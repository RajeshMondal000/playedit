"""Page switching, Player/Editor hand-off and fullscreen."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QTimer



from desktop_app.widgets.window_frame import ThemeFade
class NavigationMixin:
    """Part of MainWindow."""

    def _go(self, page) -> None:
        """Change page under a picture of the old one, so relayouts are never seen."""
        if not self.isVisible() or self.isFullScreen() or self.stack.currentWidget() is page:
            self.stack.setCurrentWidget(page)
            return
        for old in self.findChildren(ThemeFade):
            old.hide()
            old.deleteLater()
        fade = ThemeFade(self, [], duration=260)
        fade.repaint()
        self.stack.setCurrentWidget(page)
        QTimer.singleShot(120, fade.start)  # after the header, artwork and video have settled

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
        self.ambient_button.setVisible(player)
        self.top.setVisible((player or editor) and not self.isFullScreen())
        gap = 3 if (player or editor) and not self.isFullScreen() else 0
        self.stack.setContentsMargins(gap, 0, gap, gap)  # keep panels off the screen edges
        self._align_timer.start(0)
        # See-through widgets keep the last page's pixels unless the whole window repaints.
        self.update()

    def _align_header(self) -> None:
        """In the editor, end Add Video / Projects at the right edge of the video."""
        editor = self.stack.currentWidget() is self.editor_page
        width = 16777215
        self.tail.setMinimumWidth(0)
        narrow = self.width() < 1200  # keep every menu visible in small windows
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

    def show_home(self) -> None:
        self._leave_player()
        self.home_page.refresh()
        self._go(self.home_page)

    def show_player(self) -> None:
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
        gap = 0 if enabled or self.stack.currentWidget() is self.home_page else 3
        self.stack.setContentsMargins(gap, 0, gap, gap)
        self.player_page.set_fullscreen(enabled)
        if enabled:
            self.showFullScreen()  # on the monitor that currently holds the window
        elif self._was_maximized:
            self.showMaximized()
        else:
            self.showNormal()
