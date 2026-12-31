"""Export edit controls, placed in the editor tabs, and titles rendered to images."""
from __future__ import annotations

import tempfile
import threading
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QSpinBox, QWidget)

from desktop_app.widgets.color_wheel import ColorWheels
from desktop_app.services.effects import (
    DEFAULTS, FILTERS, HARDWARE, TEN_BIT_HARDWARE, POSITIONS, clean_edits, filter_order, hardware_encoders)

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
SUB_COLORS = [("Default", ""), ("White", "&H00FFFFFF"), ("Yellow", "&H0000FFFF"),
              ("Cyan", "&H00FFFF00"), ("Green", "&H0000FF00"), ("Black", "&H00000000")]
# tab -> (section title, [(key, label, kind)])
SECTIONS = {
    "Video": ("Playback", [("speed", "Speed", (0.25, 4.0)), ("reverse", "Reverse", None),
                           ("stabilize", "Stabilize", None), ("encoder", "Encoder", "encoder")]),
    "Frame": ("Crop and resize", [
        ("aspect", "Aspect", ASPECTS), ("crop_left", "Crop left %", (0, 45)),
        ("crop_top", "Crop top %", (0, 45)), ("crop_right", "Crop right %", (0, 45)),
        ("crop_bottom", "Crop bottom %", (0, 45)),
        ("rotate", "Rotate", [(f"{d}°", d) for d in (0, 90, 180, 270)]),
        ("flip_h", "Flip horizontally", None), ("flip_v", "Flip vertically", None),
        ("size", "Output size", SIZES), ("out_w", "Custom width", (0, 7680)),
        ("out_h", "Custom height", (0, 4320)),
        ("fit", "Fit", [("Add bars", "pad"), ("Fill and crop", "fill")])]),
    "Color": ("Color", [
        ("brightness", "Brightness", (-100, 100)), ("contrast", "Contrast %", (0, 200)),
        ("saturation", "Saturation %", (0, 300)), ("gamma", "Gamma %", (10, 300)),
        ("exposure", "Exposure", (-100, 100)), ("temperature", "Temperature", (-100, 100)),
        ("tint", "Tint", (-100, 100)), ("shadows", "Shadows", (-100, 100)),
        ("highlights", "Highlights", (-100, 100)), ("curve", "Curve", CURVES),
        ("lut_file", "LUT", "LUT (*.cube *.3dl)"),
        ("wheels", "Color wheels", "wheels")]),
    "Effects": ("Effects", [
        ("blur", "Blur", (0, 20)), ("sharpen", "Sharpen", (0, 100)),
        ("grayscale", "Grayscale", None), ("vignette", "Vignette", None),
        ("transition", "Transition", TRANSITIONS), ("transition_s", "Length (s)", (0.2, 5.0)),
        ("key_color", "Chroma key", [("Off", ""), ("Green", "green"), ("Blue", "blue")]),
        ("key_strength", "Key strength", (1, 100)), ("key_bg", "Background", VIDEO),
        ("filters", "Filter order (drag; untick to skip)", "filters")]),
    "Audio": ("Sound", [
        ("volume", "Volume %", (0, 400)), ("audio_delay", "Delay (s)", (-30.0, 30.0)),
        ("mute", "Remove audio", None),
        ("normalize", "Normalize", None), ("fade_in", "Fade in (s)", (0.0, 30.0)),
        ("fade_out", "Fade out (s)", (0.0, 30.0)), ("audio_file", "Replace with", MEDIA),
        ("music", "Music", MEDIA), ("music_volume", "Music volume %", (0, 200)),
        ("duck", "Duck music", None)]),
    "Subtitles": ("Subtitles", [
        ("subs", "Action", [("Remove", ""), ("Keep as track", "copy"), ("Burn in", "burn")]),
        ("sub_track", "Track (0 = first)", (0, 32)),
        ("sub_file", "Burn from file", "Subtitles (*.srt *.ass *.ssa *.vtt)"),
        ("sub_size", "Burn size (0 = default)", (0, 72)),
        ("sub_color", "Burn colour", SUB_COLORS),
        ("sub_margin", "Height from bottom % (0 = default)", (0, 90))]),
    "Overlay": ("Text, image and picture-in-picture", [
        ("text", "Text", "text"), ("text_pos", "Text position", PLACES),
        ("text_size", "Text height %", (2, 25)), ("text_from", "Show from (s)", (0.0, 1e5)),
        ("text_to", "Until (s, 0 = end)", (0.0, 1e5)),
        ("image", "Image", "Images (*.png *.jpg *.jpeg *.webp *.bmp)"),
        ("image_pos", "Image position", PLACES), ("image_width", "Image width %", (1, 100)),
        ("image_opacity", "Opacity %", (5, 100)), ("pip_file", "PiP video", VIDEO),
        ("pip_pos", "PiP position", PLACES), ("pip_width", "PiP width %", (10, 90))]),
    "Export": ("Cover frame (MP4 / MOV)", [("cover", "Embed cover", None),
                                           ("cover_at", "Frame at (s)", (0.0, 1e5))]),
}


