"""Menu bar, shortcuts and header buttons."""
from __future__ import annotations


from PySide6.QtCore import QTimer
from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QHBoxLayout, QPushButton, QWidget)

from desktop_app.widgets.theme_switch import HomeIcon, ThemeSwitch
from desktop_app.runtime import bundle_root
from desktop_app.widgets.window_frame import WindowButtons
from desktop_app.widgets.icons import icon


class MenusMixin:
    """Part of MainWindow."""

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
        add(menu, "Open network stream…", page.open_network_stream, "Ctrl+U")
        add(menu, "Add to playlist…", page.add_files_dialog)
        add(menu, "Load playlist…", page.load_playlist_dialog)
        add(menu, "Save playlist…", page.save_playlist_dialog)
        add(menu, "File information…", self.show_file_info, player=False)
        add(menu, "Batch convert files…", lambda: self.batch_convert(False), player=False)
        history = menu.addMenu("History")
        history.aboutToShow.connect(lambda: page.fill_history_menu(history))
        menu.addSeparator()
        add(menu, "Exit", self.close, "Ctrl+Q", player=False)

        def choices(menu, title, options, current, pick):
            sub = menu.addMenu(title)

            def fill():
                sub.clear()
                for value, label in options():
                    action = sub.addAction(label)
                    action.setCheckable(True)
                    action.setChecked(value == current())
                    action.triggered.connect(lambda _=False, v=value: pick(v))

            sub.aboutToShow.connect(fill)

        def settings(menu, key, text):
            add(menu, text, lambda: page.show_settings(key))

        menu = bar.addMenu("&Playback")
        add(menu, "Play / Pause\tSpace", page.toggle_play)
        add(menu, "Stop", page.stop)
        add(menu, "Previous\tP", page.play_previous)
        add(menu, "Next\tN", page.play_next)
        add(menu, "Jump back\tLeft", page.back_button.click)
        add(menu, "Jump forward\tRight", page.forward_button.click)
        speed = menu.addMenu("Speed")
        speed.aboutToShow.connect(lambda: page.fill_speed_menu(speed))
        add(menu, "Jump to specific time…", page.jump_to_time, "Ctrl+T")
        chapter = menu.addMenu("Chapter")
        add(chapter, "Previous chapter", lambda: page.step_chapter(-1))
        add(chapter, "Next chapter", lambda: page.step_chapter(1))
        listing = chapter.addMenu("All chapters")

        def fill_chapters():
            listing.clear()
            found = page.chapters()
            for number, text in found:
                listing.addAction(text.replace("&", "&&")).triggered.connect(
                    lambda _=False, n=number: page.go_to_chapter(n))
            if not found:
                listing.addAction("No chapters").setEnabled(False)

        listing.aboutToShow.connect(fill_chapters)
        add(menu, "Add bookmark…\tB", page.add_bookmark)
        add(menu, "Mini player", self.toggle_mini, "Ctrl+M")
        add(menu, "Playback statistics", page.toggle_statistics, "Ctrl+I")
        add(menu, "Stream information…", page.show_stream_info)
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
        choices(menu, "Audio device", page.audio.devices,
                lambda: page.audio.state["audio-device"],
                lambda v: page.run("Audio", page.audio.set, "audio-device", v))
        choices(menu, "Stereo mode",
                lambda: (("auto-safe", "Automatic"), ("stereo", "Stereo"), ("mono", "Mono")),
                lambda: page.audio.state["audio-channels"],
                lambda v: page.run("Audio", page.audio.set, "audio-channels", v))
        menu.addSeparator()
        volume = page.volume_slider
        add(menu, "Increase volume", lambda: volume.setValue(volume.value() + 5))
        add(menu, "Decrease volume", lambda: volume.setValue(volume.value() - 5))
        add(menu, "Mute\tM", page.toggle_mute)
        menu.addSeparator()
        settings(menu, "audio", "Advanced audio settings…")

        menu = bar.addMenu("V&ideo")
        menu.addMenu(page.video_menu)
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
        zoom = menu.addMenu("Zoom")
        add(zoom, "Zoom in", lambda: page.video_action("zoom", 0.1))
        add(zoom, "Zoom out", lambda: page.video_action("zoom", -0.1))
        add(zoom, "Reset zoom", lambda: page.video_action("set", "zoom", 0.0))
        check(menu, "Deinterlace",
              lambda: page.video_action("set", "deinterlace", not page.video.state["deinterlace"]),
              lambda: page.video.state["deinterlace"])
        add(menu, "Reset picture", lambda: page.video_action("reset"))
        menu.addSeparator()
        settings(menu, "video", "Advanced video settings…")

        menu = bar.addMenu("&Subtitle")
        menu.addMenu(page.subtitle_menu)
        add(menu, "Load subtitle file…", page.open_external_subtitle)
        add(menu, "Remove subtitle file", lambda: page.remove_external("sub"))
        add(menu, "Earlier\tZ", lambda: page.shift_subtitles(-0.1))
        add(menu, "Later\tX", lambda: page.shift_subtitles(0.1))
        settings(menu, "subtitles", "Advanced subtitle settings…")

        menu = bar.addMenu("&Tools")
        add(menu, "Video editor", self.show_editor, "Ctrl+2", player=False)
        add(menu, "Edit current video", self.edit_current, "Ctrl+E", player=False)
        settings(menu, "info", "Media information…")
        add(menu, "Favorite\tD", page.toggle_favorite)
        add(menu, "Library…", page.show_library, "Ctrl+L")
        add(menu, "Preferences…", page.show_preferences, "Ctrl+,")

        menu = bar.addMenu("Vie&w")
        add(menu, "Home", self.show_home, "Ctrl+H", player=False)
        add(menu, "Video player", self.show_player, "Ctrl+1", player=False)
        check(menu, "Playlist", page.playlist_button.toggle, page.playlist_button.isChecked)

        menu = bar.addMenu("&Help")
        add(menu, "About", self.show_about, player=False)

        def show_master():
            page.close_video()
            page.browser.reload()
            if page.browser.master is not None:
                page.browser.go(page.browser.master)

        def set_master():
            page.close_video()
            page.browser.choose()

        menu = bar.addMenu("Master &Folder")
        add(menu, "Open master folder", show_master)
        add(menu, "Set master folder…", set_master)

    def _create_nav_buttons(self) -> None:
        """One header line for the player and the editor; the logo goes Home."""
        bar = self.bar
        self._align_timer = QTimer(self)  # many resize events, one header alignment
        self._align_timer.setSingleShot(True)
        self._align_timer.timeout.connect(self._align_header)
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
        self.home_button.setIcon(QIcon(str(bundle_root() / "assets" / "logo.png")))
        self.home_button.setIconSize(QSize(28, 28))
        house = HomeIcon()
        house.clicked.connect(lambda *_: self.show_home())
        line.addWidget(house)
        line.addSpacing(6)
        self.back_button = make("Player", self.show_player, "", "accent")
        self.back_button.setIcon(icon("play"))
        line.addWidget(bar, 0, Qt.AlignmentFlag.AlignVCenter)
        line.addWidget(self.music_page.tab_bar, 0, Qt.AlignmentFlag.AlignVCenter)
        line.addStretch(1)
        self.editor_tools = (self.editor_page.add_button, self.editor_page.project_button,
                             self.editor_page.info_button)
        for widget, name in zip(self.editor_tools, ("accent", "", "")):
            widget.setObjectName(name)
            widget.setCursor(Qt.CursorShape.PointingHandCursor)
            line.addWidget(widget)
        for page in (self.music_page, self.image_page):
            for widget in page.header_buttons:
                widget.setCursor(Qt.CursorShape.PointingHandCursor)
                line.addWidget(widget)
        self.switch_button = make("Edit Video", self._switch_page, "", "accent")
        self.ambient_button = make("Ambient", self.toggle_ambient, "Ambient mode", "ambient")
        self.ambient_button.setCheckable(True)
        self.settings_button = make("Settings", self.player_page.show_preferences)
        self.nav_theme = ThemeSwitch()
        self.nav_theme.clicked.connect(lambda *_: self.toggle_theme())
        self.tail = QWidget()
        end = QHBoxLayout(self.tail)
        end.setContentsMargins(0, 0, 0, 0)
        end.setSpacing(8)
        end.insertWidget(0, self.editor_page.usage_button)
        end.addStretch(1)
        for widget in (self.nav_theme, WindowButtons()):
            end.addWidget(widget)
        line.addWidget(self.tail)
        self.editor_page.surface.installEventFilter(self)
        self.editor_page.overlay.installEventFilter(self)
        for action in bar.actions():
            title = action.text().replace("&", "").replace("  ⌄", "")
            action.setText(title)
            action.setData(None)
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
            QPushButton#headerTab {{ background: transparent; border: none; border-radius: 6px;
                padding: 5px 4px; font-weight: 500; }}
            QPushButton#headerTab:hover {{ background: {hover}; }}
            QPushButton#headerTab:checked {{ color: white; background: #f07816; }}
            QPushButton#paneTab:checked {{ color: white; border: none; background: #f07816; }}
            QPushButton#brand {{ background: transparent; border: none; font-size: 14pt;
                font-weight: 800; padding: 2px 6px; }}
            QPushButton#brand:hover {{ background: {hover}; }}
            QPushButton#icon {{ padding: 5px 0; min-width: 36px; font-size: 13pt; }}
            QPushButton#ambient:checked {{ color: white; border: 1px solid #1fb58a;
                background: #14997a; }}
            QPushButton::menu-indicator {{ width: 0; }}
            QLabel {{ color: {ink}; background: transparent; font-size: 8pt; padding: 0 8px; }}""")
