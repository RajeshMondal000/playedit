"""Building blocks of the Image Editor panel: collapsible sections and adjustment rows."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (QAbstractSlider, QAbstractSpinBox, QComboBox, QDoubleSpinBox, QHBoxLayout,
                               QLabel, QPushButton, QSlider, QVBoxLayout, QWidget)

# internal name: (label, shown units per slider step, decimals, suffix, tooltip)
ADJUSTMENTS = {
    "exposure": ("Exposure", .01, 2, " EV", "Overall light, in camera stops"),
    "brightness": ("Brightness", 1, 0, "", "Lifts or lowers every tone equally"),
    "contrast": ("Contrast", 1, 0, "", "Difference between dark and light"),
    "highlights": ("Highlights", 1, 0, "", "Brighter parts of the picture"),
    "shadows": ("Shadows", 1, 0, "", "Darker parts of the picture"),
    "white_point": ("Whites", 1, 0, "", "Where tones become pure white"),
    "black_point": ("Blacks", 1, 0, "", "Where tones become pure black"),
    "gamma": ("Gamma", 1, 0, "", "Midtones, leaving black and white alone"),
    "temperature": ("Temperature", 1, 0, "", "Cooler (blue) to warmer (orange)"),
    "tint": ("Tint", 1, 0, "", "Green to magenta"),
    "saturation": ("Saturation", 1, 0, " %", "Strength of all colours"),
    "vibrance": ("Vibrance", 1, 0, " %", "Strengthens muted colours first"),
    "hue": ("Hue", 1.8, 0, "°", "Turns every colour around the wheel"),
    "red": ("Red", 1, 0, " %", "Red channel"),
    "green": ("Green", 1, 0, " %", "Green channel"),
    "blue": ("Blue", 1, 0, " %", "Blue channel"),
    "clarity": ("Clarity", 1, 0, "", "Local contrast"),
    "sharpness": ("Sharpening", 1, 0, "", "Crisper edges"),
    "denoise": ("Noise reduction", 1, 0, "", "Smooths grain and speckles"),
    "vignette": ("Vignette", 1, 0, "", "Darkens the corners"),
}


class Section(QWidget):
    """A titled group that can be folded away."""

    def __init__(self, parent_layout, title: str, open_: bool = True) -> None:
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.header = QPushButton()
        self.header.setObjectName("section")
        self.header.setStyleSheet("QPushButton#section { text-align:left; font-weight:700; border:none;"
                                  " background:transparent; padding:5px 0; }")
        self.header.setCheckable(True)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.body = QWidget()
        self.layout_ = QVBoxLayout(self.body)
        self.layout_.setContentsMargins(0, 0, 0, 6)
        outer.addWidget(self.header)
        outer.addWidget(self.body)
        self.title = title
        self.header.setToolTip(f"{title}: click to expand or collapse these controls")
        self.header.toggled.connect(self._show)
        self.header.setChecked(open_)
        self._show(open_)
        parent_layout.addWidget(self)

    def _show(self, open_: bool) -> None:
        self.body.setVisible(open_)
        self.header.setText(("▾  " if open_ else "▸  ") + self.title)


class AdjustRow(QWidget):
    """Name, typed value, reset button and slider for one adjustment."""

    def __init__(self, name: str, one_sided: bool, moved, released) -> None:
        super().__init__()
        label, self.unit, decimals, suffix, tip = ADJUSTMENTS[name]
        self.setToolTip(tip)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 2)
        layout.setSpacing(1)
        top = QHBoxLayout()
        top.addWidget(QLabel(label))
        top.addStretch(1)
        low = 0 if one_sided else -100
        self.box = QDoubleSpinBox()
        self.box.setDecimals(decimals)
        self.box.setRange(low * self.unit, 100 * self.unit)
        self.box.setSingleStep(max(self.unit, 10 ** -decimals))
        self.box.setSuffix(suffix)
        self.box.setKeyboardTracking(False)
        self.box.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.box.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.box.setFixedWidth(82)
        self.box.setAccessibleName(label)
        self.box.setToolTip(tip)
        top.addWidget(self.box)
        reset = QPushButton("↺")
        reset.setToolTip(f"Reset {label}")
        reset.setStyleSheet("padding:0; min-width:24px; max-width:24px; min-height:22px;")
        reset.clicked.connect(lambda *_: self.slider.setValue(0))
        top.addWidget(reset)
        layout.addLayout(top)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(low, 100)
        self.slider.setAccessibleName(label)
        self.slider.setToolTip(tip)
        self.slider.valueChanged.connect(self._slid)
        self.slider.valueChanged.connect(moved)
        self.slider.sliderReleased.connect(released)
        self.box.valueChanged.connect(lambda v: self.slider.setValue(round(v / self.unit)))
        layout.addWidget(self.slider)

    def _slid(self, value: int) -> None:
        self.box.blockSignals(True)
        self.box.setValue(value * self.unit)
        self.box.blockSignals(False)

    def show_value(self, value: int) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self._slid(value)


class NoWheel(QObject):
    """Scrolling over a control scrolls the panel and never changes the value."""

    def guard(self, root: QWidget) -> None:
        for widget in root.findChildren(QWidget):
            if isinstance(widget, (QAbstractSpinBox, QComboBox)) or (
                    isinstance(widget, QAbstractSlider) and widget.metaObject().className() != "QScrollBar"):
                widget.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Wheel:
            event.ignore()
            return True
        return False
