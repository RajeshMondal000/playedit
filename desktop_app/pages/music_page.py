"""Music Player: a second view over the Player's engine, queue and library."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton,
                               QSlider, QStackedWidget, QTabBar, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from desktop_app.app_mode import AUDIO_PATTERNS
from desktop_app.services.music import Scanner, audio_files
from desktop_app.widgets.playlist_panel import format_time
from desktop_app.widgets.window_frame import WindowButtons

TABS = ("Songs", "Albums", "Artists", "Favorites", "Recent", "Playlists", "Queue")
ROLE = Qt.ItemDataRole.UserRole


def _button(row, text: str, action) -> QPushButton:
    button = QPushButton(text)
    button.clicked.connect(lambda *_: action())
    row.addWidget(button)
    return button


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
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 4, 6, 12)

        top = QHBoxLayout()
        _button(top, "← PlayEdit", self.home_requested.emit)
        self.tabs = QTabBar()
        for name in TABS:
            self.tabs.addTab(name)
        self.tabs.currentChanged.connect(lambda *_: self.open_group(None))
        top.addWidget(self.tabs)
        self.search = QLineEdit(placeholderText="Search title, artist, album, genre")
        self.search.textChanged.connect(lambda *_: self.refresh())
        top.addWidget(self.search, 1)
        _button(top, "Add folder", self.add_folder)
        _button(top, "Add files", self.browse)
        top.addWidget(WindowButtons())
        root.addLayout(top)

        self.heading = QPushButton()  # back link from an album, artist or playlist
        self.heading.clicked.connect(lambda *_: self.open_group(None))
        root.addWidget(self.heading, 0, Qt.AlignmentFlag.AlignLeft)

        self.views = QStackedWidget()
        self.table = QTreeWidget()
        self.table.setHeaderLabels(["#", "Title", "Artist", "Album", "Genre", "Time"])
        self.table.setRootIsDecorated(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        for column, width in enumerate((50, 320, 220, 240, 120)):
            self.table.setColumnWidth(column, width)
        self.table.itemActivated.connect(self._play_row)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid.setMovement(QListWidget.Movement.Static)
        self.grid.setIconSize(QSize(150, 150))
        self.grid.setGridSize(QSize(180, 215))
        self.grid.setWordWrap(True)
        self.grid.itemClicked.connect(lambda item: self.open_group(item.data(ROLE)))
        self.queue = QListWidget()
        self.queue.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.queue.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, self._reordered))
        self.queue.itemActivated.connect(lambda item: self._start(self.queue.row(item)))
        for view in (self.table, self.grid, self.queue):
            self.views.addWidget(view)
        root.addWidget(self.views, 1)
        self.status = QLabel()
        root.addWidget(self.status)

        bar = QHBoxLayout()  # Now Playing
        self.art = QLabel("♫", alignment=Qt.AlignmentFlag.AlignCenter)
        self.art.setFixedSize(72, 72)
        bar.addWidget(self.art)
        self.now = QLabel("Nothing playing")
        self.now.setTextFormat(Qt.TextFormat.PlainText)
        self.now.setFixedWidth(220)
        bar.addWidget(self.now)
        _button(bar, "⏮", player.play_previous)
        self.play = _button(bar, "▶", player.toggle_play)
        _button(bar, "⏭", player.play_next)
        self.position = QLabel("00:00:00")
        bar.addWidget(self.position)
        self.seek = QSlider(Qt.Orientation.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.sliderReleased.connect(self._seek)
        bar.addWidget(self.seek, 1)
        self.length = QLabel("00:00:00")
        bar.addWidget(self.length)
        self.shuffle = _button(bar, "Shuffle", self._shuffle)
        self.repeat = _button(bar, "Repeat: off", player._cycle_repeat)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(90)
        self.volume.setValue(player.volume_slider.value())
        self.volume.valueChanged.connect(player.volume_slider.setValue)
        player.volume_slider.valueChanged.connect(self.volume.setValue)
        bar.addWidget(self.volume)
        root.addLayout(bar)

        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self._tick)

    # --- library ---
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.tracks = {str(t["path"]): t for t in self.library.tracks()}
        self.refresh()
        self.timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        self.timer.stop()
        super().hideEvent(event)

    def browse(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add music", "", f"Audio ({AUDIO_PATTERNS})")
        if paths:
            self.open_files(paths)

    def add_folder(self) -> None:
        if folder := QFileDialog.getExistingDirectory(self, "Add music folder"):
            self.import_paths([folder])

    def open_files(self, paths: list) -> None:
        """Opened or dropped files join the library; loose files also start playing."""
        self.import_paths(paths)
        if loose := audio_files([p for p in paths if Path(p).is_file()]):
            self._play(loose, 0)

    def import_paths(self, paths: list) -> None:
        if self.scanner is not None:
            self._pending += paths
            return
        known = {key: track["mtime"] for key, track in self.tracks.items()}
        self.scanner = Scanner(paths, self.covers, known, self)
        self.scanner.track.connect(self._add_track)
        self.scanner.progress.connect(lambda n, total: self.status.setText(f"Scanning {n} of {total}"))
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

    def shutdown(self) -> None:
        if self.scanner is not None:
            self.scanner.requestInterruption()
            self.scanner.wait()

    # --- views ---
    def open_group(self, group) -> None:
        self.group = group
        self.refresh()

    def _matching(self) -> list[dict]:
        words = self.search.text().lower().split()
        found = [t for t in self.tracks.values() if all(
            w in f"{t['title']} {t['artist']} {t['album']} {t['genre']}".lower() for w in words)]
        return sorted(found, key=lambda t: t["title"].lower())

    def refresh(self) -> None:
        tab, found, group = TABS[self.tabs.currentIndex()], self._matching(), self.group
        self.heading.setVisible(group is not None)
        self.status.setText(f"{len(self.tracks)} songs" if self.tracks
                            else "Add a folder to build your music library.")
        if tab == "Queue":
            self._fill_queue()
        elif group is None and tab in ("Albums", "Artists", "Playlists"):
            self._fill_grid(tab, found)
        else:
            if group:
                kind, value = group
                self.heading.setText(f"← {value[0] if kind == 'album' else value}")
                if kind == "album":
                    found = sorted((t for t in found if (t["album"], t["album_artist"]) == tuple(value)),
                                   key=lambda t: (t["disc_number"], t["track_number"]))
                elif kind == "artist":
                    found = [t for t in found if t["artist"] == value]
                else:
                    found = self._ordered(found, self.library.playlist_paths(value))
            elif tab in ("Favorites", "Recent"):
                media = self.library.media(sort="recent", favorites=tab == "Favorites")
                found = self._ordered(found, [m.path for m in media])
            self._fill_table(found)

    @staticmethod
    def _ordered(found: list, paths: list) -> list:
        by_path = {str(t["path"]): t for t in found}
        return [by_path[str(p)] for p in paths if str(p) in by_path]

    def _fill_table(self, found: list) -> None:
        self.table.clear()
        for t in found:
            row = QTreeWidgetItem([str(t["track_number"] or ""), t["title"], t["artist"],
                                   t["album"], t["genre"], format_time(t["duration"])])
            row.setData(0, ROLE, str(t["path"]))
            self.table.addTopLevelItem(row)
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
        self.grid.clear()
        for key, (label, cover) in sorted(cards.items(), key=lambda c: c[1][0].lower()):
            picture = QPixmap(cover)
            if picture.isNull():
                picture = QPixmap(150, 150)
                picture.fill(Qt.GlobalColor.darkGray)
            item = QListWidgetItem(QIcon(picture), label)
            item.setData(ROLE, key)
            self.grid.addItem(item)
        self.views.setCurrentWidget(self.grid)

    def _fill_queue(self) -> None:
        self.queue.clear()
        for index, entry in enumerate(self.player.playlist.items):
            track = self.tracks.get(str(entry.path))
            item = QListWidgetItem(f"{track['title']} – {track['artist']}" if track else entry.name)
            item.setData(ROLE, index)
            self.queue.addItem(item)
        self.queue.setCurrentRow(self.player.playlist.current_index)
        self.views.setCurrentWidget(self.queue)

    # --- playback ---
    def _play_row(self, row, _column=0) -> None:
        rows = range(self.table.topLevelItemCount())
        paths = [self.table.topLevelItem(i).data(0, ROLE) for i in rows]
        self._play(paths, self.table.indexOfTopLevelItem(row))

    def _play(self, paths: list, index: int) -> None:
        player = self.player
        player.history.add(player.playlist)  # the old queue stays recoverable
        player._clear_playlist(keep_current=False)
        added = player.playlist.add([Path(p) for p in paths])
        self._start(player.playlist.items.index(added[index]))

    def _start(self, index: int) -> None:
        self.player._failed.clear()
        self.player._play_item(self.player.playlist.select(index), ask=False)

    def _reordered(self) -> None:
        self.player.playlist.reorder([self.queue.item(i).data(ROLE) for i in range(self.queue.count())])
        self.player._refresh_playlist()
        self._fill_queue()

    def _menu(self, point) -> None:
        paths = [Path(row.data(0, ROLE)) for row in self.table.selectedItems()]
        if not paths:
            return
        menu = QMenu(self)
        menu.addAction("Add to queue", lambda: (self.player.playlist.add(paths),
                                                self.player._refresh_playlist()))
        favorite = self.library.is_favorite(paths[0])
        menu.addAction("Remove from favorites" if favorite else "Add to favorites",
                       lambda: ([self.library.set_favorite(p, not favorite) for p in paths],
                                self.refresh()))
        menu.addAction("Save as playlist…", lambda: self._save_playlist(paths))
        for name, _ in self.library.playlists():
            menu.addAction(f"Add to “{name}”", lambda name=name: self.library.save_playlist(
                name, list(dict.fromkeys(self.library.playlist_paths(name) + paths)), time.time()))
        menu.exec(self.table.viewport().mapToGlobal(point))

    def _save_playlist(self, paths: list) -> None:
        name, ok = QInputDialog.getText(self, "Save playlist", "Name")
        if ok and name.strip():
            self.library.save_playlist(name.strip(), paths, time.time())
            self.refresh()

    def _shuffle(self) -> None:
        self.player._toggle_shuffle()

    def _seek(self) -> None:
        controller = self.player.controller
        if controller is not None and controller.is_loaded:
            controller.seek(controller.duration * self.seek.value() / 1000, False, True)

    def _tick(self) -> None:
        player, controller = self.player, self.player.controller
        self.shuffle.setText("Shuffle: on" if player.playlist.shuffle else "Shuffle: off")
        self.repeat.setText(f"Repeat: {player.playlist.repeat}")
        loaded = controller is not None and controller.is_loaded
        self.play.setText("⏸" if loaded and not controller.is_paused else "▶")
        if not loaded:
            return
        self.position.setText(format_time(controller.position))
        self.length.setText(format_time(controller.duration))
        if not self.seek.isSliderDown() and controller.duration > 0:
            self.seek.setValue(int(controller.position / controller.duration * 1000))
        current = player.current_file
        if current != self._shown:
            self._shown = current
            track = self.tracks.get(str(current))
            self.now.setText("\n".join((track["title"], track["artist"], track["album"])) if track
                             else Path(str(current)).name)
            picture = QPixmap(track["cover_path"] if track else "")
            if picture.isNull():
                self.art.setText("♫")
            else:
                self.art.setPixmap(picture.scaled(72, 72, Qt.AspectRatioMode.KeepAspectRatio,
                                                  Qt.TransformationMode.SmoothTransformation))
            if self.views.currentWidget() is self.queue:
                self._fill_queue()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        if paths := [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]:
            event.acceptProposedAction()
            self.open_files(paths)
