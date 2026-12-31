"""Invisible handles that move and resize the borderless mini player.

The video is a native libmpv window that takes the mouse, so the handles are
small windows of their own floating on its edges.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget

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


class _ModeButton(QAbstractButton):
    """Its own window, so it stays clickable while the player lets clicks through."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowDoesNotAcceptFocus
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCheckable(True)
        self.setFixedSize(32, 32)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)  # repaint on enter and leave

    def paintEvent(self, _) -> None:  # noqa: N802
        """Only the pointer is drawn: filled green while click-through is on."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 1))  # unseen, but clickable
        if self.underMouse():  # a square, with the pointer in its middle
            painter.setPen(QPen(QColor("#14c49a"), 1.5))
            painter.setBrush(QColor(0, 0, 0, 90))
            painter.drawRoundedRect(QRectF(1, 1, 30, 30), 7, 7)
        painter.translate(4, 2.5)
        shape = QPolygonF([QPointF(x, y) for x, y in (
            (5, 3), (5, 21), (9.5, 17), (13, 24), (16.5, 22.5), (13, 16), (19, 16))])
        painter.setBrush(QColor("#14c49a") if self.isChecked() else Qt.BrushStyle.NoBrush)
        for color, width in ((QColor(0, 0, 0, 170), 3.2), (QColor("white"), 1.4)):
            painter.setPen(QPen(color, width))  # dark halo, readable on bright video
            painter.drawPolygon(shape)
            painter.setBrush(Qt.BrushStyle.NoBrush)

    def show_mode(self, through: bool) -> None:
        self.setChecked(through)
        self.setToolTip("Return to the normal mini player" if through else
                        "See through the video and click what is behind it")


class _CloseButton(_ModeButton):
    """A bare cross that closes the mini player; the app waits on the taskbar."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.setCheckable(False)
        self.setToolTip("Close the mini player")

    def paintEvent(self, _) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 1))
        if self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(210, 50, 50, 210))
            painter.drawRoundedRect(QRectF(1, 1, 30, 30), 7, 7)
        for color, width in ((QColor(0, 0, 0, 170), 3.6), (QColor("white"), 1.8)):
            painter.setPen(QPen(color, width))
            painter.drawLine(QPointF(10, 10), QPointF(22, 22))
            painter.drawLine(QPointF(22, 10), QPointF(10, 22))


class MiniGrips:
    def __init__(self, window: QWidget) -> None:
        self.window, self.shape = window, 9 / 16
        # The strip first, so that the edges and corners stay above it.
        self.grips = [_Grip(window, e) for e in
                      ("move", "l", "r", "t", "b", "lt", "rt", "lb", "rb")]
        self.through = False
        self.mode = _ModeButton(window)
        self.mode.show_mode(False)
        self.mode.clicked.connect(lambda: self.set_through(not self.through))
        self.close = _CloseButton(window)
        self.close.clicked.connect(lambda: window.close_mini())
        self.timer = QTimer(window)
        self.timer.timeout.connect(self.sync)

    def show(self) -> None:
        self.timer.start(50)
        self.sync()

    def set_through(self, on: bool) -> None:
        if on == self.through:
            return
        self.through = on
        self.window.setProperty("through", on)  # read by the control bar
        percent = self.window.player_page.preferences.get("mini_opacity")
        self.window.setWindowOpacity(max(20, min(100, percent)) / 100 if on else 1.0)
        handle = self.window.windowHandle()
        if handle is not None:  # the handle, so libmpv's window is not recreated
            handle.setFlag(Qt.WindowType.WindowTransparentForInput, on)
        self.mode.show_mode(on)
        self.sync()

    def hide(self) -> None:
        self.set_through(False)
        self.timer.stop()
        self.mode.hide()
        self.close.hide()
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
        self.mode.move(box.center().x() - self.mode.width() // 2, box.top() + 2)
        self.close.move(box.right() - self.close.width() - 1, box.top() + 2)

    def sync(self) -> None:
        if not self.window.isMinimized():
            self.fit_video()
        box = self.window.geometry()
        popup = QApplication.activePopupWidget() is not None
        for grip in self.grips:
            if self.window.isMinimized() or popup or self.through:
                grip.hide()
                continue
            grip.setGeometry(area(box, grip.edges))
            if not grip.isVisible():
                grip.show()
            grip.raise_()  # stays above the control bar
        # Always there in click-through mode (the way back), otherwise on hover.
        if not self.window.isMinimized() and not popup and (
                self.through or box.contains(QCursor.pos())):
            self.place()
            self.mode.show()
            self.mode.raise_()
            self.close.setVisible(not self.through)  # click-through keeps only the way back
            self.close.raise_()
        else:
            self.mode.hide()
            self.close.hide()
