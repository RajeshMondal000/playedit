from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget


# level, colour: calm green, then yellow, orange and red as the sound gets louder
STOPS = ((.35, (23, 168, 122)), (.50, (234, 190, 40)), (.62, (240, 120, 22)), (.75, (228, 62, 54)))


def level_colour(level: float) -> QColor:
    low, first = STOPS[0]
    for high, second in STOPS[1:]:
        if level < high:
            mix = max(0.0, (level - low) / (high - low))
            return QColor(*(round(a + (b - a) * mix) for a, b in zip(first, second)))
        low, first = high, second
    return QColor(*first)


class Visualizer(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.levels: list[float] = []
        self.setFixedHeight(56)

    def show_levels(self, new: list) -> None:
        old = self.levels or [0.0] * len(new)
        self.levels = [max(n, o * .75) for n, o in zip(new, old)]  # bars fall gently
        if self.levels != old:  # no repainting while paused or silent
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        step = self.width() / max(1, len(self.levels))
        for index, level in enumerate(self.levels):
            height = max(2, level * self.height())
            painter.setBrush(level_colour(level))
            painter.drawRoundedRect(
                QRectF(index * step + 1, self.height() - height, step - 2, height), 2, 2)
