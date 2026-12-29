"""Ambient light: the window backdrop takes on the colours of the playing video.

The video keeps its own shape inside a "stage", so the space around it is the
window backdrop rather than black bars. A soft fade above the picture, never on
top of it, joins the header to the video.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap

BASE = {False: ("#123c40", "#101828", "#4a2a1c"),  # dark
        True: ("#c9efe0", "#f7f1e4", "#ffd5b5")}   # light
FADE_HEIGHT = 20  # lower part of the header that fades into the picture
TOP_PARTS = 8  # colours taken along the top edge of the picture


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


def paint_fade(painter: QPainter, picture: QRect, top, light: bool, ratio: float) -> None:
    """Fade into the picture's top edge, entirely above the picture.

    `top` is the colours along that edge, or None for a plain soft shade.
    """
    layer = QPixmap(int(picture.width() * ratio), int(FADE_HEIGHT * ratio))
    layer.setDevicePixelRatio(ratio)
    layer.fill(Qt.GlobalColor.transparent)
    paint = QPainter(layer)
    area = QRect(0, 0, picture.width(), FADE_HEIGHT)
    if top:
        across = QLinearGradient(0, 0, picture.width(), 0)
        for index, shade in enumerate(top):
            across.setColorAt((index + 0.5) / len(top), shade)
        paint.fillRect(area, across)
    else:
        paint.fillRect(area, QColor(0, 0, 0, 70 if light else 150))
    paint.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    down = QLinearGradient(0, 0, 0, FADE_HEIGHT)
    for at, alpha in ((0, 0), (0.35, 35), (0.7, 130), (1, 255)):
        down.setColorAt(at, QColor(0, 0, 0, alpha))
    paint.fillRect(area, down)
    soft = min(0.04, 40 / max(1, picture.width()))  # no hard corners at the sides
    sides = QLinearGradient(0, 0, picture.width(), 0)
    for at, alpha in ((0, 0), (soft, 255), (1 - soft, 255), (1, 0)):
        sides.setColorAt(at, QColor(0, 0, 0, alpha))
    paint.fillRect(area, sides)
    paint.end()
    painter.drawPixmap(picture.left(), picture.top() - FADE_HEIGHT, layer)


def _average(data, stride: int, xs, ys) -> QColor:
    total, count = [0, 0, 0], 0
    for y in ys:
        for x in xs:
            at = y * stride + x * 4
            total[0] += data[at + 2]
            total[1] += data[at + 1]
            total[2] += data[at]
            count += 1
    return QColor(*(value // count for value in total))


def edge_colors(frame) -> list[QColor] | None:
    """Left third, right third, then TOP_PARTS colours along the top of a bgr0 frame."""
    try:
        width, height, stride = frame["w"], frame["h"], frame["stride"]
        data = frame["data"]
        rows = range(height // 24, height, max(1, height // 12))
        colors = [_average(data, stride, range(first, first + width // 3, max(1, width // 36)), rows)
                  for first in (0, width * 2 // 3)]
        part = width // TOP_PARTS
        for index in range(TOP_PARTS):
            colors.append(_average(data, stride, range(index * part, (index + 1) * part,
                                                       max(1, part // 8)),
                                   range(0, max(1, height // 100))))
        return colors
    except (KeyError, TypeError, IndexError, ZeroDivisionError):
        return None


class AmbientLight(QObject):
    """Samples the video about once a second and eases towards its colours."""

    changed = Signal()
    _sampled = Signal(object)

    def __init__(self, page) -> None:
        super().__init__(page)
        self._page = page
        self.colors = None  # as returned by edge_colors, now on screen
        self._target = None
        self._waiting = False
        self._position = None
        self._sampled.connect(self._arrived)  # queued: samples come from libmpv's thread
        self._sample = QTimer(self)
        self._sample.timeout.connect(self.sample)
        self._sample.start(900)
        self._ease = QTimer(self)
        self._ease.timeout.connect(self._step)

    def restart(self) -> None:
        """Apply the on/off setting at once, including to a paused video."""
        self._position = None
        self.sample()

    def sample(self) -> None:
        page, controller = self._page, self._page.controller
        if not page.has_video() or not page.preferences.get("ambient"):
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
        if (colors is None or not self._page.has_video()
                or not self._page.preferences.get("ambient")):
            return
        self._target = colors
        if self.colors is None:
            self.colors = [QColor(c) for c in colors]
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
        done = moved == list(self._target)
        self.colors = moved
        self.changed.emit()
        if done:
            self._ease.stop()
