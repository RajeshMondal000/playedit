"""Native video editor: libmpv preview, cut timeline and FFmpeg export."""
from __future__ import annotations

import json
import logging
import time
from bisect import bisect
from copy import copy
from datetime import datetime
from html import escape
from pathlib import Path

from PySide6.QtCore import QProcess, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QListWidgetItem, QScrollArea, QSlider,
    QLabel, QListWidget, QMenu, QScrollBar, QMessageBox, QProgressBar, QPushButton, QSpinBox, QVBoxLayout,
    QSplitter, QTabBar, QTabWidget, QWidget)

from desktop_app.widgets.window_frame import WindowButtons
from desktop_app.player.mpv_controller import LibMPVController, PlaybackError
from desktop_app.runtime import data_dir
from desktop_app.services.recent import add_editor_recent
from desktop_app.widgets.option_group import OptionGroup
from desktop_app.services.projects import load_slots, pick_slot, save_slot
from desktop_app.widgets.project_dialog import ProjectDialog
from desktop_app.widgets.resources import ResourcePanel
from desktop_app.services.ingest import MediaIngestion
from desktop_app.services.export import (UNSUPPORTED, MediaInfo, Settings, build_command,
                                         estimate_mb, kept_segments)
from desktop_app.pages.player_page import SeekSlider, VideoSurface
from desktop_app.widgets.overlay import ControlsOverlay, icon
from desktop_app.widgets.timeline import GAP, Timeline

VIDEO_FILTER = "Video files (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.wmv *.flv *.ts);;All files (*.*)"
RIGHT_PANEL_MIN_WIDTH = 400


class FullWidthTabBar(QTabBar):
    """Keep readable tab widths, then spread any remaining width evenly."""

    def tabSizeHint(self, index: int) -> QSize:  # noqa: N802
        hint = super().tabSizeHint(index)
        parent = self.parentWidget()
        count = self.count()
        if parent is None or count == 0:
            return hint
        natural_width = sum(QTabBar.tabSizeHint(self, i).width() for i in range(count))
        extra = max(0, parent.width() - natural_width)
        width, remainder = divmod(extra, count)
        return QSize(hint.width() + width + (1 if index < remainder else 0), hint.height())


