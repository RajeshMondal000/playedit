"""YouTube-style controls floating over the video.

libmpv draws into a native window that ordinary Qt widgets cannot be blended
over, so the bar is a frameless translucent window kept on the video's bottom edge.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QGraphicsDropShadowEffect, QWidget

from desktop_app.styles import menu_style
from desktop_app.widgets.icons import icon  # noqa: F401  (re-exported for the pages)

STYLE = """
QWidget { background: transparent; color: #ffffff; }
QPushButton, QToolButton { background: transparent; border: none; border-radius: 6px;
    padding: 6px; min-width: 24px; min-height: 24px; font-weight: 600; }
QPushButton:hover, QToolButton:hover { background: rgba(255,255,255,40); }
QPushButton:checked { background: rgba(255,255,255,55); }
QPushButton:disabled, QToolButton:disabled { color: #777777; background: transparent; }
QToolButton::menu-indicator { image: none; }
QSlider { min-height: 18px; }
QSlider::groove:horizontal { height: 4px; background: rgba(255,255,255,80); border-radius: 2px; }
QSlider::sub-page:horizontal { background: #14997a; border-radius: 2px; }
QSlider::handle:horizontal { background: #14997a; width: 13px; margin: -5px 0; border-radius: 6px; }
"""

# Player only: no boxes behind the controls; a soft shadow keeps them readable.
PLAIN_STYLE = """
QPushButton[pill="true"]:hover, QToolButton[pill="true"]:hover { background: rgba(255,255,255,35); }
QPushButton[pill="true"]:checked { background: transparent; }
QPushButton[pill="true"]:checked:hover { background: rgba(255,255,255,35); }
QLabel[pill="true"] { padding: 3px 8px; }
"""


# For controls that sit on the light backdrop instead of on the video.
DARK_INK_STYLE = """
QWidget { color: #17241f; }
QPushButton:hover, QToolButton:hover,
QPushButton[pill="true"]:hover, QToolButton[pill="true"]:hover { background: rgba(23,60,48,30); }
QSlider::groove:horizontal { background: rgba(23,36,31,60); }
"""


def add_shadow(widget: QWidget) -> None:
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(8)
    shadow.setOffset(0, 1)
    shadow.setColor(QColor(0, 0, 0, 230))
    widget.setGraphicsEffect(shadow)


class ControlsOverlay(QWidget):
    HIDE_AFTER = 2.5  # seconds without mouse movement while playing
    suppressed = False  # the mini player has no top bar
    _floating = False  # over the always-on-top mini player

    def __init__(self, page: QWidget, surface: QWidget, is_playing,
                 top: bool = False, shade: bool = True) -> None:
        super().__init__(page, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._shade = shade
        self._dark_ink, self._theme = False, "dark"
        self.anchor = None  # returns the video's rectangle inside the surface
        self.set_theme("dark")
        self._page, self._surface, self._is_playing = page, surface, is_playing
        self.always_visible = False
        self._top = top  # pinned to the top edge of the video instead of the bottom
        self._cursor, self._moved = QPoint(), 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.sync)
        self._timer.start(50)

    def set_theme(self, theme: str) -> None:
        """The bar stays white-on-video; only its popup menus follow the theme."""
        self._theme = theme
        self.setStyleSheet(STYLE + ("" if self._shade else PLAIN_STYLE)
                           + (DARK_INK_STYLE if self._dark_ink else "") + menu_style(theme))

    @property
    def ink(self) -> str:
        return "#17241f" if self._dark_ink else "#ffffff"

    def set_dark_ink(self, dark: bool) -> bool:
        """Returns True if it changed, so the caller can redraw its icons."""
        if dark == self._dark_ink:
            return False
        self._dark_ink = dark
        self.set_theme(self._theme)
        for child in self.findChildren(QWidget):
            effect = child.graphicsEffect()
            if isinstance(effect, QGraphicsDropShadowEffect):
                effect.setColor(QColor(255, 255, 255, 200) if dark else QColor(0, 0, 0, 230))
        return True

    def poke(self) -> None:
        """Show the controls for a moment (mouse or keyboard activity)."""
        self._moved = time.monotonic()

    def sync(self) -> None:
        window = self._page.window()
        floating = bool(window.property("mini"))
        if floating != self._floating:  # or the topmost video window covers the controls
            self._floating = floating
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, floating)
        browser = getattr(self._page, "browser", None)  # no controls over the folder view
        if (self.suppressed or (browser is not None and not browser.isHidden())
                or window.property("through") or not self._surface.isVisible() or window.isMinimized() or window.property("sliding")
                or window.property("switching")
                or not floating and QApplication.activeWindow() not in (window, self)):
            self.hide()
            return
        video = QRect(self._surface.mapToGlobal(QPoint(0, 0)), self._surface.size())
        cursor = QCursor.pos()
        if cursor != self._cursor:
            self._cursor = cursor
            if video.contains(cursor):
                self.poke()
        hovered = self.isVisible() and self.geometry().contains(cursor)
        drawer = getattr(self._page, "drawer", None)
        listing = window.isFullScreen() and getattr(drawer, "_open", False)  # playlist is out
        if not (listing or self.always_visible or hovered or not self._is_playing()
                or QApplication.activePopupWidget()
                or time.monotonic() - self._moved < self.HIDE_AFTER):
            self.hide()
            return
        height = self.sizeHint().height()
        if self.anchor is not None:  # stay on the picture, but never squeeze the bar
            picture = self.anchor().translated(video.topLeft())
            width = min(video.width(), max(picture.width(), 720))
            left = video.left() + (video.width() - width) // 2
            top, bottom = picture.top(), picture.bottom()
            if picture.height() < height:  # no picture to sit on
                top, bottom = video.top(), video.bottom()
            top = min(top, video.bottom() - height + 1)
            bottom = max(bottom, top + height - 1)
            video = QRect(left, top, width, bottom - top + 1)
        y = video.top() if self._top else video.bottom() - height + 1
        target = QRect(video.left(), y, video.width(), height)
        if target != self.geometry():
            self.setGeometry(target)
        if not self.isVisible():
            self.show()
            self.raise_()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        if not self._shade:  # invisible, but keeps clicks from falling through the icons
            painter.fillRect(self.rect(), QColor(0, 0, 0, 1))
            return
        shade = QLinearGradient(0, 0, 0, self.height())
        shade.setColorAt(int(self._top), QColor(0, 0, 0, 0))
        shade.setColorAt(int(not self._top), QColor(0, 0, 0, 215))
        painter.fillRect(self.rect(), shade)


class SideBadge(QWidget):
    """Plain "2x" marker halfway up the video, above one of the controls."""

    def __init__(self, page: QWidget, surface: QWidget) -> None:
        super().__init__(page, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._surface, self.text = surface, ""
        self.resize(120, 40)

    def show_at(self, text: str, control: QWidget, picture: QRect) -> None:
        """`picture` is the video's rectangle inside the surface."""
        self.text = text
        origin = self._surface.mapToGlobal(QPoint(0, 0))
        area = picture.translated(origin)
        x = control.mapToGlobal(control.rect().center()).x() - self.width() // 2
        x = max(area.left() + 8, min(x, area.right() - self.width() - 8))
        self.move(x, area.center().y() - self.height() // 2)
        self.show()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(self.font())
        font.setPixelSize(20)
        font.setBold(True)
        shape = QPainterPath()
        shape.addText(0, 0, font, self.text)
        shape.translate(QRectF(self.rect()).center() - shape.boundingRect().center())
        # No box: a thin dark outline keeps the white text readable on bright scenes.
        painter.strokePath(shape, QPen(QColor(0, 0, 0, 150), 3.5, Qt.PenStyle.SolidLine,
                                       Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.fillPath(shape, QColor("#ffffff"))


class Toast(SideBadge):
    """A short confirmation near the top of the video that fades out by itself."""

    def __init__(self, page: QWidget, surface: QWidget) -> None:
        super().__init__(page, surface)
        self._hide = QTimer(self)
        self._hide.setSingleShot(True)
        self._hide.timeout.connect(self.hide)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 165))
        painter.drawRoundedRect(QRectF(self.rect()), 17, 17)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text)

    def announce(self, text: str) -> None:
        self.text = text
        self.resize(self.fontMetrics().horizontalAdvance(text) + 48, 36)
        origin = self._surface.mapToGlobal(QPoint(0, 0))
        self.move(origin.x() + (self._surface.width() - self.width()) // 2, origin.y() + 56)
        self.show()
        self.update()
        self._hide.start(2500)
