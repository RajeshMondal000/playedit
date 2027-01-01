"""One dialog for every kind of image export."""
import io

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
                               QSpinBox)

from desktop_app.services import image_ops as ops
from desktop_app.services.image_ops import PRESETS


class ExportDialog(QDialog):
    def __init__(self, parent, count: int, suffix: str, sample=None, keep=None, full=None):
        super().__init__(parent)
        self.setWindowTitle("Export image")
        form = QFormLayout(self)
        self.scope, self.preset, self.format = QComboBox(), QComboBox(), QComboBox()
        self.scope.addItems(["This picture"] + ([f"All {count} open pictures"] if count > 1 else []))
        self.preset.addItems(["Custom", *PRESETS])
        self.format.addItems([".png", ".jpg", ".webp", ".tif", ".bmp", ".gif", ".ico"])
        self.format.setCurrentText(suffix)
        self.edge, self.quality, self.limit = QSpinBox(), QSpinBox(), QSpinBox()
        for box, low, high, value in ((self.edge, 0, 30000, 0), (self.quality, 1, 100, 92),
                                      (self.limit, 0, 100000, 0)):
            box.setRange(low, high)
            box.setValue(value)
        self.edge.setSpecialValueText("Original")
        self.limit.setSpecialValueText("No limit")
        self.mark = QLineEdit(placeholderText="Optional")
        for label, widget in (("Export", self.scope), ("Preset", self.preset), ("Format", self.format),
                              ("Longest side (px)", self.edge), ("Quality (JPEG/WebP)", self.quality),
                              ("Max size in KB (JPEG/WebP)", self.limit), ("Watermark", self.mark)):
            form.addRow(label, widget)
        self.sample, self.full = sample, full  # edited preview picture and full output size
        self.background = QComboBox()
        self.background.addItem("White", "white")
        self.background.addItem("Black", "black")
        form.addRow("Transparent areas become", self.background)
        self.background_label = form.labelForField(self.background)
        profile = QLabel(ops.profile_name(keep or {}))
        profile.setWordWrap(True)
        form.addRow("Colour profile", profile)
        self.view = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.estimate = QLabel()
        form.addRow(self.view)
        form.addRow("Estimated size", self.estimate)
        self._later = QTimer(self, singleShot=True, interval=250)
        self._later.timeout.connect(self.refresh)
        for signal in (self.format.currentTextChanged, self.background.currentTextChanged,
                       self.edge.valueChanged, self.quality.valueChanged,
                       self.limit.valueChanged, self.mark.textChanged):
            signal.connect(lambda *_: self._later.start())
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.preset.currentTextChanged.connect(self._fill)
        self.refresh()

    def refresh(self) -> None:
        """Preview of the current picture and a rough size worked out from it."""
        suffix = self.format.currentText()
        see_through = (self.sample is not None and self.sample.mode == "RGBA"
                       and self.sample.getchannel("A").getextrema()[0] < 255)
        flat = see_through and suffix in (".jpg", ".bmp")
        self.background.setVisible(flat)
        self.background_label.setVisible(flat)
        if self.sample is None:
            return
        try:
            image, (width, height) = self.sample.copy(), self.full
            if edge := self.edge.value():
                scale = min(1, edge / max(width, height))
                width, height = width * scale, height * scale
                image.thumbnail((edge, edge))
            if mark := self.mark.text().strip():
                image = ops.watermark(image, mark)
            if flat:
                image = ops.flatten(image, self.background.currentData())
            kind = ops.FORMATS[suffix]
            shown = ops.flatten(image) if kind in ("JPEG", "BMP") else image
            buffer = io.BytesIO()
            shown.save(buffer, kind, quality=self.quality.value())
            size = buffer.tell() * max(1, width * height / (shown.width * shown.height)) / 1024
            if self.limit.value() and suffix in (".jpg", ".webp"):
                size = min(size, self.limit.value())
            buffer = io.BytesIO()
            picture = image.copy()
            if flat:
                picture = shown.copy()
            picture.thumbnail((320, 200))
            picture.save(buffer, "PNG")
            view = QPixmap()
            view.loadFromData(buffer.getvalue())
            self.view.setPixmap(view)
            self.estimate.setText(f"about {size:,.0f} KB, {width:.0f} × {height:.0f} (rough)")
        except (OSError, ValueError, KeyError):
            self.estimate.setText("Not available for these settings")

    def _fill(self, name):
        if name in PRESETS:
            suffix, edge, quality = PRESETS[name]
            self.format.setCurrentText(suffix)
            self.edge.setValue(edge)
            self.quality.setValue(quality)
