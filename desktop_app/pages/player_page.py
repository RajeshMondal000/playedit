"""Player page backed by the reusable libmpv controller."""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, cast

from PySide6.QtGui import QImage, QColor, QPainter
from PySide6.QtCore import QRectF
from PySide6.QtCore import QProcess, QSignalBlocker, QSize, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QInputDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSlider,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from desktop_app.runtime import portable_dir
from desktop_app.playlist.service import VIDEO_EXT
from desktop_app.playlist.service import AUDIO_EXT
from desktop_app.services.media import URL, is_url, nearby_subtitles, source
from desktop_app.styles import color
from desktop_app.services.history import History
from desktop_app.widgets.folder_browser import FolderBrowser
from desktop_app.widgets.hover_preview import HoverPreview
from desktop_app.runtime import find_tool
from desktop_app.library.database import Bookmark, Library
from desktop_app.library.tracker import WatchTracker
from desktop_app.preferences import SHORTCUTS, Preferences
from desktop_app.widgets.ambient import AmbientLight
from desktop_app.widgets.library_dialog import LibraryDialog
from desktop_app.widgets.stage import StageFitter
from desktop_app.widgets.overlay import ControlsOverlay, SideBadge, Toast, add_shadow, icon
from desktop_app.widgets.preferences_dialog import PreferencesDialog
from desktop_app.widgets.resume_dialog import ResumeDialog
from desktop_app.player.mpv_controller import LibMPVController
from desktop_app.playlist.service import PLAYLIST_EXT, Item, PlaylistService, scan_folder
from desktop_app.services.audio import AudioService
from desktop_app.services.base import load_settings, save_settings
from desktop_app.widgets.audio_view import AudioView
from desktop_app.services.subtitles import FORMATS, SubtitleService
from desktop_app.services.video import VideoService
from desktop_app.widgets.settings_dialog import SettingsDialog
from desktop_app.widgets.playlist_panel import PlaylistPanel, SlideDrawer, dropped_paths, format_time

MEDIA_FILTER = (
    "Media files (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.ts *.mts *.mpg *.mpeg "
    "*.wmv *.flv *.ogv *.mp3 *.flac *.wav *.m4a *.aac *.opus *.ogg *.m2ts *.3gp *.wma *.m3u *.m3u8);;"
    "All files (*.*)"
)
PLAYLIST_FILTER = "Playlists (*.m3u8 *.m3u)"
SPEEDS = ("0.25", "0.5", "0.75", "1.0", "1.25", "1.5", "1.75", "2.0", "2.5", "3.0", "4.0")
SEEK_STEPS = (5, 10, 30, 60)
SUBTITLE_FILTER = "Subtitle files (*.srt *.ass *.ssa *.vtt *.sup *.idx);;All files (*.*)"


class NoticeLabel(QLabel):
    """Takes no room (and draws no backing) while there is nothing to say."""

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)
        self.setVisible(bool(text))


class SeekSlider(QSlider):
    """Jumps to the clicked position, then drags normally."""

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.width() > 0:
            self.setValue(QStyle.sliderValueFromPosition(
                self.minimum(), self.maximum(), int(event.position().x()), self.width()))
        super().mousePressEvent(event)  # the handle is now under the cursor


class VideoSurface(QFrame):
    """Mouse handling for when libmpv has no video window over the frame."""

    pressed = Signal()
    clicked = Signal()
    double_clicked = Signal()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.pressed.emit()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()


class VideoStage(VideoSurface):
    """Holds the video surface; refits it at once when the space changes."""

    fitter: StageFitter | None = None
    picture: QWidget | None = None
    cover_view: QWidget | None = None

    def paintEvent(self, event) -> None:  # noqa: N802
        """A slightly darker panel sets the video area apart from the playlist."""
        super().paintEvent(event)
        if self.window().isFullScreen() or self.window().property("mini"):
            return
        light = color("#111a17") != "#111a17" and QColor(color("#eaf3f0")).lightness() < 128
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(20, 50, 40, 30) if light else QColor(0, 0, 0, 75))
        painter.setPen(QColor(20, 70, 50, 60) if light else QColor(255, 255, 255, 30))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)

    def _on_picture(self, event) -> bool:
        return self.picture is None or self.picture.geometry().contains(event.position().toPoint())

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._on_picture(event):
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._on_picture(event):
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if self._on_picture(event):
            super().mouseDoubleClickEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.cover_view is not None:
            self.cover_view.setGeometry(self.rect())
        if self.fitter is not None:
            self.fitter.fit()


