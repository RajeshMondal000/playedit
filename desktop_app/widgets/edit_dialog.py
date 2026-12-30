"""The export edits dialog, and titles rendered to images for FFmpeg to overlay."""
from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLineEdit, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from desktop_app.services.effects import DEFAULTS, POSITIONS, clean_edits, hardware_encoders

PLACES = [(name.replace("_", " ").title(), name) for name in POSITIONS]
ASPECTS = [("Original", ""), *((a, a) for a in ("16:9", "9:16", "1:1", "4:5", "4:3"))]
SIZES = [("Automatic", ""), *((s.replace("x", " × "), s) for s in
                              ("1920x1080", "1280x720", "1080x1920", "1080x1080", "1080x1350"))]
MEDIA = "Media (*.mp3 *.m4a *.aac *.wav *.flac *.ogg *.mp4 *.mkv)"
CURVES = [("None", ""), *((n.replace("_", " ").title(), n) for n in
                          ("vintage", "lighter", "darker", "increase_contrast", "strong_contrast"))]
TRANSITIONS = [("None", ""), ("Crossfade", "fade"), ("Fade to black", "fadeblack"),
               ("Dissolve", "dissolve"), ("Wipe left", "wipeleft"), ("Wipe right", "wiperight"),
               ("Slide left", "slideleft"), ("Circle open", "circleopen")]
VIDEO = "Video or image (*.mp4 *.mkv *.mov *.webm *.avi *.png *.jpg *.jpeg *.webp)"
TABS = {
    "Video": [("speed", "Speed", (0.25, 4.0)), ("brightness", "Brightness", (-100, 100)),
              ("contrast", "Contrast %", (0, 200)), ("saturation", "Saturation %", (0, 300)),
              ("gamma", "Gamma %", (10, 300)), ("blur", "Blur", (0, 20)),
              ("sharpen", "Sharpen", (0, 100)), ("grayscale", "Grayscale", None),
              ("vignette", "Vignette", None), ("encoder", "Hardware encoder", "encoder")],
    "Frame": [("aspect", "Crop to aspect", ASPECTS), ("crop_left", "Crop left %", (0, 45)),
              ("crop_top", "Crop top %", (0, 45)), ("crop_right", "Crop right %", (0, 45)),
              ("crop_bottom", "Crop bottom %", (0, 45)),
              ("rotate", "Rotate", [(f"{d}°", d) for d in (0, 90, 180, 270)]),
              ("flip_h", "Flip horizontally", None), ("flip_v", "Flip vertically", None),
              ("size", "Output size", SIZES), ("out_w", "Custom width", (0, 7680)),
              ("out_h", "Custom height", (0, 4320)),
              ("fit", "Fit", [("Add bars", "pad"), ("Fill and crop", "fill")])],
    "Color": [("temperature", "Temperature", (-100, 100)), ("tint", "Tint (green / magenta)", (-100, 100)),
              ("exposure", "Exposure", (-100, 100)), ("shadows", "Shadows", (-100, 100)),
              ("highlights", "Highlights", (-100, 100)), ("curve", "Curve preset", CURVES)],
    "Compose": [("transition", "Transition between sections", TRANSITIONS),
                ("transition_s", "Transition length (s)", (0.2, 5.0)),
                ("reverse", "Reverse", None), ("stabilize", "Stabilize", None),
                ("pip_file", "Picture-in-picture", VIDEO), ("pip_pos", "PiP position", PLACES),
                ("pip_width", "PiP width %", (10, 90)),
                ("key_color", "Chroma key", [("Off", ""), ("Green", "green"), ("Blue", "blue")]),
                ("key_strength", "Key strength", (1, 100)),
                ("key_bg", "New background (else keys PiP)", VIDEO)],
    "Audio": [("volume", "Volume %", (0, 400)), ("mute", "Remove audio", None),
              ("normalize", "Normalize loudness", None), ("fade_in", "Fade in (s)", (0.0, 30.0)),
              ("fade_out", "Fade out (s)", (0.0, 30.0)), ("audio_file", "Replace with", MEDIA),
              ("music", "Background music", MEDIA), ("music_volume", "Music volume %", (0, 200)),
              ("duck", "Lower music during sound", None)],
    "Subtitles": [("subs", "Subtitles", [("Remove", ""), ("Keep as track", "copy"),
                                         ("Burn into video", "burn")]),
                  ("sub_track", "Track (0 = default)", (0, 32)),
                  ("sub_file", "Burn from file", "Subtitles (*.srt *.ass *.ssa *.vtt)")],
    "Overlay": [("text", "Text", "text"), ("text_pos", "Text position", PLACES),
                ("text_size", "Text height %", (2, 25)), ("text_from", "Show from (s)", (0.0, 1e5)),
                ("text_to", "Until (s, 0 = end)", (0.0, 1e5)),
                ("image", "Image / logo", "Images (*.png *.jpg *.jpeg *.webp *.bmp)"),
                ("image_pos", "Image position", PLACES), ("image_width", "Image width %", (1, 100)),
                ("image_opacity", "Opacity %", (5, 100)), ("cover", "Embed cover (MP4/MOV)", None),
                ("cover_at", "Cover frame at (s)", (0.0, 1e5))],
}


