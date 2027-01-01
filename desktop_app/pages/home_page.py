"""Home screen: one card each for the player and the editor."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtCore import QPointF
from PySide6.QtCore import QProcess, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QImageReader, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from desktop_app.app_mode import AUDIO_PATTERNS, IMAGE_PATTERNS
from desktop_app.styles import accented
from desktop_app.services.recent import editor_recents
from desktop_app.widgets.theme_switch import ThemeSwitch
from desktop_app.widgets.window_frame import WindowButtons
from desktop_app.library.database import Library
from desktop_app.preferences import Preferences
from desktop_app.playlist.service import VIDEO_EXT
from desktop_app.runtime import find_tool

ASSETS = Path(__file__).resolve().parents[2] / "assets"
PALETTES = {
    "light": dict(bg="#f6f4ef", text="#17211e", muted="#54635f", chip="rgba(255,255,255,170)",
                  theme_bg="rgba(255,255,255,235)", tip_bg="rgba(255,255,255,230)",
                  line="rgba(30,50,45,65)", tints=("#eaf7f1", "#fdf0e4"), alpha=150,
                  row="rgba(255,255,255,90)", row_hover="rgba(255,255,255,190)"),
    "dark": dict(bg="#121b28", text="#f4f7f8", muted="#a9b8bc", chip="rgba(255,255,255,18)",
                 theme_bg="rgba(18,27,40,235)", tip_bg="rgba(12,20,30,225)",
                 line="rgba(255,255,255,80)", tints=("#1f4a44", "#4a2f24"), alpha=200,
                 row="rgba(255,255,255,12)", row_hover="rgba(255,255,255,34)"),
}
GREEN, ORANGE = "#17ad7c", "#f97316"
VIOLET, BLUE = "#8b5cf6", "#2f80ed"
# Homepage layout knobs (pixels): adjust these to tune the brand and card placement.
HOME_HEADER_HEIGHT = 120
HOME_BRAND_TOP_INSET = 19
HOME_CARDS_TOP_GAP = 4
HOME_CARD_MAX_HEIGHT = 396
# Lower values soften the homepage backdrop more; 1.0 keeps it crisp.
BACKGROUND_SOFTENING = 0.70
STYLE = """
#home QLabel, #home QCheckBox, #home QWidget#plain {{ background: transparent; color: {text}; }}
#home QFrame#card {{ background: transparent; border: none; }}
#home QLabel#muted {{ color: {muted}; }}
#home QLabel#brandPlay, #home QLabel#brandEdit {{ font-size: 42pt; font-weight: 800; }}
#home QLabel#brandPlay {{ color: {green}; }}
#home QLabel#brandEdit {{ color: {orange}; }}
#home QLabel#tagline {{ font-size: 16pt; }}
#home QCheckBox, #home QLabel#muted {{ font-size: 11.5pt; }}
#home QPushButton#play, #home QPushButton#edit, #home QPushButton#music, #home QPushButton#image {{ font-size: 11.5pt; }}
#home QLabel#title {{ font-size: 21pt; font-weight: 700; }}
#home QCheckBox {{ font-weight: 700; spacing: 0; }}
#home QCheckBox {{ spacing: 8px; }}
#home QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {muted}; border-radius: 3px; }}
#home QCheckBox::indicator:checked {{ background: {green}; border-color: {green}; image: url("{tick}"); }}
#home QLabel#pill {{ background: {chip}; border: 1px solid {line}; border-radius: 9px;
    padding: 1px 7px; font-size: 8pt; color: {muted}; }}
#home QLabel#tip {{ background: {tip_bg}; border: 1px solid {line}; border-radius: 8px;
    padding: 0 14px; color: {text}; }}
#home QPushButton#theme {{ background: {theme_bg}; color: {text};
    border: 1px solid {line}; border-radius: 8px; padding: 5px 12px; }}
#home QPushButton#chip {{ background: {chip}; color: {text};
    border: 1px solid {line}; border-radius: 8px; padding: 3px 9px; min-height: 24px; }}
#home QPushButton#chip:hover {{ border-color: {orange}; }}
#home QPushButton#play, #home QPushButton#edit {{ color: white; border: none; border-radius: 8px;
    padding: 10px; font-weight: 700; }}
#home QPushButton#music, #home QPushButton#image {{ color: white; border: none;
    border-radius: 8px; padding: 10px; font-weight: 700; }}
