from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget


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
        painter.setBrush(QColor("#17a87e"))
        step = self.width() / max(1, len(self.levels))
        for index, level in enumerate(self.levels):
            height = max(2, level * self.height())
            painter.drawRoundedRect(
                QRectF(index * step + 1, self.height() - height, step - 2, height), 2, 2)
