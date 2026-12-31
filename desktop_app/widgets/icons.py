"""Line icons drawn in code (24x24 grid), so no image files or icon fonts are needed."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

SCALE = 4  # drawn large, so high-DPI screens stay sharp


def _draw(p: QPainter, name: str, ink: QColor) -> None:
    def line(*points):
        p.drawPolyline(QPolygonF([QPointF(*point) for point in points]))

    def solid(*points):
        p.setBrush(ink)
        p.drawPolygon(QPolygonF([QPointF(*point) for point in points]))
        p.setBrush(Qt.BrushStyle.NoBrush)

    def box(x, y, w, h, radius=2.0):
        p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)

    def circle(x, y, radius):
        p.drawEllipse(QPointF(x, y), radius, radius)

    if name == "play":
        solid((8, 5), (19, 12), (8, 19))
    elif name == "pause":
        p.setBrush(ink)
        box(7, 5, 3, 14, 1)
        box(14, 5, 3, 14, 1)
    elif name in ("next", "marker-next"):
        solid((6, 6), (15, 12), (6, 18))
        line((18, 6), (18, 18))
    elif name in ("previous", "marker-previous"):
        solid((18, 6), (9, 12), (18, 18))
        line((6, 6), (6, 18))
    elif name.startswith(("back:", "forward:")):
        kind, seconds = name.split(":")
        if kind == "back":
            p.drawArc(QRectF(3, 3, 18, 18), 150 * 16, -300 * 16)
            line((3.5, 3.5), (4.2, 8), (8.7, 7.3))
        else:
            p.drawArc(QRectF(3, 3, 18, 18), 30 * 16, 300 * 16)
            line((20.5, 3.5), (19.8, 8), (15.3, 7.3))
        font = QFont()
        font.setBold(True)
        font.setPixelSize(8)
        p.setFont(font)
        p.drawText(QRectF(0, 1, 24, 24), Qt.AlignmentFlag.AlignCenter, seconds)
    elif name in ("volume", "muted"):
        solid((4, 9), (7, 9), (12, 5), (12, 19), (7, 15), (4, 15))
        if name == "muted":
            line((16, 9.5), (21, 14.5))
            line((21, 9.5), (16, 14.5))
        else:
            p.drawArc(QRectF(9.5, 8, 8, 8), -55 * 16, 110 * 16)
            p.drawArc(QRectF(7.5, 4, 14, 16), -55 * 16, 110 * 16)
    elif name == "audio":
        line((9, 17), (9, 5), (19, 3), (19, 15))
        circle(6.5, 17, 2.5)
        circle(16.5, 15, 2.5)
    elif name == "subtitles":
        box(3, 5, 18, 14, 3)
        line((7, 12), (11, 12))
        line((14, 12), (17, 12))
        line((7, 15.5), (14, 15.5))
    elif name == "camera":
        path = QPainterPath(QPointF(8.5, 6))
        path.lineTo(10, 4)
        path.lineTo(14, 4)
        path.lineTo(15.5, 6)
        p.drawPath(path)
        box(3, 6, 18, 14, 3)
        circle(12, 13, 3.5)
    elif name == "fullscreen":
        for corner in (((4, 9), (4, 4), (9, 4)), ((15, 4), (20, 4), (20, 9)),
                       ((20, 15), (20, 20), (15, 20)), ((9, 20), (4, 20), (4, 15))):
            line(*corner)
    elif name == "cursor":  # a mouse pointer
        line((6, 3), (6, 19), (10, 15), (13, 21), (16, 20), (13, 14), (18, 14), (6, 3))
    elif name == "mini":  # a screen with a small window in its corner
        for corner in (((11, 19), (3, 19), (3, 5), (21, 5), (21, 11)),
                       ((13, 13), (21, 13), (21, 19), (13, 19), (13, 13))):
            line(*corner)
    elif name == "playlist":
        for y in (6, 12, 18):
            line((4, y), (13 if y == 18 else 16, y))
        solid((17, 15), (21, 18), (17, 21))
    elif name == "scissors":
        circle(6, 7, 2.8)
        circle(6, 17, 2.8)
        line((8.3, 8.6), (20, 18))
        line((8.3, 15.4), (20, 6))
    elif name == "keep":
        circle(12, 12, 9)
        line((8, 12.5), (11, 15.5), (16.5, 9))
    elif name in ("marker-add", "marker-remove"):
        line((5, 21), (5, 4), (14, 4), (14, 14), (9.5, 11), (5, 14))
        line((16, 18), (22, 18))
        if name == "marker-add":
            line((19, 15), (19, 21))
    elif name == "frame-previous":
        line((14, 6), (8, 12), (14, 18))
        line((18, 6), (18, 18))
    elif name == "frame-next":
        line((10, 6), (16, 12), (10, 18))
        line((6, 6), (6, 18))
    elif name in ("undo", "redo"):
        if name == "redo":
            p.translate(24, 0)
            p.scale(-1, 1)
        line((9, 5), (4, 10), (9, 15))
        path = QPainterPath(QPointF(4, 10))
        path.lineTo(14, 10)
        path.cubicTo(22, 10, 22, 20, 13, 20)
        p.drawPath(path)
    elif name in ("zoom-in", "zoom-out"):
        circle(10.5, 10.5, 6.5)
        line((15.5, 15.5), (21, 21))
        line((7.5, 10.5), (13.5, 10.5))
        if name == "zoom-in":
            line((10.5, 7.5), (10.5, 13.5))
    elif name == "fit":
        line((3, 5), (3, 19))
        line((21, 5), (21, 19))
        line((7, 12), (17, 12))
        line((10, 9), (7, 12), (10, 15))
        line((14, 9), (17, 12), (14, 15))
    elif name == "more":
        p.setBrush(ink)
        for x in (5, 12, 19):
            circle(x, 12, 1.2)
    elif name == "plus":
        line((12, 5), (12, 19))
        line((5, 12), (19, 12))
    elif name == "ambient":  # a screen with light around it
        box(6.5, 8, 11, 8, 2)
        for start, end in (((12, 2.5), (12, 4.5)), ((12, 19.5), (12, 21.5)),
                           ((2, 12), (3.5, 12)), ((20.5, 12), (22, 12)),
                           ((4, 5), (5.5, 6.5)), ((20, 5), (18.5, 6.5)),
                           ((4, 19), (5.5, 17.5)), ((20, 19), (18.5, 17.5))):
            line(start, end)
    elif name == "moon":
        disc, bite = QPainterPath(), QPainterPath()
        disc.addEllipse(QPointF(11.5, 12.5), 8.5, 8.5)
        bite.addEllipse(QPointF(17, 7.5), 7.5, 7.5)
        p.setBrush(ink)
        p.drawPath(disc.subtracted(bite))
    elif name == "sun":
        p.setBrush(ink)
        circle(12, 12, 3.8)
        for start, end in (((12, 2.5), (12, 4.5)), ((12, 19.5), (12, 21.5)),
                           ((2.5, 12), (4.5, 12)), ((19.5, 12), (21.5, 12)),
                           ((5.3, 5.3), (6.7, 6.7)), ((17.3, 17.3), (18.7, 18.7)),
                           ((5.3, 18.7), (6.7, 17.3)), ((17.3, 6.7), (18.7, 5.3))):
            line(start, end)
    elif name == "menu":
        for y in (6, 12, 18):
            line((4, y), (20, y))
    elif name == "tab-mode":  # two switches
        box(3, 4, 18, 7, 3.5)
        box(3, 13, 18, 7, 3.5)
        p.setBrush(ink)
        circle(17.5, 7.5, 1.8)
        circle(6.5, 16.5, 1.8)
    elif name == "tab-video":  # film strip
        box(3, 4, 18, 16, 2)
        line((7, 4), (7, 20))
        line((17, 4), (17, 20))
        for y in (8, 12, 16):
            line((3, y), (7, y))
            line((17, y), (21, y))
    elif name == "tab-frame":  # crop corners
        line((7, 2), (7, 17), (22, 17))
        line((2, 7), (17, 7), (17, 22))
    elif name == "tab-color":  # droplet, half filled
        drop = QPainterPath(QPointF(12, 3))
        drop.cubicTo(14, 7, 19, 10, 19, 14.5)
        drop.cubicTo(19, 23.5, 5, 23.5, 5, 14.5)
        drop.cubicTo(5, 10, 10, 7, 12, 3)
        p.drawPath(drop)
        solid((12, 7), (12, 19), (9, 18), (7.5, 14.5), (9, 11))
    elif name == "tab-effects":  # sparkles
        solid((10, 4), (12, 11), (19, 13), (12, 15), (10, 22), (8, 15), (1, 13), (8, 11))
        line((18, 2), (18, 8))
        line((15, 5), (21, 5))
    elif name == "tab-overlay":  # stacked layers
        line((12, 3), (21, 8), (12, 13), (3, 8), (12, 3))
        line((3, 12.5), (12, 17.5), (21, 12.5))
        line((3, 16.5), (12, 21.5), (21, 16.5))
    elif name == "tab-compression":  # arrows pressing inwards
        line((4, 12), (20, 12))
        line((12, 2), (12, 8))
        line((9, 5.5), (12, 8.5), (15, 5.5))
        line((12, 22), (12, 16))
        line((9, 18.5), (12, 15.5), (15, 18.5))
    elif name == "tab-merge":  # two paths joining
        line((4, 4), (12, 12), (12, 21))
        line((20, 4), (12, 12))
        line((9, 18), (12, 21), (15, 18))
    elif name == "tab-export":  # out of the tray
        line((4, 14), (4, 20), (20, 20), (20, 14))
        line((12, 15), (12, 3))
        line((7, 8), (12, 3), (17, 8))
    elif name == "settings":
        for y, knob in ((6, 15), (12, 8), (18, 13)):
            line((4, y), (knob - 2.5, y))
            line((knob + 2.5, y), (20, y))
            circle(knob, y, 2.3)


def _pixmap(name: str, color: str) -> QPixmap:
    pixmap = QPixmap(24 * SCALE, 24 * SCALE)
    pixmap.fill(Qt.GlobalColor.transparent)
    ink = QColor(color)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(SCALE, SCALE)
    p.setPen(QPen(ink, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    _draw(p, name, ink)
    p.end()
    return pixmap


def icon(name: str, ink: str = "#ffffff", on: str | None = None) -> QIcon:
    """`on` is the colour while a checkable button is selected."""
    result = QIcon(_pixmap(name, ink))
    if on:
        result.addPixmap(_pixmap(name, on), QIcon.Mode.Normal, QIcon.State.On)
    return result