class SettingsTabs(QTabWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setTabBar(FullWidthTabBar(self))


def clock(seconds: float) -> str:
    minutes, rest = divmod(seconds, 60)
    hours, minutes = divmod(int(minutes), 60)
    return f"{hours:02}:{minutes:02}:{rest:06.3f}"


STYLE = """
QWidget { background:transparent; color:#e7edf5; font-family:"Segoe UI"; font-size:10pt; }
QLabel { background:transparent; }
QFrame#card { background:rgba(18,29,46,220); border:0; border-radius:14px; }
QFrame#card QLabel { background:transparent; border:0; }
QFrame#section { background:transparent; border:0; }
QPushButton#blue { background:qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #f07816, stop:1 #ff8a24); color:#ffffff; border:1px solid #ff8a24; border-radius:9px; padding:9px 14px; font-weight:700; }
QPushButton#blue:hover { background:#ff922f; }
QPushButton#blue:disabled, QPushButton#plain:disabled { background:#1a2333; color:#66758a; border:1px solid #2b374a; }
QPushButton#plain { background:#202c3e; color:#e7edf5; border:1px solid #39485e; border-radius:9px; padding:7px 12px; }
QPushButton#plain:hover { background:#2b3a50; border-color:#53647d; }
QSpinBox, QListWidget, QComboBox { background:#19263a; color:#e7edf5; border:1px solid #35445b; border-radius:8px; padding:6px 9px; }
QSlider::groove:horizontal { height:6px; background:#2b394e; border-radius:3px; }
QSlider::handle:horizontal { width:14px; margin:-4px 0; border-radius:7px; background:#11b88c; border:1px solid #52d7b3; }
QSlider::sub-page:horizontal { background:#0eb88a; border-radius:3px; }
QScrollArea { border:0; background:transparent; }
QTabWidget::pane { background:transparent; border:0; }
QTabBar::tab { background:transparent; color:#9daabd; padding:12px 10px; border:0; border-bottom:3px solid transparent; }
QTabBar::tab:selected { color:#ff8122; border-bottom:3px solid #ff8122; font-weight:700; }
QTabBar::tab:hover:!selected { color:#e7edf5; background:#19263a; }
QFrame#switch { background:#182438; border:1px solid #34445b; border-radius:22px; }
QFrame#switch QPushButton { border:0; border-radius:17px; padding:8px 18px; font-weight:700; }
QPushButton#green { background:#0caf86; color:#ffffff; }
QPushButton#ghost { background:transparent; color:#aeb9c9; }
QPushButton::menu-indicator { width:0; }
QSplitter::handle:horizontal { background:#26344a; margin:0 3px; }
QPushButton::menu-indicator { image:none; }
QDialog { background:#0f1726; }
QComboBox QAbstractItemView { background:#19263a; color:#e7edf5; selection-background-color:#f07816; }
QPushButton#option { background:#202c3e; color:#dce5ef; border:1px solid #39485e; border-radius:8px; padding:8px 10px; }
QPushButton#option:checked { background:qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #f07816, stop:1 #ff8a24); border:1px solid #ff8a24; color:#ffffff; }
QScrollBar:vertical, QScrollBar:horizontal { background:#111b2b; border:0; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal { background:#34445b; border-radius:4px; min-height:24px; min-width:24px; }
"""

LIGHT_STYLE = """
QWidget { background:transparent; color:#1d2938; font-family:"Segoe UI"; font-size:10pt; }
QLabel { background:transparent; }
QFrame#card { background:rgba(255,255,255,175); border:0; border-radius:14px; }
QFrame#card QLabel, QFrame#section QLabel { background:transparent; border:0; }
QFrame#section { background:transparent; border:0; }
QPushButton#blue { background:#f47716; color:#ffffff; border:0; border-radius:9px; padding:9px 14px; font-weight:700; }
QPushButton#blue:hover { background:#ff8924; }
QPushButton#blue:disabled, QPushButton#plain:disabled { background:#e8edf3; color:#98a4b3; border:1px solid #d7dfe8; }
QPushButton#plain { background:#ffffff; color:#263548; border:1px solid #d7dfe8; border-radius:9px; padding:7px 12px; }
QPushButton#plain:hover { background:#edf2f7; border-color:#bcc8d6; }
QSpinBox, QListWidget, QComboBox { background:#ffffff; color:#1d2938; border:1px solid #d7dfe8; border-radius:8px; padding:6px 9px; }
QSlider::groove:horizontal { height:6px; background:#d5dde7; border-radius:3px; }
QSlider::handle:horizontal { width:14px; margin:-4px 0; border-radius:7px; background:#0caf86; border:1px solid #079b77; }
QSlider::sub-page:horizontal { background:#0caf86; border-radius:3px; }
QScrollArea { border:0; background:transparent; }
QTabWidget::pane { background:transparent; border:0; }
QTabBar::tab { background:transparent; color:#637184; padding:12px 10px; border:0; border-bottom:3px solid transparent; }
QTabBar::tab:selected { color:#e96c10; border-bottom:3px solid #f47716; font-weight:700; }
QTabBar::tab:hover:!selected { color:#263548; background:#e8edf3; }
QFrame#switch { background:#e5ebf2; border:1px solid #d2dbe6; border-radius:22px; }
QFrame#switch QPushButton { border:0; border-radius:17px; padding:8px 18px; font-weight:700; }
QPushButton#green { background:#0caf86; color:#ffffff; }
QPushButton#ghost { background:transparent; color:#59687b; }
QPushButton::menu-indicator { width:0; image:none; }
QSplitter::handle:horizontal { background:#dce3eb; margin:0 4px; }
QDialog { background:#f2f5f8; }
QComboBox QAbstractItemView { background:#ffffff; color:#1d2938; selection-background-color:#f47716; selection-color:#ffffff; }
QPushButton#option { background:#ffffff; color:#263548; border:1px solid #d7dfe8; border-radius:8px; padding:8px 10px; }
QPushButton#option:checked { background:#f47716; border:1px solid #f47716; color:#ffffff; }
QScrollBar:vertical, QScrollBar:horizontal { background:#f2f5f8; border:0; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal { background:#c5d0dd; border-radius:4px; min-height:24px; min-width:24px; }
"""


class Clip:
    def __init__(self, info: MediaInfo) -> None:
        self.info, self.mode = info, "keep"
        self.markers, self.selected = [], [False]  # one flag per section
        self.undo: list[tuple[list[float], list[bool]]] = []
        self.redo: list[tuple[list[float], list[bool]]] = []
        self.preset: tuple[list[int], int] | None = None

    @property
    def ranges(self):
        bounds = [0.0, *self.markers, self.info.duration]
        return [(bounds[i], bounds[i + 1]) for i, chosen in enumerate(self.selected) if chosen]

    def state(self):
        return list(self.markers), list(self.selected)

    def restore(self, state) -> None:
        self.markers[:], self.selected[:] = state

    def segments(self):
        return kept_segments(self.info.duration, self.ranges, self.mode)


class EditorPage(QWidget):
    home_requested = Signal()
    player_requested = Signal()
    theme_requested = Signal()
    open_in_player = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.clips: list[Clip] = []
        self.clip: Clip | None = None
        self.controller: LibMPVController | None = None
        self._engine_failed = False
        self._jobs: list = []
        self._process: QProcess | None = None
        self._applying = False

        self.setStyleSheet(STYLE)

        def button(text, slot, row, name="blue"):
            widget = QPushButton(text)
            widget.setObjectName(name)
            widget.clicked.connect(lambda *_: slot())
            row.addWidget(widget)
            return widget

        def card(title, column):
            box = QFrame()
            box.setObjectName("section")
            layout = QVBoxLayout(box)
            if title:
                layout.addWidget(QLabel(f"<b>{title}</b>"))
            column.addWidget(box)
            return layout

        def combo(label, items, layout, columns=3):
            widget = OptionGroup(columns)
            for text, value in items:
                widget.addItem(text, value)
            if label:
                widget.label = QLabel(label)
                layout.addWidget(widget.label)
            layout.addWidget(widget)
            return widget

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 0, 8, 8)  # start right under the header, like the player
        self.ingest = MediaIngestion(self)
        self._after_load, self._load_errors = [], []
        self.ingest.loaded.connect(self.media_loaded)
        self.ingest.failed.connect(lambda p, e: self._load_errors.append(f"{p.name}: {e}"))
        self.ingest.progress.connect(self.media_progress)
        self.ingest.idle.connect(self.media_idle)
        self.loading_row = QWidget()
        row = QHBoxLayout(self.loading_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.loading = QLabel()
        row.addWidget(self.loading, 1)
        button("Cancel loading", self.cancel_loading, row, "plain")
        self.loading_row.hide()
        columns = QSplitter(Qt.Orientation.Horizontal)
        columns.setChildrenCollapsible(False)
        columns.setHandleWidth(8)
        self.columns = columns
        root.addWidget(columns, 1)

        # Left pane: metrics, preview with overlay controls, cutting
        left_pane = QWidget()
        left = QVBoxLayout(left_pane)
        left.setContentsMargins(0, 0, 0, 0)
        columns.addWidget(left_pane)
        # Placed in the window's single header line by MainWindow.
        self.add_button = QPushButton("＋  Add Video")
        self.add_button.clicked.connect(lambda *_: self.add_dialog())
        self.project_button = QPushButton("Projects ▾")
        projects = QMenu(self.project_button)
        projects.addAction("📂  Load").triggered.connect(lambda _=False: self.show_projects(False))
        save_action = projects.addAction("💾  Save")
        save_action.triggered.connect(lambda _=False: self.show_projects(True))
        projects.aboutToShow.connect(lambda: save_action.setEnabled(bool(self.clips)))
        self.project_button.setMenu(projects)
        self.info_button = QPushButton("Info")
        left.addWidget(self.loading_row)
        self._slot: int | None = None
        self.project_file = data_dir() / "projects.json"
        self._saved_state = None  # what the open project's slot already holds
        self._autosave = QTimer(self)
        self._autosave.timeout.connect(self.autosave)
        self._autosave.start(3000)
        self.surface = VideoSurface()
        self.surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.surface.setStyleSheet("background: black;")
        self.surface.setMinimumSize(420, 260)
        self.surface.clicked.connect(self.video_clicked)
        left.addWidget(self.surface, 1)
        self._clicked_at = 0.0
        self.build_overlay()
        box = card("", left)
        cut_card = box.parentWidget()
        assert isinstance(cut_card, QFrame)
        cut_card.setObjectName("card")
        self.cut_card = cut_card
        self._narrow, self._short_labels = False, []
        tools = QHBoxLayout()
        box.addLayout(tools)
        # Row 2: result preview on the left half, right half kept free for future tools.
        lower, controls = QHBoxLayout(), QHBoxLayout()
        lower.addLayout(controls, 1)
        lower.addStretch(1)

        def tool(text, slot, tip):
            widget = button(text, slot, tools, "plain")
            widget.setToolTip(tip)
            short = {"＋ Marker": "＋M", "－ Marker": "－M", "‹ Frame": "‹F", "Frame ›": "F›"}.get(text)
            if short:
                self._short_labels.append((widget, text, short))
            return widget

        tool("＋ Marker", self.add_range, "Add marker at the playhead (A)")
        tool("－ Marker", self.delete_range, "Remove the nearest marker (Delete)")
        tool("|◀", lambda: self.jump(False), "Previous marker (Up)")
        tool("▶|", lambda: self.jump(True), "Next marker (Down)")
        tool("‹ Frame", lambda: self.step_frame(True), "Previous frame (,)")
        tool("Frame ›", lambda: self.step_frame(False), "Next frame (.)")
        tool("↩", lambda: self.step(False), "Undo (Ctrl+Z)")
        tool("↪", lambda: self.step(True), "Redo (Ctrl+Y)")
        self.mode = combo("", [("■  Keep Selected", "keep"), ("✂  Cut Selected", "cut")], tools, 2)
        self.mode.activated.connect(self.change_mode)
        tool("－", lambda: self.timeline.zoom(2), "Zoom out timeline (-)")
        tool("＋", lambda: self.timeline.zoom(0.5), "Zoom in timeline (+)")
        tool("Fit", lambda: self.timeline.fit(), "Show the whole video (0)")
        more = QPushButton("More ▾")
        more.setObjectName("plain")
        menu = QMenu(more)
        for text, slot in (("Select all sections", lambda: self.select_sections(lambda _: True)),
                           ("Unselect all sections", lambda: self.select_sections(lambda _: False)),
                           ("Invert selection", lambda: self.select_sections(lambda on: not on)),
                           ("Remove all markers", self.clear_markers),
                           ("Save current frame as image…\tS", self.save_frame),
                           ("Keyboard and mouse help", self.show_help)):
            menu.addAction(text).triggered.connect(lambda _=False, run=slot: run())
        more.setMenu(menu)
        tools.addWidget(more)
        box.addLayout(lower)

        self.result_button = button("▶  Preview Result", self.play_result, controls, "plain")
        self.result = SeekSlider(Qt.Orientation.Horizontal)
        self.result.setRange(0, 1000)
        for signal in (self.result.sliderMoved, self.result.sliderReleased):
            signal.connect(lambda *_: self.seek_result(self.result.value()))
        controls.addWidget(self.result, 1)
        self.result_label = QLabel("00:00:00 / 00:00:00")
        controls.addWidget(self.result_label)
        self.preview = QCheckBox()  # on while playing the final result
        self.preview.toggled.connect(lambda *_: self.sync_result_button())
        self.timeline = Timeline()
        self.timeline.seek.connect(self.seek)
        self.timeline.marker_requested.connect(self.add_range)
        self.timeline.edit_started.connect(self.snapshot)
        self.timeline.edited.connect(self.refresh)
        box.addWidget(self.timeline)
        self.scrollbar = QScrollBar(Qt.Orientation.Horizontal)
        self.scrollbar.valueChanged.connect(lambda v: self.timeline.set_view(v / 1000))
        self.timeline.view_changed.connect(self.sync_scrollbar)
        box.addWidget(self.scrollbar)
        self.scrollbar.hide()

        # Right pane: settings tabs with the process button underneath
        right_pane = QFrame()
        right_pane.setObjectName("card")
        right = QVBoxLayout(right_pane)
        right.setContentsMargins(4, 4, 4, 8)
        columns.addWidget(right_pane)
        self.right_pane = right_pane
        columns.handle(1).setEnabled(False)  # width follows the window, not the mouse
        columns.setStretchFactor(0, 3)
        columns.setStretchFactor(1, 1)
        tabs = SettingsTabs()
        self.tabs = tabs
        tabs.tabBar().setExpanding(False)
        tabs.tabBar().setDrawBase(False)  # no stray white line above the tabs
        right.addWidget(tabs, 1)

        def page(title):
            content = QWidget()
            layout = QVBoxLayout(content)
            layout.setContentsMargins(6, 6, 6, 6)
            layout.setSpacing(8)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(content)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            tabs.addTab(scroll, title)
            return layout

        mode_tab, video_tab, audio_tab, compression_tab, merge_tab = map(
            page, ("Mode", "Video", "Audio", "Compression", "Merge"))
        tabs.addTab(ResourcePanel(), "Usage")
        tabs.tabBar().ensurePolished()
        right_pane.setFixedWidth(RIGHT_PANEL_MIN_WIDTH)

        self.list = QListWidget()
        self.list.setIconSize(QSize(96, 54))
        self.list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.list.currentRowChanged.connect(self.select)
        self.list.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, self.reordered))
        button("＋ Add videos", self.add_dialog, merge_tab)
        merge_tab.addWidget(self.list, 1)
        hint = QLabel("Two or more videos are merged in this order. Drag to reorder.")
        hint.setWordWrap(True)
        merge_tab.addWidget(hint)
        button("✕ Remove selected", self.remove_clip, merge_tab, "plain")
        self.details = QLabel("No video selected")
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.TextFormat.RichText)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.info_dialog = QDialog(self)
        self.info_dialog.setWindowTitle("Video information")
        self.info_dialog.setMinimumSize(520, 460)
        info_layout = QVBoxLayout(self.info_dialog)
        info_layout.setContentsMargins(20, 18, 20, 18)
        info_title = QLabel("Video information")
        info_title.setStyleSheet("font-size:16pt; font-weight:700;")
        info_layout.addWidget(info_title)
        info_scroll = QScrollArea()
        info_scroll.setWidgetResizable(True)
        info_scroll.setWidget(self.details)
        info_layout.addWidget(info_scroll, 1)
        info_close = QPushButton("Close")
        info_close.setObjectName("plain")
        info_close.clicked.connect(self.info_dialog.close)
        info_layout.addWidget(info_close, 0, Qt.AlignmentFlag.AlignRight)
        self.info_button.clicked.connect(self.show_info)
        self.job_mode = combo("Mode:", [("Single / Merge", "single"), ("Batch processing", "batch")], mode_tab, 1)
        upload = card("Upload Video", mode_tab)
        button("Choose Files", self.add_dialog, upload, "plain")
        self.info_label = QLabel("No file chosen")
        self.info_label.setWordWrap(True)
        upload.addWidget(self.info_label)
        self.preset = combo("Batch preset:", [("Single preset (all videos)", "single"),
                                              ("Custom per video", "custom")], upload, 1)
        self.split = QCheckBox("Save kept sections as separate files")
        mode_tab.addWidget(self.split)
        box = card("", video_tab)
        self.video_codec = combo("Video codec:", [
            ("H.264 (AVC)", "libx264"), ("H.265 (HEVC)", "libx265"), ("VP8", "libvpx"),
            ("VP9", "libvpx-vp9"), ("AV1", "libaom-av1"), ("ProRes", "prores_ks"),
            ("DNxHD / DNxHR", "dnxhd")], box)
        self.container = combo("Container:", [(x.upper() if x != "webm" else "WebM", x)
                                              for x in ("mp4", "mov", "webm", "mkv")], box, 4)
        box = card("", audio_tab)
        self.audio_codec = combo("Audio codec:", [
            ("AAC", "aac"), ("MP3", "libmp3lame"), ("Opus", "libopus"),
            ("Vorbis", "libvorbis"), ("FLAC (lossless)", "flac")], box)
        self.audio_kbps = combo("Audio bitrate:", [("Original (source)", 0)] + [
            (f"{n} kbps", n) for n in (32, 64, 96, 128, 160, 192, 256, 320)], box, 3)
        box = card("", compression_tab)
        self.compress = combo("Mode:", [
            ("Copy (no re-encode)", "copy"), ("Quality % (higher is better)", "quality"),
            ("Target File Size (MB)", "size"), ("Advanced: CRF", "crf")], box, 1)
        self.compress.setCurrentIndex(1)
        self.resolution = combo("Resolution:", [("Original", 0)] + [
            (f"{w}x{h} ({h}p)", h) for w, h in
            ((1920, 1080), (1280, 720), (854, 480), (640, 360), (426, 240))], box, 2)
        self.value_label = QLabel()
        box.addWidget(self.value_label)
        self.value = QSpinBox()
        self.value.setRange(0, 100000)
        self.value.setValue(75)
        box.addWidget(self.value)
        self.compress.currentIndexChanged.connect(lambda *_: self.value.setValue(
            {"quality": 75, "size": 100, "crf": 23}.get(self.compress.currentData(), 0)))
        self.compress.currentIndexChanged.connect(lambda *_: self.clip and self.refresh())
        self.value.valueChanged.connect(lambda *_: self.clip and self.refresh())
        for widget in (self.video_codec, self.resolution):
            widget.currentIndexChanged.connect(lambda *_: self.clip and self.refresh())
        for layout in (mode_tab, video_tab, audio_tab, compression_tab):
            layout.addStretch(1)
        self.export_buttons = [button("Process Video", self.process, right)]
        self.progress = QProgressBar()
        right.addWidget(self.progress)
        self.cancel_button = button("Cancel", self.cancel, right, "plain")
        self.cancel_button.setEnabled(False)
        self.job_mode.currentIndexChanged.connect(lambda *_: self.arrange())
        for widget in (self.compress, self.video_codec, self.container, self.audio_codec):
            widget.currentIndexChanged.connect(lambda *_: self.sync_options())
        self.arrange()

        for kind in (QPushButton, QSlider):  # keys always reach the shortcuts
            for widget in self.findChildren(kind):
                widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for keys, slot in (
                ("Space", self.toggle_play), ("A|M", self.add_range), ("Delete", self.delete_range),
                ("Ctrl+Z", lambda: self.step(False)), ("Ctrl+Y|Ctrl+Shift+Z", lambda: self.step(True)),
                ("Left", lambda: self.nudge(-1)), ("Right", lambda: self.nudge(1)),
                ("Shift+Left", lambda: self.nudge(-10)), ("Shift+Right", lambda: self.nudge(10)),
                (",", lambda: self.step_frame(True)), (".", lambda: self.step_frame(False)),
                ("Up", lambda: self.jump(False)), ("Down", lambda: self.jump(True)),
                ("+|=", lambda: self.timeline.zoom(0.5)), ("-", lambda: self.timeline.zoom(2)),
                ("0", lambda: self.timeline.fit()), ("S", self.save_frame), ("Ctrl+S", self.quick_save)):
            for key in keys.split("|"):
                shortcut = QShortcut(QKeySequence(key), self)
                shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                shortcut.activated.connect(slot)

    # --- called by the main window ---
    def apply_theme(self, theme: str) -> None:
        light = theme == "light"
        card, line = (("rgba(255,255,255,125)", "rgba(30,80,65,45)") if light else
                      ("rgba(10,18,30,110)", "rgba(255,255,255,30)"))
        self.setStyleSheet((LIGHT_STYLE if light else STYLE)
                           + f"QFrame#card {{ background:{card}; border:1px solid {line}; }}"
                           "QTabBar::tab { padding:10px 6px; font-size:9pt; }"
                           "QSplitter::handle:horizontal { background:transparent; }")
        self.update()

    def show_info(self) -> None:
        self.info_dialog.show()
        self.info_dialog.raise_()
        self.info_dialog.activateWindow()

    def resizeEvent(self, event) -> None:  # noqa: N802
        """Scale the settings panel; shorten cut labels when the row is too narrow."""
        super().resizeEvent(event)
        self.right_pane.setFixedWidth(max(RIGHT_PANEL_MIN_WIDTH, round(self.width() * 0.26)))
        narrow = self.width() < 1450
        if narrow == self._narrow:
            return
        self._narrow = narrow
        for widget, full, short in self._short_labels:
            widget.setText(short if narrow else full)
        self.mode.setItemText(0, "■" if narrow else "■  Keep Selected")
        self.mode.setItemText(1, "✂" if narrow else "✂  Cut Selected")
        self.cut_card.setStyleSheet("QPushButton { padding-left:6px; padding-right:6px; }" if narrow else "")
        self.sync_result_button()

    def activate(self) -> None:
        self.setFocus()

    def load_file(self, path) -> None:
        self.add_files([path])

    @property
    def is_exporting(self) -> bool:
        return self._process is not None

    def shutdown(self) -> None:
        self.autosave()
        self._autosave.stop()
        self.cancel()
        self.ingest.shutdown()
        if self.controller is not None:
            self.controller.close()
            self.controller = None

    def hideEvent(self, event) -> None:  # noqa: N802
        if self.controller is not None and self.clip:
            self.controller.pause()
        super().hideEvent(event)

    # --- projects ---
    def show_projects(self, saving: bool) -> None:
        self.autosave()
        dialog = ProjectDialog(self, saving)
        if dialog.exec() and dialog.chosen is not None:
            (self.save_project if saving else self.load_project)(dialog.chosen)
        dialog.deleteLater()

    def project_state(self, data: dict) -> str:
        return json.dumps({k: v for k, v in data.items() if k not in ("saved", "stamp", "auto")})

    def autosave(self, keep: int | None = None) -> None:
        """Store unsaved changes; ``keep`` is a slot that must not be replaced."""
        if not self.clips or self._applying or self._after_load:  # _after_load: restoring
            return  # nothing to save, or a project is only partly loaded
        data = self.project_data()
        state = self.project_state(data)
        if state == self._saved_state:
            return
        slots = load_slots(self.project_file)
        slot = self._slot if self._slot is not None else pick_slot(slots, keep)
        saved = slots[slot]
        data["auto"] = self._slot is None or (saved is not None and bool(saved.get("auto")))
        try:
            save_slot(self.project_file, slot, data)
        except OSError:
            return  # try again on the next tick
        self._slot, self._saved_state = slot, state
        self.project_button.setText(f"Project {slot + 1} ▾")

    def quick_save(self) -> None:
        """Ctrl+S: the open project, otherwise a free (or the oldest) slot."""
        if self.clips:
            self.save_project(self._slot if self._slot is not None
                              else pick_slot(load_slots(self.project_file)))

    def project_data(self) -> dict:
        self.store_preset()
        first = Path(self.clips[0].info.path).stem
        more = f" +{len(self.clips) - 1}" if len(self.clips) > 1 else ""
        return {
            "name": first[:40] + more, "saved": datetime.now().strftime("%d %b %H:%M"), "stamp": time.time(),
            "current": self.clips.index(self.clip) if self.clip in self.clips else 0,
            "job_mode": self.job_mode.currentData(), "preset_mode": self.preset.currentData(),
            "settings": [w.currentData() for w in self.widgets()], "value": self.value.value(),
            "split": self.split.isChecked(),
            "clips": [{"path": str(c.info.path), "mode": c.mode, "markers": c.markers,
                       "selected": c.selected, "preset": c.preset} for c in self.clips]}

    def save_project(self, slot: int) -> None:
        if not self.clips:
            return
        slots = load_slots(self.project_file)
        old, previous = slots[slot], self._slot
        if old and slot != self._slot and QMessageBox.question(
                self, "Replace project", f"Replace \"{old.get('name')}\"?") \
                != QMessageBox.StandardButton.Yes:
            return
        data = self.project_data()
        data["auto"] = False
        try:
            save_slot(self.project_file, slot, data)
            # Saving elsewhere: drop the automatic copy so it is not listed twice.
            previous_project = slots[previous] if previous is not None else None
            if previous is not None and previous != slot and previous_project is not None \
                    and previous_project.get("auto"):
                save_slot(self.project_file, previous, None)
        except OSError as exc:
            QMessageBox.warning(self, "Could not save project", str(exc))
            return
        self._slot, self._saved_state = slot, self.project_state(data)
        self.project_button.setText(f"Project {slot + 1} ✓ ▾")

    def delete_project(self, slot: int) -> None:
        if QMessageBox.question(self, "Delete project", f"Delete project {slot + 1}?") \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            save_slot(self.project_file, slot, None)
        except OSError as exc:
            QMessageBox.warning(self, "Could not delete project", str(exc))
            return
        if slot == self._slot:
            self._slot = None
            self.project_button.setText("Projects ▾")
            if self.clips:  # do not bring it straight back; save again after the next change
                self._saved_state = self.project_state(self.project_data())

    def load_project(self, slot: int) -> None:
        project = load_slots(self.project_file)[slot]
        if not project or self._process is not None:
            return
        self.autosave(keep=slot)  # the clips being replaced stay recoverable
        self.cancel_loading()
        self._slot = None
        self.clip = None
        self.clips.clear()
        self.list.clear()
        self.arrange()
        saved = {c["path"]: c for c in project["clips"]}
        missing = [p for p in saved if not Path(p).is_file()]
        self.add_files([p for p in saved if p not in missing],
                       lambda: self.apply_project(slot, project, saved, missing))

    def apply_project(self, slot, project, saved, missing) -> None:
        for clip in self.clips:
            data = saved.get(str(clip.info.path), {})
            markers = [t for t in data.get("markers", []) if 0 < t < clip.info.duration]
            flags = data.get("selected", [])[:len(markers) + 1]
            clip.markers[:] = markers
            clip.selected[:] = flags + [False] * (len(markers) + 1 - len(flags))
            clip.mode = data.get("mode", "cut")
            clip.preset = data.get("preset")
        self._applying = True
        for combo, value in ((self.job_mode, project.get("job_mode")),
                             (self.preset, project.get("preset_mode")),
                             *zip(self.widgets(), project.get("settings", []))):
            index = combo.findData(value)
            if index >= 0:
                combo.setCurrentIndex(index)
        self.value.setValue(project.get("value", self.value.value()))
        self.split.setChecked(bool(project.get("split")))
        self._applying = False
        self.sync_options()
        if self.clips:
            self.clip = None
            self.list.setCurrentRow(-1)
            self.list.setCurrentRow(min(project.get("current", 0), len(self.clips) - 1))
        self._slot = slot
        self.project_button.setText(f"Project {slot + 1} ▾")
        loaded = {str(c.info.path) for c in self.clips}
        missing = [p for p in saved if p not in loaded]  # also files that failed to open
        if missing:
            self._slot = None  # do not silently overwrite the project with fewer clips
            self.project_button.setText("Projects ▾")
        if self.clips:
            self._saved_state = self.project_state(self.project_data())
        if missing:
            QMessageBox.warning(self, "Files not restored", "\n".join(missing))

    # --- clips ---
    def add_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add videos", "", VIDEO_FILTER)
        self.add_files(paths)

    def add_files(self, paths, done=None) -> None:
        """Queue videos for background loading; `done` runs when all are in."""
        if done:
            self._after_load.append(done)
        known = [Path(c.info.path) for c in self.clips]
        fresh = []
        for path in map(Path, paths):
            if path in known:
                self.list.setCurrentRow(known.index(path))
            elif path not in fresh and path not in self.ingest.pending():
                fresh.append(path)
        self.ingest.add(fresh)

    def media_loaded(self, path, info, data) -> None:
        image = QPixmap()
        image.loadFromData(data)
        self.clips.append(Clip(info))
        item = QListWidgetItem(QIcon(image), path.name)
        item.setData(Qt.ItemDataRole.UserRole, self.clips[-1])
        self.list.addItem(item)
        add_editor_recent(path)
        self.arrange()
        if self.list.currentRow() < 0:
            self.list.setCurrentRow(len(self.clips) - 1)

    def media_progress(self, done: int, total: int) -> None:
        self.loading.setText(f"Loading videos… {done} of {total}")
        self.loading_row.setVisible(done < total)
        for widget in (*self.export_buttons, self.project_button):
            widget.setEnabled(done == total and self._process is None)

    def media_idle(self) -> None:
        errors, self._load_errors = self._load_errors, []
        callbacks, self._after_load = self._after_load, []
        for callback in callbacks:
            callback()
        if errors:
            QMessageBox.warning(self, "Some videos could not be added", "\n".join(errors))

    def cancel_loading(self) -> None:
        self.ingest.cancel()
        self._after_load.clear()
        self._load_errors.clear()
        self.media_progress(0, 0)

    def remove_clip(self) -> None:
        row = self.list.currentRow()
        if row >= 0 and self._process is None:
            if self.clips[row].markers and QMessageBox.question(
                    self, "Remove clip", "Discard the cuts made on this clip?") \
                    != QMessageBox.StandardButton.Yes:
                return
            self.clip = None
            del self.clips[row]
            self.list.takeItem(row)
            self.arrange()
            self.select(self.list.currentRow())
            if not self.clips:  # the next video starts a new project
                self._slot = self._saved_state = None
                self.project_button.setText("Projects ▾")

    def arrange(self) -> None:
        # A preset choice only means something for a batch of two or more videos.
        shown = self.job_mode.currentData() == "batch" and len(self.clips) > 1
        if self.preset.label is not None:
            self.preset.label.setVisible(shown)
        self.preset.setVisible(shown)
        self.sync_options()

    def sync_options(self) -> None:
        """Show only the settings that affect the export as it is configured now."""
        if self._applying:
            return  # a stored preset is being restored one control at a time
        mode, container = self.compress.currentData(), self.container.currentData()
        copying = mode == "copy"
        webm = {self.video_codec: ("libvpx", "libvpx-vp9", "libaom-av1"),
                self.audio_codec: ("libopus", "libvorbis")}
        for group in (self.video_codec, self.audio_codec):
            allowed = []
            for i in range(group.count()):
                data = group.itemData(i)
                fits = (data in webm[group] if container == "webm"
                        else data not in UNSUPPORTED.get(container, ()))
                group.setItemVisible(i, fits)
                if fits:
                    allowed.append(i)
            if group.currentIndex() not in allowed:
                vp9 = group.findData("libvpx-vp9")
                group.setCurrentIndex(vp9 if vp9 in allowed else allowed[0])
        codec = self.video_codec.currentData()
        fixed = codec in ("prores_ks", "dnxhd")  # these have no quality or size control
        for data in ("size", "crf"):
            self.compress.setItemVisible(self.compress.findData(data), not fixed)
        self.compress.setItemText(self.compress.findData("quality"),
                                  "Re-encode" if fixed else "Quality % (higher is better)")
        if fixed and mode in ("size", "crf"):
            self.compress.setCurrentIndex(self.compress.findData("quality"))
            mode = "quality"
        for widget in (self.video_codec, self.resolution):
            if widget.label is not None:
                widget.label.setVisible(not copying)
            widget.setVisible(not copying)
        for widget in (self.value_label, self.value):
            widget.setVisible(not copying and not fixed)
        self.value_label.setText({"quality": "Quality %", "size": "Target size (MB)",
                                  "crf": "CRF (lower is better)"}.get(mode, ""))
        sound = not copying and (not self.clips or any(c.info.has_audio for c in self.clips))
        self.tabs.setTabVisible(2, sound)
        lossless = self.audio_codec.currentData() == "flac"
        if self.audio_kbps.label is not None:
            self.audio_kbps.label.setVisible(not lossless)
        self.audio_kbps.setVisible(not lossless)
        self.split.setVisible(self.job_mode.currentData() == "single" and len(self.clips) == 1
                              and len(self.clips[0].segments()) > 1)

    def reordered(self) -> None:
        self.clips = [self.list.item(i).data(Qt.ItemDataRole.UserRole)
                      for i in range(self.list.count())]

    def widgets(self):
        return (self.video_codec, self.container, self.audio_codec, self.audio_kbps,
                self.compress, self.resolution)

    def store_preset(self) -> None:
        clip = self.clip
        if clip is not None:
            clip.preset = ([w.currentIndex() for w in self.widgets()], self.value.value())

    def select(self, row: int) -> None:
        clip = self.clips[row] if 0 <= row < len(self.clips) else None
        if clip is not None and clip is self.clip:
            return
        self.store_preset()
        self.preview.setChecked(False)
        if clip and clip.preset and self.preset.currentData() == "custom":
            self._applying = True
            for widget, index in zip(self.widgets(), clip.preset[0]):
                widget.setCurrentIndex(index)
            self.value.setValue(clip.preset[1])
            self._applying = False
            self.sync_options()
        self.clip = clip
        if clip is None:
            self.timeline.set_media(0, [], [False], "cut")
            self.info_label.setText("No file chosen")
            self.details.setText("No video selected")
            self.result_label.setText("00:00:00 / 00:00:00")
            self.time_label.clear()
            self.seek_bar.setValue(0)
            self.result.setValue(0)
            if self.controller is not None:
                self.controller.stop()
            return
        self.timeline.set_media(clip.info.duration, clip.markers, clip.selected, clip.mode)
        self.mode.setCurrentIndex(self.mode.findData(clip.mode))
        self.refresh()
        QTimer.singleShot(0, self.open_preview)

    # --- editing tools ---
    def nudge(self, seconds: float) -> None:
        self.seek(self.timeline.position + seconds)

    def step_frame(self, backward: bool) -> None:
        if not self.clip:
            return
        if self.controller is not None and self.controller.is_loaded:
            self.preview.setChecked(False)
            self.controller.command("frame-back-step" if backward else "frame-step")
        else:
            self.nudge((-1 if backward else 1) / (self.clip.info.fps or 30))

    def jump(self, forward: bool) -> None:
        if not self.clip:
            return
        points = [0.0, *self.clip.markers, self.clip.info.duration]
        here = self.timeline.position
        found = ([t for t in points if t > here + 0.05] if forward
                 else [t for t in reversed(points) if t < here - 0.05])
        if found:
            self.seek(found[0])

    def select_sections(self, rule) -> None:
        if self.clip:
            self.snapshot()
            self.clip.selected[:] = [rule(on) for on in self.clip.selected]
            self.refresh()

    def clear_markers(self) -> None:
        if self.clip and (self.clip.markers or any(self.clip.selected)):
            self.snapshot()
            self.clip.restore(([], [False]))
            self.refresh()

    def save_frame(self) -> None:
        if not (self.clip and self.controller and self.controller.is_loaded):
            return
        source = Path(self.clip.info.path)
        name = f"{source.stem}_{int(self.timeline.position)}s.png"
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save frame", str(source.with_name(name)), "PNG image (*.png)")
        if chosen:
            try:
                self.controller.command("screenshot-to-file",
                                        str(Path(chosen).with_suffix(".png")), "video")
            except Exception as exc:
                QMessageBox.warning(self, "Could not save frame", str(exc))

    def show_help(self) -> None:
        QMessageBox.information(self, "Editor controls", "\n".join((
            "Left click: move playhead", "Left double-click: add marker",
            "Right double-click: select / unselect section", "Drag a marker: move it",
            "Wheel: zoom    Shift+wheel: scroll", "",
            "Space: play / pause", "A or M: add marker    Delete: remove marker",
            "Left / Right: 1 s    with Shift: 10 s", ", and . : one frame",
            "Up / Down: previous / next marker", "+ and - : zoom    0: fit",
            "Ctrl+Z / Ctrl+Y: undo / redo", "S: save frame    Ctrl+S: save project")))

    def sync_scrollbar(self) -> None:
        t = self.timeline
        limit = int(max(0.0, t.duration - t.span) * 1000)
        self.scrollbar.blockSignals(True)
        self.scrollbar.setRange(0, limit)
        self.scrollbar.setPageStep(int(t.span * 1000))
        self.scrollbar.setSingleStep(max(1, int(t.span * 50)))
        self.scrollbar.setValue(int(t.start * 1000))
        self.scrollbar.blockSignals(False)
        self.scrollbar.setVisible(limit > 0)

    # --- preview ---
    def open_preview(self) -> None:
        if not self.clip or self._engine_failed:
            return
        try:
            if self.controller is None:
                self.controller = LibMPVController(int(self.surface.winId()), self)
                self.controller.position_changed.connect(self.on_position)
                self.controller.file_loaded.connect(self.on_preview_loaded)
                self.controller.paused_changed.connect(self.on_paused)
                self.controller.mouse_action.connect(
                    lambda action: action == "click" and self.video_clicked())
                self.controller.set_volume(self.volume.value())
                self.controller.playback_error.connect(
                    lambda text: QMessageBox.warning(self, "Preview failed", text))
            self.timeline.load_strips(str(self.clip.info.path))
            self.controller.open(self.clip.info.path)
        except Exception as exc:
            self._engine_failed = True
            QMessageBox.warning(self, "Preview unavailable", f"{exc}\n\nExport still works.")

    def build_overlay(self) -> None:
        self.overlay = ControlsOverlay(self, self.surface, lambda: bool(
            self.controller and self.controller.is_loaded and not self.controller.is_paused))
        self.overlay.always_visible = True
        bar = QVBoxLayout(self.overlay)
        bar.setContentsMargins(12, 24, 12, 6)
        self.seek_bar = SeekSlider(Qt.Orientation.Horizontal)
        self.seek_bar.setRange(0, 10000)
        for signal in (self.seek_bar.sliderMoved, self.seek_bar.sliderReleased):
            signal.connect(lambda *_: self.clip and self.seek(
                self.clip.info.duration * self.seek_bar.value() / 10000))
        bar.addWidget(self.seek_bar)
        row = QHBoxLayout()
        bar.addLayout(row)

        def button(slot, image="", text=""):
            widget = QPushButton(text)
            if image:
                widget.setIcon(icon(image))
                widget.setIconSize(QSize(22, 22))
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            widget.clicked.connect(lambda *_: slot())
            row.addWidget(widget)
            return widget

        self.play_button = button(self.toggle_play, "play")
        button(lambda: self.seek(self.timeline.position - 10), text="−10s")
        button(lambda: self.seek(self.timeline.position + 10), text="+10s")
        self.mute_button = button(self.toggle_mute, "volume")
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(70)
        self.volume.setFixedWidth(90)
        self.volume.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume.valueChanged.connect(
            lambda value: self.controller and self.controller.set_volume(value))
        row.addWidget(self.volume)
        self.time_label = QLabel()
        row.addWidget(self.time_label)
        row.addStretch(1)
        self._muted = False

    def toggle_mute(self) -> None:
        if self.controller is not None:
            self._muted = not self._muted
            self.controller.set_muted(self._muted)
            self.mute_button.setIcon(icon("muted" if self._muted else "volume"))

    def on_paused(self, paused: bool) -> None:
        self.play_button.setIcon(icon("play" if paused else "pause"))
        self.sync_result_button()
        self.overlay.poke()

    def sync_result_button(self) -> None:
        playing = (self.preview.isChecked() and self.controller is not None
                   and self.controller.is_loaded and not self.controller.is_paused)
        text = "❚❚  Pause Preview" if playing else "▶  Preview Result"
        self.result_button.setText(text.split()[0] if self._narrow else text)
        self.result_button.setToolTip(text[3:].strip())

    def video_clicked(self) -> None:
        # Qt and libmpv may both report one click; act once.
        if time.monotonic() - self._clicked_at > 0.15:
            self._clicked_at = time.monotonic()
            self.toggle_play()

    def on_preview_loaded(self) -> None:
        if self.controller is None:
            return
        self.controller.pause()
        if self.clip:  # the very first frame is often blank (fade-in)
            try:
                self.seek(min(1.0, self.clip.info.duration / 2))
            except PlaybackError:
                pass  # the load failure is already reported

    def toggle_play(self) -> None:
        if self.controller is not None and self.clip:
            if self.controller.is_paused:  # pausing keeps the preview mode
                self.preview.setChecked(False)
            self.controller.toggle_pause()

    def seek(self, seconds: float) -> None:
        if self.clip:
            seconds = max(0.0, min(self.clip.info.duration, seconds))
            self.show_position(seconds)
            if self.controller is not None:
                self.controller.seek(seconds, exact=True)

    def on_position(self, position: float) -> None:
        clip = self.clip
        controller = self.controller
        if clip is None:
            return
        self.show_position(position)
        if self.preview.isChecked() and controller is not None and not controller.is_paused:
            segments = clip.segments()
            if not any(a - 0.05 <= position < b for a, b in segments):
                ahead = [a for a, _ in segments if a > position]
                if ahead:
                    controller.seek(ahead[0], exact=True)
                else:
                    controller.pause()

    def show_position(self, position: float) -> None:
        clip = self.clip
        if clip is None:
            return
        segments = clip.segments()
        done = sum(max(0.0, min(position, b) - a) for a, b in segments)
        total = sum(b - a for a, b in segments)
        if not self.result.isSliderDown():
            self.result.setValue(int(done / total * 1000) if total else 0)
            self.result_label.setText(f"{clock(done)[:8]} / {clock(total)[:8]}")
        self.timeline.position = position
        self.timeline.follow()
        self.timeline.update()
        if not self.seek_bar.isSliderDown():
            self.seek_bar.setValue(int(position / clip.info.duration * 10000))
        self.time_label.setText(f"{clock(position)} / {clock(clip.info.duration)}")

    # --- cutting ---
    def snapshot(self) -> None:
        if self.clip:
            self.clip.undo.append(self.clip.state())
            self.clip.redo.clear()

    def add_range(self, at: float | None = None) -> None:
        """Place a marker (default: at the playhead), splitting that section in two."""
        if not self.clip:
            return
        at = self.timeline.position if at is None else at
        markers = self.clip.markers
        if any(abs(at - t) < GAP for t in (0.0, *markers, self.clip.info.duration)):
            return
        self.snapshot()
        index = bisect(markers, at)
        markers.insert(index, at)
        self.clip.selected.insert(index, self.clip.selected[index])
        self.refresh()

    def play_result(self) -> None:
        """Play or pause the edited result; restart it once it has finished."""
        if not (self.clip and self.controller is not None and self.controller.is_loaded):
            return
        segments = self.clip.segments()
        if not segments:
            return
        if self.preview.isChecked() and not self.controller.is_paused:
            self.controller.pause()
        else:
            if not self.preview.isChecked() or self.timeline.position >= segments[-1][1] - 0.1:
                self.seek(segments[0][0])
            self.preview.setChecked(True)
            self.controller.play()
        self.sync_result_button()

    def seek_result(self, value: int) -> None:
        if not self.clip:
            return
        self.preview.setChecked(True)
        segments = self.clip.segments()
        self.result_label.setText(
            f"{clock(sum(b - a for a, b in segments) * value / 1000)[:8]} / "
            f"{clock(sum(b - a for a, b in segments))[:8]}")
        left = sum(b - a for a, b in segments) * value / 1000
        for a, b in segments:
            if left <= b - a:
                self.seek(a + left)
                return
            left -= b - a

    def delete_range(self) -> None:
        """Remove the marker nearest the playhead, joining its two sections."""
        if not self.clip or not self.clip.markers:
            return
        markers, chosen = self.clip.markers, self.clip.selected
        index = min(range(len(markers)), key=lambda i: abs(markers[i] - self.timeline.position))
        self.snapshot()
        del markers[index]
        chosen[index:index + 2] = [chosen[index] or chosen[index + 1]]
        self.refresh()

    def step(self, redo: bool) -> None:
        if not self.clip:
            return
        source, target = (self.clip.redo, self.clip.undo) if redo else (self.clip.undo, self.clip.redo)
        if source:
            target.append(self.clip.state())
            self.clip.restore(source.pop())
            self.refresh()

    def change_mode(self) -> None:
        if self.clip:
            mode = self.mode.currentData()
            if isinstance(mode, str):
                self.clip.mode = self.timeline.mode = mode
            self.refresh()

    def refresh(self, final: str = "--") -> None:
        clip = self.clip
        if clip is None:
            return
        info = clip.info
        kept = sum(b - a for a, b in clip.segments())
        source = Path(info.path)
        size = source.stat().st_size / 1048576 if source.is_file() else 0.0
        ratio = size * kept / info.duration
        estimate = estimate_mb(ratio, self.video_codec.currentData(), self.compress.currentData(),
                               self.value.value(), self.resolution.currentData(), info.height)
        modified = (datetime.fromtimestamp(source.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                    if source.is_file() else "--")
        sections = (
            ("Estimates", (("Original size", f"{size:.1f} MB"), ("Len-ratio est.", f"{ratio:.1f} MB"),
                           ("After compression", f"≈ {estimate:.1f} MB"),
                           ("Final duration", clock(kept)), ("Final size", final))),
            ("Source", (("Name", source.name), ("Folder", str(source.parent)),
                        ("Duration", clock(info.duration)), ("Modified", modified))),
            *info.details)

        def safe(text):  # let long names and paths wrap
            text = escape(text)
            for mark in ("\\", "_", "."):
                text = text.replace(mark, mark + "&#8203;")
            return text

        self.details.setText("".join(
            f"<p><b>{title}</b></p><table cellpadding='2'>" + "".join(
                f"<tr><td style='color:#9eb4ae'>{k}&nbsp;&nbsp;</td><td>{safe(v)}</td></tr>"
                for k, v in rows) + "</table>" for title, rows in sections))
        self.info_label.setText(f"{Path(info.path).name}\n{info.width}×{info.height}")
        self.show_position(self.timeline.position)
        self.timeline.update()
        self.sync_options()

    # --- export ---
    def settings(self, clip: Clip) -> Settings:
        custom = self.job_mode.currentData() == "batch" and self.preset.currentData() == "custom"
        indexes, value = clip.preset if custom and clip.preset else (
            [w.currentIndex() for w in self.widgets()], self.value.value())
        video, _, audio, kbps, mode, height = (
            w.itemData(i) for w, i in zip(self.widgets(), indexes))
        crf = round(35 - max(1, min(100, value)) / 100 * 17) if mode == "quality" else min(value, 51)
        return Settings(video, audio, crf, height, kbps or clip.info.audio_kbps, value,
                        "crf" if mode == "quality" else mode)

    def process(self) -> None:
        if not self.clip:
            return
        self.store_preset()
        if self.job_mode.currentData() == "batch":
            self.export_batch()
        elif len(self.clips) > 1:
            self.export_merge()
        else:
            self.export_one()

    def ask_output(self, clip: Clip, suffix: str) -> Path | None:
        source, ext = Path(clip.info.path), self.container.currentData()
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Export video", str(source.with_name(f"{source.stem}_{suffix}.{ext}")),
            f"Video (*.{ext})")
        if not chosen:
            return None
        target = Path(chosen)
        return target if target.suffix.lower() == f".{ext}" else target.with_name(f"{target.name}.{ext}")

    def export_one(self) -> None:
        if not self.clip:
            return
        segments = self.clip.segments()
        if self.split.isChecked() and len(segments) > 1:
            self.export_sections(segments)
        elif target := self.ask_output(self.clip, "edited"):
            self.start([([self.clip], target)])

    def export_sections(self, segments) -> None:
        clip = self.clip
        if clip is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "Save sections into folder")
        if not folder:
            return
        stem, ext = Path(clip.info.path).stem, self.container.currentData()
        jobs, number = [], 0
        for segment in segments:
            number += 1
            while (target := Path(folder) / f"{stem}_part{number}.{ext}").exists():
                number += 1
            part = copy(clip)
            part.segments = lambda piece=segment: [piece]
            jobs.append(([part], target))
        self.start(jobs)

    def export_merge(self) -> None:
        if len(self.clips) < 2:
            QMessageBox.information(self, "Merge", "Add at least two videos.")
        elif target := self.ask_output(self.clips[0], "merged"):
            self.start([(list(self.clips), target)])

    def export_batch(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Export all into folder") if self.clips else ""
        if not folder:
            return
        jobs, taken = [], set()
        for clip in self.clips:
            stem, ext, number = f"{Path(clip.info.path).stem}_edited", self.container.currentData(), 1
            target = Path(folder) / f"{stem}.{ext}"
            while target.exists() or target in taken:
                number += 1
                target = Path(folder) / f"{stem}_{number}.{ext}"
            taken.add(target)
            jobs.append(([clip], target))
        self.start(jobs)

    def start(self, jobs) -> None:
        if self._process is not None:
            return
        for clips, _ in jobs:
            for c in clips:
                unselected = c.mode == "keep" and c.markers and not any(c.selected)
                if unselected or not c.segments():
                    QMessageBox.warning(
                        self, "Nothing to export",
                        f"{Path(c.info.path).name}: double-click the sections to keep or cut.")
                    return
        sources = {Path(c.info.path).resolve() for c in self.clips}
        if any(target.resolve() in sources for _, target in jobs):
            QMessageBox.warning(self, "Choose another name", "Source videos are never overwritten.")
            return
        self._jobs = [([(c.info, c.segments()) for c in clips], self.settings(clips[0]), target)
                      for clips, target in jobs]
        self._count, self._done = len(self._jobs), []
        self.set_busy(True)
        self.next_job()

    def next_job(self) -> None:
        if not self._jobs:
            self.finish()
            return
        clips, settings, self._target = self._jobs.pop(0)
        self._part = self._target.with_name(f"{self._target.stem}.part{self._target.suffix}")
        try:
            command, self._total = build_command(clips, settings, self._part)
        except Exception as exc:
            self.fail(str(exc))
            return
        process = self._process = QProcess(self)
        self._log = ""
        process.readyReadStandardOutput.connect(self.read_progress)
        process.readyReadStandardError.connect(self.read_errors)
        process.finished.connect(self.job_finished)
        process.errorOccurred.connect(self.job_error)
        self.progress.setValue(0)
        self.progress.setFormat(f"{len(self._done) + 1}/{self._count}  %p%")
        process.start(command[0], command[1:])

    def read_progress(self) -> None:
        process = self._process
        if process is None:
            return
        text = bytes(process.readAllStandardOutput().data()).decode(errors="replace")
        for line in text.splitlines():
            key, _, value = line.partition("=")
            if key == "out_time_us" and value.isdigit():
                self.progress.setValue(min(99, int(int(value) / 1e4 / self._total)))

    def read_errors(self) -> None:
        process = self._process
        if process is None:
            return
        text = bytes(process.readAllStandardError().data()).decode(errors="replace")
        self._log = (self._log + text)[-1500:]

    def job_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._process = None
            self.fail("FFmpeg could not be started.")

    def job_finished(self, code: int, status) -> None:
        self._process = None
        if code != 0 or status != QProcess.ExitStatus.NormalExit:
            self.fail(self._log or "FFmpeg failed.")
            return
        try:
            self._part.replace(self._target)
        except OSError as exc:
            self.fail(str(exc))
            return
        Path(f"{self._part}.txt").unlink(missing_ok=True)
        self._done.append(self._target)
        if self.clip:
            self.refresh(f"{self._target.stat().st_size / 1048576:.1f} MB")
        self.next_job()

    def remove_partial(self) -> None:
        for path in (self._part, Path(f"{self._part}.txt")):
            try:
                path.unlink(missing_ok=True)
            except OSError:  # Windows keeps a file locked while FFmpeg holds it
                logging.warning("Could not delete %s", path, exc_info=True)

    def fail(self, message: str) -> None:
        self.remove_partial()
        self._jobs = []
        self.set_busy(False)
        QMessageBox.warning(self, "Export failed", message)

    def finish(self) -> None:
        self.set_busy(False)
        self.progress.setValue(100)
        if self._count > 1:
            QMessageBox.information(self, "Export finished", f"{len(self._done)} files exported.")
        elif QMessageBox.question(self, "Export finished", "Open it in the Player?") \
                == QMessageBox.StandardButton.Yes:
            self.open_in_player.emit(str(self._done[0]))

    def cancel(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        process.blockSignals(True)
        process.kill()
        if not process.waitForFinished(5000):
            logging.warning("FFmpeg did not exit after being killed")
        self.remove_partial()
        self._jobs = []
        self.set_busy(False)
        self.progress.setValue(0)

    def set_busy(self, busy: bool) -> None:
        for widget in self.export_buttons:
            widget.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)
