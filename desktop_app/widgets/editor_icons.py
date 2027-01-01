"""Line icons for the Image Editor's tool rail and brush cursors (24x24 grid)."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

# Each stroke is a list of points; "o" marks a circle (x, y, radius).
SHAPES = {
    "pan": [[(12, 3), (12, 21)], [(3, 12), (21, 12)], [(9, 6), (12, 3), (15, 6)],
            [(9, 18), (12, 21), (15, 18)], [(6, 9), (3, 12), (6, 15)], [(18, 9), (21, 12), (18, 15)]],
    "move": [[(5, 3), (19, 12), (12, 13), (9, 20), (5, 3)]],
    "crop": [[(7, 2), (7, 17), (22, 17)], [(2, 7), (17, 7), (17, 22)]],
    "corners": [[(6, 5), (18, 5), (21, 19), (3, 19), (6, 5)]],
    "brush": [[(20, 3), (10, 13), (12, 15), (21, 5), (20, 3)],
              [(10, 14), (6, 15), (5, 19), (3, 21), (9, 21), (12, 16), (10, 14)]],
    "erase": [[(3, 15), (13, 5), (20, 12), (12, 20), (8, 20), (3, 15)], [(8, 10), (15, 17)],
              [(12, 20), (21, 20)]],
    "wb": [[(15, 4), (20, 9)], [(17, 2), (22, 7), (17, 9), (15, 7), (17, 2)],
           [(15, 8), (5, 18), (3, 21), (6, 19), (16, 9)]],
    "text": [[(5, 7), (5, 4), (19, 4), (19, 7)], [(12, 4), (12, 20)], [(9, 20), (15, 20)]],
    "shape": [[(3, 10), (14, 10), (14, 21), (3, 21), (3, 10)], ("o", 15, 9, 6)],
    # A selected subject over a transparent checker pattern, for background removal.
    "cutout": [[(3, 8), (3, 3), (8, 3)], [(16, 3), (21, 3), (21, 8)],
               [(3, 16), (3, 21), (8, 21)], [(16, 21), (21, 21), (21, 16)],
               [(5, 17), (6, 14), (9, 12), (12, 14), (13, 17)], ("o", 9, 8, 2),
               [(16, 11), (20, 11)], [(16, 15), (20, 15)], [(18, 9), (18, 17)]],
}


def pixmap(name: str, colour: str, size: int = 24, width: float = 1.7) -> QPixmap:
    result = QPixmap(size * 3, size * 3)
    result.setDevicePixelRatio(3)
    result.fill(Qt.GlobalColor.transparent)
    p = QPainter(result)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 24, size / 24)
    p.setPen(QPen(QColor(colour), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    for shape in SHAPES[name]:
        if shape[0] == "o":
            p.drawEllipse(QPointF(shape[1], shape[2]), shape[3], shape[3])
        else:
            path = QPainterPath(QPointF(*shape[0]))
            for point in shape[1:]:
                path.lineTo(QPointF(*point))
            p.drawPath(path)
    p.end()
    return result


def tool_icon(name: str, ink: str) -> QIcon:
    result = QIcon(pixmap(name, ink))
    result.addPixmap(pixmap(name, "#ffffff"), QIcon.Mode.Normal, QIcon.State.On)
    return result
