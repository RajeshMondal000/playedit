"""Builds the editor widgets."""
from __future__ import annotations


from PySide6.QtCore import QProcess, QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFrame, QHBoxLayout, QScrollArea, QSlider,
    QLabel, QListWidget, QMenu, QScrollBar, QProgressBar, QPushButton, QSpinBox, QVBoxLayout,
    QSplitter, QWidget)

from desktop_app.widgets.edit_dialog import SECTIONS, EditFields
from desktop_app.services.effects import DEFAULTS
from desktop_app.player.mpv_controller import LibMPVController
from desktop_app.runtime import data_dir
from desktop_app.widgets.option_group import OptionGroup
from desktop_app.widgets.resources import ResourcePanel
from desktop_app.services.ingest import MediaIngestion
from desktop_app.pages.player_page import SeekSlider, VideoSurface
from desktop_app.widgets.timeline import Timeline
from desktop_app.editor.models import Clip
from desktop_app.services.export import PROFILES
from desktop_app.editor.theme import STYLE
from desktop_app.widgets.settings_tabs import SettingsTabs

from desktop_app.widgets.icons import icon

class LayoutMixin:
    """Part of EditorPage."""

    def build_ui(self) -> None:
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
        self.add_button = QPushButton("Add Video")
        self.add_button.setIcon(icon("plus"))
        self.add_button.clicked.connect(lambda *_: self.add_dialog())
        self.project_button = QPushButton("Projects ▾")
        projects = QMenu(self.project_button)
        projects.addAction("📂  Load").triggered.connect(lambda _=False: self.show_projects(False))
        save_action = projects.addAction("💾  Save")
        projects.addSeparator()
        projects.addAction("Open project file…").triggered.connect(lambda _=False: self.open_file())
        projects.addAction("Save As…").triggered.connect(lambda _=False: self.save_as())
        save_action.triggered.connect(lambda _=False: self.show_projects(True))
        projects.aboutToShow.connect(lambda: save_action.setEnabled(bool(self.clips)))
        self.project_button.setMenu(projects)
        self.info_button = QPushButton("Info")
        left.addWidget(self.loading_row)
        self._slot: int | None = None
        self._file = None  # the .playedit file being edited, if any
        self.project_file = data_dir() / "projects.json"
        self._saved_state = None  # what the open project's slot already holds
        self._profile_edits: dict = {}  # framing set by the last export profile
        self.layers: list[dict] = []  # items on the extra tracks
        self._layer_history: list = []
        self._thumbs: dict[str, str] = {}  # project thumbnails by first video
        self._autosave = QTimer(self)
        self._autosave.timeout.connect(self.autosave)
        self._autosave.start(3000)
        self.surface = VideoSurface()
        self.surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.surface.setStyleSheet("background: black;")
        self.surface.setMinimumSize(420, 260)
        self.surface.clicked.connect(self.video_clicked)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("<b>Native preview</b>"))
        self.preview_notice = QLabel()
        self.preview_notice.setWordWrap(True)
        self.preview_notice.setStyleSheet("color:#e59a16;")
        bar.addWidget(self.preview_notice, 1)
        rendered = QPushButton("Rendered preview ▾")
        rendered.setObjectName("plain")
        choices = QMenu(rendered)
        choices.addAction("Play now (live render)").triggered.connect(lambda _=False: self.live_preview())
        choices.addAction("Render to a file").triggered.connect(lambda _=False: self.render_preview())
        rendered.setMenu(choices)
        bar.addWidget(rendered)
        left.addLayout(bar)
        left.addWidget(self.surface, 1)
        self._clicked_at = 0.0
        self.build_overlay()
        box = card("", left)
        cut_card = box.parentWidget()
        assert isinstance(cut_card, QFrame)
        cut_card.setObjectName("card")
        self.cut_card = cut_card
        self.cut_card.setStyleSheet("QPushButton { padding-left:8px; padding-right:8px; }")
        self._narrow, self._short_labels = False, []
        tools = QHBoxLayout()
        box.addLayout(tools)
        # Row 2: result preview on the left half, right half kept free for future tools.
        lower, controls = QHBoxLayout(), QHBoxLayout()
        lower.addLayout(controls, 1)
        lower.addStretch(1)

        self._icon_buttons = []  # (button, icon name); recoloured with the theme

        def tool(text, slot, tip, image):
            widget = button(text, slot, tools, "plain")
            self._icon_buttons.append((widget, image))
            widget.setToolTip(tip)
            if text in ("Marker", "Frame"):  # words dropped when the row is narrow
                self._short_labels.append((widget, text, ""))
            return widget

        tool("Marker", self.add_range, "Add marker at the playhead (A)", "marker-add")
        tool("Marker", self.delete_range, "Remove the nearest marker (Delete)", "marker-remove")
        tool("", lambda: self.jump(False), "Previous marker (Up)", "marker-previous")
        tool("", lambda: self.jump(True), "Next marker (Down)", "marker-next")
        tool("Frame", lambda: self.step_frame(True), "Previous frame (,)", "frame-previous")
        tool("Frame", lambda: self.step_frame(False), "Next frame (.)", "frame-next")
        tool("", lambda: self.step(False), "Undo (Ctrl+Z)", "undo")
        tool("", lambda: self.step(True), "Redo (Ctrl+Y)", "redo")
        self.mode = combo("", [("Keep Selected", "keep"), ("Cut Selected", "cut")], tools, 2)
        self.mode.activated.connect(self.change_mode)
        tool("", lambda: self.timeline.zoom(2), "Zoom out timeline (-)", "zoom-out")
        tool("", lambda: self.timeline.zoom(0.5), "Zoom in timeline (+)", "zoom-in")
        tool("Fit", lambda: self.timeline.fit(), "Show the whole video (0)", "fit")
        more = QPushButton("More")
        more.setObjectName("plain")
        menu = QMenu(more)
        for text, slot in (("Select all sections", lambda: self.select_sections(lambda _: True)),
                           ("Unselect all sections", lambda: self.select_sections(lambda _: False)),
                           ("Invert selection", lambda: self.select_sections(lambda on: not on)),
                           ("Remove all markers", self.clear_markers),
                           ("Save current frame as image…\tS", self.save_frame),
                           ("Keyboard and mouse help", self.show_help)):
            menu.addAction(text).triggered.connect(lambda _=False, run=slot: run())
        sound_menu = menu.addMenu("Audio of the section at the playhead")
        sound_menu.aboutToShow.connect(lambda: self.fill_sound_menu(sound_menu))
        speed_menu = menu.addMenu("Speed of the section at the playhead")
        speed_menu.aboutToShow.connect(lambda: self.fill_speed_menu(speed_menu))
        more.setMenu(menu)
        self._icon_buttons.append((more, "more"))
        tools.addWidget(more)
        box.addLayout(lower)

        self.result_button = button("Preview Result", self.play_result, controls, "plain")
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
        self.build_tracks(box)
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
        columns.splitterMoved.connect(lambda *_: self.save_panel_width())
        columns.setStretchFactor(0, 3)
        columns.setStretchFactor(1, 1)
        tabs = SettingsTabs()
        self.tabs = tabs
        self.pane_title = QLabel("Settings")
        self.pane_title.setStyleSheet("font-size:13pt; font-weight:700; padding:2px 6px 4px 6px;")
        heading = QHBoxLayout()
        heading.addWidget(self.pane_title)
        heading.addStretch(1)
        heading.addWidget(tabs.menu_button)
        right.addLayout(heading)
        right.addWidget(tabs, 1)

        def page(title, image):
            content = QWidget()
            layout = QVBoxLayout(content)
            layout.setContentsMargins(6, 6, 6, 6)
            layout.setSpacing(8)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(content)
            # A sideways bar only if the names leave too little room in a small window.
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            tabs.addTab(scroll, title, image)
            return layout

        def part(column, heading=""):
            box = QVBoxLayout()
            box.setSpacing(8)
            if heading:
                box.addWidget(QLabel(f"<b>{heading}</b>"))
            column.addLayout(box)
            return box

        project_page = page("Project", "tab-mode")
        video_page = page("Video", "tab-video")
        image_page = page("Image & Effects", "tab-effects")
        audio_page = page("Audio", "audio")
        tracks_page = page("Tracks & Subtitles", "subtitles")
        export_page = page("Export", "tab-export")
        tabs.menu_button.setChecked(True)  # names are shown from the start
        mode_tab, merge_tab = part(project_page, "Job"), part(project_page, "Source list and merge")
        video_tab = part(video_page)
        frame_tab, color_tab, effects_tab = part(image_page), part(image_page), part(image_page)
        audio_tab = part(audio_page)
        layer_card = card("Selected track item", tracks_page)
        self.selection_text = QLabel("Click an item on the multi-track timeline to see it here.")
        self.selection_text.setWordWrap(True)
        layer_card.addWidget(self.selection_text)
        self.selection_edit = button("Edit properties…", self.edit_selected, layer_card, "plain")
        self.selection_edit.hide()
        subtitle_tab, overlay_tab = part(tracks_page), part(tracks_page)
        overview = card("Output overview", export_page)
        self.overview = QLabel()
        self.overview.setWordWrap(True)
        overview.addWidget(self.overview)
        compression_tab = part(export_page, "Compression and profiles")
        export_tab = part(export_page)
        self.audio_tab_index = 3
        self.usage_dialog = QDialog(self)  # a pop-up that stays open while you work
        self.usage_dialog.setWindowTitle("Computer usage")
        self.usage_dialog.resize(440, 520)
        usage = QScrollArea()
        usage.setWidgetResizable(True)
        usage.setWidget(ResourcePanel())
        QVBoxLayout(self.usage_dialog).addWidget(usage)
        # The main window puts this button in the header.
        self.usage_button = QPushButton("Usage")
        self.usage_button.setObjectName("paneTab")
        self.usage_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.usage_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.usage_button.setToolTip("Computer usage")
        self.usage_button.clicked.connect(lambda *_: self.show_usage())
        right_pane.setMinimumWidth(380)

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
        self.fps = combo("Frame rate:", [("First clip", 0), ("24", 24), ("30", 30), ("60", 60)], box, 4)
        self.ten_bit = QCheckBox("10-bit colour (H.264, H.265, VP9, AV1)")
        self.ten_bit.setToolTip("HDR videos are converted to SDR unless Keep HDR is on "
                                "or you use Copy mode.")
        box.addWidget(self.ten_bit)
        self.resolution = combo("Resolution:", [("Original", 0)] + [
            (f"{w}x{h} ({h}p)", h) for w, h in
            ((1920, 1080), (1280, 720), (854, 480), (640, 360), (426, 240))], box, 2)
        self.keep_hdr = QCheckBox("Keep HDR (H.265, VP9, AV1)")
        self.keep_hdr.setToolTip("Overlays, text and LUTs are not converted to HDR.")
        box.addWidget(self.keep_hdr)
        box = card("", audio_tab)
        self.audio_codec = combo("Audio codec:", [
            ("AAC", "aac"), ("MP3", "libmp3lame"), ("Opus", "libopus"),
            ("Vorbis", "libvorbis"), ("FLAC (lossless)", "flac")], box)
        self.audio_kbps = combo("Audio bitrate:", [("Original (source)", 0)] + [
            (f"{n} kbps", n) for n in (32, 64, 96, 128, 160, 192, 256, 320)], box, 3)
        self.all_audio = QCheckBox("Keep all audio tracks")
        self.surround = QCheckBox("Keep surround (5.1 / 7.1)")
        box.addWidget(self.all_audio)
        box.addWidget(self.surround)
        profile = button("Export profile ▾", lambda: None, compression_tab, "plain")
        profiles = QMenu(profile)
        for name in PROFILES:
            profiles.addAction(name).triggered.connect(lambda _=False, n=name: self.apply_profile(n))
        profile.setMenu(profiles)
        box = card("", compression_tab)
        self.compress = combo("Mode:", [
            ("Copy (no re-encode)", "copy"), ("Quality % (higher is better)", "quality"),
            ("Target File Size (MB)", "size"), ("Advanced: CRF", "crf")], box, 1)
        self.compress.setCurrentIndex(1)
        self.keep_subs = QCheckBox("Keep subtitle tracks (Copy, MKV)")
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
        self.edits = dict(DEFAULTS)
        self._preview_speed = None
        self.queue_status: dict = {}
        self.fields = EditFields(self)
        for name, column in (("Video", video_tab), ("Frame", frame_tab), ("Color", color_tab),
                             ("Effects", effects_tab), ("Audio", audio_tab),
                             ("Subtitles", subtitle_tab), ("Overlay", overlay_tab),
                             ("Export", export_tab)):
            box = card(SECTIONS[name][0], column)
            self.fields.build(name, box)
            if name == "Subtitles":
                box.addWidget(self.keep_subs)
            if name == "Effects":
                button("Transition at each cut…", self.choose_transitions, box, "plain")
            if name == "Video":
                section = button("Speed of section at playhead", lambda: None, box, "plain")
                choices = QMenu(section)
                choices.aboutToShow.connect(lambda m=choices: self.fill_speed_menu(m))
                section.setMenu(choices)
        self.proxies = QCheckBox("Edit with proxy copies (faster for large videos)")
        self.proxies.toggled.connect(lambda *_: self.open_preview())
        card("", video_tab).addWidget(self.proxies)
        button("Scopes…", self.show_scopes, card("Scopes", color_tab), "plain")
        self.ten_bit.toggled.connect(self.sync_depth)
        self.keep_hdr.toggled.connect(self.sync_depth)
        box = card("Other outputs", export_tab)
        button("Export queue…", self.show_queue, box, "plain")
        button("Export GIF…", self.export_gif, box, "plain")
        button("Extract audio…", self.extract_audio, box, "plain")
        button("Merge audio files…", self.merge_audio, box, "plain")
        self.edit_count = QLabel()
        self.edit_count.setWordWrap(True)
        export_tab.addWidget(self.edit_count)
        self.reset_button = button("Reset all edits", lambda: self.set_edits({}), export_tab, "plain")
        self.fields.changed.connect(self.edits_changed)
        self.set_edits({})
        for layout in (mode_tab, video_tab, frame_tab, color_tab, effects_tab, audio_tab,
                       subtitle_tab, overlay_tab, compression_tab, export_tab):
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
        self._overview_timer = QTimer(self, interval=500)  # follows every kind of edit
        self._overview_timer.timeout.connect(self.sync_overview)
        self._overview_timer.start()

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
