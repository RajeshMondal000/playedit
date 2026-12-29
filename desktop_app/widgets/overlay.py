"""YouTube-style controls floating over the video.

libmpv draws into a native window that ordinary Qt widgets cannot be blended
over, so the bar is a frameless translucent window kept on the video's bottom edge.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QIcon, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication, QWidget

STYLE = """
QWidget { background: transparent; color: #ffffff; }
QPushButton, QToolButton { background: transparent; border: none; border-radius: 6px;
    padding: 6px; min-width: 24px; min-height: 24px; font-weight: 600; }
QPushButton:hover, QToolButton:hover { background: rgba(255,255,255,40); }
QPushButton:checked { background: rgba(255,255,255,55); }
QPushButton:disabled, QToolButton:disabled { color: #777777; background: transparent; }
QToolButton::menu-indicator { image: none; }
QMenu { background: #212121; border: 1px solid #3d3d3d; padding: 5px; }
QMenu::item { padding: 6px 24px; }
QMenu::item:selected { background: #3d3d3d; }
QSlider { min-height: 18px; }
QSlider::groove:horizontal { height: 4px; background: rgba(255,255,255,80); border-radius: 2px; }
QSlider::sub-page:horizontal { background: #14997a; border-radius: 2px; }
QSlider::handle:horizontal { background: #14997a; width: 13px; margin: -5px 0; border-radius: 6px; }
"""

# Player only: no shadow, so each control carries its own translucent backing.
PILL_STYLE = """
QPushButton[pill="true"], QToolButton[pill="true"], QLabel[pill="true"] {
    background: rgba(0,0,0,140); border-radius: 8px; }
QLabel[pill="true"] { padding: 3px 8px; }
QFrame#times { background: rgba(0,0,0,140); border-radius: 8px; }
QPushButton[pill="true"]:hover, QToolButton[pill="true"]:hover { background: rgba(0,0,0,200); }
QPushButton[pill="true"]:checked { background: rgba(20,153,122,200); }
"""
MENU_COLORS = {"dark": ("#16202e", "#eaf0f7", "#2a3950"), "light": ("#ffffff", "#1c2430", "#e3e9f1")}


def menu_style(theme: str) -> str:
    back, text, hover = MENU_COLORS.get(theme, MENU_COLORS["dark"])
    return (f"QMenu {{ background: {back}; color: {text}; border: 1px solid {hover}; padding: 5px; }}"
            f"QMenu::item {{ padding: 6px 24px; color: {text}; }}"
            f"QMenu::item:selected {{ background: {hover}; }}"
            f"QMenu::item:disabled {{ color: #8a94a3; }}")


def icon(name: str) -> QIcon:
    """White 24x24 transport icons, drawn so no font or image files are needed."""
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2, 2)
    white = QColor("#ffffff")
    pen = QPen(white, 2)

    def fill(*points):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(white)
        p.drawPolygon(QPolygonF([QPointF(*point) for point in points]))

    def line(*points):
        p.setPen(pen)
        p.drawPolyline(QPolygonF([QPointF(*point) for point in points]))

    if name == "play":
        fill((7, 4), (20, 12), (7, 20))
    elif name == "pause":
        p.fillRect(QRectF(6, 4, 4, 16), white)
        p.fillRect(QRectF(14, 4, 4, 16), white)
    elif name == "next":
        fill((5, 5), (16, 12), (5, 19))
        p.fillRect(QRectF(16, 5, 3, 14), white)
    elif name == "previous":
        fill((19, 5), (8, 12), (19, 19))
        p.fillRect(QRectF(5, 5, 3, 14), white)
    elif name in ("volume", "muted"):
        fill((3, 9), (7, 9), (13, 4), (13, 20), (7, 15), (3, 15))
        if name == "muted":
            line((16, 9), (22, 15))
            line((22, 9), (16, 15))
        else:
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(9, 7, 10, 10), -60 * 16, 120 * 16)
            p.drawArc(QRectF(7, 3, 16, 18), -60 * 16, 120 * 16)
    elif name == "fullscreen":
        for corner in (((4, 9), (4, 4), (9, 4)), ((15, 4), (20, 4), (20, 9)),
                       ((20, 15), (20, 20), (15, 20)), ((9, 20), (4, 20), (4, 15))):
            line(*corner)
    elif name == "playlist":
        for y in (6, 12, 18):
            line((4, y), (14 if y == 18 else 20, y))
    elif name == "camera":
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(3, 7, 18, 14), 2, 2)
        fill((7, 7), (9, 4), (15, 4), (17, 7))
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(9, 10, 6, 6))
    elif name == "settings":
        p.setPen(QPen(white, 3, Qt.PenStyle.DotLine))
        p.drawEllipse(QRectF(4, 4, 16, 16))
        p.setPen(pen)
        p.drawEllipse(QRectF(7, 7, 10, 10))
    else:  # short text such as "CC"
        font = QFont()
        font.setBold(True)
        font.setPixelSize(12)
        p.setFont(font)
        p.setPen(white)
        p.drawText(QRect(0, 0, 24, 24), Qt.AlignmentFlag.AlignCenter, name)
    p.end()
    return QIcon(pixmap)


class ControlsOverlay(QWidget):
    HIDE_AFTER = 2.5  # seconds without mouse movement while playing

    def __init__(self, page: QWidget, surface: QWidget, is_playing,
                 top: bool = False, shade: bool = True) -> None:
        super().__init__(page, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._shade = shade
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
        self.setStyleSheet(STYLE + ("" if self._shade else PILL_STYLE) + menu_style(theme))

    def poke(self) -> None:
        """Show the controls for a moment (mouse or keyboard activity)."""
        self._moved = time.monotonic()

    def sync(self) -> None:
        window = self._page.window()
        if (not self._surface.isVisible() or window.isMinimized()
                or QApplication.activeWindow() not in (window, self)):
            self.hide()
            return
        video = QRect(self._surface.mapToGlobal(QPoint(0, 0)), self._surface.size())
        cursor = QCursor.pos()
        if cursor != self._cursor:
            self._cursor = cursor
            if video.contains(cursor):
                self.poke()
        hovered = self.isVisible() and self.geometry().contains(cursor)
        if not (self.always_visible or hovered or not self._is_playing() or QApplication.activePopupWidget()
                or time.monotonic() - self._moved < self.HIDE_AFTER):
            self.hide()
            return
        height = self.sizeHint().height()
        y = video.top() if self._top else video.bottom() - height + 1
        target = QRect(video.left(), y, video.width(), height)
        if target != self.geometry():
            self.setGeometry(target)
        if not self.isVisible():
            self.show()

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
    """Small "2x" marker at the middle left or right of the video."""

    def __init__(self, page: QWidget, surface: QWidget) -> None:
        super().__init__(page, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._surface, self.text = surface, ""
        self.resize(84, 34)

    def show_at(self, text: str, right: bool) -> None:
        self.text = text
        origin = self._surface.mapToGlobal(QPoint(0, 0))
        x = self._surface.width() - self.width() - 24 if right else 24
        self.move(origin.x() + x, origin.y() + (self._surface.height() - self.height()) // 2)
        self.show()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 165))
        painter.drawRoundedRect(QRectF(self.rect()), 17, 17)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text)
