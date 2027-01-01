"""Native video editor: libmpv preview, cut timeline and FFmpeg export."""
from __future__ import annotations


from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QMessageBox, QWidget)

import json
import logging
from pathlib import Path
from desktop_app.editor.theme import field_arrows
from desktop_app.runtime import data_dir
from desktop_app.services.effects import DEFAULTS
from desktop_app.styles import accented
from desktop_app.editor.layout import LayoutMixin
from desktop_app.editor.track_manager import TracksMixin
from desktop_app.editor.project_manager import ProjectsMixin
from desktop_app.editor.clip_manager import ClipsMixin
from desktop_app.editor.cut_tools import CutsMixin
from desktop_app.editor.preview_controller import PreviewMixin
from desktop_app.editor.export_manager import ExportMixin
from desktop_app.editor.models import RIGHT_PANEL_MIN_WIDTH, RIGHT_PANEL_SMALL_WIDTH
from desktop_app.editor.theme import STYLE, LIGHT_STYLE

from desktop_app.widgets.icons import icon

class EditorPage(LayoutMixin, TracksMixin, ProjectsMixin, ClipsMixin, CutsMixin, PreviewMixin, ExportMixin, QWidget):
    home_requested = Signal()
    player_requested = Signal()
    theme_requested = Signal()
    open_in_player = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._panel_file = data_dir() / "editor_layout.json"
        try:
            self._panel_width = int(json.loads(self._panel_file.read_text(encoding="utf-8"))["panel"])
        except (OSError, ValueError, KeyError, TypeError):
            self._panel_width = None
        self.build_ui()
        self.setAcceptDrops(True)


    def save_panel_width(self) -> None:
        self._panel_width = self.columns.sizes()[1]
        try:
            self._panel_file.parent.mkdir(parents=True, exist_ok=True)
            self._panel_file.write_text(json.dumps({"panel": self._panel_width}), encoding="utf-8")
        except OSError:
            logging.warning("Could not save the panel width", exc_info=True)

    def hidden_in_native_preview(self) -> list[str]:
        """Active edits that only a rendered preview can show or play."""
        names = (("reverse", "reverse"), ("stabilize", "stabilize"), ("transition", "transition"),
                 ("transitions", "cut transitions"), ("key_color", "chroma key"),
                 ("normalize", "normalize"), ("fade_in", "fade in"), ("fade_out", "fade out"),
                 ("audio_file", "replacement audio"), ("music", "music"), ("text", "text"),
                 ("image", "image"), ("pip_file", "picture-in-picture"))
        found = [label for key, label in names
                 if self.edits.get(key, DEFAULTS[key]) != DEFAULTS[key]]
        if self.edits.get("subs") == "burn":
            found.append("burned subtitles")
        if self.layers:
            found.append("extra tracks")
        return found

    def sync_overview(self) -> None:
        if not self.isVisible():
            return
        hidden = self.hidden_in_native_preview()
        self.preview_notice.setText(f"⚠ Not shown here: {', '.join(hidden)}" if hidden else "")
        copying = self.compress.currentData() == "copy"
        lines = [f"Container: {self.container.currentData().upper()}"]
        if copying:
            lines.append("Video and audio: copied without re-encoding")
        else:
            height, fps = self.resolution.currentData(), self.fps.currentData()
            depth = "HDR kept" if self.keep_hdr.isChecked() else \
                "10-bit" if self.ten_bit.isChecked() else "8-bit"
            rate = self.audio_kbps.currentData()
            quality = {"quality": f"quality {self.value.value()}%", "size": f"target {self.value.value()} MB",
                       "crf": f"CRF {self.value.value()}"}.get(self.compress.currentData(), "")
            sound = "removed" if self.edits.get("mute") else \
                f"{self.audio_codec.currentData().removeprefix('lib')}, " + \
                (f"{rate} kbps" if rate else "source bitrate")
            lines += [f"Video: {self.video_codec.currentData().removeprefix('lib')}, {depth}",
                      f"Size: {f'{height}p' if height else 'original'} · "
                      f"{f'{fps} fps' if fps else 'first clip frame rate'}",
                      f"Compression: {quality}", f"Audio: {sound}"]
        subs = {"copy": "kept as a track", "burn": "burned in"}.get(self.edits.get("subs"), "")
        if subs:
            lines.append(f"Subtitles: {subs}")
        self.overview.setText("\n".join(lines))

    def show_selection(self, item: dict | None) -> None:
        """Properties of the clicked track item; its tab comes forward."""
        self._selected_item = item
        self.selection_edit.setVisible(item is not None)
        if item is None:
            self.selection_text.setText("Click an item on the multi-track timeline to see it here.")
            return
        skip = {"id"}
        self.selection_text.setText("\n".join(
            f"{key.replace('_', ' ').capitalize()}: "
            f"{Path(value).name if key in ('path', 'file', 'source') else value}"
            for key, value in item.items()
            if key not in skip and isinstance(value, (str, int, float)) and value != ""))
        self.tabs.setCurrentIndex(4)

    def edit_selected(self) -> None:
        item = getattr(self, "_selected_item", None)
        if item is not None and any(x is item for x in self.layers):
            self.edit_layer(item)
            self.show_selection(item)
        else:
            self.show_selection(None)

    # --- called by the main window ---
    def apply_theme(self, theme: str) -> None:
        light = theme == "light"
        card, line = (("rgba(255,255,255,125)", "rgba(30,80,65,45)") if light else
                      ("rgba(10,18,30,110)", "rgba(255,255,255,30)"))
        self.setStyleSheet(accented((LIGHT_STYLE if light else STYLE)
                           + f"QFrame#card {{ background:{card}; border:1px solid {line}; }}"
                           "QTabBar::tab { padding:8px 4px; font-size:9pt; }"
                           "QSplitter::handle:horizontal { background:transparent; }"
                           + field_arrows()))
        ink = "#1c2430" if light else "#eaf0f7"
        for button, name in self._icon_buttons:
            button.setIcon(icon(name, ink))
        for index, name in enumerate(("keep", "scissors")):
            self.mode.setItemIcon(index, icon(name, ink, on="#ffffff"))
        self._ink = ink
        self.tabs.set_ink(ink)
        self.sync_result_button()
        self.update()

    def show_usage(self) -> None:
        self.usage_dialog.show()
        self.usage_dialog.raise_()
        self.usage_dialog.activateWindow()

    def show_info(self) -> None:
        self.info_dialog.show()
        self.info_dialog.raise_()
        self.info_dialog.activateWindow()

    def resizeEvent(self, event) -> None:  # noqa: N802
        """Scale the settings panel; shorten cut labels when the row is too narrow."""
        super().resizeEvent(event)
        width = self._panel_width or (RIGHT_PANEL_SMALL_WIDTH if self.width() < 1200
                                      else max(RIGHT_PANEL_MIN_WIDTH, round(self.width() * 0.26)))
        self.columns.setSizes([max(1, self.columns.width() - width), width])
        narrow = self.width() < 1450
        if narrow == self._narrow:
            return
        self._narrow = narrow
        for widget, full, short in self._short_labels:
            widget.setText(short if narrow else full)
        self.mode.setItemText(0, "" if narrow else "Keep Selected")
        self.mode.setItemText(1, "" if narrow else "Cut Selected")
        self.cut_card.setStyleSheet("QPushButton { padding-left:6px; padding-right:6px; }" if narrow else "QPushButton { padding-left:8px; padding-right:8px; }")
        self.sync_result_button()

    def activate(self) -> None:
        self.setFocus()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        if paths := [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]:
            event.acceptProposedAction()
            self.add_files([p for p in paths if Path(p).is_file()])

    def load_file(self, path) -> None:
        self.add_files([path])


    def shutdown(self) -> None:
        self.autosave()
        self._autosave.stop()
        self.track_view.stop()
        self.cancel()
        self.stop_proxy()
        self.ingest.shutdown()
        if self.controller is not None:
            self.controller.close()
            self.controller = None

    def hideEvent(self, event) -> None:  # noqa: N802
        self.usage_dialog.hide()
        if self.controller is not None and self.clip:
            self.controller.pause()
        super().hideEvent(event)


    def show_help(self) -> None:
        QMessageBox.information(self, "Editor controls", "\n".join((
            "Left click: move playhead", "Left double-click: add marker",
            "Right double-click: select / unselect section", "Drag a marker: move it",
            "Wheel: zoom    Shift+wheel: scroll", "",
            "Space: play / pause", "A or M: add marker    Delete: remove marker",
            "Left / Right: 1 s    with Shift: 10 s", ", and . : one frame",
            "Up / Down: previous / next marker", "+ and - : zoom    0: fit",
            "Ctrl+Z / Ctrl+Y: undo / redo", "S: save frame    Ctrl+S: save project")))