#home QPushButton#music {{ background: #7c4fe0; }}
#home QPushButton#image {{ background: #2870d4; }}
#home QPushButton#play {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0f8f6c, stop:1 #1fb58a); }}
#home QPushButton#edit {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #e56a12, stop:1 #f7973f); }}
#home QToolButton {{ background: {chip}; border: 1px solid {line}; border-radius: 8px; padding: 0; }}
#home QPushButton:focus {{ border: 2px solid {text}; }}
#home QToolButton#row {{ background: {row}; border: none; min-height: 46px; max-height: 46px; }}
#home QToolButton#row:hover, #home QToolButton#row:focus,
#home QToolButton#row:pressed {{ background: {row_hover}; border: 0; outline: 0; }}
#home QToolButton#rowRemove {{ background: transparent; color: {muted}; border: none;
    border-radius: 0; font-size: 16pt; font-weight: 400; padding: 0; min-width: 20px;
    max-width: 20px; min-height: 20px; max-height: 20px; }}
#home QToolButton#rowRemove:hover, #home QToolButton#rowRemove:focus,
#home QToolButton#rowRemove:pressed {{ background: transparent; color: {orange}; border: 0; outline: 0; }}
#home QLabel#tag {{ font-size: 9.5pt; color: {muted}; }}
"""


def painter_for(widget) -> QPainter:
    painter = QPainter(widget)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    return painter


# kind: (what to drop, format pills)
ZONES = {"play": ("video files", ("4K", "MP4", "MKV", "AVI", "MOV")),
         "music": ("music files", ("MP3", "FLAC", "WAV", "AAC", "OGG")),
         "image": ("pictures", ("PNG", "JPG", "WEBP", "BMP")),
         "edit": ("video files", ())}


class DropZone(QLabel):
    """Click to browse, or drop files on it; details are left out when it is small."""

    browse = Signal()
    dropped = Signal(list)

    def __init__(self, name: str, accent: str) -> None:
        super().__init__()
        self.setObjectName(name)
        self.accent, self.colors = accent, PALETTES["dark"]
        self.words, self.pills = ZONES[name.removesuffix("_zone")]
        self.setAccessibleName(f"Drag and drop {self.words} here or browse")
        self.setMinimumHeight(96)
        self._pressed = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(True)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = painter_for(self)
        accent, muted = QColor(self.accent), QColor(self.colors["muted"])
        hover = self.underMouse()
        edge = QColor(self.accent)
        edge.setAlpha(220 if hover else 100)
        p.setPen(QPen(edge, 1.2, Qt.PenStyle.DashLine))
        edge.setAlpha(38 if hover else 16)
        p.setBrush(edge)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)
        editor = self.objectName() == "edit_zone"
        mid = self.width() / 2
        free = self.height() - (50 if editor else 30)  # the tool chips or the format names
        scale = 1.35 if free >= 140 else 1.0 if free >= 112 else 0.0
        cloud_room = 36 * scale + (6 if scale else 0)
        y = max(6, (free - cloud_room - 62) / 2)
        if scale:
            p.save()
            p.translate(mid, y + 5 * scale)
            p.scale(scale, scale)
            fill = QColor(self.accent)
            fill.setAlpha(30)
            p.setBrush(fill)
            p.setPen(QPen(accent, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            cloud = QPainterPath()
            cloud.moveTo(-14, 30)
            cloud.cubicTo(-30, 30, -29, 9, -14, 11)
            cloud.cubicTo(-12, -7, 14, -7, 15, 10)
            cloud.cubicTo(30, 9, 30, 30, 15, 30)
            cloud.closeSubpath()
            p.drawPath(cloud)
            p.translate(-12, 5)  # the icon, drawn on a 48 x 48 grid
            p.scale(0.5, 0.5)
            draw_glyph(p, "video" if self.objectName() == "play_zone"
                       else self.objectName().removesuffix("_zone"), accent, 3.6)
            p.restore()
        font = p.font()
        font.setPointSizeF(10.5)
        p.setFont(font)
        p.setPen(muted)
        p.drawText(QRectF(0, y + cloud_room, self.width(), 22), Qt.AlignmentFlag.AlignCenter,
                   f"Drop {self.words} here or")
        box = QRectF(mid - 66, y + cloud_room + 26, 132, 34)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent.lighter(112) if hover else accent)
        p.drawRoundedRect(box, 8, 8)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor("white"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, "Browse Files")
        if self.pills and self.height() - 28 > box.bottom():
            font.setBold(False)
            font.setPointSizeF(9)
            p.setFont(font)
            p.setPen(muted)
            p.drawText(QRectF(2, self.height() - 26, self.width() - 4, 20),
                       Qt.AlignmentFlag.AlignCenter, " · ".join(self.pills))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._pressed = event.button() == Qt.MouseButton.LeftButton
        event.accept()  # not passed on to the card

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        pressed, self._pressed = self._pressed, False
        if pressed and self.rect().contains(event.position().toPoint()):
            self.browse.emit()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.dropped.emit(paths)


def draw_glyph(p: QPainter, kind: str, color: QColor, width: float = 3.2) -> None:
    """A tool's symbol on a 48 x 48 grid, independent of the installed fonts."""
    p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    if kind == "play":
        p.setBrush(color)
        path.moveTo(18, 13)
        path.lineTo(36, 24)
        path.lineTo(18, 35)
        path.closeSubpath()
    elif kind == "video":  # camera
        p.drawRoundedRect(QRectF(7, 14, 24, 20), 4, 4)
        path.moveTo(31, 22)
        path.lineTo(41, 16)
        path.lineTo(41, 32)
        path.lineTo(31, 26)
    elif kind == "music":
        p.setBrush(color)
        p.drawEllipse(QPointF(16, 34), 4.5, 3.5)
        p.drawEllipse(QPointF(33, 31), 4.5, 3.5)
        p.setBrush(Qt.BrushStyle.NoBrush)
        path.moveTo(20.5, 34)
        path.lineTo(20.5, 15)
        path.lineTo(37.5, 11)
        path.lineTo(37.5, 31)
    elif kind == "edit":  # scissors
        p.drawEllipse(QPointF(15, 16), 5, 5)
        p.drawEllipse(QPointF(15, 32), 5, 5)
        path.moveTo(19, 19)
        path.lineTo(37, 33)
        path.moveTo(19, 29)
        path.lineTo(37, 15)
    else:  # picture
        p.drawRoundedRect(QRectF(10, 12, 28, 24), 4, 4)
        p.drawEllipse(QPointF(19, 20), 2, 2)
        path.moveTo(13, 33)
        path.lineTo(24, 24)
        path.lineTo(29, 29)
        path.lineTo(32, 26)
        path.lineTo(36, 30)
    p.drawPath(path)


