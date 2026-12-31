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


def resized(start: QRect, edges: str, dx: int, dy: int, width: int, height: int) -> QRect:
    """`start` dragged by (dx, dy) at `edges`, never smaller than width x height."""
    if edges == "move":
        return start.translated(dx, dy)
    box = QRect(start)
    if "l" in edges:
        box.setLeft(min(start.left() + dx, start.right() - width + 1))
    if "r" in edges:
        box.setRight(max(start.right() + dx, start.left() + width - 1))
    if "t" in edges:
        box.setTop(min(start.top() + dy, start.bottom() - height + 1))
    if "b" in edges:
        box.setBottom(max(start.bottom() + dy, start.top() + height - 1))
    return box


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
            least = self.target.minimumSize()
            self.target.setGeometry(resized(self._start[1], self.edges, moved.x(), moved.y(),
                                            least.width(), least.height()))

    def mouseReleaseEvent(self, _) -> None:  # noqa: N802
        self._start = None


class MiniGrips:
    def __init__(self, window: QWidget) -> None:
        self.window = window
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

    def sync(self) -> None:
        box = self.window.geometry()
        popup = QApplication.activePopupWidget() is not None
        for grip in self.grips:
            if self.window.isMinimized() or popup:
                grip.hide()
                continue
            grip.setGeometry(area(box, grip.edges))
            if not grip.isVisible():
                grip.show()
                grip.raise_()
            elif self.window.isActiveWindow():
                grip.raise_()
