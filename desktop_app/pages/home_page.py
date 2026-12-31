"""Home screen: one card each for the player and the editor."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtCore import QPointF
from PySide6.QtCore import QProcess, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QImageReader, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QToolButton, QVBoxLayout, QWidget)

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
                  line="rgba(30,50,45,65)", tints=("#eaf7f1", "#fdf0e4"), alpha=150),
    "dark": dict(bg="#121b28", text="#f4f7f8", muted="#a9b8bc", chip="rgba(255,255,255,18)",
                 theme_bg="rgba(18,27,40,235)", tip_bg="rgba(12,20,30,225)",
                 line="rgba(255,255,255,80)", tints=("#1f4a44", "#4a2f24"), alpha=200),
}
GREEN, ORANGE = "#17ad7c", "#f97316"
VIOLET, BLUE = "#8b5cf6", "#2f80ed"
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
#home QLabel#title {{ font-size: 14pt; font-weight: 700; }}
#home QCheckBox {{ font-weight: 700; spacing: 0; }}
#home QCheckBox {{ spacing: 8px; }}
#home QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {muted}; border-radius: 3px; }}
#home QCheckBox::indicator:checked {{ background: {green}; border-color: {green}; image: url("{tick}"); }}
#home QLabel#pill {{ background: {chip}; border: 1px solid {line}; border-radius: 9px;
    padding: 1px 7px; font-size: 8pt; color: {muted}; }}
#home QLabel#tip {{ background: {tip_bg}; border: 1px solid {line}; border-radius: 8px;
    padding: 7px 14px; color: {text}; }}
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
#home QToolButton:hover, #home QToolButton:focus, #home QPushButton:focus {{ border: 2px solid {text}; }}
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
        self._box = QRectF()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(True)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = painter_for(self)
        accent, muted = QColor(self.accent), QColor(self.colors["muted"])
        edge = QColor(self.accent)
        edge.setAlpha(110)
        p.setPen(QPen(edge, 1.2, Qt.PenStyle.DashLine))
        edge.setAlpha(18)
        p.setBrush(edge)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)
        chips = 58 if self.objectName() == "edit_zone" else 26  # room kept at the bottom
        mid, free = self.width() / 2, self.height() - chips
        icon_room = 36 if free >= 100 else 0
        top = max(4, (free - 56 - icon_room) / 2)
        if icon_room:  # cloud with an upload arrow
            p.setPen(QPen(accent, 2.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            cloud = QPainterPath()
            cloud.moveTo(mid - 9, top + 27)
            cloud.cubicTo(mid - 24, top + 27, mid - 22, top + 9, mid - 10, top + 11)
            cloud.cubicTo(mid - 8, top - 3, mid + 12, top - 2, mid + 12, top + 12)
            cloud.cubicTo(mid + 24, top + 12, mid + 23, top + 27, mid + 10, top + 27)
            p.drawPath(cloud)
            for x, y in ((0, 32), (-6, 22), (6, 22)):
                p.drawLine(QPointF(mid + x, top + y), QPointF(mid, top + 16))
        p.setPen(muted)
        p.drawText(QRectF(0, top + icon_room, self.width(), 20), Qt.AlignmentFlag.AlignCenter,
                   f"Drop {self.words} here or")
        self._box = QRectF(mid - 58, top + icon_room + 24, 116, 30)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawRoundedRect(self._box, 7, 7)
        font = p.font()
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor("white"))
        p.drawText(self._box, Qt.AlignmentFlag.AlignCenter, "Browse Files")
        if self.pills and free + 22 > self._box.bottom():
            font.setBold(False)
            font.setPointSize(8)
            p.setFont(font)
            p.setPen(muted)
            text = "  •  ".join(self.pills)
            if p.fontMetrics().horizontalAdvance(text) > self.width() - 12:
                text = " · ".join(self.pills)
            p.drawText(QRectF(2, self.height() - 24, self.width() - 4, 18), Qt.AlignmentFlag.AlignCenter, text)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._box.contains(event.position()):
            event.accept()
        else:
            event.ignore()  # the card opens its tool

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._box.contains(event.position()):
            self.browse.emit()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.dropped.emit(paths)


class Tile(QToolButton):
    """A thumbnail button that grows with its card."""

    def __init__(self) -> None:
        super().__init__()
        self.length = 0.0
        self.setFixedSize(78, 50)
        self.setIconSize(QSize(92, 52))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self.property("still"):
            return
        p = painter_for(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 140))
        p.drawEllipse(QRectF(28, 14, 22, 22))
        p.setBrush(QColor("white"))
        arrow = QPainterPath()
        arrow.moveTo(36, 19)
        arrow.lineTo(45, 25)
        arrow.lineTo(36, 31)
        p.drawPath(arrow)
        if self.length > 0:
            minutes, seconds = divmod(int(self.length), 60)
            box = QRectF(39, 35, 36, 13)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(box, 3, 3)
            p.setPen(QColor("white"))
            font = p.font()
            font.setPointSize(7)
            p.setFont(font)
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, f"{minutes}:{seconds:02}")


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
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pressed = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 12)
        layout.setSpacing(8)
        head = QHBoxLayout()
        badge = QLabel(symbol)
        badge.setFixedSize(30, 30)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(f"background: {accent}; color: white; border-radius: 8px; font-size: 12pt;")
        large = QLabel(title)
        large.setObjectName("title")
        large.setToolTip(text)
        head.addWidget(badge)
        head.addWidget(large, 1)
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
            inside.addStretch(1)
            chips = QGridLayout()
            chips.setSpacing(4)
            inside.addLayout(chips)
            for n, name in enumerate(("Trim", "Merge", "Compress", "Speed", "Effects", "Convert")):
                chip = QPushButton(name)
                chip.setObjectName("chip")
                chip.setStyleSheet("QPushButton#chip { padding: 1px 2px; font-size: 8pt; min-height: 20px; }")
                chip.clicked.connect(lambda *_, t=name: self.tool.emit(t))
                chips.addWidget(chip, n // 3, n % 3)
            self.zone.setMinimumHeight(130)

        side = QVBoxLayout()
        columns.addLayout(side, 1)
        noun = {"music": "Music", "image": "Pictures"}.get(kind, "Videos")
        self.toggle = QCheckBox(f"Recent {noun}")
        self.toggle.setToolTip(f"Show or hide recent {noun.lower()}")
        self.strip = QWidget()
        self.strip.setObjectName("plain")
        self.tiles = QGridLayout(self.strip)
        self.tiles.setContentsMargins(0, 0, 0, 0)
        self.tiles.setSpacing(5)
        self.tiles.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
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
            self.recent_button.setMinimumHeight(36)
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
        p.fillRect(QRectF(0, 0, self.width(), 42), band)
        p.restore()
        edge.setAlpha(210)
        p.setPen(QPen(edge, 1.4))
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
        self._rows = 2
        self._library: Library | None = None
        self._thumbs: dict[Path, QIcon] = {}
        self._queue: list[Path] = []
        self._process: QProcess | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 10)
        root.setSpacing(0)

        # Same height, margins and spacing as the Player / Editor header.
        header = QWidget()
        header.setObjectName("plain")
        header.setFixedHeight(46)
        top = QHBoxLayout(header)
        top.setContentsMargins(10, 4, 6, 4)
        top.setSpacing(8)
        top.addStretch(1)
        self.theme_button = ThemeSwitch()
        self.theme_button.clicked.connect(lambda *_: self.theme_requested.emit())
        top.addWidget(self.theme_button)
        top.addWidget(WindowButtons())
        root.addWidget(header)
        body = QVBoxLayout()
        body.setContentsMargins(36, 0, 36, 0)
        body.setSpacing(8)
        root.addLayout(body, 1)

        brand = QWidget()
        brand.setObjectName("plain")
        brand_layout = QHBoxLayout(brand)
        brand_layout.setContentsMargins(0, 0, 0, 0)
        brand_layout.setSpacing(10)
        logo = QLabel()
        logo_pixmap = QPixmap(str(ASSETS / "logo.png"))
        if not logo_pixmap.isNull():
            logo.setPixmap(logo_pixmap.scaled(76, 76, Qt.AspectRatioMode.KeepAspectRatio,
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
        tagline = QLabel("Choose where you want to start")
        tagline.setObjectName("tagline")
        body.addSpacing(0)  # sized in resizeEvent
        body.addWidget(brand)
        body.addWidget(tagline)
        body.addSpacing(14)

        videos = " ".join(f"*{ext}" for ext in sorted(VIDEO_EXT))
        self.player_card = Card("play", "▶", GREEN, "Video Player",
                                "Videos, playlists, subtitles and playback", videos)
        self.music_card = Card("music", "♫", VIOLET, "Music Player",
                               "Music, albums, artists and playlists", AUDIO_PATTERNS)
        self.image_card = Card("image", "▣", BLUE, "Image Editor",
                               "Crop, resize, adjust and export images", IMAGE_PATTERNS)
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
        for card, row, column in ((self.player_card, 0, 0), (self.music_card, 1, 0),
                                  (self.editor_card, 0, 1), (self.image_card, 1, 1)):
            cards.addWidget(card, row, column)
        for n in (0, 1):
            cards.setColumnStretch(n, 1)
            cards.setRowStretch(n, 1)
        body.addLayout(cards, 1)
        body.addSpacing(14)
        tip = QLabel("💡 Tip: Drag && drop videos, music, pictures or projects here   •   "
                     "Local processing · 100% secure on this computer".replace("&&", "&"))
        tip.setObjectName("tip")
        body.addWidget(tip, 0, Qt.AlignmentFlag.AlignHCenter)
        self.editor_card.tool.connect(self.tool_requested)
        self.editor_card.recent_button.clicked.connect(lambda *_: self.recent_requested.emit())
        self._root, self._body = root, (brand, tagline, cards)
        self._logo = logo

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        content_width = min(max(int(self.width() * .76), 780), max(780, self.width() - 72), 1450)
        side = max(36, (self.width() - content_width) // 2)
        for label in self._body[:2]:
            label.setContentsMargins(side - 36, 0, 0, 0)
        self._body[2].setContentsMargins(side - 36, 0, side - 36, 0)
        drop = max(0, min(int(self.height() * .1) - 40, self.height() - 900))
        body_item = self._root.itemAt(1)
        body = body_item.layout() if body_item is not None else None
        if body is not None:
            top_item = body.itemAt(0)
            spacer = top_item.spacerItem() if top_item is not None else None
            if spacer is not None:
                spacer.changeSize(0, drop)
            body.invalidate()
        self._body[1].setVisible(self.height() >= 880)
        self._logo.setVisible(self.height() >= 660)
        self._compact()
        if self.backdrop.isNull():
            self._render()
        else:
            self._render_timer.start(80)

    def _compact(self) -> None:
        """Short windows show one row of recents, very short ones none."""
        rows = 2 if self.height() >= 740 else 1
        for card in self.cards:
            card.toggle.setVisible(self.height() >= 600)
            card.strip.setVisible(card.toggle.isChecked() and self.height() >= 600)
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
        for card, key in zip(self.cards, ("recent_player", "recent_music", "recent_image", "recent_editor")):
            card.toggle.setChecked(preferences.get(key))
            card.strip.setVisible(preferences.get(key))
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

    def _show_recent(self, card: Card, key: str, shown: bool) -> None:
        if self._preferences is None:
            return
        self._preferences.set(key, shown)
        self._preferences.sync()
        self._compact()
        self.refresh()

    def refresh(self) -> None:
        if self._library is None:
            return
        self._queue = []
        lengths = {m.path: m.duration for m in self._library.media()}
        sounds = {p.lstrip("*").lower() for p in AUDIO_PATTERNS.split()}
        stills = {p.lstrip("*").lower() for p in IMAGE_PATTERNS.split()}
        try:
            pictures = [Path(p) for p in json.loads(self.image_recents.read_text("utf-8"))]
        except (AttributeError, OSError, ValueError, TypeError):
            pictures = []
        for card, paths, signal in ((self.player_card, list(lengths), self.play_files),
                                    (self.music_card, list(lengths), self.music_files),
                                    (self.image_card, pictures, self.image_files),
                                    (self.editor_card, editor_recents(), self.edit_files)):
            while card.tiles.count():
                item = card.tiles.takeAt(0)
                if item is not None:
                    widget = item.widget()
                    if widget is not None:
                        widget.hide()
                        widget.deleteLater()
            if not card.toggle.isChecked():
                continue
            # Newest first; the same video reached by another path or a copy counts once.
            unique = {}
            for p in paths:
                kinds = {"music": sounds, "image": stills}.get(card.kind, VIDEO_EXT)
                if p.suffix.lower() in kinds and p.is_file():
                    unique.setdefault((p.name.casefold(), p.stat().st_size), p)
                    wanted = self._rows * {"music": 2, "image": 3}.get(card.kind, 2)
                    if len(unique) == wanted:
                        break
            found = list(unique.values())
            columns = {"music": 1, "image": 3}.get(card.kind, 2)
            for n, path in enumerate(found):
                tile = Tile()
                tile.length = lengths.get(path, 0)
                tile.setToolTip(path.name)
                tile.setAccessibleName(path.name)
                tile.setProperty("path", str(path))
                if card.kind == "music":  # a list row with the song's name
                    tile.deleteLater()
                    tile = QPushButton()
                    tile.setObjectName("chip")
                    tile.setFixedWidth(160)
                    tile.setText(tile.fontMetrics().elidedText(f"♫  {path.stem}", Qt.TextElideMode.ElideRight, 130))
                    tile.setStyleSheet("QPushButton#chip { text-align: left; }")
                    tile.setToolTip(path.name)
                elif card.kind == "image":
                    tile.setProperty("still", True)
                    tile.setFixedSize(52, 50)
                    tile.setIconSize(QSize(48, 46))
                    reader = QImageReader(str(path))
                    reader.setAutoTransform(True)
                    if reader.size().isValid():
                        reader.setScaledSize(reader.size().scaled(96, 92, Qt.AspectRatioMode.KeepAspectRatioByExpanding))
                    tile.setIcon(QIcon(QPixmap.fromImage(reader.read())))
                elif path in self._thumbs:
                    tile.setIcon(self._thumbs[path])
                else:
                    self._queue.append(path)
                tile.clicked.connect(lambda *_, p=str(path), s=signal: s.emit([p]))
                card.tiles.addWidget(tile, n // columns, n % columns)
            if not found:
                empty = QLabel(f"No {card.toggle.text().lower()} yet")
                empty.setObjectName("muted")
                card.tiles.addWidget(empty, 0, 0)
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
                for tile in self.findChildren(QToolButton):
                    if tile.property("path") == str(path):
                        tile.setIcon(self._thumbs[path])
            self._next_thumbnail()

        process.finished.connect(done)
        process.errorOccurred.connect(
            lambda error: done() if error == QProcess.ProcessError.FailedToStart else None)
        process.start(ffmpeg, ["-v", "error", "-i", str(path), "-frames:v", "1", "-vf",
                               "scale=336:208:force_original_aspect_ratio=increase,crop=336:208",
                               "-f", "image2pipe", "-c:v", "png", "-"])
