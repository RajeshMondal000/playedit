"""The area the video lives in: libmpv's window takes the picture's own shape."""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtWidgets import QWidget


class StageFitter:
    """Fits `surface` into `stage` at the video's aspect ratio, against the top."""

    def __init__(self, stage: QWidget, surface: QWidget, size_of) -> None:
        self.stage, self.surface, self._size_of = stage, surface, size_of
        self.moved = None  # called after the picture changes place or size
        self._timer = QTimer(stage)
        self._timer.timeout.connect(self.fit)
        self._timer.start(150)

    def fit(self) -> None:
        width, height = self.stage.width(), self.stage.height()
        size = self._size_of()  # None fills the stage; empty means no picture
        if size is None:
            target = QRect(0, 0, width, height)
        elif size.isEmpty():
            target = QRect(width // 2, height // 2, 1, 1)
        else:
            fitted = QSize(size).scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio)
            # Top-aligned (except fullscreen, which fills): no gap under the header.
            top = (height - fitted.height()) // 2 if self.stage.window().isFullScreen() else 0
            target = QRect((width - fitted.width()) // 2, top,
                           fitted.width(), fitted.height())
        if target != self.surface.geometry():
            self.surface.setGeometry(target)
            if self.moved is not None:
                self.moved()
