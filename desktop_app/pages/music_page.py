"""Music Player: a second view over the Player's engine, queue and library."""
from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QMessageBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QLineEdit, QStyle, QStyledItemDelegate, QListWidget, QListWidgetItem, QMenu, QSlider, QStackedWidget, QButtonGroup, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from desktop_app.app_mode import AUDIO_PATTERNS
from desktop_app.pages.player_page import SeekSlider
from desktop_app.playlist.service import AUDIO_EXT, PlaylistService
from desktop_app.services.extras import Lyrics, MediaKeys, Spectrum, levels
from desktop_app.services.transitions import Transitions
from desktop_app.services.music import Scanner, audio_files, write_tags
from desktop_app.widgets.playlist_panel import format_time
from desktop_app.widgets.folder_browser import FolderBrowser
from desktop_app.widgets.icons import icon
from desktop_app.widgets.visualizer import Visualizer
from desktop_app.widgets.tool_style import button, card, style_tool

TABS = ("Songs", "Albums", "Artists", "Favorites", "Recent", "Playlists", "Folders")
ROLE = Qt.ItemDataRole.UserRole


class NoOutline(QStyledItemDelegate):
    """Rows show hover and selection by their background only, with no focus box."""

    def initStyleOption(self, option, index) -> None:  # noqa: N802
        super().initStyleOption(option, index)
        option.state &= ~QStyle.StateFlag.State_HasFocus


