"""Hover and press feedback for buttons.

Normal buttons get a green outline. Coloured buttons only lighten; tick boxes, radio buttons
and the app logo are left to their own styles.
"""
from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QPushButton, QToolButton, QWidget

# Object names of the buttons that have their own fill colour.
COLOURED = {"accent", "blue", "green", "primaryButton", "play", "edit"}


class _Tint(QWidget):
    def __init__(self, button: QWidget) -> None:
        super().__init__(button)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.down = False

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        radius = min(8.0, box.height() / 2)
        # Pressed darkens; hover lifts. The mid-tone ring shows on light and dark themes.
        p.setBrush(QColor(0, 0, 0, 80) if self.down else QColor(255, 255, 255, 38))
        button = self.parentWidget()
        if button.objectName() in COLOURED or button.isChecked():
            p.setPen(Qt.PenStyle.NoPen)
        else:
            p.setPen(QPen(QColor(31, 200, 150, 255 if self.down else 190), 2 if self.down else 1.4))
        p.drawRoundedRect(box, radius, radius)


class ButtonFeedback(QObject):
    """Install on the application."""

    KINDS = (QEvent.Type.Enter, QEvent.Type.Leave, QEvent.Type.Hide,
             QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        kind = event.type()
        if kind not in self.KINDS or not isinstance(watched, (QPushButton, QToolButton)):
            return False
        if watched.property("noFeedback") or watched.objectName() == "brand":
            return False
        tint = next((c for c in watched.children() if type(c) is _Tint), None)
        if kind in (QEvent.Type.Leave, QEvent.Type.Hide) or not watched.isEnabled():
            if tint:
                tint.hide()
            return False
        if tint is None:
            if kind == QEvent.Type.MouseButtonRelease:
                return False
            tint = _Tint(watched)
            watched.setCursor(Qt.CursorShape.PointingHandCursor)
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            if event.button() != Qt.MouseButton.LeftButton:
                return False
            tint.down = kind == QEvent.Type.MouseButtonPress
        else:
            tint.down = False
        tint.setGeometry(watched.rect())
        tint.show()
        tint.raise_()
        tint.update()
        return False