def badge_icon(kind: str, accent: str, size: int = 52) -> QPixmap:
    """A card's symbol on its accent colour."""
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = painter_for(pixmap)
    p.scale(size / 48, size / 48)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(accent))
    p.drawRoundedRect(QRectF(0, 0, 48, 48), 12, 12)
    draw_glyph(p, kind, QColor("white"))
    p.end()
    return pixmap


class Ghost(QWidget):
    """A blurred stand-in that fills an unused recent slot."""

    def __init__(self, accent: str, colors: dict, note: str = "") -> None:
        super().__init__()
        self.accent, self.colors, self.note = accent, colors, note
        self.setFixedHeight(46)
        self.setMinimumWidth(150)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event) -> None:  # noqa: N802
        # Drawn very small, then stretched: a cheap blur.
        small = QPixmap(max(1, self.width() // 7), 7)
        small.fill(Qt.GlobalColor.transparent)
        q = painter_for(small)
        q.scale(small.width() / max(1, self.width()), small.height() / 46)
        q.setPen(Qt.PenStyle.NoPen)
        tone = QColor(self.accent)
        tone.setAlpha(75)
        q.setBrush(tone)
        q.drawRoundedRect(QRectF(6, 7, 62, 32), 8, 8)
        tone = QColor(self.colors["muted"])
        tone.setAlpha(70)
        q.setBrush(tone)
        q.drawRoundedRect(QRectF(82, 9, (self.width() - 90) * .72, 12), 6, 6)
        q.drawRoundedRect(QRectF(82, 28, (self.width() - 90) * .42, 10), 5, 5)
        q.end()
        p = painter_for(self)
        p.setOpacity(.75)
        p.drawPixmap(self.rect(), small)
        if self.note:
            p.setOpacity(1)
            p.setPen(QColor(self.colors["muted"]))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.note)


class Row(QToolButton):
    """One recent item: thumbnail, name and details."""

    removeRequested = Signal(str)

    def __init__(self, kind: str, accent: str, title: str, info: str, colors: dict,
                 path: str = "", removable: bool = False) -> None:
        super().__init__()
        self.kind, self.accent, self.title, self.info, self.colors = kind, accent, title, info, colors
        self.path = path
        self.thumb = QIcon()
        self.setObjectName("row")  # its height comes from STYLE
        self.setProperty("noFeedback", True)  # no app-wide hover outline on Home
        self.setMinimumWidth(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.remove_button = None
        if removable:
            self.remove_button = QToolButton(self)
            self.remove_button.setObjectName("rowRemove")
            self.remove_button.setProperty("noFeedback", True)
            self.remove_button.setText("×")
            self.remove_button.setToolTip("Hide this item from the home screen")
            self.remove_button.setAccessibleName("Hide from home screen")
            self.remove_button.setFixedSize(20, 20)
            self.remove_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.remove_button.clicked.connect(lambda: self.removeRequested.emit(self.path))
            self.remove_button.raise_()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.remove_button is not None:
            self.remove_button.move(self.width() - self.remove_button.width() - 5, 2)

    def setIcon(self, value: QIcon | QPixmap) -> None:  # noqa: N802
        self.thumb = QIcon(value) if isinstance(value, QPixmap) else value
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)  # the background and hover border
        p = painter_for(self)
        box = QRectF(5, 4, 68, 38)
        if self.kind == "music":
            p.drawPixmap(QPointF(21, 5), badge_icon("music", self.accent, 36))
        elif not self.thumb.isNull():
            picture = self.thumb.pixmap(336, 208)
            ratio = box.width() / box.height()
            w = min(picture.width(), picture.height() * ratio)
            source = QRectF((picture.width() - w) / 2, (picture.height() - w / ratio) / 2, w, w / ratio)
            clip = QPainterPath()
            clip.addRoundedRect(box, 6, 6)
            p.save()
            p.setClipPath(clip)
            p.drawPixmap(box, picture, source)
            p.restore()
        else:
            p.fillRect(box, QColor(128, 140, 145, 50))
        width = self.width() - (128 if self.remove_button is not None else 96)
        font = p.font()
        font.setPointSizeF(10.5)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(self.colors["text"]))
        name = p.fontMetrics().elidedText(self.title, Qt.TextElideMode.ElideMiddle, width)
        p.drawText(QRectF(84, 2, width, 24), Qt.AlignmentFlag.AlignVCenter, name)
        font.setPointSizeF(9)
        font.setBold(False)
        p.setFont(font)
        p.setPen(QColor(self.colors["muted"]))
        p.drawText(QRectF(84, 25, width, 18), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.info, Qt.TextElideMode.ElideRight, width))


