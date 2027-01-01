"""Main desktop window and application navigation."""
from __future__ import annotations


from PySide6.QtGui import QPixmap
from PySide6.QtCore import QTimer
from PySide6.QtGui import QPainter
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QComboBox, QMainWindow, QDialog, QMenu,
                               QMessageBox, QScrollArea, QStackedWidget, QWidget)

from PySide6.QtGui import QKeySequence
from desktop_app.pages import image_page as image_module
from desktop_app.services.export import PROFILES
from desktop_app.window.hub import HubMixin
from desktop_app.widgets.feedback import ButtonFeedback
from desktop_app.widgets.window_frame import ThemeFade
from desktop_app.pages.editor_page import EditorPage
from desktop_app.pages.home_page import HomePage
from desktop_app.pages.image_page import ImageEditorPage
from desktop_app.pages.music_page import MusicPlayerPage
from desktop_app.pages.player_page import PlayerPage
from desktop_app.widgets.ambient import backdrop_colors, paint_backdrop
from desktop_app.widgets.overlay import ControlsOverlay
from desktop_app.widgets.resume_dialog import ResumeDialog
from desktop_app.widgets.window_frame import ChevronMenuBar
from desktop_app.styles import menu_style, set_accent, set_theme, stylesheet, themed
from desktop_app.window.menus import MenusMixin
from desktop_app.window.frame import FrameMixin
from desktop_app.window.navigation import NavigationMixin

from desktop_app.widgets.icons import icon

class _NoWheelChange(QObject):
    """Scrolling must not silently change a dropdown or number box."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Wheel and isinstance(obj, (QComboBox, QAbstractSpinBox)):
            event.ignore()  # the parent can still scroll
            return True
        return False


class _RoundedMenus(QObject):
    """Menus need a clear, frameless window, or their round corners show as a box."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Polish and isinstance(obj, QMenu):
            obj.setWindowFlag(Qt.WindowType.FramelessWindowHint)
            obj.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint)
            obj.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        elif isinstance(obj, QMenu) and event.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            # A menu inherits its parent's sheet, and the editor's makes every widget clear.
            # Its own sheet wins over that, so each menu gets the popup look itself.
            if event.type() == QEvent.Type.Show:
                theme = self.parent().player_page.preferences.get("theme")
                obj.setStyleSheet(menu_style(theme, self.parent().popup_tint()))
        elif (isinstance(obj, QDialog) and not isinstance(obj, ResumeDialog)
              and event.type() == QEvent.Type.Show):
            obj.setWindowOpacity(0.98)
            _fit_width(obj)
            tint = self.parent().popup_tint()
            if tint:
                obj.setStyleSheet(
                    "QDialog { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, "
                    f"stop:0 {tint[0].name()}, stop:0.5 {tint[1].name()}, stop:1 {tint[2].name()}); }}")
        return False


