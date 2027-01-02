"""Page switching, Player/Editor hand-off and fullscreen."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox
from desktop_app.widgets.mini_music import MiniMusic
from desktop_app.app_mode import AppMode, split_drop
from desktop_app.playlist.service import AUDIO_EXT
from desktop_app.widgets.mini_grips import MiniGrips
from PySide6.QtCore import QPoint, QTimer

from desktop_app.widgets.window_frame import PageFade


class NavigationMixin:
    """Part of MainWindow."""

    @property
    def mode(self) -> AppMode | None:
        """The tool on screen; None on Home."""
        return {self.player_page: AppMode.VIDEO_PLAYER, self.built("music"): AppMode.MUSIC_PLAYER,
                self.built("image"): AppMode.IMAGE_EDITOR, self.built("editor"): AppMode.VIDEO_EDITOR
                }.get(self.stack.currentWidget())

    def _has_header(self) -> bool:
        """Every tool uses the shared header; Home has its own."""
        return self.mode is not None

    def show_music(self) -> None:
        current = self.player_page.current_file
        if current and Path(str(current)).suffix.lower() in AUDIO_EXT:
            self.set_fullscreen(False)  # a song keeps playing
        else:
            self._leave_player()
        self.player_page.use_queue(True)
        self._go(self.music_page)

    def open_music(self, paths: list) -> None:
        self.show_music()
        self.music_page.open_files(paths)

    def show_image_editor(self) -> None:
        self._leave_player()
        self._go(self.image_page)

    def open_images(self, paths: list) -> None:
        self.show_image_editor()
        self.image_page.open_files(paths)

    def open_by_type(self, paths: list) -> None:
        """Send every file to its tool. The page shown last wins: video project,
        then video and audio, then pictures and image projects."""
        pictures, others = split_drop(paths)
        projects = [p for p in others if str(p).lower().endswith(".playedit")]
        media = [p for p in others if p not in projects]
        if pictures:
            self.open_images(pictures)
        if media:
            self.show_player()
            self.player_page.open_paths(media)
        if projects:
            self.open_project_file(projects[0])  # the editor holds one project
            if len(projects) > 1:
                QMessageBox.information(
                    self, "Projects", "Only one video project can be open at a time. "
                    f"Opened {Path(projects[0]).name}.")

    _travelling = False

    def travel(self, forward: bool) -> None:
        """Back or forward through the pages visited."""
        here = self.stack.currentWidget()
        source, target = ((self._later, self._earlier) if forward
                          else (self._earlier, self._later))
        if source:
            page = source.pop()
        elif not forward and here is not self.built("home"):
            page = self.home_page
        else:
            return
        show = {self.built("home"): self.show_home, self.player_page: self.show_player,
                self.built("music"): self.show_music, self.built("image"): self.show_image_editor,
                self.built("editor"): self.show_editor}[page]
        self._travelling = True
        try:
            show()
        finally:
            self._travelling = False
        if self.stack.currentWidget() is not here:
            target.append(here)

    def _go(self, page) -> None:
        if self._mini and page is not self.player_page:
            self.set_mini(False)
        """Change page in one step: nothing of the old page stays on the new one."""
        if self.stack.currentWidget() is page:
            return
        # The video controls are separate windows, so they are cleared by hand and
        # held back until the new page has settled.
        if not self._travelling and self.stack.currentWidget() is not None:
            self._earlier.append(self.stack.currentWidget())
            del self._earlier[:-50]
            self._later.clear()
        self.setProperty("switching", True)
        player = self.player_page
        for floating in (player.overlay, player.top_overlay, player.badge, player.toast):
            floating.hide()
        for old in self.findChildren(PageFade):
            old.hide()
            old.deleteLater()
        self.setUpdatesEnabled(False)
        fade = PageFade(self) if self.isVisible() else None
        try:
            self.stack.setCurrentWidget(page)
        finally:
            QTimer.singleShot(0, lambda: self.setUpdatesEnabled(True))  # after the relayout
        if fade is not None:
            QTimer.singleShot(0, fade.start)
        QTimer.singleShot(220, lambda: self.setProperty("switching", False))

    def _update_nav(self) -> None:
        player = self.mode is AppMode.VIDEO_PLAYER
        editor = self.mode is AppMode.VIDEO_EDITOR
        for action in self.bar.actions():  # menus belong to the player only
            action.setVisible(player)
        self.bar.setVisible(player)
        self.back_button.setVisible(editor)
        self.switch_button.setVisible(player)
        here = self.stack.currentWidget()
        for name, slot in self._slots.items():
            owner = {"tabs": "music", "usage": "editor"}.get(name, name)
            slot.setVisible(self.built(owner) is not None and here is self.built(owner))
        self.settings_button.setVisible(True)  # every tool
        self.ambient_button.setVisible(player)
        self.top.setVisible(self._has_header() and not self.isFullScreen() and not self._mini)
        gap = 3 if self._has_header() and not self.isFullScreen() else 0
        self.stack.setContentsMargins(gap, 0, gap, gap)  # keep panels off the screen edges
        self._align_timer.start(0)
        # See-through widgets keep the last page's pixels unless the whole window repaints.
        self.update()

    def _align_header(self) -> None:
        """In the editor, end Add Video / Projects at the right edge of the video."""
        editor = (self.built("editor") is not None
                  and self.stack.currentWidget() is self.built("editor"))
        width = 16777215
        self.tail.setMinimumWidth(0)
        # keep every menu visible in small windows; the music tabs need more of the row
        narrow = self.width() < (1500 if self.stack.currentWidget() is self.built("music") else 1200)
        self.home_button.setText("" if narrow else "PlayEdit")
        self.switch_button.setText("" if narrow else "Edit Video")
        self.switch_button.setToolTip("Edit Video")
        self.settings_button.setText("" if narrow else "Settings")
        self.settings_button.setToolTip("Settings")
        self.ambient_button.setText("" if narrow else "Ambient")
        if editor:
            surface = self.editor_page.surface
            right = self.top.mapFromGlobal(surface.mapToGlobal(QPoint(surface.width(), 0))).x()
            width = self.top.width() - right - 14  # header margin + spacing
            width = max(180, min(width, self.top.width() // 2))
            self.tail.setMinimumWidth(width)
        self.tail.setMaximumWidth(width)
        self.update()  # moved widgets must not leave old backdrop behind

    def _switch_page(self) -> None:
        if self.stack.currentWidget() is self.built("editor"):
            self.show_player()
        else:
            self.edit_current()

    def play_from_home(self, paths: list) -> None:
        self.open_by_type(paths)

    def edit_from_home(self, paths: list) -> None:
        self.show_editor()
        self.editor_page.add_files([p for p in paths if Path(p).is_file()])

    def open_tool(self, name: str) -> None:
        self.show_editor()
        title = {"Trim": "Project", "Merge": "Project", "Compress": "Export", "Convert": "Video",
                 "Speed": "Video", "Effects": "Image & Effects"}[name]
        tabs = self.editor_page.tabs
        for index in range(tabs.count()):
            if tabs.tabText(index) == title:
                tabs.setCurrentIndex(index)

    def show_home(self) -> None:
        if self.stack.currentWidget() is not self.built("music"):  # music plays on at Home
            self._leave_player()
        self.home_page.refresh()
        self._go(self.home_page)
        self.preload("editor", "music", "image")

    _mini_music = None

    def open_mini_music(self) -> None:
        if self._mini_music is None:
            self._mini_music = MiniMusic(self)
        self._mini_music.open()

    def show_player(self) -> None:
        if self.stack.currentWidget() is not self.player_page:
            self.player_page.show_videos()
        self._go(self.player_page)
        self.player_page.activate()

    def show_editor(self) -> None:
        self._leave_player()
        self._go(self.editor_page)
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
            self.open_by_type(paths)
            return
        show = {"player": self.show_player, "music": self.show_music,
                "image": self.show_image_editor, "editor": self.show_editor}.get(
                    self.player_page.preferences.get("startup_page"))
        if show:
            show()

    _mini = False
    _grips = None

    def toggle_mini(self) -> None:
        self.set_mini(not self._mini)

    def set_mini(self, enabled: bool) -> None:
        """A small always-on-top player window."""
        if enabled == self._mini:
            return
        if enabled:
            self.set_fullscreen(False)
            self.show_player()
            self._before_mini = self.saveGeometry()
            self._maximized_before_mini = self.isMaximized()
        self._mini = enabled
        self.top.setVisible(not enabled)
        self.player_page.set_mini(enabled)
        if enabled:
            self.showNormal()
            self.setContentsMargins(0, 0, 0, 0)
            self.stack.setContentsMargins(0, 0, 0, 0)
            self.setMinimumSize(384, 216)
            picture = self.player_page._picture_size()
            shape = picture.height() / picture.width() if picture and picture.width() > 0 else 9 / 16
            width, height = 480, max(180, min(600, round(480 * shape)))
            area = self.screen().availableGeometry()
            self.setGeometry(area.right() - width - 20, area.bottom() - height - 20, width, height)
        else:
            self.setMinimumSize(960, 640)
            self.restoreGeometry(self._before_mini)
            gap = 3
            self.stack.setContentsMargins(gap, 0, gap, gap)
            edge = 0 if self._maximized_before_mini else 4
            self.setContentsMargins(edge, edge, edge, edge)
        handle = self.windowHandle()
        if handle is not None:  # QWindow flag: keeps the embedded video window alive
            handle.setFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        if self._grips is None:
            self._grips = MiniGrips(self)
        if enabled:
            self._grips.show()
        else:
            self._grips.hide()

    def close_mini(self) -> None:
        """Close the mini player without bringing the app to the front."""
        controller = self.player_page.controller
        if controller is not None and controller.is_loaded:
            controller.pause()
        self.setWindowOpacity(0)  # no flash of the full window on the way down
        self.set_mini(False)
        self.showMinimized()
        self.setWindowOpacity(1)

    def toggle_fullscreen(self) -> None:
        if self.stack.currentWidget() is self.player_page:
            self.set_fullscreen(not self.isFullScreen())

    def set_fullscreen(self, enabled: bool) -> None:
        if enabled:
            self.set_mini(False)
        if enabled == self.isFullScreen():
            return
        if enabled:
            self._was_maximized = self.isMaximized()
        self.top.setVisible(not enabled)
        gap = 0 if enabled or not self._has_header() else 3
        self.stack.setContentsMargins(gap, 0, gap, gap)
        self.player_page.set_fullscreen(enabled)
        if enabled:
            self.showFullScreen()  # on the monitor that currently holds the window
        elif self._was_maximized:
            self.showMaximized()
        else:
            self.showNormal()