def details(path: Path, seconds: float) -> str:
    parts = []
    if seconds > 0:
        minutes, rest = divmod(int(seconds), 60)
        hours, minutes = divmod(minutes, 60)
        parts.append(f"{hours}:{minutes:02}:{rest:02}" if hours else f"{minutes}:{rest:02}")
    parts.append(path.suffix[1:].upper())
    size = path.stat().st_size
    parts.append(f"{size / 1_048_576:.1f} MB" if size >= 1_048_576 else f"{max(1, size // 1024)} KB")
    return "  •  ".join(parts)


class Card(QFrame):
    opened = Signal()
    files = Signal(list)
    tool = Signal(str)

    def __init__(self, kind: str, symbol: str, accent: str, title: str, text: str,
                 patterns: str) -> None:
        super().__init__()
        self.setObjectName("card")
        self.kind, self.accent, self.colors = kind, accent, PALETTES["dark"]
        self.patterns = patterns
        self.setAcceptDrops(True)
        self.setMaximumHeight(HOME_CARD_MAX_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pressed = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 12)
        layout.setSpacing(8)
        head = QHBoxLayout()
        badge = QLabel()
        badge.setPixmap(badge_icon(kind, accent))
        badge.setFixedSize(52, 52)
        large = QLabel(title)
        large.setObjectName("title")
        head.setSpacing(14)
        head.addWidget(badge)
        names = QVBoxLayout()
        names.setSpacing(0)
        tag = QLabel(text)
        tag.setObjectName("tag")
        names.addWidget(large)
        names.addWidget(tag)
        head.addLayout(names, 1)
        layout.addLayout(head)
        columns = QHBoxLayout()
        columns.setSpacing(12)
        layout.addLayout(columns, 1)

        self.zone = DropZone(f"{kind}_zone", accent)
        self.zone.browse.connect(self.browse)
        self.zone.dropped.connect(self.files)
        columns.addWidget(self.zone, 1)
        if kind == "edit":  # the editor's features sit inside the drop zone
            inside = QVBoxLayout(self.zone)
            inside.setContentsMargins(4, 4, 4, 6)
            inside.addStretch(1)
            chips = QGridLayout()
            chips.setSpacing(3)
            row = QHBoxLayout()
            row.addStretch(1)
            row.addLayout(chips)
            row.addStretch(1)
            inside.addLayout(row)
            for n, name in enumerate(("Trim", "Merge", "Compress", "Speed", "Effects", "Convert")):
                chip = QPushButton(name)
                chip.setObjectName("chip")
                chip.setStyleSheet("QPushButton#chip { padding: 0 3px; font-size: 8pt; "
                                   "border-radius: 5px; min-height: 17px; max-height: 17px; }")
                chip.setFixedWidth(64)
                chip.clicked.connect(lambda *_, t=name: self.tool.emit(t))
                chips.addWidget(chip, n // 3, n % 3)
            self.zone.setMinimumHeight(140)

        side = QVBoxLayout()
        columns.addLayout(side, 1)
        side.setSpacing(8)
        noun = {"music": "Music", "image": "Pictures"}.get(kind, "Videos")
        self.toggle = QCheckBox(f"Recent {noun}")
        self.toggle.setToolTip(f"Show or hide recent {noun.lower()}")
        self.strip = QWidget()
        self.strip.setObjectName("plain")
        self.tiles = QGridLayout(self.strip)
        self.tiles.setContentsMargins(0, 0, 0, 0)
        self.tiles.setSpacing(5)
        self.tiles.setAlignment(Qt.AlignmentFlag.AlignTop)
        side.addWidget(self.toggle)
        side.addWidget(self.strip)
        side.addStretch(1)
        button = QPushButton(f"Open {title}  →")
        button.setObjectName(kind)
        button.clicked.connect(lambda *_: self.opened.emit())
        actions = QHBoxLayout()
        actions.addWidget(button, 1)
        if kind == "edit":
            self.recent_button = QPushButton("▾")
            self.recent_button.setObjectName("chip")
            self.recent_button.setToolTip("Recent projects and exports, batch convert, file information")
            self.recent_button.setMinimumHeight(44)
            actions.addWidget(self.recent_button)
        side.addLayout(actions)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._pressed = event.button() == Qt.MouseButton.LeftButton

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        pressed, self._pressed = self._pressed, False
        if pressed and self.rect().contains(event.position().toPoint()):
            self.opened.emit()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.files.emit(paths)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = painter_for(self)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 14, 14)
        p.save()
        p.setClipPath(shape)
        tint = QColor(self.colors["tints"][self.kind in ("edit", "music")])
        tint.setAlpha(self.colors["alpha"])
        p.fillPath(shape, tint)
        p.restore()
        edge = QColor(self.accent)
        glow = QLinearGradient(0, 0, 0, 120)
        start, end = QColor(self.accent), QColor(self.accent)
        start.setAlpha(45)
        end.setAlpha(0)
        glow.setColorAt(0, start)
        glow.setColorAt(1, end)
        p.fillPath(shape, glow)
        band = QColor(self.accent)
        band.setAlpha(55)
        p.save()
        p.setClipPath(shape)
        p.fillRect(QRectF(0, 0, self.width(), 66), band)
        p.restore()
        edge.setAlpha(255 if self.underMouse() else 190)
        p.setPen(QPen(edge, 2.4 if self.underMouse() else 1.4))
        p.drawPath(shape)

    def browse(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Open files", "", f"Files ({self.patterns})")
        if paths:
            self.files.emit(paths)


class HomePage(QWidget):
    open_player_requested = Signal()
    open_editor_requested = Signal()
    open_music_requested = Signal()
    open_image_requested = Signal()
    music_files = Signal(list)
    image_files = Signal(list)
    dropped = Signal(list)  # dropped outside the cards: routed by file type
    play_files = Signal(list)
    edit_files = Signal(list)
    theme_requested = Signal()
    settings_requested = Signal()
    tool_requested = Signal(str)
    recent_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("home")
        self.setAcceptDrops(True)
        self.setMinimumSize(860, 540)
        self.colors, self.art = PALETTES["dark"], QPixmap()
        self.backdrop = QPixmap()
        self._art_cache: dict[str, QPixmap] = {}
        self._render_timer = QTimer(self)  # sharpen once resizing pauses
        self._render_timer.setSingleShot(True)
        self._render_timer.timeout.connect(self._render)
        self._preferences: Preferences | None = None
        self.image_recents: Path | None = None
        self._rows = 3
        self._library: Library | None = None
        self._thumbs: dict[Path, QIcon] = {}
        self._queue: list[Path] = []
        self._hidden_recent: dict[str, set[str]] = {}
        self._process: QProcess | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 10)
        root.setSpacing(0)

        # Same height, margins and spacing as the Player / Editor header.
        header = QWidget()
        header.setObjectName("plain")
        header.setFixedHeight(HOME_HEADER_HEIGHT)
        top = QHBoxLayout(header)
        top.setContentsMargins(10, 4, 6, 4)
        top.setSpacing(8)
        top.addStretch(1)
        settings = QPushButton("Settings")
        settings.clicked.connect(lambda *_: self.settings_requested.emit())
        top.addWidget(settings, 0, Qt.AlignmentFlag.AlignTop)
        self.theme_button = ThemeSwitch()
        self.theme_button.clicked.connect(lambda *_: self.theme_requested.emit())
        top.addWidget(self.theme_button, 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(WindowButtons(), 0, Qt.AlignmentFlag.AlignTop)
        root.addWidget(header)
        body = QVBoxLayout()
        body.setContentsMargins(36, HOME_CARDS_TOP_GAP, 36, 0)
        body.setSpacing(8)
        root.addLayout(body, 1)

        brand = QWidget()
        brand.setObjectName("plain")
        brand_layout = QHBoxLayout(brand)
        # Move only the logo and wordmark down; window controls stay at the top.
        brand_layout.setContentsMargins(0, HOME_BRAND_TOP_INSET, 0, 0)
        brand_layout.setSpacing(10)
        logo = QLabel()
        logo_pixmap = QPixmap(str(ASSETS / "logo.png"))
        if not logo_pixmap.isNull():
            logo.setPixmap(logo_pixmap.scaled(66, 66, Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation))
        brand_layout.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)
        title_layout = QHBoxLayout()
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_layout.setSpacing(0)
        play_title = QLabel("Play")
        play_title.setObjectName("brandPlay")
        edit_title = QLabel("Edit")
        edit_title.setObjectName("brandEdit")
        title_layout.addWidget(play_title)
        title_layout.addWidget(edit_title)
        brand_layout.addLayout(title_layout)
        brand_layout.addStretch(1)
        top.insertWidget(0, brand, 0, Qt.AlignmentFlag.AlignTop)

        videos = " ".join(f"*{ext}" for ext in sorted(VIDEO_EXT))
        self.player_card = Card("play", "▶", GREEN, "Video Player",
                                "Videos, playlists, subtitles and playback", videos)
        self.music_card = Card("music", "♫", VIOLET, "Music Player",
                               "Songs, albums, artists and playlists", AUDIO_PATTERNS)
        self.image_card = Card("image", "▣", BLUE, "Image Editor",
                               "Crop, adjust, layers and export", IMAGE_PATTERNS)
        self.editor_card = Card("edit", "✂", ORANGE, "Video Editor",
                                "Multi-track editing, effects and export", videos)
        self.cards = (self.player_card, self.music_card, self.image_card, self.editor_card)
        for card, opened, files in (
                (self.player_card, self.open_player_requested, self.play_files),
                (self.music_card, self.open_music_requested, self.music_files),
                (self.image_card, self.open_image_requested, self.image_files),
                (self.editor_card, self.open_editor_requested, self.edit_files)):
            card.opened.connect(opened)
            card.files.connect(files)
        cards = QGridLayout()
        cards.setSpacing(14)
        cards.setAlignment(Qt.AlignmentFlag.AlignTop)
        for card, row, column in ((self.player_card, 0, 0), (self.music_card, 1, 0),
                                  (self.editor_card, 0, 1), (self.image_card, 1, 1)):
            cards.addWidget(card, row, column)
        for n in (0, 1):
            cards.setColumnStretch(n, 1)
        body.addLayout(cards, 1)
        body.addSpacing(8)
        tip = QLabel("💡 Tip: Drag && drop videos, music, pictures or projects here   •   "
                     "Local processing · 100% secure on this computer".replace("&&", "&"))
        tip.setObjectName("tip")
        body.addWidget(tip, 0, Qt.AlignmentFlag.AlignHCenter)
        self.editor_card.tool.connect(self.tool_requested)
        self.editor_card.recent_button.clicked.connect(lambda *_: self.recent_requested.emit())
        self._header, self._cards_layout = top, cards

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        content_width = min(max(int(self.width() * .76), 780), max(780, self.width() - 72), 1450)
        side = max(36, (self.width() - content_width) // 2)
        self._header.setContentsMargins(side, 4, 6, 2)
        self._cards_layout.setContentsMargins(side - 36, 0, side - 36, 0)
        self._compact()
        if self.backdrop.isNull():
            self._render()
        else:
            self._render_timer.start(80)

    def _compact(self) -> None:
        """As many recent rows as the cards have room for."""
        card_height = (self.height() - 150) // 2
        rows = max(1, min(3, (card_height - 172) // 50))
        for card in self.cards:
            card.toggle.setVisible(self.height() >= 600)
            card.strip.setVisible(self.height() >= 600)
        if rows != self._rows:
            self._rows = rows
            self.refresh()

    def _render(self) -> None:
        if self.size().isEmpty():
            return
        dpr = self.devicePixelRatioF()
        pixel_size = QSize(round(self.width() * dpr), round(self.height() * dpr))
        self.backdrop = QPixmap(pixel_size)
        self.backdrop.setDevicePixelRatio(dpr)
        self.backdrop.fill(QColor(self.colors["bg"]))
        if not self.art.isNull():
            painter = QPainter(self.backdrop)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            image_ratio = self.art.width() / self.art.height()
            widget_ratio = self.width() / self.height()
            if image_ratio > widget_ratio:
                target_width = self.height() * image_ratio
                target = QRectF((self.width() - target_width) / 2, 0, target_width, self.height())
            else:
                target_height = self.width() / image_ratio
                target = QRectF(0, (self.height() - target_height) / 2, self.width(), target_height)
            painter.drawPixmap(target, self.art, QRectF(self.art.rect()))
            painter.end()
        soft_size = QSize(
            max(1, round(pixel_size.width() * BACKGROUND_SOFTENING)),
            max(1, round(pixel_size.height() * BACKGROUND_SOFTENING)),
        )
        softened = self.backdrop.scaled(
            soft_size, Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ).scaled(pixel_size, Qt.AspectRatioMode.IgnoreAspectRatio,
                 Qt.TransformationMode.SmoothTransformation)
        softened.setDevicePixelRatio(dpr)
        self.backdrop = softened
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        QPainter(self).drawPixmap(self.rect(), self.backdrop)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.dropped.emit(paths)

    def bind(self, preferences: Preferences, library: Library) -> None:
        self._preferences, self._library = preferences, library
        try:
            saved_hidden = json.loads(preferences.get("home_hidden_items"))
            self._hidden_recent = {
                kind: set(values) for kind, values in saved_hidden.items()
                if isinstance(values, list)
            }
        except (AttributeError, TypeError, ValueError):
            self._hidden_recent = {}
        for card, key in zip(self.cards, ("recent_player", "recent_music", "recent_image", "recent_editor")):
            card.toggle.setChecked(preferences.get(key))
            card.strip.setVisible(True)
            card.toggle.toggled.connect(
                lambda on, c=card, k=key: self._show_recent(c, k, on))

    def apply_theme(self, theme: str) -> None:
        name = "light" if theme == "light" else "dark"
        self.colors = PALETTES[name]
        self.setStyleSheet(accented(STYLE.format(
            tick=(ASSETS / "check.png").as_posix(), green=GREEN, orange=ORANGE, **self.colors)))
        if name not in self._art_cache:  # decode each large picture only once
            self._art_cache[name] = QPixmap(str(ASSETS / f"home_{name}.png"))
        self.art = self._art_cache[name]
        for card in self.cards:
            card.colors = card.zone.colors = self.colors
            card.update()
        self._render()
        self.refresh()

    def _show_recent(self, card: Card, key: str, shown: bool) -> None:
        if self._preferences is None:
            return
        self._preferences.set(key, shown)
        self._preferences.sync()
        self._compact()
        self.refresh(card)

    def _hide_recent_item(self, kind: str, path: str) -> None:
        """Hide one recent item from this homepage without deleting the source file."""
        if self._preferences is None:
            return
        self._hidden_recent.setdefault(kind, set()).add(path)
        self._preferences.set("home_hidden_items", json.dumps({
            name: sorted(items) for name, items in self._hidden_recent.items()
        }))
        self._preferences.sync()
        card = next((item for item in self.cards if item.kind == kind), None)
        if card is not None:
            self.refresh(card)

    def refresh(self, only_card: Card | None = None) -> None:
        if self._library is None:
            return
        if only_card is None:
            self._queue = []
        lengths = {m.path: m.duration for m in self._library.media()}
        sounds = {p.lstrip("*").lower() for p in AUDIO_PATTERNS.split()}
        stills = {p.lstrip("*").lower() for p in IMAGE_PATTERNS.split()}
        image_recents = self.image_recents
        try:
            pictures = ([Path(p) for p in json.loads(image_recents.read_text("utf-8"))]
                        if image_recents is not None else [])
        except (AttributeError, OSError, ValueError, TypeError):
            pictures = []
        for card, paths, signal in ((self.player_card, list(lengths), self.play_files),
                                    (self.music_card, list(lengths), self.music_files),
                                    (self.image_card, pictures, self.image_files),
                                    (self.editor_card, editor_recents(), self.edit_files)):
            if only_card is not None and card is not only_card:
                continue
            while card.tiles.count():
                item = card.tiles.takeAt(0)
                if item is not None:
                    widget = item.widget()
                    if widget is not None:
                        widget.hide()
                        widget.deleteLater()
            if not card.toggle.isChecked():
                for n in range(self._rows):
                    card.tiles.addWidget(Ghost(card.accent, card.colors), n, 0)
                continue
            # Newest first; the same video reached by another path or a copy counts once.
            unique = {}
            for p in paths:
                kinds = {"music": sounds, "image": stills}.get(card.kind, VIDEO_EXT)
                if (str(p) not in self._hidden_recent.get(card.kind, set())
                        and p.suffix.lower() in kinds and p.is_file()):
                    unique.setdefault((p.name.casefold(), p.stat().st_size), p)
                    if len(unique) == self._rows:
                        break
            found = list(unique.values())
            for n, path in enumerate(found):
                reader = QImageReader(str(path)) if card.kind == "image" else None
                info = details(path, lengths.get(path, 0))
                if reader is not None and reader.size().isValid():
                    info = f"{reader.size().width()} × {reader.size().height()}  •  {info}"
                row = Row(card.kind, card.accent, path.stem, info, card.colors,
                          path=str(path), removable=True)
                row.setToolTip(path.name)
                row.setAccessibleName(path.name)
                row.setProperty("path", str(path))
                if reader is not None:
                    reader.setAutoTransform(True)
                    if reader.size().isValid():
                        reader.setScaledSize(reader.size().scaled(
                            336, 208, Qt.AspectRatioMode.KeepAspectRatioByExpanding))
                    row.setIcon(QIcon(QPixmap.fromImage(reader.read())))
                elif card.kind != "music":
                    if path in self._thumbs:
                        row.setIcon(self._thumbs[path])
                    else:
                        self._queue.append(path)
                row.clicked.connect(lambda *_, p=str(path), s=signal: s.emit([p]))
                row.removeRequested.connect(
                    lambda hidden, kind=card.kind: self._hide_recent_item(kind, hidden))
                card.tiles.addWidget(row, n, 0)
            for n in range(len(found), self._rows):
                note = f"No {card.toggle.text().lower()} yet" if not found and not n else ""
                card.tiles.addWidget(Ghost(card.accent, card.colors, note), n, 0)
        self._next_thumbnail()

    def _next_thumbnail(self) -> None:
        ffmpeg = find_tool("ffmpeg")
        if self._process is not None or not self._queue or not ffmpeg:
            return
        path = self._queue.pop(0)
        process = self._process = QProcess(self)

        def done(*_):
            image = QPixmap()
            image.loadFromData(process.readAllStandardOutput().data())
            self._process = None
            process.deleteLater()
            if not image.isNull():
                self._thumbs[path] = QIcon(image)
                for tile in self.findChildren(Row):
                    if tile.property("path") == str(path):
                        tile.setIcon(self._thumbs[path])
            self._next_thumbnail()

        process.finished.connect(done)
        process.errorOccurred.connect(
            lambda error: done() if error == QProcess.ProcessError.FailedToStart else None)
        process.start(ffmpeg, ["-v", "error", "-i", str(path), "-frames:v", "1", "-vf",
                               "scale=336:208:force_original_aspect_ratio=increase,crop=336:208",
                               "-f", "image2pipe", "-c:v", "png", "-"])
