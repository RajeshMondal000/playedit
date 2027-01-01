"""The sliding sun/moon theme switch and the plain home icon."""
from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QToolButton

from desktop_app.styles import color

DURATION = 160
SUN, MOON = QColor("#f47716"), QColor("#14805f")  # theme orange, night green


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(*(round(x + (y - x) * t) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))


class ThemeSwitch(QAbstractButton):
    """The knob rolls across, turning from a coral sun into a navy moon."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(60, 34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setProperty("noFeedback", True)
        self.progress, self.dark, self.held = 0.0, False, False
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(DURATION)
        self.animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.animation.valueChanged.connect(self._step)

    def set_dark(self, dark: bool) -> None:
        self.dark = dark
        self.setToolTip("Switch to light mode" if dark else "Switch to dark mode")
        self.setAccessibleName(self.toolTip())
        if self.held:
            self.animation.stop()  # ThemeFade rolls the knob, in step with the colours
        elif self.isVisible():
            QTimer.singleShot(0, self._start)  # after the restyle, so no frames are lost
        else:
            self.animation.stop()
            self._step(float(dark))

    def _start(self) -> None:
        self.animation.stop()
        self.animation.setStartValue(self.progress)
        self.animation.setEndValue(float(self.dark))
        self.animation.start()

    def _step(self, value: float) -> None:
        self.progress = value
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        self.draw(QPainter(self), QPointF(0, 0))

    def draw(self, p: QPainter, origin) -> None:
        t = self.progress
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(origin)
        p.setPen(QPen(QColor(0, 0, 0, 28), 1))
        p.setBrush(QColor("white"))
        p.drawRoundedRect(QRectF(4, 6, 52, 22), 11, 11)
        knob = _mix(SUN, MOON, t)
        p.translate(17 + 26 * t, 17)
        p.setPen(QPen(QColor("white"), 2))
        p.setBrush(knob)
        p.drawEllipse(QPointF(0, 0), 15, 15)
        p.rotate(360 * t)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("white"))
        if t < 0.5:  # sun: a toothed disc with a ringed centre
            for _ in range(8):
                p.drawPolygon([QPointF(-3, -6), QPointF(0, -10), QPointF(3, -6)])
                p.rotate(45)
            p.drawEllipse(QPointF(0, 0), 6.8, 6.8)
            p.setPen(QPen(knob, 1.4))
            p.drawEllipse(QPointF(0, 0), 3.8, 3.8)
        else:  # crescent
            moon, bite = QPainterPath(), QPainterPath()
            moon.addEllipse(QPointF(0, 0), 8.5, 8.5)
            bite.addEllipse(QPointF(4.5, -3.5), 7, 7)
            p.drawPath(moon.subtracted(bite))
        p.restore()


class HomeIcon(QAbstractButton):
    """A bare house; it turns green under the pointer instead of getting a box."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(30, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setProperty("noFeedback", True)
        self.setToolTip("Home")
        self.setAccessibleName("Home")

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.isDown():
            ink = QColor("#0f8f6c")
        else:
            ink = QColor("#1fc896") if self.underMouse() else QColor(color("#eaf3f0"))
        p.setPen(QPen(ink, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        house = QPainterPath(QPointF(5, 13.5))
        for x, y in ((15, 5), (25, 13.5)):
            house.lineTo(x, y)
        house.moveTo(8, 12)
        for x, y in ((8, 24), (12.5, 24), (12.5, 17), (17.5, 17), (17.5, 24), (22, 24), (22, 12)):
            house.lineTo(x, y)
        p.drawPath(house)


class MenuButton(QToolButton):
    """Three thin bars with no box; they turn green under the pointer."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(34, 34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setProperty("noFeedback", True)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = QColor("#1fc896") if self.underMouse() else QColor(color("#eaf3f0"))
        p.setPen(QPen(ink, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for y in (11.5, 17.0, 22.5):
            p.drawLine(QPointF(9, y), QPointF(25, y))
