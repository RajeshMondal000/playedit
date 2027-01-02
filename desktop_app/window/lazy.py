"""Tool pages are imported and built on first use, or shortly afterwards in idle moments."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QWidget

from desktop_app.services.export import PROFILES


def _lazy(name: str) -> property:
    return property(lambda self: self._pages.get(name) or self._build(name))


class LazyPagesMixin:
    home_page = _lazy("home")
    editor_page = _lazy("editor")
    music_page = _lazy("music")
    image_page = _lazy("image")
    editor_tools: tuple = ()
    _GAP = 250  # ms between background builds, so input and playback controls stay live

    def built(self, name: str):
        """The page if it exists already; never builds it."""
        return getattr(self, "_pages", {}).get(name)

    def _slot(self, name: str) -> QWidget:
        """A place in the header for the buttons of a page that may not exist yet."""
        slot = self._slots[name] = QWidget()
        line = QHBoxLayout(slot)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        slot.hide()
        return slot

    def _build(self, name: str):
        page = self._pages[name] = getattr(self, f"_make_{name}")()
        self.stack.addWidget(page)
        theme = self.player_page.preferences.get("theme")
        self._recolour(page)
        page.apply_theme(theme)
        if name == "home":
            page.theme_button.set_dark(theme != "light")
        else:
            for slot in self._slots.values():
                self._recolour(slot)
        self._tool_keys(name)
        self._update_nav()
        return page

    def _make_home(self):
        from desktop_app.pages.home_page import HomePage
        page = HomePage(self)
        page.open_music_requested.connect(self.show_music)
        page.open_image_requested.connect(self.show_image_editor)
        page.music_files.connect(self.open_music)
        page.image_files.connect(self.open_images)
        page.dropped.connect(self.open_by_type)
        page.open_player_requested.connect(self.show_player)
        page.open_editor_requested.connect(self.show_editor)
        page.tool_requested.connect(self.open_tool)
        page.theme_requested.connect(self.toggle_theme)
        page.settings_requested.connect(self.player_page.show_preferences)
        page.play_files.connect(self.play_from_home)
        page.edit_files.connect(self.edit_from_home)
        page.recent_requested.connect(self.show_recent_menu)
        page.image_recents = self.player_page._state_file.with_name("recent_images.json")
        page.bind(self.player_page.preferences, self.player_page.library)
        for path in self._opened_early:
            page.opened(path)
        return page

    def _make_editor(self):
        from desktop_app.pages.editor_page import EditorPage
        page = EditorPage(self)
        page.open_in_player.connect(self.open_paths_from_editor)
        page.home_requested.connect(self.show_home)
        page.player_requested.connect(self.show_player)
        page.theme_requested.connect(self.toggle_theme)
        page.ingest.loaded.connect(lambda path, *_: self._opened(str(path)))
        page.proxies.setChecked(self.player_page.preferences.get("editor_proxies"))
        if (profile := self.player_page.preferences.get("export_profile")) in PROFILES:
            page.apply_profile(profile)
        self.editor_tools = (page.add_button, page.project_button, page.info_button)
        for widget, style in zip(self.editor_tools, ("accent", "", "")):
            widget.setObjectName(style)
            widget.setCursor(Qt.CursorShape.PointingHandCursor)
            self._slots["editor"].layout().addWidget(widget)
        self._slots["usage"].layout().addWidget(page.usage_button)
        page.surface.installEventFilter(self)
        page.overlay.installEventFilter(self)
        return page

    def _make_music(self):
        from desktop_app.pages.music_page import MusicPlayerPage
        page = MusicPlayerPage(self.player_page, self)
        page.home_requested.connect(self.show_home)
        self._slots["tabs"].layout().addWidget(page.tab_bar)
        self._add_header("music", page)
        return page

    def _make_image(self):
        from desktop_app.pages import image_page
        image_page.PREVIEW = self.player_page.preferences.get("image_preview")
        page = image_page.ImageEditorPage(
            self.player_page._state_file.with_name("recent_images.json"), self)
        page.home_requested.connect(self.show_home)
        self._add_header("image", page)
        return page

    def _add_header(self, name: str, page) -> None:
        for widget in page.header_buttons:
            widget.setCursor(Qt.CursorShape.PointingHandCursor)
            self._slots[name].layout().addWidget(widget)

    def _tool_keys(self, tool: str) -> None:
        page, prefs = self.built(tool), self.player_page.preferences
        if tool in ("image", "editor") and page is not None:
            for action, shortcut in page.tool_keys.items():
                shortcut.setKeys([QKeySequence(k) for k in
                                  prefs.tool_key(tool, action).split("|") if k])

    def _opened(self, path: str) -> None:
        """Home unhides a file that is used again; remember it until Home exists."""
        if home := self.built("home"):
            home.opened(path)
        else:
            self._opened_early.append(path)

    def preload(self, *names: str, delay: int = 600) -> None:
        """Build these pages later, one at a time."""
        self._to_build += [n for n in names if n not in self._to_build and not self.built(n)]
        if self._to_build and not self._builder.isActive():
            self._builder.start(delay)

    def _build_next(self) -> None:
        while self._to_build:
            name = self._to_build.pop(0)
            if not self.built(name):
                self._build(name)
                break
        if self._to_build:
            self._builder.start(self._GAP)

    def _init_pages(self) -> None:
        self._pages, self._slots, self._opened_early, self._to_build = {}, {}, [], []
        self._builder = QTimer(self, singleShot=True)
        self._builder.timeout.connect(self._build_next)
