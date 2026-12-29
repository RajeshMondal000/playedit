"""Home screen: one card each for the player and the editor."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QProcess, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QToolButton, QVBoxLayout, QWidget)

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
#home QLabel#title {{ font-size: 15pt; font-weight: 700; }}
#home QCheckBox {{ font-weight: 700; spacing: 0; }}
#home QCheckBox::indicator {{ width: 0; height: 0; border: none; }}
#home QLabel#pill {{ background: {chip}; border: 1px solid {line}; border-radius: 9px;
    padding: 1px 7px; font-size: 8pt; color: {muted}; }}
#home QLabel#tip {{ background: {tip_bg}; border: 1px solid {line}; border-radius: 8px;
    padding: 7px 14px; color: {text}; }}
#home QPushButton#theme {{ background: {theme_bg}; color: {text};
    border: 1px solid {line}; border-radius: 8px; padding: 5px 12px; }}
#home QPushButton#chip {{ background: {chip}; color: {text};
    border: 1px solid {line}; border-radius: 8px; padding: 5px 12px; }}
#home QPushButton#chip:hover {{ border-color: {orange}; }}
#home QPushButton#play, #home QPushButton#edit {{ color: white; border: none; border-radius: 8px;
    padding: 10px; font-weight: 700; }}
#home QPushButton#play {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0f8f6c, stop:1 #1fb58a); }}
#home QPushButton#edit {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #e56a12, stop:1 #f7973f); }}
#home QToolButton {{ background: {chip}; border: 1px solid {line}; border-radius: 8px; padding: 0; }}
#home QToolButton:hover, #home QToolButton:focus, #home QPushButton:focus {{ border: 2px solid {text}; }}
"""


def painter_for(widget) -> QPainter:
    painter = QPainter(widget)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    return painter