class PlayerPage(QWidget):
    home_requested = Signal()
    editor_requested = Signal()
    fullscreen_requested = Signal()
    exit_fullscreen_requested = Signal()
    preferences_changed = Signal()
    media_opened = Signal(str)  # a file started loading successfully
    screenshot_done = Signal(object, str)  # file, error text ("" when saved)

    mini_requested = Signal()
    mini = False

    def __init__(self, parent: QWidget | None = None, state_file: Path | None = None) -> None:
        super().__init__(parent)
        self.screenshot_done.connect(self._on_screenshot_done)
        self.controller: LibMPVController | None = None
        self.current_file: Path | None = None
        self._engine_start_attempted = False
        self._shut_down = False
        self._is_seeking = False
        self._muted = False
        self._state = "No media"
        self._seek_step = 10
        self._failed: set[Path] = set()
        self._probe_queue: list[Item] = []
        self._probe: QProcess | None = None
        self.playlist = PlaylistService()
        portable = portable_dir()
        data_dir = str(portable) if portable else \
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
        self._state_file = state_file or Path(data_dir) / "last_playlist.m3u8"
        self.history = History(self._state_file.parent / "history")
        self._settings_file = self._state_file.with_name("settings.json")
        saved = load_settings(self._settings_file)
        self.subtitles = SubtitleService(saved.get("subtitles"))
        self.subtitles.load(load_settings(self._state_file.with_name("track_memory.json")))
        self.audio = AudioService(saved.get("audio"))
        self.video = VideoService(saved.get("video"))
        self._settings: SettingsDialog | None = None
        self.preferences = Preferences(self._state_file.with_name("preferences.ini"))
        self.library = Library(self._state_file.with_name("application.db"))
        self.tracker = WatchTracker(self.library)
        self._start_at = 0.0
        self.subtitles.off = not self.preferences.get("subtitles_on")
        self._watch_timer = QTimer(self)
        self._watch_timer.timeout.connect(self._count_watch_time)
        self._watch_timer.start(1000)
        # Saved within two seconds of a change, so a crash does not lose it.
        self._saved_data = ""
        self._save_timer = QTimer(self)
        self._save_timer.timeout.connect(self._save_player_data)
        self._save_timer.start(2000)
        self._audio_only = False
        # Coalesce playlist redraws (each one checks every file on disk).
        self._redraw = QTimer(self)
        self._redraw.setSingleShot(True)
        self._redraw.timeout.connect(self._refresh_playlist)

        root = self._root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.stage = VideoStage()
        self.video_surface = VideoSurface(self.stage)
        self.audio_view = AudioView(self.stage)
        self.stage.cover_view = self.audio_view
        # A click waits briefly so that a double click can cancel it.
        self._click_timer = QTimer(self, singleShot=True)
        self._click_timer.timeout.connect(self._click_play_pause)
        self._double_clicked_at = self._clicked_at = 0.0
        # Press and hold: right half plays fast, left half rewinds.
        self._hold = None  # (side, was_paused) while holding
        self._hold_side, self._hold_ended = "right", 0.0
        self._hold_timer = QTimer(self)
        self._hold_timer.setSingleShot(True)
        self._hold_timer.timeout.connect(self._start_hold)
        self._rewind_timer = QTimer(self)
        self._rewind_timer.timeout.connect(self._rewind_step)
        application = cast(QApplication | None, QApplication.instance())
        if application is not None:
            application.applicationStateChanged.connect(
                lambda state: state != Qt.ApplicationState.ApplicationActive and self._end_hold())
        for area in (self.stage, self.video_surface):  # picture and the space around it
            area.clicked.connect(self._video_clicked)
            area.pressed.connect(self._video_pressed)
            area.double_clicked.connect(self._video_double_clicked)
        self.video_surface.setObjectName("videoSurface")
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
        self.stage.setMinimumSize(400, 225)
        root.addWidget(self.stage, 1)
        self.stage.fitter = StageFitter(self.stage, self.video_surface, self._picture_size)
        self.browser = FolderBrowser(  # fills the stage while nothing is open
            self._state_file.with_name("master_folder.txt"), VIDEO_EXT, self._play_from_folder, self._play_folder,
            lambda: self.preferences.get("theme"), self.stage)
        self.browser.hide()
        self.stage.picture = self.video_surface
        self.panel = PlaylistPanel()
        self.drawer = SlideDrawer(self.panel)
        root.addWidget(self.drawer)
        self.drawer.sliding.connect(self._freeze_picture)
        self.drawer.settled.connect(self._thaw_picture)

        # Controls hide whenever the mouse rests, once something is loaded.
        has_media = lambda: self.current_file is not None
        self.overlay = ControlsOverlay(self, self.stage, has_media, shade=False)
        self.overlay.anchor = self.video_surface.geometry
        self.top_overlay = ControlsOverlay(self, self.stage, has_media, top=True,
                                           shade=False)
        self.top_overlay.anchor = self.video_surface.geometry
        self.badge = SideBadge(self, self.stage)
        self.toast = Toast(self, self.stage)
        top_row = QHBoxLayout(self.top_overlay)
        top_row.setContentsMargins(14, 8, 14, 24)
        top_row.setSpacing(4)
        self.status_label = NoticeLabel()  # short notices only, not Playing / Paused
        self.status_label.setProperty("pill", True)
        self.status_label.hide()
        top_row.addWidget(self.status_label)
        top_row.addStretch(1)
        bar = QVBoxLayout(self.overlay)
        bar.setContentsMargins(14, 28, 14, 8)
        bar.setSpacing(2)
        info = QHBoxLayout()
        self.file_label = NoticeLabel()
        self.file_label.hide()
        self.file_label.setMinimumWidth(1)
        self.file_label.setProperty("pill", True)
        info.addWidget(self.file_label)
        info.addStretch(1)
        times = QFrame()
        times.setObjectName("times")
        time_row = QHBoxLayout(times)
        time_row.setContentsMargins(8, 3, 8, 3)
        self.position_label = QLabel("00:00:00")
        self.duration_label = QLabel("00:00:00")
        for label in (self.position_label, QLabel("/"), self.duration_label):
            time_row.addWidget(label)
        info.addWidget(times)
        bar.addLayout(info)
        self.seek_slider = SeekSlider(Qt.Orientation.Horizontal)
        HoverPreview(self.seek_slider, self._preview_at)
        self.seek_slider.setRange(0, 10000)
        self.seek_slider.setEnabled(False)
        self.seek_slider.sliderPressed.connect(self._begin_seek)
        self.seek_slider.sliderMoved.connect(self._preview_seek)
        self.seek_slider.sliderReleased.connect(self._finish_seek)
        bar.addWidget(self.seek_slider)
        controls = self._control_row = QHBoxLayout()
        bar.addLayout(controls)
        # Equal stretch on both sides keeps the transport buttons centred.
        left, middle, right = QHBoxLayout(), QHBoxLayout(), QHBoxLayout()
        for part, stretch in ((left, 1), (middle, 0), (right, 1)):
            part.setSpacing(4)
            controls.addLayout(part, stretch)

        def button(row, image, slot, tip, text=""):
            widget = QPushButton(text)
            if image:
                self._glyph(widget, image)
                widget.setIconSize(QSize(24, 24))
            widget.setToolTip(tip)
            widget.clicked.connect(lambda _=False: slot())
            row.addWidget(widget)
            return widget

        def menu_button(row, image, tip):
            tool = QToolButton()
            self._glyph(tool, image)
            tool.setIconSize(QSize(24, 24))
            tool.setToolTip(tip)
            tool.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(tool)
            tool.setMenu(menu)
            row.addWidget(tool)
            return tool, menu

        self.camera_button = button(left, "camera", self.take_screenshot, "Take snapshot (C)")
        left.addStretch(1)
        self.previous_button = button(middle, "previous", self.play_previous, "Previous (P)")
        self.back_button = button(middle, "back:10", lambda: self._seek_relative(-self._seek_step),
                                  "Back")
        self.play_button = button(middle, "play", self.toggle_play, "Play / pause (Space)")
        self.forward_button = button(middle, "forward:10", lambda: self._seek_relative(self._seek_step),
                                     "Forward")
        self.next_button = button(middle, "next", self.play_next, "Next (N)")
        right.addStretch(1)
        self.mute_button = button(right, "volume", self.toggle_mute, "Mute (M)")
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(70)
        self.volume_slider.setFixedWidth(90)
        self.volume_slider.valueChanged.connect(self.change_volume)
        right.addWidget(self.volume_slider)

        self.speed_combo = QComboBox(self)  # holds the speed; chosen from menus
        self.speed_combo.addItems([f"{speed}×" for speed in SPEEDS])
        self.speed_combo.setCurrentText("1.0×")
        self.speed_combo.currentTextChanged.connect(self.change_speed)
        self.speed_combo.hide()
        self.audio_button, self.audio_menu = menu_button(top_row, "audio", "Audio track")
        self.audio_menu.setTitle("Audio Track")
        self.subtitle_button, self.subtitle_menu = menu_button(top_row, "subtitles", "Subtitles")
        self.subtitle_menu.setTitle("Subtitle Track")
        self.playlist_button = button(top_row, "playlist", lambda: None, "Playlist")
        self.playlist_button.setCheckable(True)
        self.playlist_button.setChecked(True)
        self.speed_button = QToolButton()
        self.speed_button.setText(self.speed_combo.currentText())
        self.speed_button.setToolTip("Playback speed")
        self.speed_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        speed_menu = QMenu(self.speed_button)
        self.speed_button.setMenu(speed_menu)
        right.addWidget(self.speed_button)
        speed_menu.aboutToShow.connect(lambda: self.fill_speed_menu(speed_menu))
        self.mini_button = button(right, "mini", self.mini_requested.emit,
                                  "Mini player (Ctrl+M)")
        self.fullscreen_button = button(right, "fullscreen", self.fullscreen_requested.emit,
                                        "Fullscreen (F)")

        for widget in (self.camera_button, self.previous_button, self.back_button,
                       self.play_button, self.forward_button, self.next_button,
                       self.speed_button, self.audio_button, self.subtitle_button,
                       self.playlist_button):
            widget.setProperty("pill", True)
        self._glyph(self.playlist_button, "playlist")
        for widget in (self.camera_button, self.previous_button, self.back_button,
                       self.play_button, self.forward_button, self.next_button,
                       self.mute_button, self.volume_slider, self.speed_button,
                       self.fullscreen_button, self.mini_button, self.audio_button, self.subtitle_button,
                       self.playlist_button, self.file_label, self.status_label, times):
            add_shadow(widget)
        self.video_menu = QMenu("Video track", self)

        # Keys always reach the shortcuts, never a focused slider or button.
        for kind in (QPushButton, QToolButton, QSlider, QComboBox):
            for widget in self.findChildren(kind):
                widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._set_media_controls_enabled(False)

        self.playlist_button.toggled.connect(self.drawer.set_open)
        self.panel.close_requested.connect(lambda: self.playlist_button.setChecked(False))
        self.panel.play_requested.connect(lambda i: self._play_item(self.playlist.select(i)))
        self.panel.remove_requested.connect(self._remove_items)
        self.panel.reorder_requested.connect(self._reorder_items)
        self.panel.files_dropped.connect(self._enqueue)
        self.panel.add_files_requested.connect(self.add_files_dialog)
        self.panel.add_folder_requested.connect(self.add_folder_dialog)
        self.panel.load_requested.connect(self.load_playlist_dialog)
        self.panel.history_menu.aboutToShow.connect(
            lambda: self.fill_history_menu(self.panel.history_menu))
        self.panel.save_requested.connect(self.save_playlist_dialog)
        self.panel.clear_requested.connect(self._clear_playlist)

        self.volume_slider.setValue(self.preferences.get("volume"))
        self.playlist.repeat = self.preferences.get("repeat")
        self.speed_combo.setCurrentText(f"{self.preferences.get('speed')}×")
        self.playlist_button.setChecked(self.preferences.get("playlist_visible"))
        self._build_empty_track_menus()
        self._shortcuts: list[QShortcut] = []
        self._install_shortcuts()

        self.setAcceptDrops(True)
        self.stage.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.stage.customContextMenuRequested.connect(lambda _: self._show_context_menu())
        self.drawer.set_open(self.playlist_button.isChecked(), animate=False)
        self._restore_playlist()

        self.ambient = AmbientLight(self)
        self.stage.fitter.moved = self._repaint_backdrop
        self.stage.fitter.shaped = self._set_shaped
        self.ambient.changed.connect(self._repaint_backdrop)
        self._ink_timer = QTimer(self)
        self._ink_timer.timeout.connect(self.refresh_ink)
        self._ink_timer.start(200)

    def _set_shaped(self, fitted: bool) -> None:
        controller = self.controller
        if controller is not None and controller.get_property("keepaspect") == fitted:
            try:
                controller.set_property("keepaspect", not fitted)
            except Exception:
                logging.debug("Could not set keepaspect", exc_info=True)

    def _freeze_picture(self, growth: int) -> None:
        image = None
        if not self.stage.fitter.frozen and self.has_video():
            try:
                frame = self.controller.still()
                image = QImage(frame["data"], frame["w"], frame["h"], frame["stride"],
                               QImage.Format.Format_RGB32).copy()
            except Exception:
                logging.debug("No still for the slide", exc_info=True)
        self.stage.fitter.freeze(image, self.stage.width() - growth)

    def _thaw_picture(self) -> None:
        if self.stage.fitter is not None:
            self.stage.fitter.thaw()

    def _repaint_backdrop(self) -> None:
        if self.isVisible():  # other pages do not use the video's colours
            self.window().update()

    # --- picture shape and control colours ---
    def has_video(self) -> bool:
        return (not self._audio_only and self.current_file is not None
                and self.controller is not None
                and any(track.get("type") == "video" for track in self.controller.tracks))

    def _picture_size(self) -> QSize | None:
        if self._audio_only:
            return QSize()
        if self.window().isFullScreen() and not self.drawer._open:
            return None  # fill the screen; beside the playlist, keep the video's shape
        if not self.has_video():
            return QSize()
        params = self.controller.get_property("video-out-params")
        if not params or not params.get("dw") or self.video.geometry["zoom"]:
            return None
        size = QSize(int(params["dw"]), int(params["dh"]))
        return size.transposed() if int(params.get("rotate") or 0) % 180 else size

    def refresh_ink(self) -> None:
        """Dark controls where they sit on the light backdrop, white over video."""
        light = self.preferences.get("theme") == "light" and not self.window().isFullScreen()
        dark = light and not self.has_video()  # both bars sit on the picture otherwise
        changed = self.top_overlay.set_dark_ink(dark)
        changed |= self.overlay.set_dark_ink(dark)
        if changed:
            for bar in (self.overlay, self.top_overlay):
                for widget in (*bar.findChildren(QPushButton), *bar.findChildren(QToolButton)):
                    if widget.property("glyph"):
                        self._glyph(widget, widget.property("glyph"))

    def _glyph(self, widget, name: str) -> None:
        """Set a control's icon in the ink of the bar it belongs to."""
        widget.setProperty("glyph", name)
        bar = widget.window()
        ink = bar.ink if isinstance(bar, ControlsOverlay) else "#ffffff"
        on = None
        if name == "playlist":  # colour shows "open"
            on = "#0f7a59" if ink != "#ffffff" else "#3fe0b0"
        widget.setIcon(icon(name, ink, on))

    def activate(self) -> None:
        self._show_browser()
        """Initialize libmpv after the native video widget has been realized."""
        if self.controller is not None or self._engine_start_attempted:
            return
        self._engine_start_attempted = True
        QTimer.singleShot(0, self._initialize_controller)

    def _initialize_controller(self) -> None:
        if self.controller is not None or self._shut_down:
            return
        self._engine_start_attempted = True
        try:
            controller = LibMPVController(int(self.video_surface.winId()), self)
            controller.file_started.connect(self._on_file_started)
            controller.file_loaded.connect(self._on_file_loaded)
            controller.file_ended.connect(self._on_file_ended)
            controller.playback_error.connect(self._on_playback_error)
            controller.position_changed.connect(self._on_position)
            controller.duration_changed.connect(self._on_duration)
            controller.paused_changed.connect(self._on_paused)
            controller.muted_changed.connect(self._on_muted)
            controller.tracks_changed.connect(self._refresh_track_menus)
            controller.hwdec_changed.connect(self._on_hwdec)
            controller.mouse_action.connect(self._on_mouse_action)
            controller.set_volume(self.volume_slider.value())
            controller.set_speed(float(self.speed_combo.currentText().rstrip("×")))
            for service in (self.subtitles, self.audio, self.video):
                service.attach(controller)
            self.controller = controller
            self._apply_languages()
        except Exception as exc:
            self.status_label.setText("libmpv runtime unavailable")
            QMessageBox.critical(
                self,
                "Could not initialize libmpv",
                f"The desktop player opened, but libmpv could not initialize.\n\n{exc}\n\n"
                "Check MPV_HOME and the native DLL files.",
            )

    def _set_media_controls_enabled(self, enabled: bool) -> None:
        for widget in (self.back_button, self.forward_button,
                       self.audio_button, self.subtitle_button, self.camera_button,
                       self.seek_slider):
            widget.setEnabled(enabled)

    def _show_browser(self) -> None:
        empty = self.current_file is None
        if empty == self.browser.isHidden():
            self.video_surface.setVisible(not empty)  # a native window would cover the list
            self.browser.setVisible(empty)
            if empty:
                self.browser.setGeometry(self.stage.rect())
                self.browser.raise_()

    def _play_from_folder(self, files: list, index: int) -> None:
        self.open_paths([files[index]])

    def _play_folder(self, files: list) -> None:
        self.use_queue(False)
        self.history.add(self.playlist)  # the old queue stays recoverable
        self._clear_playlist(keep_current=False)
        self.open_paths(files)

    _closed = None  # the video Back left, for Forward to reopen

    def close_video(self) -> None:
        """Back to the master folder; the watch position is kept."""
        if self.current_file is None:
            return
        self._closed = self.current_file
        self.tracker.end()
        if self.controller is not None:
            self.controller.unload()
        self.current_file = None
        self._set_audio_only(False)
        self._set_state("Stopped")

    def navigate(self, forward: bool) -> bool:
        """Mouse Back and Forward; False when there is nowhere to go on this page."""
        if self.current_file is not None:
            if forward:
                return False
            self.close_video()
        elif forward and self.browser.future:
            self.browser.forward()
        elif forward and self._closed is not None:
            self.open_paths([self._closed])
        elif not forward and self.browser.past:
            self.browser.back()
        else:
            return False
        return True

    def _set_state(self, state: str, detail: str = "") -> None:
        self._show_browser()
        self._state = state
        quiet = state in ("Playing", "Paused")
        self.status_label.setText(detail if quiet else f"{state} · {detail}" if detail else state)
        self._glyph(self.play_button, "pause" if state in ("Playing", "Loading") else "play")
        self.overlay.poke()
        self.top_overlay.poke()

    # --- opening and playlist ---
    def _start_dir(self) -> str:
        local = self.current_file and not isinstance(self.current_file, URL)
        return str(self.current_file.parent if local else Path.home())

    def _pick_files(self, title: str) -> list[str]:
        return QFileDialog.getOpenFileNames(self, title, self._start_dir(), MEDIA_FILTER)[0]

    def open_media_dialog(self) -> None:
        self.open_paths(self._pick_files("Open media"))

    def open_network_stream(self) -> None:
        text, ok = QInputDialog.getText(self, "Open network stream",
                                        "Address (HTTP, HLS, DASH, RTSP, RTMP):")
        if not ok or not text.strip():
            return
        if not is_url(text):
            QMessageBox.warning(self, "Open network stream", "That is not a supported address.")
            return
        self.open_paths([text.strip()])

    def add_files_dialog(self) -> None:
        self._enqueue(self._pick_files("Add to playlist"))

    def _pick_folder(self) -> list[str]:
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder", self._start_dir())
        return [folder] if folder else []

    def open_folder_dialog(self) -> None:
        self.open_paths(self._pick_folder())

    def add_folder_dialog(self) -> None:
        self._enqueue(self._pick_folder())

    def load_playlist_dialog(self) -> None:
        path = QFileDialog.getOpenFileName(self, "Load playlist", self._start_dir(), PLAYLIST_FILTER)[0]
        if path:
            self._enqueue([path])

    def save_playlist_dialog(self) -> None:
        path = QFileDialog.getSaveFileName(
            self, "Save playlist", str(Path(self._start_dir()) / "playlist.m3u8"), PLAYLIST_FILTER)[0]
        if path:
            try:
                self.playlist.save(path)
            except OSError as exc:
                self._show_error("Could not save playlist", exc)

    def open_paths(self, paths, play: bool = True) -> None:
        """Add files, folders or playlists; optionally play the first new entry."""
        added: list[Item] = []
        paths = list(paths)
        if play and paths and not is_url(paths[0]) and Path(paths[0]).is_file():
            suffix = Path(paths[0]).suffix.lower()
            if suffix not in PLAYLIST_EXT:
                self.use_queue(suffix in AUDIO_EXT)
        if any(not is_url(p) and (Path(p).is_dir() or Path(p).suffix.lower() in PLAYLIST_EXT)
               for p in paths):
            self.history.add(self.playlist)
            self._clear_playlist(keep_current=False)
        try:
            for path in map(source, paths):
                if isinstance(path, URL):
                    added += self.playlist.add([path])
                elif path.is_dir():
                    added += self.playlist.add(scan_folder(path))
                elif path.suffix.lower() in PLAYLIST_EXT:
                    added += self.playlist.load(path)
                else:
                    added += self.playlist.add([path])
        except OSError as exc:
            self._show_error("Could not open", exc)
        if added:
            audio = self._audio_queue
            if play:  # video wins when a folder or list holds both
                audio = all(i.path.suffix.lower() in AUDIO_EXT for i in added)
            wanted = {str(i.path) for i in added}
            self._separate(audio)
            added = [i for i in self.playlist.items if str(i.path) in wanted]
        self._refresh_playlist()
        self._queue_probes(added)
        if play and added:
            self._failed.clear()
            self._play_item(self.playlist.select(self.playlist.items.index(added[0])))

    def _enqueue(self, paths) -> None:
        self.open_paths(paths, play=self.current_file is None)

    def load_media(self, file_path: str | Path) -> None:
        self.open_paths([file_path])

    def _play_item(self, item: Item | None, ask: bool = True) -> None:
        if item is None:
            return
        self._refresh_playlist()
        if item.missing:
            self._set_state("Error", "file not found")
            QMessageBox.warning(self, "File not found", f"This file is unavailable:\n{item.path}")
            return
        self._initialize_controller()  # no-op when the engine already exists
        if self.controller is None:
            return
        start = self._choose_start(item, ask)
        self.tracker.end()  # save the outgoing file first
        self._start_at = start
        self._remember_audio_delay()
        self.current_file = item.path
        self.file_label.setText(item.name)
        self.file_label.setToolTip(item.name if isinstance(item.path, URL) else str(item.path))
        self.position_label.setText("00:00:00")
        self.duration_label.setText("00:00:00")
        self.seek_slider.setValue(0)
        self._build_empty_track_menus()
        self._set_audio_only(False)
        self._set_state("Loading")
        try:
            self.subtitles.prepare(item.path)
            self.audio.set_delay(self.subtitles.memory(item.path)["adelay"])
            self.video.clear_loop()
            self.controller.open(item.path)
            self._set_media_controls_enabled(True)
        except Exception as exc:
            self._set_state("Error")
            self._show_error("Could not open media", exc)

    def _choose_start(self, item: Item, ask: bool) -> float:
        mode = self.preferences.get("resume")
        if not ask or mode == "never" or isinstance(item.path, URL):
            return 0.0
        self.tracker.flush()
        point = self.tracker.resume_point(item.path, item.duration)
        if not point or mode == "always":
            return point
        if self.controller is not None and self.current_file:
            self.run("Pause failed", self.controller.pause)
        return point if self._ask_resume(point) else 0.0

    def _ask_resume(self, position: float) -> bool:
        dialog = ResumeDialog(self, format_time(position), self.preferences.get("theme"),
                              self.window().popup_tint())
        resume = bool(dialog.exec())
        dialog.deleteLater()
        return resume

    def play_next(self) -> None:
        self._play_item(self.playlist.next())

    def play_previous(self) -> None:
        self._play_item(self.playlist.previous())

    def _refresh_playlist(self) -> None:
        self.panel.refresh(self.playlist.items, self.playlist.current_index)

    def _remove_items(self, rows: list) -> None:
        playing = self._playing_item()
        self.playlist.remove([r for r in rows
                              if not (0 <= r < len(self.playlist.items) and self.playlist.items[r] is playing)])
        self._refresh_playlist()

    def _reorder_items(self, order: list) -> None:
        self.playlist.reorder(order)
        self._refresh_playlist()

    def fill_history_menu(self, menu) -> None:
        menu.clear()
        sessions = self.history.sessions()
        if not sessions:
            menu.addAction("No earlier sessions").setEnabled(False)
            return
        for number, (file, when, videos) in enumerate(sessions):
            sub = menu.addMenu(f"Session {len(sessions) - number}  ·  {when}  ({len(videos)})")
            sub.addAction("Open whole session", lambda f=file: self.open_paths([f]))
            sub.addSeparator()
            for video in videos:
                action = sub.addAction(video.name.replace("&", "&&"),
                                       lambda v=video: self.open_paths([v]))
                action.setEnabled(video.is_file())
        menu.addSeparator()
        menu.addAction("Clear history", self.history.clear)

    def _preview_at(self, x: int):
        slider = self.seek_slider
        item = next((i for i in self.playlist.items if i.path == self.current_file), None)
        if item is None or not item.duration or slider.width() <= 0:
            return None
        if isinstance(item.path, URL):
            return None
        return item.path, item.duration * x / slider.width(), item.duration

    def _playing_item(self):
        """The entry whose video is loaded; Clear and Remove leave it alone."""
        item = self.playlist.current
        return item if item is not None and item.path == self.current_file else None

    _audio_queue = False  # which queue self.playlist currently is
    _other_queue = None

    def use_queue(self, audio: bool) -> None:
        if audio != self._audio_queue:
            if self._other_queue is None:
                self._other_queue = PlaylistService()
                self._other_queue.repeat = self.playlist.repeat
            self.playlist, self._other_queue = self._other_queue, self.playlist
            self._audio_queue = audio
            self._probe_queue.clear()
            self._refresh_playlist()

    def _separate(self, audio: bool) -> None:
        """Move songs and videos into their own queues, then show the chosen one."""
        current = self._audio_queue
        for kind in (current, not current):
            self.use_queue(kind)
            wrong = [i for i, item in enumerate(self.playlist.items)
                     if (item.path.suffix.lower() in AUDIO_EXT) != kind]
            if wrong:
                paths = [self.playlist.items[i].path for i in wrong]
                self.playlist.remove(wrong)
                self.use_queue(not kind)
                self.playlist.add(paths)
        self.use_queue(audio)
        self._refresh_playlist()

    def show_videos(self) -> None:
        if self._audio_queue:
            current = self.current_file
            # Only music is stopped; a paused video keeps its position.
            if current is not None and Path(str(current)).suffix.lower() in AUDIO_EXT:
                self.stop()
            self.use_queue(False)

    def _clear_playlist(self, *_, keep_current: bool = True) -> None:
        playing = self._playing_item() if keep_current else None
        if playing is None:
            self.playlist.clear()
        else:
            self.playlist.remove([i for i, item in enumerate(self.playlist.items) if item is not playing])
        self._probe_queue.clear()
        self._refresh_playlist()

    def _toggle_shuffle(self) -> None:
        self.playlist.shuffle = not self.playlist.shuffle

    def _cycle_repeat(self) -> None:
        modes = self.playlist.REPEAT_MODES
        self.playlist.repeat = modes[(modes.index(self.playlist.repeat) + 1) % len(modes)]

    def _toggle_stop_after(self) -> None:
        self.playlist.stop_after_current = not self.playlist.stop_after_current

    def _restore_playlist(self) -> None:
        try:
            if self._state_file.is_file():
                self.playlist.load(self._state_file)
                self.history.add(self.playlist)
                self.playlist.clear()
                self._state_file.unlink()
        except OSError:
            logging.warning("Could not read or write player data", exc_info=True)
        self._refresh_playlist()

    def _queue_probes(self, items: list[Item]) -> None:
        """Read durations with ffprobe (if installed), one file at a time."""
        self._probe_queue += [i for i in items if i.tags is None and not i.missing
                              and not isinstance(i.path, URL)]
        self._probe_next()

    def _probe_next(self) -> None:
        ffprobe = find_tool("ffprobe")
        if not ffprobe or self._probe is not None or not self._probe_queue or self._shut_down:
            return
        item = self._probe_queue.pop(0)
        process = self._probe = QProcess(self)

        def done(*_):
            item.tags = ""
            try:
                found = json.loads(bytes(process.readAllStandardOutput().data())).get("format", {})
                item.tags = " ".join(str(v) for v in found.get("tags", {}).values())
                item.duration = float(found["duration"])
            except (ValueError, KeyError, AttributeError):
                pass
            self._probe = None
            process.deleteLater()
            self._redraw.start(200)
            self._probe_next()

        process.finished.connect(done)
        process.errorOccurred.connect(
            lambda error: done() if error == QProcess.ProcessError.FailedToStart else None)
        process.start(ffprobe, ["-v", "error", "-show_entries",
                                "format=duration:format_tags=title,artist,album",
                                "-of", "json", str(item.path)])

    # --- transport ---
    def toggle_play(self) -> None:
        if self.controller is None or self.current_file is None:
            if not self.playlist.items:
                self.open_media_dialog()
                return
            index = max(0, self.playlist.current_index)
            self._play_item(self.playlist.select(index))
            return
        try:
            self.controller.toggle_pause()
        except Exception as exc:
            self._show_error("Playback control failed", exc)

    def stop(self) -> None:
        if self.controller is None or self.current_file is None:
            return
        try:
            self.controller.stop()
            self._set_state("Stopped")
            self.tracker.position = 0.0  # Stop means start over next time
            self.tracker.flush()
        except Exception as exc:
            self._show_error("Stop failed", exc)

    def _seek_relative(self, seconds: float) -> None:
        if self.controller is not None:
            try:
                self.controller.seek(seconds, relative=True)
            except Exception as exc:
                self._show_error("Seek failed", exc)

    def _begin_seek(self) -> None:
        self._is_seeking = True

    def _preview_seek(self, value: int) -> None:
        duration = self.controller.duration if self.controller else 0.0
        target = duration * value / 10000.0
        self.position_label.setText(format_time(target))

    def _finish_seek(self) -> None:
        self._is_seeking = False
        if self.controller is None:
            return
        duration = self.controller.duration
        target = duration * self.seek_slider.value() / 10000.0
        try:
            self.controller.seek(target)
        except Exception as exc:
            self._show_error("Seek failed", exc)

    def change_speed(self, text: str) -> None:
        self.speed_button.setText(text)
        if self.controller is None:
            return
        try:
            speed = float(text.lower().replace("×", "").replace("x", ""))
            self.controller.set_speed(speed)
        except Exception as exc:
            self._show_error("Could not change playback speed", exc)

    def change_volume(self, value: int) -> None:
        if self.controller is not None:
            try:
                self.controller.set_volume(value)
            except Exception as exc:
                self._show_error("Could not change volume", exc)

    def toggle_mute(self) -> None:
        if self.controller is None:
            return
        try:
            self.controller.set_muted(not self._muted)
            self._on_muted(not self._muted)
        except Exception as exc:
            self._show_error("Could not toggle mute", exc)

    def _need_media(self) -> bool:
        if self.controller is not None and self.controller.is_loaded:
            return True
        QMessageBox.information(self, "No media loaded", "Open a media file first.")
        return False

    def run(self, title: str, action, *args) -> None:
        """Run a feature action and show a readable error if it fails."""
        try:
            action(*args)
        except Exception as exc:
            self._show_error(title, exc)

    def _add_external(self, kind: str, title: str, file_filter: str) -> None:
        if not self._need_media():
            return
        media = self.current_file
        if media is None:
            return
        paths = QFileDialog.getOpenFileNames(self, title, self._start_dir(), file_filter)[0]
        errors = []
        for path in paths:
            if media != self.current_file:
                return  # playback moved on while the dialog was open
            try:
                self.subtitles.add_file(media, path, kind)
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            QMessageBox.warning(self, title, "\n".join(errors))

    def open_external_subtitle(self) -> None:
        self.subtitles.off = False
        self._add_external("sub", "Load subtitles", SUBTITLE_FILTER)

    def open_external_audio(self) -> None:
        self._add_external("audio", "Load audio track",
                           "Audio (*.mp3 *.aac *.m4a *.flac *.wav *.opus *.ogg *.ac3 *.mka);;All files (*.*)")

    def remove_external(self, kind: str) -> None:
        """Remove the selected external track, or else the last one added."""
        if not self._need_media():
            return
        controller = self.controller
        if controller is None:
            return
        tracks = [t for t in controller.tracks if t["type"] == kind and t.get("external")]
        if not tracks:
            QMessageBox.information(self, "Remove track", "No external track is loaded.")
            return
        track = next((t for t in tracks if t.get("selected")), tracks[-1])
        self.run("Could not remove track", self.subtitles.remove_track, self.current_file, track)

    def select_track(self, key: str, track_id: Any) -> None:
        if self.controller is not None and self.current_file and track_id is not None:
            if not self.subtitles.select(self.current_file, key, track_id):
                self.status_label.setText("That track could not be selected")

    # --- library and preferences ---
    def _count_watch_time(self) -> None:
        if self._state == "Playing":
            self.tracker.tick()

    def add_bookmark(self) -> None:
        if not self._need_media():
            return
        media, controller = self.current_file, self.controller
        if media is None or controller is None:
            return
        position = controller.position
        title, ok = QInputDialog.getText(self, "Add bookmark", "Name:",
                                         text=f"Bookmark at {format_time(position)}")
        if ok and title.strip():
            note = QInputDialog.getMultiLineText(self, "Add bookmark", "Note (optional):")[0]
            saved = self.library.add_bookmark(media, position, title.strip(), note.strip())
            self.status_label.setText("Bookmark saved" if saved else "Library unavailable")

    def open_bookmark(self, mark: Bookmark) -> None:
        if mark.path == self.current_file and self.controller and self.controller.is_loaded \
                and self._state != "Stopped":
            self.run("Seek failed", self.controller.seek, mark.position, False, True)
            return
        item = self.playlist.add([mark.path])[0]
        self._play_item(self.playlist.select(self.playlist.items.index(item)), ask=False)
        self._start_at = mark.position

    def toggle_favorite(self) -> None:
        if self.current_file:
            value = not self.library.is_favorite(self.current_file)
            self.library.set_favorite(self.current_file, value)
            self.status_label.setText("Added to favorites" if value else "Removed from favorites")

    def load_saved_playlist(self, name: str) -> None:
        paths = self.library.playlist_paths(name)
        self._clear_playlist(keep_current=False)
        self.playlist.add(paths)  # missing files stay visible as missing
        self._separate(all(Path(str(p)).suffix.lower() in AUDIO_EXT for p in paths))
        self._queue_probes(self.playlist.items)
        self._refresh_playlist()
        self.playlist_button.setChecked(True)

    def show_library(self) -> None:
        self.tracker.flush()
        dialog = LibraryDialog(self)
        dialog.refresh()
        dialog.exec()
        dialog.deleteLater()

    def show_preferences(self) -> None:
        dialog = PreferencesDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def _apply_languages(self) -> None:
        controller = self.controller
        if controller is None:
            return
        for prop, key in (("slang", "subtitle_language"), ("alang", "audio_language")):
            self.run("Language preference", controller.set_property, prop,
                     self.preferences.get(key))

    def apply_preferences(self) -> None:
        self.volume_slider.setValue(self.preferences.get("volume"))
        self.speed_combo.setCurrentText(f"{self.preferences.get('speed')}×")
        self.subtitles.off = not self.preferences.get("subtitles_on")
        if self.controller is not None:
            self._apply_languages()
        self._install_shortcuts()
        self.preferences_changed.emit()

    def set_default_repeat(self, mode: str) -> None:
        self.playlist.repeat = mode
        if self._other_queue is not None:
            self._other_queue.repeat = mode

    # --- settings, frames, A-B loop, screenshots ---
    def show_settings(self, section: str | None = None) -> None:
        """Open one advanced-settings window; with no section, ask which."""
        if section is None:
            menu = QMenu(self)
            for key, title in SettingsDialog.TITLES.items():
                menu.addAction(f"{title}…").triggered.connect(
                    lambda _=False, k=key: self.show_settings(k))
            menu.exec(QCursor.pos())
            menu.deleteLater()
            return
        self._initialize_controller()
        if self.controller is None:
            return
        if self._settings is None:
            self._settings = SettingsDialog(self, section)
        else:
            self._settings.rebuild(section)
        self._settings.show()
        self._settings.raise_()

    def jump_to_time(self) -> None:
        if not self._need_media() or self.controller is None:
            return
        text, accepted = QInputDialog.getText(self, "Jump to time", "Time (hh:mm:ss or mm:ss):",
                                              text=self.position_label.text())
        if not accepted:
            return
        try:
            seconds = 0.0
            for part in text.split(":"):
                seconds = seconds * 60 + float(part)
        except ValueError:
            self.status_label.setText("Not a valid time")
            return
        self.run("Jump", self.controller.seek, max(0.0, seconds), False, True)

    def step_chapter(self, step: int) -> None:
        if self._need_media() and self.controller is not None:
            self.run("Chapter", self.controller.command, "add", "chapter", step)

    def chapters(self) -> list[tuple[int, str]]:
        found = self.controller.get_property("chapter-list") if self.controller else None
        return [(n, f"{format_time(c.get('time') or 0)}  {c.get('title') or f'Chapter {n + 1}'}")
                for n, c in enumerate(found or [])]

    def go_to_chapter(self, number: int) -> None:
        if self._need_media() and self.controller is not None:
            self.run("Chapter", self.controller.set_property, "chapter", number)

    def _remember_audio_delay(self) -> None:
        if self.current_file:
            self.subtitles.memory(self.current_file)["adelay"] = self.audio.delay

    def toggle_statistics(self) -> None:
        """mpv's own overlay: FPS, dropped frames, decoder, bitrate, cache."""
        if self._need_media() and self.controller is not None:
            self.run("Statistics", self.controller.command,
                     "script-binding", "stats/display-stats-toggle")

    def show_stream_info(self) -> None:
        if not self._need_media() or self.controller is None:
            return
        fields = (("codec", "Codec"), ("lang", "Language"), ("title", "Title"),
                  ("demux-w", "Width"), ("demux-h", "Height"), ("demux-fps", "FPS"),
                  ("demux-samplerate", "Sample rate"), ("demux-channel-count", "Channels"),
                  ("demux-bitrate", "Bitrate"))
        lines = [self.current_file.name]
        for track in self.controller.get_property("track-list") or []:
            mark = " (selected)" if track.get("selected") else ""
            lines.append(f"\n{str(track.get('type')).title()} #{track.get('id')}{mark}")
            lines += [f"    {label}: {track[key]}" for key, label in fields if track.get(key)]
        QMessageBox.information(self, "Stream information", "\n".join(lines))

    def set_mini(self, on: bool) -> None:
        self.mini = on
        self.drawer.set_open(not on and self.playlist_button.isChecked(), animate=False)
        self.stage.setMinimumSize(*((240, 135) if on else (400, 225)))
        self.window().setProperty("mini", on)  # read by the stage: no padding or panel
        self.video_surface.setProperty("fullscreen", on)  # the borderless style
        self.video_surface.style().unpolish(self.video_surface)
        self.video_surface.style().polish(self.video_surface)
        self.top_overlay.suppressed = on
        if on:  # only what fits a small window
            self._mini_hidden = [w for w in (
                self.camera_button, self.audio_button, self.subtitle_button,
                self.playlist_button, self.fullscreen_button, self.mini_button)
                if not w.isHidden()]
        for widget in getattr(self, "_mini_hidden", []):
            widget.setVisible(not on)
        for side in (0, 2):  # no centring space in a narrow window
            self._control_row.setStretch(side, 0 if on else 1)
        self.volume_slider.setFixedWidth(56 if on else 90)
        self.stage.fitter.fit()
        self.setFocus()

    def remember_delay(self) -> None:
        if self.current_file:
            self.subtitles.remember_delay(self.current_file)

    def shift_subtitles(self, seconds: float) -> None:
        if self.controller is not None:
            self.subtitles.shift(seconds)
            self.remember_delay()
            self.status_label.setText(f"Subtitle delay {self.subtitles.delay:+.1f} s")

    def step_frame(self, backward: bool = False) -> None:
        if self._need_media():
            self.run("Frame step", self.video.frame, backward)

    def mark_loop(self, index: int) -> None:
        if self._need_media():
            controller = self.controller
            if controller is None:
                return
            self.run("A-B loop", self.video.mark, index, controller.position)
            self.status_label.setText("A-B loop: " + " → ".join(
                "?" if t is None else format_time(t) for t in self.video.ab))

    def clear_loop(self) -> None:
        self.video.clear_loop()
        self.status_label.setText("A-B loop cleared")

    def take_screenshot(self) -> None:
        if not self._need_media():
            return
        media, controller = self.current_file, self.controller
        if media is None or controller is None:
            return
        try:
            pictures = QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.PicturesLocation)
            target = self.video.screenshot(media, controller.position, pictures,
                                           self.screenshot_done.emit)
            self.toast.announce(f"Snapshot taken: {target.parent.name}/{target.name}")
        except Exception as exc:
            self._show_error("Screenshot failed", exc)

    def _on_screenshot_done(self, target: Path, error: str) -> None:
        if error and not self._shut_down:
            self.toast.hide()
            self._show_error("Screenshot failed", RuntimeError(error))

    @staticmethod
    def _track_label(track: dict[str, Any]) -> str:
        track_type = str(track.get("type", "track")).upper()
        track_id = track.get("id", "?")
        title = str(track.get("title") or "")
        language = str(track.get("lang") or "")
        codec = str(track.get("codec") or "")
        external = bool(track.get("external", False))
        parts = [f"{track_type} {track_id}"]
        if title:
            parts.append(title)
        if language:
            parts.append(language)
        if codec:
            parts.append(codec)
        if track.get("demux-channel-count"):
            parts.append(f"{track['demux-channel-count']} ch")
        if external:
            parts.append("external")
        if track.get("selected"):
            parts.append("selected")
        return " · ".join(parts)

    def _add_nearby_menu(self) -> None:
        nearby = self.subtitle_menu.addMenu("Subtitles found nearby")

        def fill():
            nearby.clear()
            media = self.current_file
            found = [] if media is None or isinstance(media, URL) \
                else nearby_subtitles(media, FORMATS)
            for path in found:
                nearby.addAction(path.name.replace("&", "&&")).triggered.connect(
                    lambda _=False, p=path, m=media: self._attach_subtitle(m, p))
            if not found:
                nearby.addAction("None found").setEnabled(False)

        nearby.aboutToShow.connect(fill)

    def _attach_subtitle(self, media: Path, path: Path) -> None:
        if media == self.current_file:
            self.subtitles.off = False
            self.run("Could not load subtitles", self.subtitles.add_file, media, path)

    def _build_empty_track_menus(self) -> None:
        self.video_menu.clear()
        self.video_menu.addAction("No video tracks loaded").setEnabled(False)
        self.audio_menu.clear()
        self.subtitle_menu.clear()
        audio_none = self.audio_menu.addAction("No audio tracks loaded")
        audio_none.setEnabled(False)
        subtitle_none = self.subtitle_menu.addAction("No subtitle tracks loaded")
        subtitle_none.setEnabled(False)
        self.subtitle_menu.addSeparator()
        external = self.subtitle_menu.addAction("Load external subtitle…")
        external.triggered.connect(self.open_external_subtitle)
        self._add_nearby_menu()

    def _refresh_track_menus(self, tracks: list[dict[str, Any]]) -> None:
        self._build_empty_track_menus()
        if not tracks:
            return

        video = [t for t in tracks if t.get("type") == "video"]
        if video:
            self.video_menu.clear()
            for track in video:
                self._add_track_action(self.video_menu, track,
                                       lambda i: self.select_track("vid", i))

        self.audio_menu.clear()
        audio = [t for t in tracks if t.get("type") == "audio"]
        for track in audio:
            self._add_track_action(self.audio_menu, track, self._select_audio_track)
        if not audio:
            self.audio_menu.addAction("No audio tracks").setEnabled(False)

        self.subtitle_menu.clear()
        subtitles = [t for t in tracks if t.get("type") == "sub"]
        off = QAction("Subtitles off", self.subtitle_menu)
        off.setCheckable(True)
        off.setChecked(not any(t.get("selected") for t in subtitles))
        off.triggered.connect(lambda: self._select_subtitle_track("no"))
        self.subtitle_menu.addAction(off)
        if subtitles:
            self.subtitle_menu.addSeparator()
        for track in subtitles:
            self._add_track_action(self.subtitle_menu, track, self._select_subtitle_track)
        self.subtitle_menu.addSeparator()
        external = self.subtitle_menu.addAction("Load external subtitle…")
        external.triggered.connect(self.open_external_subtitle)
        self._add_nearby_menu()

    def _add_track_action(self, menu: QMenu, track: dict[str, Any], select) -> None:
        action = QAction(self._track_label(track), menu)
        action.setCheckable(True)
        action.setChecked(bool(track.get("selected")))
        action.triggered.connect(lambda checked=False, track_id=track.get("id"): select(track_id))
        menu.addAction(action)

    def _select_audio_track(self, track_id: Any) -> None:
        self.select_track("aid", track_id)

    def _select_subtitle_track(self, track_id: Any) -> None:
        self.select_track("sid", track_id)

    def _on_file_started(self) -> None:
        self._end_hold()
        self._set_state("Loading")

    def _on_file_loaded(self) -> None:
        controller, media = self.controller, self.current_file
        if controller is None or media is None:
            return
        self._failed.discard(media)
        self._set_state("Paused" if controller.is_paused else "Playing")
        self.tracker.begin(media, controller.duration)
        self.media_opened.emit(str(media))
        if self._start_at:
            self.run("Resume failed", controller.seek, self._start_at, False, True)
            self._start_at = 0.0
        self._set_media_controls_enabled(True)
        errors = self.subtitles.restore(media)
        metadata = controller.get_property("metadata")
        tags = {str(k).lower(): v for k, v in metadata.items()} if isinstance(metadata, dict) else {}
        if getattr(media, "suffix", "").lower() in AUDIO_EXT and tags.get("title"):
            self.file_label.setText(" – ".join(
                str(tags[k]) for k in ("artist", "title", "album") if tags.get(k)))
        if errors:
            self.status_label.setToolTip("\n".join(errors))
        self._show_audio_view(controller, media, tags)

    def _show_audio_view(self, controller, media, tags: dict) -> None:
        """Switch to the cover-and-tags layout for files with no moving picture."""
        tracks = controller.tracks if isinstance(controller.tracks, list) else []
        pictures = [t for t in tracks if t.get("type") == "video"]
        audio = getattr(media, "suffix", "").lower() in AUDIO_EXT or (
            bool(tracks) and all(t.get("albumart") for t in pictures))
        if not audio:
            return
        self.audio_view.show_tags(str(tags.get("title") or media.name),
                                  str(tags.get("artist") or ""), str(tags.get("album") or ""))
        self._set_audio_only(True)
        if pictures:  # the cover is decoded a moment after the file loads
            QTimer.singleShot(400, lambda: self._load_cover(media))

    def _load_cover(self, media) -> None:
        if self._shut_down or not self._audio_only or self.current_file != media \
                or self.controller is None:
            return
        try:
            frame = self.controller.cover()
            self.audio_view.set_cover(QImage(frame["data"], frame["w"], frame["h"],
                                             frame["stride"], QImage.Format.Format_RGB32).copy())
        except Exception:
            logging.debug("No cover picture", exc_info=True)

    def _set_audio_only(self, on: bool) -> None:
        self._audio_only = on
        self.audio_view.setVisible(on)
        if not on:
            self.audio_view.set_cover(None)
        self.stage.picture = None if on else self.video_surface  # clicks work anywhere
        self.stage.fitter.fit()

    def _on_file_ended(self) -> None:
        self._set_state("Ended")
        self.tracker.position = 0.0  # finished: next time start over
        self.tracker.flush()
        finished = self.current_file
        # Deferred so this signal finishes before another file is opened.
        QTimer.singleShot(0, lambda: self._advance(finished))

    def _advance(self, finished: Path | None) -> None:
        if not self._shut_down and self._state == "Ended" and finished == self.current_file:
            self._play_item(self.playlist.next(auto=True), ask=False)

    def _on_playback_error(self, message: str) -> None:
        self._set_state("Error", message)
        if self.current_file is not None:
            self._failed.add(self.current_file)
        item = self.playlist.next()
        if item is not None and item.path not in self._failed:
            self._play_item(item, ask=False)  # skip the bad file and keep playing
        else:
            QMessageBox.warning(self, "Playback error", message)

    def _on_position(self, position: float) -> None:
        if self.tracker.path == self.current_file and self._state in ("Playing", "Paused"):
            self.tracker.position = position
        if self._is_seeking or self.controller is None:
            return
        self.position_label.setText(format_time(position))
        duration = self.controller.duration
        progress = int(position / duration * 10000) if duration > 0 else 0
        with QSignalBlocker(self.seek_slider):
            self.seek_slider.setValue(max(0, min(10000, progress)))

    def _on_duration(self, duration: float) -> None:
        self.duration_label.setText(format_time(duration))
        item = self.playlist.current
        if duration > 0 and item and item.path == self.current_file and item.duration != duration \
                and not isinstance(item.path, URL):
            item.duration = duration
            self._redraw.start(200)

    def _on_paused(self, paused: bool) -> None:
        if self.controller is None or not self.controller.is_loaded:
            return
        if not paused:
            self._set_state("Playing")
        elif self._state == "Playing":
            self._set_state("Paused")

    def _on_muted(self, muted: bool) -> None:
        self._muted = muted
        self._glyph(self.mute_button, "muted" if muted else "volume")

    def _on_hwdec(self, hwdec: str) -> None:
        self.status_label.setToolTip(f"Hardware decoding: {hwdec}")

    # --- fullscreen and context menu ---
    def set_fullscreen(self, enabled: bool) -> None:
        self.drawer.set_open(not enabled and self.playlist_button.isChecked(), animate=False)
        self.video_surface.setProperty("fullscreen", enabled)
        self.video_surface.style().unpolish(self.video_surface)
        self.video_surface.style().polish(self.video_surface)
        self.setFocus()

    def _on_mouse_action(self, action: str) -> None:
        self.window().activateWindow()
        self.setFocus()
        self.overlay.poke()
        self.top_overlay.poke()
        if action in ("back", "forward"):
            if not self.navigate(action == "forward"):
                self.window().travel(action == "forward")
        elif action == "press":
            self._video_pressed()
        elif action == "click":
            self._video_clicked()
        elif action == "fullscreen":
            self._video_double_clicked()
        elif action == "context":
            self._show_context_menu()

    def _video_pressed(self) -> None:
        if self.mini:  # a click plays / pauses; only a drag moves the window
            self._drag_from, self._dragged = QCursor.pos(), False
            if self._drag_timer is None:
                self._drag_timer = QTimer(self)
                self._drag_timer.timeout.connect(self._check_drag)
            self._drag_timer.start(15)
            return
        if (self._hold or self._hold_timer.isActive() or self.current_file is None
                or self.controller is None or not self.controller.is_loaded):
            return
        x = self.stage.mapFromGlobal(QCursor.pos()).x()
        self._hold_side = "right" if x >= self.stage.width() / 2 else "left"
        self._hold_timer.start(400)  # shorter presses stay ordinary clicks

    def _start_hold(self) -> None:
        speed = float(self.preferences.get("hold_speed"))
        controller = self.controller
        if controller is None:
            return
        self._hold = (self._hold_side, controller.is_paused)
        if self._hold_side == "right":
            self.run("Fast forward", controller.set_speed, speed)
            self.run("Fast forward", controller.play)
            self.badge.show_at(f"▶▶ {speed:g}×", self.volume_slider,
                               self.video_surface.geometry())
        else:  # libmpv cannot play most files backwards, so step back repeatedly
            self.run("Rewind", controller.pause)
            self._rewind_timer.start(200)
            self.badge.show_at(f"◀◀ {speed:g}×", self.camera_button,
                               self.video_surface.geometry())

    def _rewind_step(self) -> None:
        controller = self.controller
        if controller is None:
            return
        step = float(self.preferences.get("hold_speed")) * self._rewind_timer.interval() / 1000
        self.run("Rewind", controller.seek, -step, True, True)

    def _end_hold(self) -> None:
        self._hold_timer.stop()
        if not self._hold:
            return
        (side, was_paused), self._hold = self._hold, None
        self._rewind_timer.stop()
        self.badge.hide()
        self._hold_ended = time.monotonic()
        if self.controller is None:
            return
        if side == "right":
            self.run("Speed", self.controller.set_speed,
                     float(self.speed_combo.currentText().rstrip("×")))
        self.run("Playback", self.controller.pause if was_paused else self.controller.play)
        self.status_label.setText("")

    _drag_timer = None
    _drag_from = None
    _dragged = False

    def _check_drag(self) -> None:
        moved = (QCursor.pos() - self._drag_from).manhattanLength()
        if moved < QApplication.startDragDistance():
            return
        self._drag_timer.stop()
        self._dragged = True
        handle = self.window().windowHandle()
        if handle is not None:
            handle.startSystemMove()

    def _video_clicked(self) -> None:
        self._hold_timer.stop()
        if self._drag_timer is not None:
            self._drag_timer.stop()
        if self.mini and self._dragged:
            return  # that was a move, not a click
        if self._hold:
            self._end_hold()
            return
        if time.monotonic() - self._hold_ended < 0.15:
            return  # the same release, reported a second time
        now = time.monotonic()
        if now - self._clicked_at < 0.12:
            return  # Qt and libmpv reporting the same release
        if (now - self._double_clicked_at) * 1000 <= QApplication.doubleClickInterval():
            return  # second release of a double click
        self._clicked_at = now
        self._click_timer.start(min(QApplication.doubleClickInterval(), 350))

    def _video_double_clicked(self) -> None:
        now = time.monotonic()
        if now - self._double_clicked_at < 0.15:
            return
        self._double_clicked_at = now
        if self._click_timer.isActive():
            self._click_timer.stop()
        elif (now - self._clicked_at) * 1000 <= QApplication.doubleClickInterval():
            self._click_play_pause()  # undo the pause made by the first click
        self.fullscreen_requested.emit()

    def _click_play_pause(self) -> None:
        if self.current_file:
            self.toggle_play()

    def _set_seek_step(self, seconds: int) -> None:
        self._seek_step = seconds
        self._glyph(self.back_button, f"back:{seconds}")
        self._glyph(self.forward_button, f"forward:{seconds}")

    def fill_speed_menu(self, menu: QMenu) -> None:
        menu.clear()
        for index, value in enumerate(SPEEDS):
            action = menu.addAction(f"{value}×")
            action.setCheckable(True)
            action.setChecked(index == self.speed_combo.currentIndex())
            action.triggered.connect(lambda _=False, i=index: self.speed_combo.setCurrentIndex(i))

    def video_action(self, method: str, *args) -> None:
        """Apply a picture adjustment from the Video menu."""
        if self._need_media():
            self.run("Video", getattr(self.video, method), *args)

    def _build_context_menu(self) -> QMenu:
        menu = QMenu(self)

        def add(target, text, slot, checked=None):
            action = target.addAction(text)
            if checked is not None:
                action.setCheckable(True)
                action.setChecked(checked)
            action.triggered.connect(lambda _=False: slot())

        add(menu, "Play / Pause", self.toggle_play)
        add(menu, "Stop", self.stop)
        add(menu, "Previous", self.play_previous)
        add(menu, "Next", self.play_next)
        seek = menu.addMenu("Seek")
        add(seek, "Back", lambda: self._seek_relative(-self._seek_step))
        add(seek, "Forward", lambda: self._seek_relative(self._seek_step))
        seek.addSeparator()
        for step in SEEK_STEPS:
            add(seek, f"Step {step}s", lambda s=step: self._set_seek_step(s), step == self._seek_step)
        speed = menu.addMenu("Speed")
        for index, value in enumerate(SPEEDS):
            add(speed, f"{value}×", lambda i=index: self.speed_combo.setCurrentIndex(i),
                index == self.speed_combo.currentIndex())
        menu.addMenu(self.audio_menu).setEnabled(self.audio_button.isEnabled())
        menu.addMenu(self.subtitle_menu).setEnabled(self.subtitle_button.isEnabled())
        menu.addSeparator()
        video = menu.addMenu("Video")
        add(video, "Screenshot", self.take_screenshot)
        add(video, "Next frame", self.step_frame)
        add(video, "Previous frame", lambda: self.step_frame(True))
        add(video, "Set loop A", lambda: self.mark_loop(0))
        add(video, "Set loop B", lambda: self.mark_loop(1))
        add(video, "Clear loop", self.clear_loop)
        add(menu, "Settings…", self.show_settings)
        add(menu, "Add bookmark…", self.add_bookmark)
        add(menu, "Favorite", self.toggle_favorite,
            bool(self.current_file and self.library.is_favorite(self.current_file)))
        add(menu, "Library…", self.show_library)
        add(menu, "Preferences…", self.show_preferences)
        add(menu, "Fullscreen", self.fullscreen_requested.emit, self.window().isFullScreen())
        add(menu, "Open media…", self.open_media_dialog)
        add(menu, "Open network stream…", self.open_network_stream)
        add(menu, "Mini player", self.mini_requested.emit, self.mini)
        add(menu, "Playback statistics", self.toggle_statistics)
        add(menu, "Stream information…", self.show_stream_info)
        add(menu, "Show playlist", self.playlist_button.toggle, self.playlist_button.isChecked())
        add(menu, "Home", self.home_requested.emit)
        return menu

    def _show_context_menu(self) -> None:
        menu = self._build_context_menu()
        menu.exec(QCursor.pos())
        menu.deleteLater()

    def _install_shortcuts(self) -> None:
        for shortcut in self._shortcuts:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self._shortcuts = []
        volume = self.volume_slider
        actions = {
            "play": self.toggle_play,
            "back": lambda: self._seek_relative(-self._seek_step),
            "forward": lambda: self._seek_relative(self._seek_step),
            "volume_up": lambda: volume.setValue(volume.value() + 5),
            "volume_down": lambda: volume.setValue(volume.value() - 5),
            "mute": self.toggle_mute,
            "fullscreen": self.fullscreen_requested.emit,
            "exit_fullscreen": self.exit_fullscreen_requested.emit,
            "next": self.play_next, "previous": self.play_previous,
            "settings": self.show_settings, "screenshot": self.take_screenshot,
            "frame_next": self.step_frame, "frame_previous": lambda: self.step_frame(True),
            "loop_a": lambda: self.mark_loop(0), "loop_b": lambda: self.mark_loop(1),
            "loop_clear": self.clear_loop,
            "subtitle_earlier": lambda: self.shift_subtitles(-0.1),
            "subtitle_later": lambda: self.shift_subtitles(0.1),
            "bookmark": self.add_bookmark, "favorite": self.toggle_favorite,
            "library": self.show_library,
        }
        for action in SHORTCUTS:
            key = self.preferences.shortcut(action)
            if not key:
                continue
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(actions[action])
            self._shortcuts.append(shortcut)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = dropped_paths(event)
        if paths:
            self.open_paths(paths)
            event.acceptProposedAction()
        else:
            event.ignore()

    def deactivate(self) -> None:
        """Pause when navigating away; preserve media and its current position."""
        self._end_hold()
        if self.controller is not None and self.current_file is not None:
            try:
                self.controller.pause()
            except Exception:
                pass

    def _save_player_data(self) -> None:
        """Write settings and per-video choices, only when they have changed."""
        self._remember_audio_delay()
        settings = {"subtitles": self.subtitles.state, "audio": self.audio.state,
                    "video": self.video.state}
        tracks = self.subtitles.dump()
        snapshot = json.dumps([settings, tracks], sort_keys=True)
        if snapshot == self._saved_data:
            return
        try:
            save_settings(self._settings_file, settings)
            save_settings(self._state_file.with_name("track_memory.json"), tracks)
            self._saved_data = snapshot
        except OSError:
            logging.warning("Could not write player data", exc_info=True)

    def shutdown(self) -> None:
        self._shut_down = True
        self._save_timer.stop()
        self._remember_audio_delay()
        self.badge.hide()
        self.toast.hide()
        self.panel.shutdown()
        self._watch_timer.stop()
        self._redraw.stop()
        self.tracker.end()
        self.library.close()
        self.preferences.set("playlist_visible", self.playlist_button.isChecked())
        self.preferences.sync()
        self._save_player_data()
        if self._settings is not None:
            self._settings.close()
        if self._probe is not None:
            self._probe.blockSignals(True)
            self._probe.kill()
            self._probe.waitForFinished(1000)
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            self.playlist.save(self._state_file)
        except OSError:
            logging.warning("Could not read or write player data", exc_info=True)
        if self.controller is not None:
            self.controller.close()
            self.controller = None

    def _show_error(self, title: str, error: Exception) -> None:
        QMessageBox.warning(self, title, str(error))
