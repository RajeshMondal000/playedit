"""Three colour wheels: shadows, midtones and highlights."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QConicalGradient, QPainter, QRadialGradient
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

SIZE = 92


class _Wheel(QWidget):
    moved = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.point = (0.0, 0.0)  # x right, y up, inside the unit circle
        self.setFixedSize(SIZE, SIZE)
        self.setToolTip("Drag to tint; double-click to reset")

    def paintEvent(self, _) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        centre, radius = QPointF(SIZE / 2, SIZE / 2), SIZE / 2 - 4
        hues = QConicalGradient(centre, 0)
        for step in range(7):
            hues.setColorAt(step / 6, QColor.fromHsv(step * 60 % 360, 220, 230))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(hues)
        painter.drawEllipse(centre, radius, radius)
        fade = QRadialGradient(centre, radius)
        fade.setColorAt(0, QColor(128, 128, 128, 255))
        fade.setColorAt(1, QColor(128, 128, 128, 0))
        painter.setBrush(fade)
        painter.drawEllipse(centre, radius, radius)
        x, y = self.point
        painter.setPen(QColor("white"))
        painter.setBrush(QColor("black"))
        painter.drawEllipse(centre + QPointF(x * radius, -y * radius), 4, 4)

    def _drag(self, event) -> None:
        radius = SIZE / 2 - 4
        x = (event.position().x() - SIZE / 2) / radius
        y = (SIZE / 2 - event.position().y()) / radius
        length = max(1.0, math.hypot(x, y))
        self.point = (round(x / length, 3), round(y / length, 3))
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._drag(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self._drag(event)

    def mouseReleaseEvent(self, _) -> None:  # noqa: N802
        self.moved.emit()

    def mouseDoubleClickEvent(self, _) -> None:  # noqa: N802
        self.point = (0.0, 0.0)
        self.update()


class ColorWheels(QWidget):
    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.wheels = []
        for name in ("Shadows", "Midtones", "Highlights"):
            column, wheel = QVBoxLayout(), _Wheel()
            wheel.moved.connect(self.changed.emit)
            column.addWidget(wheel)
            column.addWidget(QLabel(name), 0, Qt.AlignmentFlag.AlignHCenter)
            row.addLayout(column)
            self.wheels.append(wheel)

    def value(self) -> list[float]:
        found = [float(v) for wheel in self.wheels for v in wheel.point]
        return found if any(found) else []

    def set_value(self, value) -> None:
        value = value if len(value) == 6 else [0.0] * 6
        for n, wheel in enumerate(self.wheels):
            wheel.point = (value[2 * n], value[2 * n + 1])
            wheel.update()
