"""Ambient light: the window backdrop takes on the colours of the playing video.

The video keeps its own shape inside a "stage", so the space around it is the
window backdrop rather than black bars, and a soft fade joins it to the header.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

BASE = {False: ("#123c40", "#101828", "#4a2a1c"),  # dark
        True: ("#c9efe0", "#f7f1e4", "#ffd5b5")}   # light
FADE_HEIGHT = 64


def _mix(a: QColor, b: QColor, amount: float) -> QColor:
    return QColor(*(round(x + (y - x) * amount) for x, y in
                    zip((a.red(), a.green(), a.blue()), (b.red(), b.green(), b.blue()))))


def backdrop_colors(light: bool, ambient=None) -> list[QColor]:
    """Left, middle and right colours. `ambient` is (left, right) from the video.

    Only the hue and richness come from the video; the theme fixes the lightness.
    """
    colors = [QColor(name) for name in BASE[light]]
    if ambient is None:
        return colors
    left, right = ambient
    middle = _mix(left, right, 0.5)

    def tone(seen: QColor, lightness: float) -> QColor:
        hue, saturation, _, _ = seen.getHslF()
        return QColor.fromHslF(max(hue, 0.0), min(1.0, saturation * 1.2) * (0.85 if light else 0.7),
                               lightness)

    levels = (0.83, 0.90, 0.83) if light else (0.18, 0.10, 0.18)
    return [_mix(base, tone(seen, level), 0.8)
            for base, seen, level in zip(colors, (left, middle, right), levels)]


def paint_backdrop(painter: QPainter, width: int, height: int, colors: list[QColor]) -> None:
    gradient = QLinearGradient(0, 0, width, height)
    for at, shade in zip((0, .5, 1), colors):
        gradient.setColorAt(at, shade)
    painter.fillRect(0, 0, width, height, gradient)


def edge_colors(frame) -> tuple[QColor, QColor] | None:
    """Average colour of the left and right thirds of a libmpv bgr0 frame."""
    try:
        width, height, stride = frame["w"], frame["h"], frame["stride"]
        data = frame["data"]
        sides = []
        for first in (0, width * 2 // 3):
            total, count = [0, 0, 0], 0
            for y in range(height // 24, height, max(1, height // 12)):
                for x in range(first, first + width // 3, max(1, width // 36)):
                    at = y * stride + x * 4
                    total[0] += data[at + 2]
                    total[1] += data[at + 1]
                    total[2] += data[at]
                    count += 1
            sides.append(QColor(*(value // count for value in total)))
        return sides[0], sides[1]
    except (KeyError, TypeError, IndexError, ZeroDivisionError):
        return None


class AmbientLight(QObject):
    """Samples the video about once a second and eases towards its colours."""

    changed = Signal()
    _sampled = Signal(object)

    def __init__(self, page) -> None:
        super().__init__(page)
        self._page = page
        self.colors = None  # (left, right) now on screen
        self._target = None
        self._waiting = False
        self._position = None
        self._sampled.connect(self._arrived)  # queued: samples come from libmpv's thread
        self._sample = QTimer(self)
        self._sample.timeout.connect(self.sample)
        self._sample.start(900)
        self._ease = QTimer(self)
        self._ease.timeout.connect(self._step)

    def sample(self) -> None:
        page, controller = self._page, self._page.controller
        if not page.has_video():
            self._position = None
            if self.colors is not None:
                self.colors = self._target = None
                self.changed.emit()
            return
        if (self._waiting or not page.isVisible() or page.window().isMinimized()
                or not controller.is_loaded or controller.position == self._position):
            return
        self._position = controller.position
        self._waiting = True
        try:
            controller.grab_frame(lambda frame: self._sampled.emit(
                edge_colors(frame) if frame else None))
        except Exception:
            self._waiting = False  # the backdrop simply stays as it is

    def _arrived(self, colors) -> None:
        self._waiting = False
        if colors is None or not self._page.has_video():
            return
        self._target = colors
        if self.colors is None:
            self.colors = tuple(QColor(c) for c in colors)
            self.changed.emit()
        else:
            self._ease.start(70)

    def _step(self) -> None:
        if self.colors is None or self._target is None:
            self._ease.stop()
            return
        moved = []
        for now, goal in zip(self.colors, self._target):
            close = max(abs(now.red() - goal.red()), abs(now.green() - goal.green()),
                        abs(now.blue() - goal.blue())) < 6
            moved.append(QColor(goal) if close else _mix(now, goal, 0.18))
        done = all(a == b for a, b in zip(moved, self._target))
        self.colors = tuple(moved)
        self.changed.emit()
        if done:
            self._ease.stop()


class TopFade(QWidget):
    """Melts the top of the video into the header.

    Ordinary widgets cannot be blended over libmpv's native window, so this is a
    click-through translucent window, like the player controls.
    """

    def __init__(self, page: QWidget, stage: QWidget, backdrop) -> None:
        super().__init__(page, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._page, self._stage, self._backdrop = page, stage, backdrop
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.sync)
        self._timer.start(50)

    def sync(self) -> None:
        window = self._page.window()
        active = QApplication.activeWindow()
        if (not self._stage.isVisible() or window.isMinimized() or window.isFullScreen()
                or not self._page.has_video()
                or active not in (window, self._page.overlay, self._page.top_overlay)):
            self.hide()
            return
        target = QRect(self._stage.mapToGlobal(QPoint(0, 0)), self._stage.size())
        target.setHeight(FADE_HEIGHT)
        if target != self.geometry():
            self.setGeometry(target)
            self.update()
        if not self.isVisible():
            self.show()
            for controls in (self._page.top_overlay, self._page.overlay):
                if controls.isVisible():
                    controls.raise_()

    def paintEvent(self, event) -> None:  # noqa: N802
        window = self._page.window()
        ratio = self.devicePixelRatioF()
        layer = QPixmap(self.size() * ratio)
        layer.setDevicePixelRatio(ratio)
        layer.fill(Qt.GlobalColor.transparent)
        painter = QPainter(layer)
        painter.translate(window.mapToGlobal(QPoint(0, 0)) - self.mapToGlobal(QPoint(0, 0)))
        paint_backdrop(painter, window.width(), window.height(), self._backdrop())
        painter.resetTransform()
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        mask = QLinearGradient(0, 0, 0, self.height())
        for at, alpha in ((0, 255), (0.25, 205), (0.6, 80), (1, 0)):
            mask.setColorAt(at, QColor(0, 0, 0, alpha))
        painter.fillRect(self.rect(), mask)
        painter.end()
        QPainter(self).drawPixmap(0, 0, layer)
