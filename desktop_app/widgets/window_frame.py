"""Minimise, maximise and close buttons for the frameless window."""
from PySide6.QtCore import QEasingCurve, QPoint, QRect, QVariantAnimation
from PySide6.QtGui import QRegion
from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QMenuBar, QWidget

from desktop_app.styles import color
from desktop_app.widgets.ambient import paint_backdrop


def toggle_maximized(window) -> None:
    window.showNormal() if window.isMaximized() else window.showMaximized()


class _Button(QAbstractButton):
    def __init__(self, kind: str, ink: str | None = None) -> None:
        super().__init__()
        self.kind = kind
        self.ink = ink
        self.setFixedSize(40, 32)
        self.setProperty("noFeedback", True)  # it paints its own hover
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
            p.save()
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(229, 72, 77, 150) if closing else QColor(128, 140, 140, 70))
            p.drawRoundedRect(QRectF(self.rect()), 8, 8)
            p.restore()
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


class ThemeFade(QWidget):
    """A picture of the old theme that fades away to reveal the new one."""

    def __init__(self, window: QWidget, holes: list, switch=None, duration: int = 260) -> None:
        if switch is not None:
            switch.skip = True  # drawn live on top instead, so it can animate
        picture = window.grab()  # taken before this widget exists
        if switch is not None:
            switch.skip = False
        super().__init__(window)
        self._picture, self._opacity, self._switch = picture, 1.0, switch
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(window.rect())
        area = QRegion(self.rect())
        for video in holes:  # never cover live video with a still frame
            if video.isVisible():
                area -= QRegion(QRect(video.mapTo(window, QPoint(0, 0)), video.size()))
        self.setMask(area)
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(1.0)
        self._animation.setEndValue(0.0)
        self._animation.setDuration(duration)
        self._animation.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._animation.valueChanged.connect(self._step)
        self._animation.finished.connect(self.deleteLater)
        self.show()
        self.raise_()

    def start(self) -> None:
        self._animation.start()

    def _step(self, value: float) -> None:
        self._opacity = value
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setOpacity(self._opacity)
        painter.drawPixmap(0, 0, self._picture)
        if self._switch is not None and self._switch.isVisible():
            painter.setOpacity(1.0)
            self._switch.draw(painter, self._switch.mapTo(self.window(), QPoint(0, 0)))


class PageFade(QWidget):
    """The new page surfaces out of the plain backdrop.

    It holds nothing of the old page, so the two can never show on top of each other.
    """

    def __init__(self, window: QWidget, duration: int = 160) -> None:
        super().__init__(window)
        self._opacity = 1.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(window.rect())
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(1.0)
        self._animation.setEndValue(0.0)
        self._animation.setDuration(duration)
        self._animation.setEasingCurve(QEasingCurve.Type.OutQuad)
        self._animation.valueChanged.connect(self._step)
        self._animation.finished.connect(self.deleteLater)
        self.show()
        self.raise_()

    def start(self) -> None:
        self._animation.start()

    def _step(self, value: float) -> None:
        self._opacity = value
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setOpacity(self._opacity)
        paint_backdrop(painter, self.width(), self.height(), self.window().backdrop_colors())
