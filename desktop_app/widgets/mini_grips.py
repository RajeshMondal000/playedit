"""Invisible handles that move and resize the borderless mini player.

The video is a native libmpv window that takes the mouse, so the handles are
small windows of their own floating on its edges.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QWidget

EDGE, CORNER, STRIP = 7, 16, 30
CURSORS = {"l": Qt.CursorShape.SizeHorCursor, "r": Qt.CursorShape.SizeHorCursor,
           "t": Qt.CursorShape.SizeVerCursor, "b": Qt.CursorShape.SizeVerCursor,
           "lt": Qt.CursorShape.SizeFDiagCursor, "rb": Qt.CursorShape.SizeFDiagCursor,
           "rt": Qt.CursorShape.SizeBDiagCursor, "lb": Qt.CursorShape.SizeBDiagCursor,
           "move": Qt.CursorShape.SizeAllCursor}


def resized(start: QRect, edges: str, dx: int, dy: int, least: int, shape: float) -> QRect:
    """`start` dragged by (dx, dy) at `edges`, keeping height = width x `shape`."""
    if edges == "move":
        return start.translated(dx, dy)
    changes = []
    if "l" in edges or "r" in edges:
        changes.append(dx if "r" in edges else -dx)
    if "t" in edges or "b" in edges:
        changes.append(round((dy if "b" in edges else -dy) / shape))
    width = max(least, start.width() + max(changes, key=abs))
    height = round(width * shape)
    x = start.right() - width + 1 if "l" in edges else start.x()
    y = start.bottom() - height + 1 if "t" in edges else start.y()
    return QRect(x, y, width, height)


def area(box: QRect, edges: str) -> QRect:
    """Where the handle for `edges` sits inside the window rectangle `box`."""
    x, y, w, h = box.x(), box.y(), box.width(), box.height()
    if edges == "move":
        return QRect(x + CORNER, y + EDGE, w - 2 * CORNER, STRIP)
    if len(edges) == 2:
        return QRect(x if "l" in edges else x + w - CORNER,
                     y if "t" in edges else y + h - CORNER, CORNER, CORNER)
    if edges in "lr":
        return QRect(x if edges == "l" else x + w - EDGE, y + CORNER, EDGE, h - 2 * CORNER)
    return QRect(x + CORNER, y if edges == "t" else y + h - EDGE, w - 2 * CORNER, EDGE)


class _Grip(QWidget):
    def __init__(self, window: QWidget, edges: str) -> None:
        super().__init__(window, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(CURSORS[edges])
        self.target, self.edges, self._start = window, edges, None

    def paintEvent(self, _) -> None:  # noqa: N802
        QPainter(self).fillRect(self.rect(), QColor(0, 0, 0, 1))  # unseen, but clickable

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._start = event.globalPosition().toPoint(), self.target.geometry()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._start:
            moved = event.globalPosition().toPoint() - self._start[0]
            start = self._start[1]
            self.target.setGeometry(resized(
                start, self.edges, moved.x(), moved.y(), self.target.minimumWidth(),
                start.height() / start.width()))

    def mouseReleaseEvent(self, _) -> None:  # noqa: N802
        self._start = None


class MiniGrips:
    def __init__(self, window: QWidget) -> None:
        self.window, self.shape = window, 9 / 16
        # The strip first, so that the edges and corners stay above it.
        self.grips = [_Grip(window, e) for e in
                      ("move", "l", "r", "t", "b", "lt", "rt", "lb", "rb")]
        self.timer = QTimer(window)
        self.timer.timeout.connect(self.sync)

    def show(self) -> None:
        self.timer.start(50)
        self.sync()

    def hide(self) -> None:
        self.timer.stop()
        for grip in self.grips:
            grip.hide()

    def fit_video(self) -> None:
        """Give the window the exact shape of the video, also when the video changes."""
        page = self.window.player_page
        size = page._picture_size()
        if size is not None and size.width() > 0 and size.height() > 0:
            self.shape = size.height() / size.width()
        least = max(384, page.overlay.sizeHint().width())
        low = round(least * self.shape)
        if self.window.minimumWidth() != least or self.window.minimumHeight() != low:
            self.window.setMinimumSize(least, low)
        box = self.window.geometry()
        width = max(least, box.width())
        height = round(width * self.shape)
        if (width, height) != (box.width(), box.height()):  # the bottom right stays put
            self.window.setGeometry(box.right() - width + 1, box.bottom() - height + 1,
                                    width, height)

    def place(self) -> None:
        box = self.window.geometry()
        for grip in self.grips:
            grip.setGeometry(area(box, grip.edges))

    def sync(self) -> None:
        if not self.window.isMinimized():
            self.fit_video()
        box = self.window.geometry()
        popup = QApplication.activePopupWidget() is not None
        for grip in self.grips:
            if self.window.isMinimized() or popup:
                grip.hide()
                continue
            grip.setGeometry(area(box, grip.edges))
            if not grip.isVisible():
                grip.show()
            grip.raise_()  # stays above the control bar