class DropZone(QLabel):
    """Click to browse, or drop videos on it."""

    browse = Signal()
    dropped = Signal(list)

    def __init__(self, name: str, accent: str) -> None:
        super().__init__()
        self.setObjectName(name)
        self.accent, self.colors = accent, PALETTES["dark"]
        self.setAccessibleName("Drag and drop video here or browse")
        self.setMinimumHeight(84)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(True)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = painter_for(self)
        muted, mid, top = QColor(self.colors["muted"]), self.width() / 2, self.height() / 2 - 28
        p.setPen(QPen(QColor(128, 140, 145, 140), 1.2, Qt.PenStyle.DashLine))
        p.setBrush(QColor(128, 140, 145, 24))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 9, 9)
        p.setPen(QPen(muted, 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.objectName() == "play_zone":  # cloud with an upload arrow
            cloud = QPainterPath()
            cloud.moveTo(mid - 8, top + 24)
            cloud.cubicTo(mid - 21, top + 24, mid - 19, top + 8, mid - 9, top + 10)
            cloud.cubicTo(mid - 7, top - 2, mid + 11, top - 1, mid + 11, top + 11)
            cloud.cubicTo(mid + 21, top + 11, mid + 20, top + 24, mid + 9, top + 24)
            p.drawPath(cloud)
            for x1, y1, x2, y2 in ((0, 29, 0, 14), (-5, 19, 0, 14), (5, 19, 0, 14)):
                p.drawLine(int(mid + x1), int(top + y1), int(mid + x2), int(top + y2))
        else:
            font = p.font()
            font.setPointSize(22)
            p.drawText(QRectF(0, top - 6, self.width(), 38), Qt.AlignmentFlag.AlignCenter, "✂")
        lead, link = "Drag & drop video here or ", "browse"
        metrics = p.fontMetrics() if self.objectName() == "play_zone" else self.fontMetrics()
        p.setFont(self.font())
        x = int(mid - (metrics.horizontalAdvance(lead + link)) / 2)
        p.drawText(x, int(top + 52), lead)
        p.setPen(QColor(self.accent))
        p.drawText(x + metrics.horizontalAdvance(lead), int(top + 52), link)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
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
        self.setFixedSize(82, 56)
        self.setIconSize(QSize(92, 52))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        p = painter_for(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 140))
        p.drawEllipse(QRectF(30, 17, 22, 22))
        p.setBrush(QColor("white"))
        arrow = QPainterPath()
        arrow.moveTo(38, 22)
        arrow.lineTo(47, 28)
        arrow.lineTo(38, 34)
        p.drawPath(arrow)
        if self.length > 0:
            minutes, seconds = divmod(int(self.length), 60)
            box = QRectF(42, 40, 36, 13)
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

    def __init__(self, kind: str, symbol: str, accent: str, eyebrow: str, title: str) -> None:
        super().__init__()
        self.setObjectName("card")
        self.kind, self.accent, self.colors = kind, accent, PALETTES["dark"]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(14)
        badge = QLabel(symbol)
        badge.setFixedSize(46, 46)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(f"background: {accent}; color: white; border-radius: 10px; font-size: 18pt;")
        names = QVBoxLayout()
        small = QLabel(eyebrow)
        small.setStyleSheet(f"color: {accent}; font-weight: 700;")
        large = QLabel(title)
        large.setObjectName("title")
        names.addWidget(small)
        names.addWidget(large)
        head.addWidget(badge)
        head.addLayout(names, 1)
        layout.addLayout(head)

        zone = self.zone = DropZone(f"{kind}_zone", accent)
        zone.browse.connect(self.browse)
        zone.dropped.connect(self.files)
        layout.addWidget(zone, 1)  # takes the spare height

        self.toggle = QCheckBox("Recent Videos")
        self.toggle.setToolTip("Show or hide recent videos")
        self.strip = QWidget()
        self.strip.setObjectName("plain")
        self.strip.setFixedHeight(58)
        self.tiles = QHBoxLayout(self.strip)
        self.tiles.setContentsMargins(0, 0, 0, 0)
        if kind == "play":
            row = QHBoxLayout()
            row.addWidget(self.toggle)
            row.addStretch(1)
            for text in ("4K UHD", "MP4", "MKV", "AVI"):
                pill = QLabel(text)
                pill.setObjectName("pill")
                row.addWidget(pill)
            layout.addLayout(row)
            layout.addWidget(self.strip)
        else:
            heading = QLabel("Quick Tools")
            heading.setStyleSheet("font-weight: 700;")
            layout.addWidget(heading)
            chips = QVBoxLayout()
            chips.setSpacing(6)
            for names in (("Trim", "Merge", "Compress", "Speed", "Effects"), ("Convert",)):
                row = QHBoxLayout()
                for text in names:
                    chip = QPushButton(text)
                    chip.setObjectName("chip")
                    if text in ("Speed", "Effects"):
                        chip.setToolTip("Not available yet")
                    else:
                        chip.clicked.connect(lambda *_, t=text: self.tool.emit(t))
                    row.addWidget(chip)
                row.addStretch(1)
                chips.addLayout(row)
            layout.addLayout(chips)

        button = QPushButton(f"Open {title}  →")
        button.setObjectName(kind)
        button.clicked.connect(lambda *_: self.opened.emit())
        layout.addWidget(button)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = painter_for(self)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 14, 14)
        p.save()
        p.setClipPath(shape)
        tint = QColor(self.colors["tints"][self.kind == "edit"])
        tint.setAlpha(self.colors["alpha"])
        p.fillPath(shape, tint)
        p.restore()
        edge = QColor(self.accent)
        edge.setAlpha(110)
        p.setPen(QPen(edge, 1))
        p.drawPath(shape)

    def browse(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(VIDEO_EXT))
        paths, _ = QFileDialog.getOpenFileNames(self, "Open video", "", f"Video ({patterns})")
        if paths:
            self.files.emit(paths)


