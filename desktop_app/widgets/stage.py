"""The area the video lives in: libmpv's window takes the picture's own shape."""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QWidget


PAD = 4  # keeps the video inside the container's border
PARKED = 20000  # how far off to the side libmpv's window waits during a slide


class _Still(QWidget):
    """A frozen copy of the picture, which Qt can move and scale smoothly."""

    def __init__(self, fitter: "StageFitter") -> None:
        super().__init__(fitter.stage)
        self.fitter, self.image = fitter, QImage()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(self.fitter.target(self.width(), self.height()), self.image)


class StageFitter:
    """Fits `surface` into `stage` at the video's aspect ratio, inside a margin."""

    def __init__(self, stage: QWidget, surface: QWidget, size_of) -> None:
        self.stage, self.surface, self._size_of = stage, surface, size_of
        self.moved = None  # called after the picture changes place or size
        self.frozen = False
        self.shaped = None  # told whether the window matches the picture's shape
        self._still = _Still(self)
        self._timer = QTimer(stage)
        self._timer.timeout.connect(self.fit)
        self._timer.start(150)

    def target(self, stage_width: int, stage_height: int) -> QRect:
        window = self.stage.window()
        pad = 0 if window.isFullScreen() or window.property("mini") else PAD
        width = max(1, stage_width - 2 * pad)
        height = max(1, stage_height - 2 * pad)
        size = self._size_of()  # None fills the stage; empty means no picture
        if size is None:
            return QRect(pad, pad, width, height)
        if size.isEmpty():
            return QRect(pad + width // 2, pad + height // 2, 1, 1)
        fitted = QSize(size).scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio)
        return QRect(pad + (width - fitted.width()) // 2, pad + (height - fitted.height()) // 2,
                     fitted.width(), fitted.height())

    def freeze(self, image: QImage | None, final_width: int) -> None:
        """Show `image` in place of the video while the stage changes width.

        Resizing libmpv's window on every frame stutters, so it is resized once,
        out of sight, and brought back when the stage has settled.
        """
        if not self.frozen:
            if image is None or image.isNull():
                return
            self.frozen = True
            self._still.image = image
        self.surface.setGeometry(self.target(final_width, self.stage.height())
                                 .translated(PARKED, 0))
        self._still.setGeometry(self.stage.rect())
        self._still.show()

    def thaw(self) -> None:
        if self.frozen:
            self.frozen = False
            self.fit()
            self._still.hide()

    def _fill_window(self) -> None:
        """Stop libmpv drawing a hairline black bar left over from whole-pixel sizes."""
        size = self._size_of()
        fitted = size is not None and not size.isEmpty()  # the window has the video's shape
        if self.shaped is not None:
            self.shaped(fitted)

    def fit(self) -> None:
        if self.frozen:
            self._still.setGeometry(self.stage.rect())
            return
        self._fill_window()
        target = self.target(self.stage.width(), self.stage.height())
        if target != self.surface.geometry():
            self.surface.setGeometry(target)
            if self.moved is not None:
                self.moved()
