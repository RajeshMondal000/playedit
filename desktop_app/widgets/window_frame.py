"""Minimise, maximise and close buttons for the frameless window."""
from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QMenuBar, QWidget

from desktop_app.styles import color


def toggle_maximized(window) -> None:
    window.showNormal() if window.isMaximized() else window.showMaximized()


class _Button(QAbstractButton):
    def __init__(self, kind: str, ink: str | None = None) -> None:
        super().__init__()
        self.kind = kind
        self.ink = ink
        self.setFixedSize(40, 32)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setToolTip(kind.title())
        self.setAccessibleName(kind.title())
        self.clicked.connect(self._run)

    def set_ink(self, ink: str | None) -> None:
        self.ink = ink
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(40, 32)

    def _run(self) -> None:
        window = self.window()
        if self.kind == "minimize":
            window.showMinimized()
        elif self.kind == "maximize":
            toggle_maximized(window)
        else:
            window.close()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        ink = QColor(self.ink or color("#eaf3f0"))
        if self.underMouse():
            closing = self.kind == "close"
            p.fillRect(self.rect(), QColor("#e5484d") if closing else QColor(128, 140, 140, 60))
            if closing:
                ink = QColor("white")
        p.setPen(QPen(ink, 1.2))
        x, y = self.width() // 2, self.height() // 2
        if self.kind == "minimize":
            p.drawLine(x - 5, y, x + 5, y)
        elif self.kind == "close":
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.drawLine(x - 5, y - 5, x + 5, y + 5)
            p.drawLine(x - 5, y + 5, x + 5, y - 5)
        elif self.window().isMaximized():
            p.drawRect(QRectF(x - 5, y - 3, 8, 8))
            p.drawPolyline(_restore_back(x, y))
        else:
            p.drawRect(QRectF(x - 5, y - 5, 10, 10))


def _restore_back(x: int, y: int):
    return [QPoint(x - 2, y - 3), QPoint(x - 2, y - 6), QPoint(x + 6, y - 6),
            QPoint(x + 6, y + 2), QPoint(x + 3, y + 2)]


class WindowButtons(QWidget):
    def __init__(self, ink: str | None = None) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 0, 0, 0)
        row.setSpacing(2)
        for kind in ("minimize", "maximize", "close"):
            row.addWidget(_Button(kind, ink))

    def set_ink(self, ink: str | None) -> None:
        for button in self.findChildren(_Button):
            button.set_ink(ink)


class ChevronMenuBar(QMenuBar):
    """A menu bar that draws a centred chevron beside the actions marked "chevron"."""

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(color("#eaf3f0")), 1.5))
        for action in self.actions():
            if action.data() == "chevron" and action.isVisible():
                box = self.actionGeometry(action)
                x, y = box.right() - 13, box.center().y() + 1
                p.drawPolyline([QPoint(x - 4, y - 2), QPoint(x, y + 2), QPoint(x + 4, y - 2)])