def _fit_width(dialog: QDialog) -> None:
    """Widen a dialog until nothing in its scrolling pages is cut off sideways."""
    areas = [area for area in dialog.findChildren(QScrollArea) if area.widget() is not None]
    for area in areas:
        area.widget().ensurePolished()
        area.widget().layout() and area.widget().layout().activate()
        bar = area.verticalScrollBar().sizeHint().width()
        area.setMinimumWidth(area.widget().minimumSizeHint().width() + bar + 2 * area.frameWidth())
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    if areas:
        dialog.layout().activate()
        before = dialog.width()
        dialog.resize(max(before, dialog.minimumSizeHint().width()), dialog.height())
        dialog.move(dialog.x() - (dialog.width() - before) // 2, dialog.y())  # stay centred


class _MouseNav(QObject):
    """The mouse's Back and Forward buttons."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) \
                or event.button() not in (Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton):
            return False
        if QApplication.activeModalWidget() or QApplication.activePopupWidget():
            return False
        window, forward = self.parent(), event.button() == Qt.MouseButton.ForwardButton
        page = window.stack.currentWidget()
        # A step inside the page first; when there is none, change page.
        if page is window.player_page:
            used = page.navigate(forward)
        elif page is window.music_page:
            used = page.navigate(forward)
        else:
            used = False
        if not used:
            window.travel(forward)
        return True


class MainWindow(HubMixin, MenusMixin, FrameMixin, NavigationMixin, QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self._feedback = ButtonFeedback(self)  # hover and click response on all buttons
        QApplication.instance().installEventFilter(self._feedback)
        self.setWindowTitle("PlayEdit")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setContentsMargins(4, 4, 4, 4)
        self.resize(1280, 820)
        self.setMinimumSize(960, 640)

        self._earlier: list = []  # pages visited, for Back and Forward
        self._later: list = []
        self._mouse_nav = _MouseNav(self)
        QApplication.instance().installEventFilter(self._mouse_nav)
        self._no_wheel = _NoWheelChange(self)
        QApplication.instance().installEventFilter(self._no_wheel)
        self._rounded_menus = _RoundedMenus(self)
        QApplication.instance().installEventFilter(self._rounded_menus)
        self.stack = QStackedWidget(self)
        self.setCentralWidget(self.stack)

        self.home_page = HomePage(self)
        self.player_page = PlayerPage(self)
        self.editor_page = EditorPage(self)
        self.stack.addWidget(self.home_page)
        self.stack.addWidget(self.player_page)
        self.stack.addWidget(self.editor_page)
        self.music_page = MusicPlayerPage(self.player_page, self)
        self.image_page = ImageEditorPage(
            self.player_page._state_file.with_name("recent_images.json"), self)
        self.stack.addWidget(self.music_page)
        self.stack.addWidget(self.image_page)
        for page in (self.music_page, self.image_page):
            page.home_requested.connect(self.show_home)
        self.home_page.open_music_requested.connect(self.show_music)
        self.home_page.open_image_requested.connect(self.show_image_editor)
        self.home_page.music_files.connect(self.open_music)
        self.home_page.image_files.connect(self.open_images)
        self.home_page.dropped.connect(self.open_by_type)

        self.home_page.open_player_requested.connect(self.show_player)
        self.home_page.open_editor_requested.connect(self.show_editor)
        self.home_page.tool_requested.connect(self.open_tool)
        self.player_page.home_requested.connect(self.show_home)
        self.player_page.editor_requested.connect(self.edit_current)
        self.editor_page.open_in_player.connect(self.open_paths_from_editor)
        self.player_page.fullscreen_requested.connect(self.toggle_fullscreen)
        self.player_page.exit_fullscreen_requested.connect(
            lambda: (self.set_mini(False), self.set_fullscreen(False)))
        self.player_page.mini_requested.connect(self.toggle_mini)
        self.editor_page.home_requested.connect(self.show_home)
        self.editor_page.player_requested.connect(self.show_player)

        self._was_maximized = False
        self.bar = ChevronMenuBar()
        self.bar.setNativeMenuBar(False)
        self._create_menus()
        self._create_nav_buttons()
        self.player_page.preferences_changed.connect(self.apply_theme)
        self.player_page.preferences_changed.connect(self.apply_tool_preferences)
        self.home_page.theme_requested.connect(self.toggle_theme)
        self.editor_page.theme_requested.connect(self.toggle_theme)
        self.home_page.image_recents = self.player_page._state_file.with_name("recent_images.json")
        self.home_page.bind(self.player_page.preferences, self.player_page.library)
        self.player_page.media_opened.connect(self.home_page.opened)
        self.editor_page.ingest.loaded.connect(
            lambda path, *_: self.home_page.opened(str(path)))
        self.home_page.settings_requested.connect(self.player_page.show_preferences)
        self.editor_page.proxies.setChecked(self.player_page.preferences.get("editor_proxies"))
        self.apply_tool_preferences()
        if profile := self.player_page.preferences.get("export_profile"):
            if profile in PROFILES:
                self.editor_page.apply_profile(profile)
        self.home_page.play_files.connect(self.play_from_home)
        self.home_page.edit_files.connect(self.edit_from_home)
        self.home_page.recent_requested.connect(self.show_recent_menu)
        self.apply_theme()
        geometry = self.player_page.preferences.blob("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        self.show_home()


    def popup_tint(self) -> list | None:
        """The ambient colours for popups, or None for their normal look."""
        page = self.player_page
        if (self.stack.currentWidget() is page and page.preferences.get("ambient")
                and page.ambient.colors):
            return self.backdrop_colors()
        return None

    def backdrop_colors(self) -> list:
        light = self.player_page.preferences.get("theme") == "light"
        playing = self.stack.currentWidget() is self.player_page
        seen = self.player_page.ambient.colors
        return backdrop_colors(light, seen[:2] if playing and seen else None)

    _backdrop_key = None
    _backdrop = None

    def paintEvent(self, event) -> None:  # noqa: N802
        """The window backdrop; on the Player it follows the video's colours.

        Every progress tick of a see-through child lands here, so the picture is
        built once and reused until something that shapes it changes.
        """
        colors = self.backdrop_colors()
        ratio = self.devicePixelRatioF()
        key = (self.width(), self.height(), ratio, tuple(c.rgba() for c in colors))
        if key != self._backdrop_key:
            cache = QPixmap(round(self.width() * ratio), round(self.height() * ratio))
            cache.setDevicePixelRatio(ratio)
            painter = QPainter(cache)
            paint_backdrop(painter, self.width(), self.height(), colors)
            painter.end()
            self._backdrop_key, self._backdrop = key, cache
        QPainter(self).drawPixmap(0, 0, self._backdrop)

    def toggle_theme(self) -> None:
        preferences = self.player_page.preferences
        preferences.set("theme", "dark" if preferences.get("theme") == "light" else "light")
        preferences.sync()
        if not self.isVisible() or self.isMinimized():
            self.apply_theme()
            return
        for old in self.findChildren(ThemeFade):
            old.hide()
            old.deleteLater()
        switch = self.home_page.theme_button if self.stack.currentWidget() is self.home_page else self.nav_theme
        fade = ThemeFade(self, [self.player_page.video_surface, self.editor_page.surface], switch)
        fade.repaint()  # on screen before the restyle blocks the event loop
        switch.held = True
        # These Python filters see every style event and double the time a restyle takes.
        app = QApplication.instance()
        filters = (self._feedback, self._no_wheel, self._rounded_menus)
        for watcher in filters:
            app.removeEventFilter(watcher)
        try:
            self.apply_theme()
        finally:
            for watcher in filters:
                app.installEventFilter(watcher)
        QTimer.singleShot(0, fade.start)  # start once the new layout has settled

    def toggle_ambient(self) -> None:
        preferences = self.player_page.preferences
        preferences.set("ambient", not preferences.get("ambient"))
        preferences.sync()
        self._style_ambient(preferences.get("theme"))
        self.player_page.ambient.restart()

    def _style_ambient(self, theme: str) -> None:
        on = self.player_page.preferences.get("ambient")
        ink = "#ffffff" if on or theme != "light" else "#1c2430"
        self.ambient_button.setChecked(on)
        self.ambient_button.setIcon(icon("ambient", ink))
        self.ambient_button.setToolTip("Ambient mode: on" if on else "Ambient mode: off")

    def _theme_page(self, *_) -> None:
        page = self.stack.currentWidget()
        if page in getattr(self, "_stale_pages", ()):
            self._stale_pages.discard(page)
            page.apply_theme(self.player_page.preferences.get("theme"))

    def apply_tool_preferences(self) -> None:
        prefs = self.player_page.preferences
        image_module.PREVIEW = prefs.get("image_preview")
        for tool, page in (("image", self.image_page), ("editor", self.editor_page)):
            for action, shortcut in page.tool_keys.items():
                shortcut.setKeys([QKeySequence(k) for k in
                                  prefs.tool_key(tool, action).split("|") if k])

    def apply_theme(self) -> None:
        theme = self.player_page.preferences.get("theme")
        set_accent(self.player_page.preferences.get("accent"))
        set_theme(theme)
        # Styled on the window, not the application: an application-wide sheet re-polishes
        # every widget and froze the switch for over a second.
        app = QApplication.instance()
        if not getattr(self, "_follows_pages", False):
            self._follows_pages = True
            self.stack.currentChanged.connect(self._theme_page)
        if app.styleSheet():  # the startup sheet, dropped once
            app.setStyleSheet("")
        self.setStyleSheet(stylesheet(theme))
        for widget in self.findChildren(QWidget):
            if isinstance(widget.window(), ControlsOverlay):
                continue  # controls on top of the video stay dark
            if widget is self.home_page or self.home_page.isAncestorOf(widget):
                continue  # Home has its own palette
            if widget in (self.editor_page, self.music_page, self.image_page,
                          getattr(self, "top", None), self.player_page.browser):
                continue  # styled once, below; a second pass re-polishes the whole subtree
            original = widget.property("darkStyle") or widget.styleSheet()
            if original:
                widget.setProperty("darkStyle", original)
                widget.setStyleSheet(themed(original))
            widget.update()
        self.home_page.apply_theme(theme)
        if self._mini_music is not None:
            self._mini_music.apply_theme()
        for overlay in (self.player_page.overlay, self.player_page.top_overlay):
            overlay.set_theme(theme)
        self.player_page.refresh_ink()
        self.player_page.browser.restyle()
        # Only the page on screen is restyled now; the others catch up when opened.
        self._stale_pages = {self.editor_page, self.music_page, self.image_page}
        self._theme_page()
        self._style_header(theme)
        self.switch_button.setIcon(icon("scissors"))
        self._style_ambient(theme)
        self.settings_button.setIcon(icon("settings", "#1c2430" if theme == "light" else "#eaf0f7"))
        self.update()
        mode, ink = ("moon", "#1c2430") if theme == "light" else ("sun", "#eaf0f7")
        self.nav_theme.set_dark(theme != "light")
        self.home_page.theme_button.set_dark(theme != "light")


    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "About PlayEdit",
            "PlayEdit \n"
            "Video player, music player, image editor and video editor\n\n"
            "Local-first media playback powered by libmpv.\n"
            "Includes the FFmpeg-based video editor.",
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.editor_page.is_exporting and QMessageBox.question(
                self, "Export running", "Closing will cancel the export. Close anyway?") \
                != QMessageBox.StandardButton.Yes:
            event.ignore()
            return
        if not self.image_page.confirm_close():
            event.ignore()
            return
        self.set_mini(False)
        self.set_fullscreen(False)
        self.player_page.preferences.set("geometry", self.saveGeometry())
        if self._mini_music is not None:
            self._mini_music.close()
        self.player_page.browser.shutdown()
        self.music_page.folders.shutdown()
        self.music_page.shutdown()
        self.home_page.shutdown()
        self.player_page.shutdown()
        self.editor_page.shutdown()
        self.end_session()
        event.accept()