class _EncoderCombo(QComboBox):
    """Testing the hardware takes seconds, so it runs in the background on first use."""

    def __init__(self) -> None:
        super().__init__()
        self._thread: threading.Thread | None = None
        self._found: tuple[str, ...] | None = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._collect)

    def load(self) -> None:
        if self._thread is not None:
            return

        found, ten_bit = [], getattr(self, "ten_bit", False)
        self._found = found

        def check():
            found.extend(hardware_encoders(ten_bit))

        self._thread = threading.Thread(target=check, daemon=True)
        self._thread.start()
        self.addItem("Checking hardware…")
        self.model().item(self.count() - 1).setEnabled(False)
        self._timer.start(100)

    def _collect(self) -> None:
        if self._thread is None or self._thread.is_alive():
            return
        self._timer.stop()
        found = self._found or ()
        for index in range(self.count() - 1, 0, -1):  # keep "Software" at the top
            if self.itemData(index) not in found:
                self.removeItem(index)  # the placeholder, or an encoder this PC lacks
        for name in found:
            if self.findData(name) < 0:
                self.addItem(name, name)

    def set_depth(self, ten_bit: bool) -> None:
        """Offer only the encoders that can write the chosen bit depth."""
        if ten_bit == getattr(self, "ten_bit", False):
            return
        self.ten_bit = ten_bit
        self._timer.stop()
        self._thread = None
        if ten_bit and self.currentData() and self.currentData() not in TEN_BIT_HARDWARE:
            self.setCurrentIndex(0)
        for index in range(self.count() - 1, 0, -1):
            if index != self.currentIndex():
                self.removeItem(index)
        if self.currentData():
            self.load()

    def choose(self, value: str) -> None:
        """Select a stored encoder at once; the check removes it if it does not work here."""
        if value in HARDWARE and self.findData(value) < 0:
            self.addItem(value, value)
        self.setCurrentIndex(max(0, self.findData(value)))
        if value:
            self.load()

    def showPopup(self) -> None:  # noqa: N802
        self.load()
        super().showPopup()


class _FilterList(QListWidget):
    """As tall as its rows, whatever the theme's row height, so nothing scrolls inside it."""

    def fit(self) -> None:
        rows = sum(self.sizeHintForRow(i) for i in range(self.count()))
        self.setFixedHeight(rows + 2 * self.frameWidth() + 16)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.fit()


class EditFields(QObject):
    """Every edit control; ``changed`` fires when the person alters one."""

    changed = Signal()

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self._fields: dict = {}
        self._filling = False

    def build(self, tab: str, layout) -> None:
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)  # name above its control
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addLayout(form)
        for key, label, kind in SECTIONS[tab][1]:
            field = self._field(key, kind)
            if isinstance(field, QCheckBox):  # its name sits beside the tick
                field.setText(label)
                form.addRow(field)
            else:
                form.addRow(label, field)

    def _emit(self, *_) -> None:
        if not self._filling:
            self.changed.emit()

    def _field(self, key, kind) -> QWidget:
        if kind == "wheels":
            widget = ColorWheels()
            widget.changed.connect(self._emit)
            self._fields[key] = widget.value, widget.set_value
        elif kind == "filters":
            widget = self._filter_list()
        elif kind is None:
            widget = QCheckBox()
            widget.toggled.connect(self._emit)
            self._fields[key] = widget.isChecked, widget.setChecked
        elif isinstance(kind, tuple):
            widget = QDoubleSpinBox() if isinstance(kind[0], float) else QSpinBox()
            widget.setRange(*kind)
            if key == "speed":
                widget.setSingleStep(0.25)
            widget.valueChanged.connect(self._emit)
            self._fields[key] = widget.value, widget.setValue
        elif isinstance(kind, list) or kind == "encoder":
            widget = _EncoderCombo() if kind == "encoder" else QComboBox()
            if kind == "encoder":
                self.encoder = widget
            for text, data in ([("Software", "")] if kind == "encoder" else kind):
                widget.addItem(text, data)

            def write(value, box=widget):
                if isinstance(box, _EncoderCombo):
                    box.choose(value)
                else:
                    box.setCurrentIndex(max(0, box.findData(value)))

            widget.currentIndexChanged.connect(self._emit)
            self._fields[key] = widget.currentData, write
        else:
            line = QLineEdit()
            line.setMinimumWidth(40)  # lets the panel stay narrow
            line.textChanged.connect(self._emit)
            self._fields[key] = line.text, line.setText
            if kind == "text":
                return line
            widget = QWidget()
            row = QHBoxLayout(widget)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(line, 1)
            browse = QPushButton("…")
            browse.setObjectName("plain")
            browse.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            browse.setToolTip("Browse")
            row.addWidget(browse)

            def pick(*_):
                if chosen := QFileDialog.getOpenFileName(self.parent(), "Choose file", "", kind)[0]:
                    line.setText(chosen)

            browse.clicked.connect(pick)
        return widget

    def _filter_list(self) -> QListWidget:
        box = _FilterList()
        box.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        box.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        def write(value):
            box.clear()
            for name, on in filter_order(value):
                item = QListWidgetItem(FILTERS[name])
                item.setData(Qt.ItemDataRole.UserRole, name)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                box.addItem(item)
            box.fit()

        def read():
            items = [box.item(i) for i in range(box.count())]
            return [[i.data(Qt.ItemDataRole.UserRole), i.checkState() == Qt.CheckState.Checked]
                    for i in items]

        box.itemChanged.connect(self._emit)
        box.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, self._emit))
        self._fields["filters"] = read, write
        return box

    def fill(self, edits: dict) -> None:
        self._filling = True
        for key, (_, write) in self._fields.items():
            write(edits.get(key, DEFAULTS[key]))
        self._filling = False

    def values(self) -> dict:
        return clean_edits({key: read() for key, (read, _) in self._fields.items()})


@lru_cache(maxsize=1)
def _title_folder() -> tempfile.TemporaryDirectory:
    """One folder per run; Python deletes it on exit."""
    return tempfile.TemporaryDirectory(prefix="playedit_", ignore_cleanup_errors=True)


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
    target = Path(_title_folder().name) / f"{uuid4().hex}.png"
    image.save(str(target))
    return str(target)