class HomePage(QWidget):
    open_player_requested = Signal()
    open_editor_requested = Signal()
    play_files = Signal(list)
    edit_files = Signal(list)
    theme_requested = Signal()
    tool_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("home")
        self.setAcceptDrops(True)
        self.setMinimumSize(860, 540)
        self.colors, self.art = PALETTES["dark"], QPixmap()
        self.backdrop = QPixmap()
        self._preferences: Preferences | None = None
        self._library: Library | None = None
        self._thumbs: dict[Path, QIcon] = {}
        self._queue: list[Path] = []
        self._process: QProcess | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 16)
        root.setSpacing(0)

        # Same height, margins and spacing as the Player / Editor header.
        header = QWidget()
        header.setObjectName("plain")
        header.setFixedHeight(46)
        top = QHBoxLayout(header)
        top.setContentsMargins(10, 4, 6, 4)
        top.setSpacing(8)
        top.addStretch(1)
        self.theme_button = QPushButton()
        self.theme_button.setObjectName("theme")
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
            logo.setPixmap(logo_pixmap.scaled(92, 92, Qt.AspectRatioMode.KeepAspectRatio,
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
        body.addStretch(1)
        body.addWidget(brand)
        body.addWidget(tagline)
        body.addSpacing(14)

        self.player_card = Card("play", "▶", GREEN, "WATCH & MANAGE", "Video Player")
        self.editor_card = Card("edit", "✂", ORANGE, "CREATE & PROCESS", "Video Editor")
        self.player_card.opened.connect(self.open_player_requested)
        self.editor_card.opened.connect(self.open_editor_requested)
        self.player_card.files.connect(self.play_files)
        self.editor_card.files.connect(self.edit_files)
        cards = QHBoxLayout()
        cards.setSpacing(18)
        cards.addWidget(self.player_card, 1)
        cards.addWidget(self.editor_card, 1)
        body.addLayout(cards, 8)
        body.addStretch(1)
        tip = QLabel("💡 Tip: Drag && drop any video file here to start instantly   •   "
                     "Local processing · 100% secure on this computer".replace("&&", "&"))
        tip.setObjectName("tip")
        body.addWidget(tip, 0, Qt.AlignmentFlag.AlignHCenter)
        self.editor_card.tool.connect(self.tool_requested)
        self._root, self._body = root, (brand, tagline, cards)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        content_width = min(max(int(self.width() * .82), 780), max(780, self.width() - 72), 1450)
        side = max(36, (self.width() - content_width) // 2)
        for label in self._body[:2]:
            label.setContentsMargins(side - 36, 0, 0, 0)
        self._body[2].setContentsMargins(side - 36, 0, side - 36, 0)
        self._render()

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
        QPainter(self).drawPixmap(0, 0, self.backdrop)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.play_files.emit(paths)

    def bind(self, preferences: Preferences, library: Library) -> None:
        self._preferences, self._library = preferences, library
        card, key = self.player_card, "recent_player"
        card.toggle.setChecked(preferences.get(key))
        card.strip.setVisible(preferences.get(key))
        card.toggle.toggled.connect(lambda on: self._show_recent(card, key, on))

    def apply_theme(self, theme: str) -> None:
        name = "light" if theme == "light" else "dark"
        self.colors = PALETTES[name]
        self.setStyleSheet(STYLE.format(green=GREEN, orange=ORANGE, **self.colors))
        self.art = QPixmap(str(ASSETS / f"home_{name}.png"))
        for card in (self.player_card, self.editor_card):
            card.colors = card.zone.colors = self.colors
            card.update()
        self._render()

    def _show_recent(self, card: Card, key: str, shown: bool) -> None:
        if self._preferences is None:
            return
        self._preferences.set(key, shown)
        self._preferences.sync()
        card.strip.setVisible(shown)
        self.refresh()

    def refresh(self) -> None:
        if self._library is None:
            return
        self._queue = []
        lengths = {m.path: m.duration for m in self._library.media()}
        for card, paths, signal in ((self.player_card, list(lengths), self.play_files),):
            while card.tiles.count():
                item = card.tiles.takeAt(0)
                if item is not None:
                    widget = item.widget()
                    if widget is not None:
                        widget.hide()
                        widget.deleteLater()
            if not card.toggle.isChecked():
                continue
            found = [p for p in paths if p.suffix.lower() in VIDEO_EXT and p.is_file()][:4]
            for path in found:
                tile = Tile()
                tile.length = lengths.get(path, 0)
                tile.setToolTip(path.name)
                tile.setAccessibleName(path.name)
                tile.setProperty("path", str(path))
                if path in self._thumbs:
                    tile.setIcon(self._thumbs[path])
                else:
                    self._queue.append(path)
                tile.clicked.connect(lambda *_, p=str(path), s=signal: s.emit([p]))
                card.tiles.addWidget(tile)
            if not found:
                empty = QLabel("No recent videos yet")
                empty.setObjectName("muted")
                card.tiles.addWidget(empty)
            card.tiles.addStretch(100 if not found else 1)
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
