"""The layout for audio files: cover art with title, artist and album."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QWidget

from desktop_app.styles import color


class AudioView(QWidget):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._cover: QImage | None = None
        self._lines = ("", "", "")
        self.hide()

    def show_tags(self, title: str, artist: str, album: str) -> None:
        self._lines = (title, artist, album)
        self.update()

    def set_cover(self, image: QImage | None) -> None:
        self._cover = image
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing
                               | QPainter.RenderHint.SmoothPixmapTransform)
        # The controls sit along the bottom, so lay out in the space above them.
        side = max(80, min(int(self.width() * 0.6), self.height() - 240, 360))
        top = max(16, (self.height() - side - 230) // 2 + 40)
        box = QRectF((self.width() - side) / 2, top, side, side)
        ink = QColor(color("#eaf3f0"))
        if self._cover is None or self._cover.isNull():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(127, 140, 140, 50))
            painter.drawRoundedRect(box, 16, 16)
            painter.setFont(QFont(self.font().family(), max(20, side // 5)))
            painter.setPen(ink)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, "\u266a")
        else:
            size = self._cover.size().scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio)
            painter.drawImage(QRectF(box.center().x() - size.width() / 2,
                                     box.center().y() - size.height() / 2,
                                     size.width(), size.height()), self._cover)
        y = box.bottom() + 12
        for text, points, bold in zip(self._lines, (15, 11, 10), (True, False, False)):
            if not text:
                continue
            font = QFont(self.font())
            font.setPointSize(points)
            font.setBold(bold)
            painter.setFont(font)
            painter.setPen(ink)
            line = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight,
                                                    self.width() - 40)
            height = painter.fontMetrics().height() + 4
            painter.drawText(QRectF(20, y, self.width() - 40, height),
                             Qt.AlignmentFlag.AlignCenter, line)
            y += height
