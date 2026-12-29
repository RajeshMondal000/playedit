"""Main desktop window and application navigation."""
from __future__ import annotations

from pathlib import Path

from pathlib import Path
from PySide6.QtCore import QPoint, QRectF, QTimer
from PySide6.QtGui import QPainterPath, QRegion
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMenuBar
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QComboBox, QHBoxLayout, QMainWindow,
                               QMessageBox, QPushButton, QStackedWidget, QWidget)

from desktop_app.pages.editor_page import EditorPage
from desktop_app.pages.home_page import HomePage
from desktop_app.pages.player_page import PlayerPage
from desktop_app.widgets.overlay import ControlsOverlay
from desktop_app.widgets.window_frame import ChevronMenuBar, WindowButtons, toggle_maximized
from desktop_app.styles import set_theme, stylesheet, themed


class _NoWheelChange(QObject):
    """Scrolling must not silently change a dropdown or number box."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Wheel and isinstance(obj, (QComboBox, QAbstractSpinBox)):
            event.ignore()  # the parent can still scroll
            return True
        return False


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PlayEdit")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setContentsMargins(4, 4, 4, 4)
        self.resize(1280, 820)
        self.setMinimumSize(960, 640)

        self._no_wheel = _NoWheelChange(self)
        QApplication.instance().installEventFilter(self._no_wheel)
        self.stack = QStackedWidget(self)
        self.setCentralWidget(self.stack)

        self.home_page = HomePage(self)
        self.player_page = PlayerPage(self)
        self.editor_page = EditorPage(self)
        self.stack.addWidget(self.home_page)
        self.stack.addWidget(self.player_page)
        self.stack.addWidget(self.editor_page)

        self.home_page.open_player_requested.connect(self.show_player)
        self.home_page.open_editor_requested.connect(self.show_editor)
        self.home_page.tool_requested.connect(self.open_tool)
        self.player_page.home_requested.connect(self.show_home)
        self.player_page.editor_requested.connect(self.edit_current)
        self.editor_page.open_in_player.connect(self.open_paths_from_editor)
        self.player_page.fullscreen_requested.connect(self.toggle_fullscreen)
        self.player_page.exit_fullscreen_requested.connect(lambda: self.set_fullscreen(False))
        self.editor_page.home_requested.connect(self.show_home)
        self.editor_page.player_requested.connect(self.show_player)

        self._was_maximized = False
        self.bar = ChevronMenuBar()
        self.bar.setNativeMenuBar(False)
        self._create_menus()
        self._create_nav_buttons()
        self.player_page.preferences_changed.connect(self.apply_theme)
        self.home_page.theme_requested.connect(self.toggle_theme)
        self.editor_page.theme_requested.connect(self.toggle_theme)
        self.home_page.bind(self.player_page.preferences, self.player_page.library)
        self.home_page.play_files.connect(self.play_from_home)
        self.home_page.edit_files.connect(self.edit_from_home)
        self.apply_theme()
        geometry = self.player_page.preferences.blob("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        self.show_home()

    def _create_menus(self) -> None:
        """VLC-style menu bar. Key hints after a tab are handled by the player page."""
        page = self.player_page

        def add(menu, text, slot, key="", player=True):
            action = QAction(text, self)
            if key:
                action.setShortcut(QKeySequence(key))
                self.addAction(action)  # keeps working when the menu bar is hidden

            def run(_=False):
                if player:
                    self.show_player()
                slot()

            action.triggered.connect(run)
            menu.addAction(action)
            return action

        def check(menu, text, slot, state):
            action = add(menu, text, slot)
            action.setCheckable(True)
            menu.aboutToShow.connect(lambda: action.setChecked(state()))

        bar = self.bar
        menu = bar.addMenu("&Media")
        add(menu, "Open files…", page.open_media_dialog, "Ctrl+O")
        add(menu, "Open folder…", page.open_folder_dialog, "Ctrl+F")
        add(menu, "Add to playlist…", page.add_files_dialog)
        add(menu, "Load playlist…", page.load_playlist_dialog)
        add(menu, "Save playlist…", page.save_playlist_dialog)
        menu.addSeparator()
        add(menu, "Exit", self.close, "Ctrl+Q", player=False)

        menu = bar.addMenu("&Playback")
        add(menu, "Play / Pause\tSpace", page.toggle_play)
        add(menu, "Stop", page.stop)
        add(menu, "Previous\tP", page.play_previous)
        add(menu, "Next\tN", page.play_next)
        add(menu, "Jump back\tLeft", page.back_button.click)
        add(menu, "Jump forward\tRight", page.forward_button.click)
        speed = menu.addMenu("Speed")
        speed.aboutToShow.connect(lambda: page.fill_speed_menu(speed))
        menu.addSeparator()
        add(menu, "Set loop A\t[", lambda: page.mark_loop(0))
        add(menu, "Set loop B\t]", lambda: page.mark_loop(1))
        add(menu, "Clear loop", page.clear_loop)
        menu.addSeparator()
        check(menu, "Shuffle", page._toggle_shuffle, lambda: page.playlist.shuffle)
        repeat = add(menu, "Repeat", page._cycle_repeat)
        menu.aboutToShow.connect(lambda: repeat.setText(f"Repeat: {page.playlist.repeat}"))
        check(menu, "Stop after current", page._toggle_stop_after,
              lambda: page.playlist.stop_after_current)

        menu = bar.addMenu("&Audio")
        menu.addMenu(page.audio_menu)
        add(menu, "Load audio file…", page.open_external_audio)
        add(menu, "Remove audio file", lambda: page.remove_external("audio"))
        menu.addSeparator()
        add(menu, "Mute\tM", page.toggle_mute)
        add(menu, "Audio settings…", page.show_settings)

        menu = bar.addMenu("V&ideo")
        add(menu, "Fullscreen\tF", self.toggle_fullscreen, "F11", player=False)
        add(menu, "Take screenshot\tC", page.take_screenshot)
        add(menu, "Next frame\t.", page.step_frame)
        add(menu, "Previous frame\t,", lambda: page.step_frame(True))
        menu.addSeparator()
        aspect = menu.addMenu("Aspect ratio")
        for value in ("Original", "16:9", "4:3", "21:9", "1:1"):
            add(aspect, value, lambda v=value: page.video_action("set_aspect", v))
        crop = menu.addMenu("Crop")
        for value in ("None", "16:9", "4:3", "21:9", "1:1"):
            add(crop, value, lambda v=value: page.video_action("set", "crop", v))
        add(menu, "Rotate 90°", lambda: page.video_action("rotate"))
        add(menu, "Zoom in", lambda: page.video_action("zoom", 0.1))
        add(menu, "Zoom out", lambda: page.video_action("zoom", -0.1))
        add(menu, "Reset picture", lambda: page.video_action("reset"))

        menu = bar.addMenu("&Subtitle")
        menu.addMenu(page.subtitle_menu)
        add(menu, "Load subtitle file…", page.open_external_subtitle)
        add(menu, "Remove subtitle file", lambda: page.remove_external("sub"))
        add(menu, "Earlier\tZ", lambda: page.shift_subtitles(-0.1))
        add(menu, "Later\tX", lambda: page.shift_subtitles(0.1))
        add(menu, "Subtitle settings…", page.show_settings)

        menu = bar.addMenu("&Tools")
        add(menu, "Video editor", self.show_editor, "Ctrl+2", player=False)
        add(menu, "Edit current video", self.edit_current, "Ctrl+E", player=False)
        add(menu, "Add bookmark…\tB", page.add_bookmark)
        add(menu, "Favorite\tD", page.toggle_favorite)
        add(menu, "Library…", page.show_library, "Ctrl+L")
        add(menu, "Preferences…", page.show_preferences, "Ctrl+,")

        menu = bar.addMenu("Vie&w")
        add(menu, "Home", self.show_home, "Ctrl+H", player=False)
        add(menu, "Video player", self.show_player, "Ctrl+1", player=False)
        check(menu, "Playlist", page.playlist_button.toggle, page.playlist_button.isChecked)

        menu = bar.addMenu("&Help")
        add(menu, "About", self.show_about, player=False)

    def _create_nav_buttons(self) -> None:
        """One header line for the player and the editor; the logo goes Home."""
        bar = self.bar
        self.top = QWidget()
        self.top.setObjectName("playerTop")
        self.top.setFixedHeight(46)  # same on both pages
        line = QHBoxLayout(self.top)
        line.setContentsMargins(10, 4, 6, 4)
        line.setSpacing(8)

        def make(text, slot, tip="", name=""):
            button = QPushButton(text)
            button.setObjectName(name)
            button.setToolTip(tip)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False: slot())
            line.addWidget(button)
            return button

        self.home_button = make("PlayEdit", self.show_home, "Home (Ctrl+H)", "brand")
        self.home_button.setIcon(QIcon(str(Path(__file__).resolve().parents[1] / "assets" / "logo.png")))
        self.home_button.setIconSize(QSize(28, 28))
        line.addSpacing(6)
        self.back_button = make("▶  Player", self.show_player, "", "accent")
        line.addWidget(bar, 0, Qt.AlignmentFlag.AlignVCenter)
        line.addStretch(1)
        self.editor_tools = (self.editor_page.add_button, self.editor_page.project_button,
                             self.editor_page.info_button)
        for widget, name in zip(self.editor_tools, ("accent", "", "")):
            widget.setObjectName(name)
            widget.setCursor(Qt.CursorShape.PointingHandCursor)
            line.addWidget(widget)
        self.switch_button = make("✂  Edit Video", self._switch_page, "", "accent")
        self.settings_button = make("⚙\ufe0e  Settings", self.player_page.show_preferences)
        self.nav_theme = make("", self.toggle_theme, "", "icon")
        self.version_pill = QLabel("DESKTOP PREVIEW · 0.1.0")
        self.tail = QWidget()
        end = QHBoxLayout(self.tail)
        end.setContentsMargins(0, 0, 0, 0)
        end.setSpacing(8)
        end.addStretch(1)
        for widget in (self.nav_theme, self.version_pill, WindowButtons()):
            end.addWidget(widget)
        line.addWidget(self.tail)
        self.editor_page.surface.installEventFilter(self)
        self.editor_page.overlay.installEventFilter(self)
        for action in bar.actions():
            title = action.text().replace("&", "").replace("  ⌄", "")
            drop = title in ("Media", "Audio", "Video")
            action.setText(title + "      " if drop else title)  # room for the chevron
            action.setData("chevron" if drop else None)
        bar.installEventFilter(self)
        self.top.installEventFilter(self)
        self.setMenuWidget(self.top)
        self.stack.currentChanged.connect(lambda _: self._update_nav())
        self._update_nav()

    def _style_header(self, theme: str) -> None:
        ink, fill, line, hover = (("#eef5f4", "rgba(255,255,255,20)", "rgba(255,255,255,40)", "rgba(255,255,255,45)")
                                  if theme != "light" else
                                  ("#17241f", "rgba(255,255,255,150)", "rgba(30,80,65,50)", "rgba(255,255,255,230)"))
        self.top.setStyleSheet(f"""
            QWidget#playerTop {{ background: transparent; }}
            QMenuBar {{ background: transparent; border: none; color: {ink}; }}
            QMenuBar::item {{ background: transparent; padding: 7px 9px; border-radius: 6px; }}
            QMenuBar::item:selected {{ background: {hover}; }}
            QPushButton {{ background: {fill}; color: {ink}; border: 1px solid {line}; border-radius: 8px;
                padding: 5px 14px; min-height: 20px; font-weight: 600; }}
            QPushButton:hover {{ background: {hover}; }}
            QPushButton#accent {{ color: white; border: none; background: qlineargradient(
                x1:0, y1:0, x2:1, y2:0, stop:0 #e96a12, stop:1 #ff9438); }}
            QPushButton#brand {{ background: transparent; border: none; font-size: 14pt;
                font-weight: 800; padding: 2px 6px; }}
            QPushButton#brand:hover {{ background: {hover}; }}
            QPushButton#icon {{ padding: 5px 0; min-width: 36px; font-size: 13pt; }}
            QPushButton::menu-indicator {{ width: 0; }}
            QLabel {{ color: {ink}; background: transparent; font-size: 8pt; padding: 0 8px; }}""")

    def paintEvent(self, event) -> None:  # noqa: N802
        """The window backdrop, in the colours of the Home artwork."""
        light = self.player_page.preferences.get("theme") == "light"
        p = QPainter(self)
        base = QLinearGradient(0, 0, self.width(), self.height())
        for at, shade in zip((0, .5, 1), ("#c9efe0", "#f7f1e4", "#ffd5b5") if light else
                             ("#123c40", "#101828", "#4a2a1c")):
            base.setColorAt(at, QColor(shade))
        p.fillRect(self.rect(), base)

    # ----- frameless window: moving and resizing -----
    def _edges(self, pos) -> Qt.Edge:
        edges = Qt.Edge(0)
        if self.isMaximized() or self.isFullScreen():
            return edges
        for hit, edge in ((pos.x() < 6, Qt.Edge.LeftEdge), (pos.x() >= self.width() - 6, Qt.Edge.RightEdge),
                          (pos.y() < 4, Qt.Edge.TopEdge), (pos.y() >= self.height() - 6, Qt.Edge.BottomEdge)):
            if hit:
                edges |= edge
        return edges

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.HoverMove:
            e = self._edges(event.position().toPoint())
            horizontal = bool(e & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
            vertical = bool(e & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge))
            if horizontal and vertical:
                falling = bool(e & Qt.Edge.LeftEdge) == bool(e & Qt.Edge.TopEdge)
                self.setCursor(Qt.CursorShape.SizeFDiagCursor if falling else Qt.CursorShape.SizeBDiagCursor)
            elif horizontal or vertical:
                self.setCursor(Qt.CursorShape.SizeHorCursor if horizontal else Qt.CursorShape.SizeVerCursor)
            else:
                self.unsetCursor()
        return super().event(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton:
            edges = self._edges(pos)
            if edges:
                self.windowHandle().startSystemResize(edges)
                return
            if pos.y() < 46 and not self.isFullScreen():  # top strip of Home and the editor
                self.windowHandle().startSystemMove()
                return
        super().mousePressEvent(event)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        page = getattr(self, "editor_page", None)
        if page and watched in (page.surface, page.overlay) and event.type() in (
                QEvent.Type.Resize, QEvent.Type.Move):
            shape = QPainterPath()
            shape.addRoundedRect(QRectF(watched.rect()), 14, 14)
            watched.setMask(QRegion(shape.toFillPolygon().toPolygon()))
            QTimer.singleShot(0, self._align_header)
        kinds = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick)
        if (watched in (getattr(self, "bar", None), getattr(self, "top", None)) and watched and event.type() in kinds
                and event.button() == Qt.MouseButton.LeftButton
                and (watched is self.top or watched.actionAt(event.position().toPoint()) is None)):
            if event.type() == QEvent.Type.MouseButtonDblClick:
                toggle_maximized(self)
            else:
                self.windowHandle().startSystemMove()
            return True
        return super().eventFilter(watched, event)

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.Type.WindowStateChange:
            edge = 0 if self.isMaximized() or self.isFullScreen() else 4
            self.setContentsMargins(edge, edge, edge, edge)  # room to grab for resizing
        super().changeEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "version_pill"):
            self._align_header()

    def _update_nav(self) -> None:
        page = self.stack.currentWidget()
        player, editor = page is self.player_page, page is self.editor_page
        for action in self.bar.actions():  # menus belong to the player only
            action.setVisible(player)
        self.bar.setVisible(player)
        self.back_button.setVisible(editor)
        self.switch_button.setVisible(player)
        for widget in self.editor_tools:
            widget.setVisible(editor)
        self.settings_button.setVisible(player)
        self.top.setVisible((player or editor) and not self.isFullScreen())
        QTimer.singleShot(0, self._align_header)

    def _align_header(self) -> None:
        """In the editor, end Add Video / Projects at the right edge of the video."""
        editor = self.stack.currentWidget() is self.editor_page
        width = 16777215
        self.tail.setMinimumWidth(0)
        narrow = self.width() < 1200  # keep every menu visible in small windows
        self.home_button.setText("" if narrow else "PlayEdit")
        self.switch_button.setText("✂" if narrow else "✂  Edit Video")
        self.switch_button.setToolTip("Edit Video")
        self.settings_button.setText("⚙\ufe0e" if narrow else "⚙\ufe0e  Settings")
        self.settings_button.setToolTip("Settings")
        self.version_pill.setVisible(self.width() >= 1300)
        if editor:
            surface = self.editor_page.surface
            right = self.top.mapFromGlobal(surface.mapToGlobal(QPoint(surface.width(), 0))).x()
            width = self.top.width() - right - 14  # header margin + spacing
            # hide the version label if the settings column is too narrow for it
            self.version_pill.setVisible(width >= 340)
            width = max(180, min(width, self.top.width() // 2))
            self.tail.setMinimumWidth(width)
        self.tail.setMaximumWidth(width)

    def _switch_page(self) -> None:
        if self.stack.currentWidget() is self.editor_page:
            self.show_player()
        else:
            self.edit_current()

    def play_from_home(self, paths: list) -> None:
        self.show_player()
        self.player_page.open_paths(paths)

    def edit_from_home(self, paths: list) -> None:
        self.show_editor()
        self.editor_page.add_files([p for p in paths if Path(p).is_file()])

    def open_tool(self, name: str) -> None:
        self.show_editor()
        title = {"Trim": "Mode", "Merge": "Merge", "Compress": "Compression", "Convert": "Video"}[name]
        tabs = self.editor_page.tabs
        for index in range(tabs.count()):
            if tabs.tabText(index) == title:
                tabs.setCurrentIndex(index)

    def toggle_theme(self) -> None:
        preferences = self.player_page.preferences
        preferences.set("theme", "dark" if preferences.get("theme") == "light" else "light")
        preferences.sync()
        self.apply_theme()

    def apply_theme(self) -> None:
        theme = self.player_page.preferences.get("theme")
        set_theme(theme)
        QApplication.instance().setStyleSheet(stylesheet(theme))
        for widget in (self, *self.findChildren(QWidget)):
            if isinstance(widget.window(), ControlsOverlay):
                continue  # controls on top of the video stay dark
            if widget is self.home_page or self.home_page.isAncestorOf(widget):
                continue  # Home has its own palette
            original = widget.property("darkStyle") or widget.styleSheet()
            if original:
                widget.setProperty("darkStyle", original)
                widget.setStyleSheet(themed(original))
            widget.update()
        self.home_page.apply_theme(theme)
        self.editor_page.apply_theme(theme)
        self._style_header(theme)
        self.update()
        self.nav_theme.setText("☾" if theme == "light" else "☀")
        self.nav_theme.setToolTip("Switch to dark mode" if theme == "light" else "Switch to light mode")
        for page in (self.home_page,):
            page.theme_button.setText("☾  Dark mode" if theme == "light" else "☀  Light mode")

    def show_home(self) -> None:
        self._leave_player()
        self.home_page.refresh()
        self.stack.setCurrentWidget(self.home_page)

    def show_player(self) -> None:
        self.stack.setCurrentWidget(self.player_page)
        self.player_page.activate()

    def show_editor(self) -> None:
        self._leave_player()
        self.stack.setCurrentWidget(self.editor_page)
        self.editor_page.activate()

    def edit_current(self) -> None:
        current = self.player_page.current_file
        self.show_editor()  # pauses the player; its position and playlist are kept
        if current:
            self.editor_page.load_file(current)

    def open_paths_from_editor(self, path: str) -> None:
        self.open_paths([path])

    def _leave_player(self) -> None:
        self.set_fullscreen(False)
        self.player_page.deactivate()

    def open_paths(self, paths: list[str]) -> None:
        """Files passed on the command line, e.g. Explorer's "Open with"."""
        if paths:
            self.show_player()
            self.player_page.open_paths(paths)

    def toggle_fullscreen(self) -> None:
        if self.stack.currentWidget() is self.player_page:
            self.set_fullscreen(not self.isFullScreen())

    def set_fullscreen(self, enabled: bool) -> None:
        if enabled == self.isFullScreen():
            return
        if enabled:
            self._was_maximized = self.isMaximized()
        self.top.setVisible(not enabled)
        self.player_page.set_fullscreen(enabled)
        if enabled:
            self.showFullScreen()  # on the monitor that currently holds the window
        elif self._was_maximized:
            self.showMaximized()
        else:
            self.showNormal()

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "About PlayEdit",
            "PlayEdit \n"
            "Video player with playlist\n\n"
            "Local-first media playback powered by libmpv.\n"
            "Includes the FFmpeg-based video editor.",
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.editor_page.is_exporting and QMessageBox.question(
                self, "Export running", "Closing will cancel the export. Close anyway?") \
                != QMessageBox.StandardButton.Yes:
            event.ignore()
            return
        self.set_fullscreen(False)
        self.player_page.preferences.set("geometry", self.saveGeometry())
        self.player_page.shutdown()
        self.editor_page.shutdown()
        event.accept()
