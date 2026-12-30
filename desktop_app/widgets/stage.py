"""The area the video lives in: libmpv's window takes the picture's own shape."""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QPainterPath, QRegion
from PySide6.QtWidgets import QWidget


PAD, RADIUS = 8, 12


class StageFitter:
    """Fits `surface` into `stage` at the video's aspect ratio, inside a margin."""

    _shape = None

    def __init__(self, stage: QWidget, surface: QWidget, size_of) -> None:
        self.stage, self.surface, self._size_of = stage, surface, size_of
        self.moved = None  # called after the picture changes place or size
        self._timer = QTimer(stage)
        self._timer.timeout.connect(self.fit)
        self._timer.start(150)

    def fit(self) -> None:
        full = self.stage.window().isFullScreen()
        pad = 0 if full else PAD  # the video stays inside its box on every side
        width = max(1, self.stage.width() - 2 * pad)
        height = max(1, self.stage.height() - 2 * pad)
        size = self._size_of()  # None fills the stage; empty means no picture
        if size is None:
            target = QRect(pad, pad, width, height)
        elif size.isEmpty():
            target = QRect(pad + width // 2, pad + height // 2, 1, 1)
        else:
            fitted = QSize(size).scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio)
            target = QRect(pad + (width - fitted.width()) // 2, pad + (height - fitted.height()) // 2,
                           fitted.width(), fitted.height())
        if target != self.surface.geometry():
            self.surface.setGeometry(target)
            if self.moved is not None:
                self.moved()
        shape = (target.size(), full)
        if shape != self._shape:  # round the corners of libmpv's window
            self._shape = shape
            if full or target.width() <= 2 * RADIUS:
                self.surface.clearMask()
            else:
                path = QPainterPath()
                path.addRoundedRect(QRectF(0, 0, target.width(), target.height()), RADIUS, RADIUS)
                self.surface.setMask(QRegion(path.toFillPolygon().toPolygon()))
