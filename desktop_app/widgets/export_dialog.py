"""One dialog for every kind of image export."""
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QSpinBox

from desktop_app.services.image_ops import PRESETS


class ExportDialog(QDialog):
    def __init__(self, parent, count: int, suffix: str):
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
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.preset.currentTextChanged.connect(self._fill)

    def _fill(self, name):
        if name in PRESETS:
            suffix, edge, quality = PRESETS[name]
            self.format.setCurrentText(suffix)
            self.edge.setValue(edge)
            self.quality.setValue(quality)