class MusicPlayerPage(QWidget):
    home_requested = Signal()

    def __init__(self, player, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.player, self.library = player, player.library
        self.covers = player._state_file.with_name("covers")
        self.tracks: dict[str, dict] = {}
        self.group = None  # (column, value) while inside an album, artist or playlist
        self.scanner = None
        self._pending: list = []
        self._shown = None
        self.setAcceptDrops(True)
        self.header_buttons = [button(None, "＋ Add Folder", self.add_folder, "accent"),
                               button(None, "Add Files", self.browse, "")]
        columns = QHBoxLayout(self)
        columns.setContentsMargins(8, 4, 8, 8)
        left = QVBoxLayout()
        columns.addLayout(left, 1)
        library_card = card()
        root = QVBoxLayout(library_card)
        left.addWidget(library_card, 1)
        top = QHBoxLayout()
        self.tab_bar = QWidget()  # lives in the window header, where the player has its menus
        tab_line = QHBoxLayout(self.tab_bar)
        tab_line.setContentsMargins(0, 0, 0, 0)
        tab_line.setSpacing(2)
        self.tabs = QButtonGroup(self)
        for index, name in enumerate(TABS):
            tab = button(tab_line, name, name="headerTab")
            tab.setCheckable(True)
            tab.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            tab.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tabs.addButton(tab, index)
        self.tabs.button(0).setChecked(True)
        self.tabs.idClicked.connect(lambda *_: self.open_group(None))
        self.search = QLineEdit(placeholderText="Search title, artist, album, genre")
        self.typing = QTimer(self, singleShot=True, interval=150)  # one refresh per pause
        self.typing.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda *_: self.typing.start())
        self._icons: dict = {}
        self._words = None
        top.addWidget(self.search, 1)
        self.import_button = button(top, "Import playlist", self.import_playlist)
        button(top, "Library ▾", self._library_menu)
        root.addLayout(top)

        self.heading = button(None, "", lambda: self.open_group(None))
        root.addWidget(self.heading, 0, Qt.AlignmentFlag.AlignLeft)

        self.views = QStackedWidget()
        self.table = QTreeWidget()
        self.table.setHeaderLabels(["#", "Title", "Artist", "Album", "Genre", "Year", "Time"])
        self.table.setRootIsDecorated(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        header = self.table.header()
        header.setStretchLastSection(False)
        for column, width in ((0, 50), (4, 110), (5, 70), (6, 90)):
            self.table.setColumnWidth(column, width)
        for column in (1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.table.itemActivated.connect(self._play_row)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)  # natural order until clicked
        self.grid = QListWidget()
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._group_menu)
        self.grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid.setMovement(QListWidget.Movement.Static)
        self.grid.setIconSize(QSize(150, 150))
        self.grid.setGridSize(QSize(180, 215))
        self.grid.setWordWrap(True)
        self.grid.itemClicked.connect(lambda item: self.open_group(item.data(ROLE)))
        self.queue = QListWidget()
        for view in (self.table, self.queue):
            view.setItemDelegate(NoOutline(view))
        self.queue.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.queue.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, self._reordered))
        self.queue.itemActivated.connect(lambda item: self._start(item.data(ROLE)))
        self.queue.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.queue.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.queue.customContextMenuRequested.connect(self._queue_menu)
        QShortcut(QKeySequence.StandardKey.Delete, self.queue, self._remove_queued,
                  context=Qt.ShortcutContext.WidgetShortcut)
        self.keys = MediaKeys({0xB3: player.toggle_play, 0xB0: player.play_next,
                               0xB1: player.play_previous, 0xB2: player.stop})
        for key, code, action in ((Qt.Key.Key_MediaPlay, 0xB3, player.toggle_play),
                                  (Qt.Key.Key_MediaTogglePlayPause, 0xB3, player.toggle_play),
                                  (Qt.Key.Key_MediaNext, 0xB0, player.play_next),
                                  (Qt.Key.Key_MediaPrevious, 0xB1, player.play_previous)):
            if code not in self.keys.registered:  # in-app fallback
                QShortcut(QKeySequence(key), self.window(), action,
                          context=Qt.ShortcutContext.ApplicationShortcut)
        self.settings_file = player._state_file.with_name("music_settings.json")
        try:
            self.settings = json.loads(self.settings_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.settings = {}
        self.transitions = Transitions(player, self.settings.get("transition", 0))
        self.animate = QTimer(self, interval=50)
        self.animate.timeout.connect(self._animate)
        self.sleep = QTimer(self, singleShot=True)
        self.sleep.timeout.connect(self._sleep_now)
        self.folders = FolderBrowser(player._state_file.with_name("master_folder.txt"),
                                     AUDIO_EXT, self._play_from_folder,
                                     lambda files: self._play_from_folder(files, 0))
        for view in (self.table, self.grid, self.folders):
            self.views.addWidget(view)
        root.addWidget(self.views, 1)
        self.status = QLabel()
        root.addWidget(self.status)

        side = card()  # the queue, placed like the Video Player's playlist
        side.setFixedWidth(340)
        panel = QVBoxLayout(side)
        head = QHBoxLayout()
        button(head, "＋ Add", self.browse)
        self.queue_title = QLabel("Queue · 0", alignment=Qt.AlignmentFlag.AlignCenter)
        self.queue_title.setStyleSheet("font-size:13pt; font-weight:700;")
        head.addWidget(self.queue_title, 1)
        self.lyrics_button = button(head, "Lyrics", self._toggle_lyrics, "option")
        self.lyrics_button.setCheckable(True)
        button(head, "Clear", lambda: (player._clear_playlist(), self._fill_queue()))
        panel.addLayout(head)
        panel.addWidget(self.queue, 1)
        self.lyrics = QListWidget()
        self.lyrics.setWordWrap(True)
        self.lyrics.hide()
        self.lines: list = []
        panel.addWidget(self.lyrics, 1)
        columns.addWidget(side)

        transport = card()  # Now Playing
        stack = QVBoxLayout(transport)
        seek_row = QHBoxLayout()
        self.position = QLabel("00:00:00")
        self.seek = SeekSlider(Qt.Orientation.Horizontal)  # click jumps, drag scrubs
        self.seek.setRange(0, 10000)
        self._seek_hold = 0.0  # until then, the engine may still report the old position
        self.scrub = QTimer(self, singleShot=True, interval=80)  # seeks while dragging
        self.scrub.timeout.connect(self._seek)
        self.seek.sliderPressed.connect(self._scrub)
        self.seek.sliderMoved.connect(self._scrub)
        self.seek.sliderReleased.connect(self._seek)
        self.seek.actionTriggered.connect(  # keys and wheel
            lambda _: None if self.seek.isSliderDown() else self.scrub.start())
        self.length = QLabel("00:00:00")
        seek_row.addWidget(self.position)
        seek_row.addWidget(self.seek, 1)
        seek_row.addWidget(self.length)
        stack.addLayout(seek_row)
        bar = QHBoxLayout()
        self.art = QLabel("♫", alignment=Qt.AlignmentFlag.AlignCenter)
        self.art.setFixedSize(56, 56)
        bar.addWidget(self.art)
        self.now = QLabel("Nothing playing")
        self.now.setTextFormat(Qt.TextFormat.PlainText)
        self.now.setFixedWidth(220)
        bar.addWidget(self.now)
        bar.addStretch(1)
        self.previous = button(bar, "", player.play_previous)
        self.play = button(bar, "", self._toggle_play, "blue")
        self.next = button(bar, "", player.play_next)
        bar.addStretch(1)
        self.shuffle = button(bar, "Shuffle", self._shuffle, "option")
        self.shuffle.setCheckable(True)
        self.repeat = button(bar, "Repeat: off", player._cycle_repeat, "option")
        mini = button(bar, "Mini player", lambda: self.window().open_mini_music(), "option")
        mini.setToolTip("Minimise the app and keep small music controls on screen")
        self.volume_icon = QLabel()
        bar.addWidget(self.volume_icon)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(100)
        self.volume.setValue(player.volume_slider.value())
        self.volume.valueChanged.connect(player.volume_slider.setValue)
        player.volume_slider.valueChanged.connect(self.volume.setValue)
        bar.addWidget(self.volume)
        stack.addLayout(bar)
        self.visualizer = Visualizer()
        self.visualizer.setVisible(bool(self.settings.get("visualizer", True)))
        left.addWidget(self.visualizer)
        left.addWidget(transport)
        self.spectrum, self._frames, self._worker = b"", None, None
        self._ink = "#1c2430"

        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self._tick)

    def apply_theme(self, theme: str) -> None:
        hover, picked = (("rgba(23,168,122,35)", "rgba(23,168,122,95)") if theme == "light"
                         else ("rgba(255,255,255,20)", "rgba(23,168,122,110)"))
        views = ("QTreeWidget", "QListWidget")
        rows = lambda state: ", ".join(f"{view}::item{state}" for view in views)
        self._ink = style_tool(self, theme, (
            f"QTreeWidget, QListWidget {{ outline:0; }} {rows('')} {{ border:0; }}"
            f"{rows(':hover')} {{ background:{hover}; border:0; }}"
            f"{rows(':selected')} {{ background:{picked}; border:0; }}"))
        self.previous.setIcon(icon("previous", self._ink))
        self.next.setIcon(icon("next", self._ink))
        self.play.setIcon(icon("play", "#ffffff"))
        self.volume_icon.setPixmap(icon("volume", self._ink).pixmap(22, 22))

    # --- library ---
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.tracks = {str(t["path"]): t for t in self.library.tracks()}
        self.refresh()
        self.timer.start()
        self.animate.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        self.timer.stop()
        self.animate.stop()
        super().hideEvent(event)

    def browse(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add music", "", f"Audio ({AUDIO_PATTERNS})")
        if paths:
            self.open_files(paths)

    def add_folder(self) -> None:
        if folder := QFileDialog.getExistingDirectory(self, "Add music folder"):
            self._remember([folder])
            self.import_paths([folder])

    def open_files(self, paths: list) -> None:
        """Opened or dropped files join the library; loose files also start playing."""
        self._remember([p for p in paths if Path(p).is_dir()])
        self.import_paths(paths)
        if loose := audio_files([p for p in paths if Path(p).is_file()]):
            self._play(loose, 0)

    def import_paths(self, paths: list) -> None:
        if self.scanner is not None:
            self._pending += paths
            return
        known = {key: (track["mtime_ns"], track["size"]) for key, track in self.tracks.items()}
        self._failures = 0
        self.scanner = Scanner(paths, self.covers, known, self)
        self.scanner.artwork = self.player.preferences.get("music_artwork")
        self.scanner.track.connect(self._add_track)
        self.scanner.progress.connect(lambda n, total: self.status.setText(f"Scanning {n} of {total}"))
        self.scanner.failed.connect(self._scan_failed)
        self.scanner.finished.connect(self._scanned)
        self.scanner.start()

    def _add_track(self, track: dict) -> None:
        self.library.save_track(track, time.time())
        self.tracks[str(track["path"])] = track

    def _scanned(self) -> None:
        self.scanner = None
        if self._pending:
            paths, self._pending = self._pending, []
            self.import_paths(paths)
        self.refresh()
        if self.scanner is None and self._failures:
            self.status.setText(f"{self.status.text()} · {self._failures} unreadable file(s) skipped")

    def _scan_failed(self, count: int) -> None:
        self._failures = count

    def _remember(self, folders: list) -> None:
        known = self.settings.get("folders", [])
        self._store("folders", list(dict.fromkeys([*known, *map(str, folders)])))

    def _store(self, key: str, value) -> None:
        self.settings[key] = value
        try:
            self.settings_file.write_text(json.dumps(self.settings), encoding="utf-8")
        except OSError:
            self.status.setText("Could not save music settings")

    def _set_transition(self, mode: int) -> None:
        self.transitions.stop_fade()
        self.transitions.mode = mode
        self._store("transition", mode)

    def _toggle_lyrics(self) -> None:
        shown = self.lyrics_button.isChecked()
        self.lyrics.setVisible(shown)
        self.queue.setVisible(not shown)
        self._shown = None  # reload for the current song

    def _load_extras(self, path) -> None:
        self.lines = []
        self.lyrics.clear()
        self.spectrum, self._frames = b"", str(path)
        if self._worker is not None and self._worker.path != self._frames:
            self._worker.stop()  # _analysed then starts the new song
        if self.lyrics_button.isChecked():  # read off the UI thread
            self._words = Lyrics(str(path), self)
            self._words.ready.connect(self._show_lyrics)
            self._words.finished.connect(self._words.deleteLater)
            self._words.start()
        self._analyse()

    def _show_lyrics(self, path: str, lines: list) -> None:
        if path != self._frames:
            return  # the song changed meanwhile
        self.lines = lines
        self.lyrics.clear()
        self.lyrics.addItems([words for _, words in lines]
                             or ["No lyrics. Put a .lrc file with the song's name beside it."])

    def _analyse(self) -> None:
        if self._worker is None and self._frames and Path(self._frames).is_file():
            self._worker = Spectrum(self._frames, self)
            self._worker.ready.connect(self._spectrum_ready)
            self._worker.finished.connect(self._analysed)
            self._worker.start()

    def _spectrum_ready(self, path: str, data: bytes) -> None:
        if path == self._frames:
            self.spectrum = data

    def _analysed(self) -> None:
        done, self._worker = self._worker, None
        done.deleteLater()
        if done.path != self._frames:  # the song changed meanwhile
            self._analyse()

    def _animate(self) -> None:
        controller = self.player.controller
        if controller is None or not controller.is_loaded:
            return
        position = controller.position
        if (not self.seek.isSliderDown() and not self.scrub.isActive() and controller.duration > 0
                and time.monotonic() > self._seek_hold):
            self.seek.setValue(round(position / controller.duration * 10000))
            self.position.setText(format_time(position))
        self.visualizer.show_levels(levels(self.spectrum, position))
        if self.lyrics_button.isChecked() and self.lines and self.lines[0][0] is not None:
            row = sum(when <= position for when, _ in self.lines) - 1
            if row >= 0 and row != self.lyrics.currentRow():
                self.lyrics.setCurrentRow(row)
                self.lyrics.scrollToItem(self.lyrics.item(row),
                                         QAbstractItemView.ScrollHint.PositionAtCenter)

    def shutdown(self) -> None:
        self.keys.close()
        self.transitions.shutdown()
        self.animate.stop()
        if self._worker is not None:
            self._worker.stop()
            self._worker.wait()
        for worker in self.findChildren(Lyrics):
            worker.wait()
        if self.scanner is not None:
            self.scanner.requestInterruption()
            self.scanner.wait()

    # --- views ---
    def navigate(self, forward: bool) -> bool:
        """Mouse Back and Forward inside this page; False when there is nowhere to go."""
        if self.views.currentWidget() is self.folders:
            if not (self.folders.future if forward else self.folders.past):
                return False
            (self.folders.forward if forward else self.folders.back)()
            return True
        if not forward and self.group is not None:
            self.open_group(None)
            return True
        return False

    def open_group(self, group) -> None:
        self.group = group
        self.table.header().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.refresh()

    def _matching(self) -> list[dict]:
        words = self.search.text().lower().split()
        found = [t for t in self.tracks.values() if all(
            w in f"{t['title']} {t['artist']} {t['album']} {t['genre']}".lower() for w in words)]
        return sorted(found, key=lambda t: t["title"].lower())

    def refresh(self) -> None:
        tab, found, group = TABS[self.tabs.checkedId()], self._matching(), self.group
        self.heading.setVisible(group is not None)
        self.status.setText(f"{len(self.tracks)} song{'' if len(self.tracks) == 1 else 's'}" if self.tracks
                            else "Add a folder to build your music library.")
        self._fill_queue()
        if tab == "Folders":
            self.import_button.setVisible(False)
            self.views.setCurrentWidget(self.folders)
            self.folders.filter(self.search.text())
        elif group is None and tab in ("Albums", "Artists", "Playlists"):
            self._fill_grid(tab, found)
        else:
            if group:
                kind, value = group
                self.heading.setText(f"← {value[0] if kind == 'album' else value}")
                found = self._members(group, found)
            elif tab in ("Favorites", "Recent"):
                media = self.library.media(sort="recent", favorites=tab == "Favorites")
                found = self._ordered(found, [m.path for m in media])
            self._fill_table(found)

    def _members(self, group, found: list) -> list:
        kind, value = group
        if kind == "playlist":
            return self._ordered(found, self.library.playlist_paths(value))
        if kind == "artist":
            found = [t for t in found if t["artist"] == value]
        else:
            found = [t for t in found if (t["album"], t["album_artist"]) == tuple(value)]
        return sorted(found, key=lambda t: (t["album"], t["disc_number"], t["track_number"]))

    @staticmethod
    def _ordered(found: list, paths: list) -> list:
        by_path = {str(t["path"]): t for t in found}
        return [by_path[str(p)] for p in paths if str(p) in by_path]

    def _play_from_folder(self, files: list, index: int) -> None:
        self.import_paths(files)  # tags and artwork join the library
        self._play(files, index)

    def _fill_table(self, found: list) -> None:
        self.import_button.setVisible(TABS[self.tabs.checkedId()] == "Playlists")
        self.table.setSortingEnabled(False)
        self.table.clear()
        for t in found:
            title = t["title"] if t["path"].is_file() else f"{t['title']}  (missing)"
            row = QTreeWidgetItem(["", title, t["artist"], t["album"], t["genre"], "",
                                   format_time(t["duration"])])
            for column, key in ((0, "track_number"), (5, "year")):
                if t[key]:
                    row.setData(column, Qt.ItemDataRole.DisplayRole, t[key])
            row.setData(0, ROLE, str(t["path"]))
            self.table.addTopLevelItem(row)
        self.table.setSortingEnabled(True)
        self.views.setCurrentWidget(self.table)

    def _fill_grid(self, tab: str, found: list) -> None:
        cards: dict = {}  # key -> (label, cover)
        if tab == "Playlists":
            for name, count in self.library.playlists():
                cards[("playlist", name)] = (f"{name}\n{count} songs", "")
        for t in found if tab != "Playlists" else []:
            if tab == "Albums":
                key, label = ("album", (t["album"], t["album_artist"])), f"{t['album']}\n{t['album_artist']}"
            else:
                key, label = ("artist", t["artist"]), t["artist"]
            if key not in cards or not cards[key][1]:
                cards[key] = (label, t["cover_path"])
        self.import_button.setVisible(tab == "Playlists")
        self.grid.clear()
        for key, (label, cover) in sorted(cards.items(), key=lambda c: c[1][0].lower()):
            item = QListWidgetItem(self._cover(cover), label)
            item.setData(ROLE, key)
            self.grid.addItem(item)
        self.views.setCurrentWidget(self.grid)

    def _cover(self, path: str) -> QIcon:
        if path not in self._icons:  # decode and shrink each cover once
            picture = QPixmap(path) if path else QPixmap()
            if picture.isNull():
                picture = QPixmap(150, 150)
                picture.fill(Qt.GlobalColor.darkGray)
            self._icons[path] = QIcon(picture.scaled(
                150, 150, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        return self._icons[path]

    def _fill_queue(self) -> None:
        self.queue.clear()
        playlist = self.player.playlist
        self.queue.setUpdatesEnabled(False)
        rows = {id(entry): row for row, entry in enumerate(playlist.items)}
        for entry in playlist.play_order:
            track = self.tracks.get(str(entry.path))
            item = QListWidgetItem(f"{track['title']} – {track['artist']}" if track else entry.name)
            item.setData(ROLE, rows[id(entry)])
            self.queue.addItem(item)
            if entry is playlist.current:
                self.queue.setCurrentItem(item)
        self.queue.setUpdatesEnabled(True)
        self.queue_title.setText(f"Queue · {self.queue.count()}")

    # --- playback ---
    def _play_row(self, row, _column=0) -> None:
        rows = range(self.table.topLevelItemCount())
        paths = [self.table.topLevelItem(i).data(0, ROLE) for i in rows]
        self._play(paths, self.table.indexOfTopLevelItem(row))

    def _play(self, paths: list, index: int) -> None:
        player = self.player
        player.use_queue(True)
        player.history.add(player.playlist)  # the old queue stays recoverable
        player._clear_playlist(keep_current=False)
        added = player.playlist.add([Path(p) for p in paths])
        self._start(player.playlist.items.index(added[index]))

    def _toggle_play(self) -> None:
        player = self.player
        current = player.current_file
        if current is None or Path(str(current)).suffix.lower() in AUDIO_EXT:
            player.toggle_play()
        elif player.playlist.items:  # a paused video is loaded: play the music queue
            self._start(max(0, player.playlist.current_index))

    def _start(self, index: int) -> None:
        self.player._failed.clear()
        self.player._play_item(self.player.playlist.select(index), ask=False)

    def _reordered(self) -> None:
        playlist = self.player.playlist
        shown = [playlist.items[self.queue.item(i).data(ROLE)] for i in range(self.queue.count())]
        order = playlist.play_order
        playlist.reorder_queue([order.index(entry) for entry in shown])
        self.player._refresh_playlist()
        self._fill_queue()

    def _enqueue(self, paths: list, next_up: bool = False) -> None:
        playlist = self.player.playlist
        (playlist.queue_next if next_up else playlist.add)(paths)
        self.player._refresh_playlist()
        self._fill_queue()

    def _remove_queued(self) -> None:
        self.player._remove_items([i.data(ROLE) for i in self.queue.selectedItems()])
        self._fill_queue()

    def _queue_menu(self, point) -> None:
        rows = [i.data(ROLE) for i in self.queue.selectedItems()]
        if not rows:
            return
        paths = [self.player.playlist.items[r].path for r in rows]
        menu = QMenu(self)
        menu.addAction("Play now", lambda: self._start(rows[0]))
        menu.addAction("Play next", lambda: self._enqueue(paths, True))
        menu.addAction("Remove from queue", self._remove_queued)
        menu.exec(self.queue.viewport().mapToGlobal(point))

    def _menu(self, point) -> None:
        paths = [Path(row.data(0, ROLE)) for row in self.table.selectedItems()]
        if not paths:
            return
        menu = QMenu(self)
        menu.addAction("Play next", lambda: self._enqueue(paths, True))
        menu.addAction("Add to queue", lambda: self._enqueue(paths))
        marked = [self.library.is_favorite(p) for p in paths]
        several = "all " if len(paths) > 1 else ""
        if not all(marked):
            menu.addAction(f"Add {several}to favorites", lambda: self._set_favorites(paths, True))
        if any(marked):
            menu.addAction(f"Remove {several}from favorites",
                           lambda: self._set_favorites(paths, False))
        menu.addAction("Save as playlist…", lambda: self._save_playlist(paths))
        for name, _ in self.library.playlists():
            menu.addAction(f"Add to “{name}”", lambda name=name: self.library.save_playlist(
                name, list(dict.fromkeys(self.library.playlist_paths(name) + paths)), time.time()))
        if self.group and self.group[0] == "playlist":
            name = self.group[1]
            menu.addAction("Remove from this playlist", lambda: (self.library.save_playlist(
                name, [p for p in self.library.playlist_paths(name) if p not in paths], time.time()),
                self.refresh()))
        menu.addSeparator()
        if len(paths) == 1:
            if paths[0].is_file():
                menu.addAction("Edit details…", lambda: self._edit(paths[0]))
            else:
                menu.addAction("Locate missing file…", lambda: self._locate(paths[0]))
        menu.addAction("Remove from library (keeps files)", lambda: self._remove(paths))
        menu.exec(self.table.viewport().mapToGlobal(point))

    def _set_favorites(self, paths: list, value: bool) -> None:
        for path in paths:
            self.library.set_favorite(path, value)
        self.refresh()

    def _group_menu(self, point) -> None:
        item = self.grid.itemAt(point)
        if item is None:
            return
        kind, value = item.data(ROLE)
        paths = [t["path"] for t in self._members((kind, value), list(self.tracks.values()))]
        menu = QMenu(self)
        if paths:
            menu.addAction("Play", lambda: self._play(paths, 0))
            menu.addAction("Play next", lambda: self._enqueue(paths, True))
            menu.addAction("Add to queue", lambda: self._enqueue(paths))
        if kind == "playlist":
            menu.addAction("Rename…", lambda: self._rename(value))
            menu.addAction("Export…", lambda: self._export(value))
            menu.addAction("Delete playlist", lambda: self._delete(value))
        menu.exec(self.grid.viewport().mapToGlobal(point))

    def _confirm(self, text: str) -> bool:
        return QMessageBox.question(self, "Music Player", text) == QMessageBox.StandardButton.Yes

    def _remove(self, paths: list) -> None:
        if not self._confirm(f"Remove {len(paths)} from the library? Files are not deleted."):
            return
        for path in paths:
            self.library.remove_track(path)
            self.tracks.pop(str(path), None)
        self.refresh()

    def _locate(self, old: Path) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Locate file", "", f"Audio ({AUDIO_PATTERNS})")
        if not name:
            return
        new = Path(name).resolve()
        if not self.library.relink(old, new):
            QMessageBox.warning(self, "Music Player", "That file is already in the library.")
            return
        self.tracks.pop(str(old), None)
        self.import_paths([new])

    def _edit(self, path: Path) -> None:
        track = self.tracks[str(path)]
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit details")
        dialog.setMinimumWidth(360)
        layout = QVBoxLayout(dialog)
        fields = {}
        for tag, key in (("title", "title"), ("artist", "artist"), ("album", "album"),
                         ("album_artist", "album_artist"), ("genre", "genre"),
                         ("date", "year"), ("track", "track_number")):
            layout.addWidget(QLabel(key.replace("_", " ").title()))
            fields[tag] = QLineEdit(str(track[key] or ""))
            layout.addWidget(fields[tag])
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                               | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(dialog.accept)
        box.rejected.connect(dialog.reject)
        layout.addWidget(box)
        if not dialog.exec():
            return
        try:
            write_tags(path, {tag: field.text().strip() for tag, field in fields.items()})
        except Exception as exc:  # locked file, unsupported format or no ffmpeg
            QMessageBox.warning(self, "Could not save", f"Stop the song if it is playing.\n{exc}")
            return
        track["mtime_ns"] = 0  # read it again
        self.import_paths([path])

    def _rename(self, old: str) -> None:
        new, ok = QInputDialog.getText(self, "Rename playlist", "Name", text=old)
        if ok and new.strip() and new.strip() != old:
            if not self.library.rename_playlist(old, new.strip()):
                QMessageBox.warning(self, "Music Player", "That name is already used.")
            self.refresh()

    def _delete(self, name: str) -> None:
        if self._confirm(f"Delete the playlist “{name}”?"):
            self.library.delete_playlist(name)
            self.refresh()

    def _export(self, name: str) -> None:
        target, _ = QFileDialog.getSaveFileName(self, "Export playlist", f"{name}.m3u8",
                                                "Playlists (*.m3u8 *.m3u)")
        if target:
            playlist = PlaylistService()
            playlist.add(self.library.playlist_paths(name))
            try:
                playlist.save(target)
            except OSError as exc:
                QMessageBox.warning(self, "Export failed", str(exc))

    def import_playlist(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Import playlist", "",
                                              "Playlists (*.m3u8 *.m3u)")
        if not name:
            return
        try:
            paths = audio_files([i.path for i in PlaylistService().load(name)
                                 if isinstance(i.path, Path)])
        except OSError as exc:
            QMessageBox.warning(self, "Import failed", str(exc))
            return
        title = Path(name).stem
        taken = {n for n, _ in self.library.playlists()}
        while title in taken:
            title += " (imported)"
        if paths:
            self.library.save_playlist(title, paths, time.time())
            self.import_paths(paths)
        self.status.setText(f"Imported {len(paths)} songs" if paths else "No audio files found")
        self.refresh()

    def _library_menu(self) -> None:
        menu = QMenu(self)
        menu.addSection("Library folders and scanning")
        menu.addAction("Add folder…", self.add_folder)
        menu.addAction("Rescan library and folders", self.rescan)
        menu.addAction("Remove missing songs", lambda: self._remove(
            [t["path"] for t in self.tracks.values() if not t["path"].is_file()]))
        menu.addSection("Playback and transitions")
        change = menu.addMenu("Between songs")
        for mode, text in ((0, "Gapless"), (3, "Crossfade 3 s"), (6, "Crossfade 6 s"),
                           (10, "Crossfade 10 s"), (-1, "Normal")):
            action = change.addAction(text, lambda m=mode: self._set_transition(m))
            action.setCheckable(True)
            action.setChecked(mode == self.transitions.mode)
        menu.addSection("Audio output and equalizer")
        menu.addAction("Equalizer, output and ReplayGain…",
                       lambda: self.player.show_settings("audio"))
        menu.addSection("Lyrics and visualiser")
        lyrics = menu.addAction("Show lyrics", self.lyrics_button.click)
        lyrics.setCheckable(True)
        lyrics.setChecked(self.lyrics_button.isChecked())
        bars = menu.addAction("Show visualiser")
        bars.setCheckable(True)
        bars.setChecked(not self.visualizer.isHidden())
        bars.toggled.connect(self._show_visualizer)
        menu.addSection("Media keys and sleep timer")
        keys = menu.addAction("Media keys work system-wide" if len(self.keys.registered) == 4
                              else "Media keys work while PlayEdit is focused")
        keys.setEnabled(False)
        sleep = menu.addMenu("Sleep timer")
        sleep.addAction("Off", self.sleep.stop)
        for minutes in (15, 30, 60):
            sleep.addAction(f"{minutes} minutes", lambda m=minutes: self.sleep.start(m * 60000))
        menu.exec(self.cursor().pos())

    def _show_visualizer(self, shown: bool) -> None:
        self.visualizer.setVisible(shown)
        self._store("visualizer", shown)

    def rescan(self) -> None:
        for track in self.tracks.values():
            track["mtime_ns"] = 0
        self.import_paths([p for p in self.settings.get("folders", []) if Path(p).is_dir()]
                          + [t["path"] for t in self.tracks.values() if t["path"].is_file()])

    def _sleep_now(self) -> None:
        if self.player.controller is not None and self.player.controller.is_loaded:
            self.player.controller.pause()

    def _save_playlist(self, paths: list) -> None:
        name, ok = QInputDialog.getText(self, "Save playlist", "Name")
        if ok and name.strip():
            self.library.save_playlist(name.strip(), paths, time.time())
            self.refresh()

    def _shuffle(self) -> None:
        self.player._toggle_shuffle()
        self._fill_queue()

    def _scrub(self, *_) -> None:
        controller = self.player.controller
        if controller is not None and controller.is_loaded:  # the time follows at once
            self.position.setText(format_time(controller.duration * self.seek.sliderPosition() / 10000))
        if not self.scrub.isActive():  # at most one seek per interval, however fast the drag
            self.scrub.start()

    def _seek(self) -> None:
        self.scrub.stop()
        controller = self.player.controller
        if controller is not None and controller.is_loaded:
            self._seek_hold = time.monotonic() + .4
            controller.seek(controller.duration * self.seek.sliderPosition() / 10000, False, True)

    def _tick(self) -> None:
        player, controller = self.player, self.player.controller
        self.shuffle.setChecked(player.playlist.shuffle)
        self.repeat.setText(f"Repeat: {player.playlist.repeat}")
        loaded = controller is not None and controller.is_loaded
        self.play.setIcon(icon("pause" if loaded and not controller.is_paused else "play", "#ffffff"))
        if not loaded:
            return
        self.length.setText(format_time(controller.duration))
        current = player.current_file
        if current != self._shown:
            self._shown = current
            self._load_extras(current)
            track = self.tracks.get(str(current))
            self.now.setText("\n".join((track["title"], track["artist"], track["album"])) if track
                             else Path(str(current)).name)
            picture = QPixmap(track["cover_path"] if track else "")
            if picture.isNull():
                self.art.setText("♫")
            else:
                self.art.setPixmap(picture.scaled(72, 72, Qt.AspectRatioMode.KeepAspectRatio,
                                                  Qt.TransformationMode.SmoothTransformation))
            self._fill_queue()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        if paths := [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]:
            event.acceptProposedAction()
            self.open_files(paths)