class EditDialog(QDialog):
    def __init__(self, parent, edits: dict) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edits (applied to every export)")
        self._fields: dict = {}
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        for title, fields in TABS.items():
            page = QWidget()
            form = QFormLayout(page)
            for key, label, kind in fields:
                form.addRow(label, self._field(key, kind))
            tabs.addTab(page, title)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel
                                   | QDialogButtonBox.StandardButton.Reset)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Reset).clicked.connect(
            lambda *_: self._fill(DEFAULTS))
        layout.addWidget(buttons)
        self._fill(clean_edits(edits))

    def _field(self, key, kind) -> QWidget:
        if kind is None:
            widget = QCheckBox()
            self._fields[key] = widget.isChecked, widget.setChecked
        elif isinstance(kind, tuple):
            widget = QDoubleSpinBox() if isinstance(kind[0], float) else QSpinBox()
            widget.setRange(*kind)
            self._fields[key] = widget.value, widget.setValue
        elif isinstance(kind, list) or kind == "encoder":
            widget = QComboBox()
            items = kind if isinstance(kind, list) else \
                [("Off (software)", ""), *((n, n) for n in hardware_encoders())]
            for text, data in items:
                widget.addItem(text, data)
            self._fields[key] = widget.currentData, \
                lambda v, w=widget: w.setCurrentIndex(max(0, w.findData(v)))
        else:
            line = QLineEdit()
            self._fields[key] = line.text, line.setText
            if kind == "text":
                return line
            widget = QWidget()
            row = QHBoxLayout(widget)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(line)
            browse = QPushButton("Browse…")
            row.addWidget(browse)

            def pick(*_):
                if chosen := QFileDialog.getOpenFileName(self, "Choose file", "", kind)[0]:
                    line.setText(chosen)

            browse.clicked.connect(pick)
        return widget

    def _fill(self, edits: dict) -> None:
        for key, (_, write) in self._fields.items():
            write(edits[key])

    def values(self) -> dict:
        return clean_edits({key: read() for key, (read, _) in self._fields.items()})


def render_text(text: str, width: int, height: int, percent: int) -> str:
    """White outlined text on a transparent PNG, sized for the output video."""
    font = QFont()
    font.setBold(True)
    font.setPixelSize(max(8, height * percent // 100))
    probe = QImage(1, 1, QImage.Format.Format_ARGB32)
    painter = QPainter(probe)
    painter.setFont(font)
    flags = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap
    box = painter.boundingRect(QRect(0, 0, int(width * 0.9), height), flags, text)
    painter.end()
    image = QImage(box.width() + 8, box.height() + 8, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setFont(font)
    for colour, dx, dy in [("black", x, y) for x in (-2, 0, 2) for y in (-2, 0, 2)] + [("white", 0, 0)]:
        painter.setPen(QColor(colour))
        painter.drawText(image.rect().translated(dx, dy), flags, text)
    painter.end()
    target = Path(tempfile.mkdtemp(prefix="playedit_")) / "text.png"
    image.save(str(target))
    return str(target)
