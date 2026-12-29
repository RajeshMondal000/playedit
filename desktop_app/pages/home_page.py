"""Home screen: one card each for the player and the editor."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QProcess, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from desktop_app.playlist.service import VIDEO_EXT
from desktop_app.runtime import find_tool
from desktop_app.services.recent import editor_recents

PALETTES = {
    "light": dict(bg="#f5f7f6", card="#ffffff", line="#dfe6e3", text="#17211e", muted="#596763",
                  play_zone="#f0f6f4", edit_zone="#fdf1e7"),
    "dark": dict(bg="#0f1a17", card="#162521", line="#29403a", text="#f2f7f5", muted="#9db2ab",
                 play_zone="#1b2e29", edit_zone="#2a2a22"),
}
GREEN, ORANGE = "#14997a", "#f5852f"
STYLE = """
#home {{ background: {bg}; }}
#home QLabel, #home QCheckBox, #home QWidget#plain {{ background: transparent; color: {text}; }}
#home QLabel#muted {{ color: {muted}; }}
#home QLabel#brand {{ font-size: 40pt; font-weight: 800; }}
#home QLabel#title {{ font-size: 16pt; font-weight: 700; }}
#home QFrame#card {{ background: {card}; border: 1px solid {line}; border-radius: 14px; }}
#home QLabel#play_zone, #home QLabel#edit_zone {{ border: 2px dashed {line}; border-radius: 10px; }}
#home QLabel#play_zone {{ background: {play_zone}; }}
#home QLabel#edit_zone {{ background: {edit_zone}; }}
#home QPushButton#theme {{ background: {card}; color: {text}; border: 1px solid {line};
    border-radius: 8px; padding: 5px 12px; }}
#home QPushButton#play, #home QPushButton#edit {{ color: white; border: none; border-radius: 9px;
    padding: 12px; font-weight: 700; }}
#home QPushButton#play {{ background: {green}; }}
#home QPushButton#edit {{ background: {orange}; }}
#home QToolButton {{ background: {line}; color: {text}; border: 2px solid {line};
    border-radius: 8px; padding: 0; }}
#home QToolButton:hover, #home QPushButton:focus {{ border: 2px solid {text}; }}
"""


class DropZone(QLabel):
    """Click to browse, or drop videos on it."""

    browse = Signal()
    dropped = Signal(list)

    def __init__(self, name: str, accent: str) -> None:
        super().__init__(f"Drag &amp; drop video here or <b style='color:{accent}'><u>browse</u></b>")
        self.setObjectName(name)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(76)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(True)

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
        self.setMinimumSize(72, 48)
        self.setMaximumSize(168, 104)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(168, 104)

    def resizeEvent(self, event) -> None:  # noqa: N802
        self.setIconSize(self.size() - QSize(4, 4))
        super().resizeEvent(event)


class Card(QFrame):
    opened = Signal()
    files = Signal(list)

    def __init__(self, kind: str, symbol: str, accent: str, eyebrow: str, title: str) -> None:
        super().__init__()
        self.setObjectName("card")
        self.kind = kind
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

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

        zone = DropZone(f"{kind}_zone", accent)
        zone.browse.connect(self.browse)
        zone.dropped.connect(self.files)
        layout.addWidget(zone, 1)  # takes the spare height

        self.toggle = QCheckBox("Recent Videos")
        layout.addWidget(self.toggle)
        self.strip = QWidget()
        self.strip.setObjectName("plain")
        self.strip.setFixedHeight(108)
        self.tiles = QHBoxLayout(self.strip)
        self.tiles.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.strip)

        button = QPushButton(f"Open {title}  →")
        button.setObjectName(kind)
        button.clicked.connect(lambda *_: self.opened.emit())
        layout.addWidget(button)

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

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("home")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._preferences = self._library = None
        self._thumbs: dict[Path, QIcon] = {}
        self._queue: list[Path] = []
        self._process: QProcess | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(36, 24, 36, 28)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.addStretch(1)
        version = QLabel("DESKTOP PREVIEW  ·  0.1.0")
        version.setObjectName("muted")
        self.theme_button = QPushButton()
        self.theme_button.setObjectName("theme")
        self.theme_button.clicked.connect(lambda *_: self.theme_requested.emit())
        top.addWidget(version)
        top.addWidget(self.theme_button)
        root.addLayout(top)

        brand = QLabel("PlayEdit")
        brand.setObjectName("brand")
        tagline = QLabel("Choose where you want to start")
        tagline.setObjectName("muted")
        root.addWidget(brand)
        root.addWidget(tagline)
        root.addSpacing(16)

        self.player_card = Card("play", "▶", GREEN, "WATCH & MANAGE", "Video Player")
        self.editor_card = Card("edit", "✂", ORANGE, "CREATE & PROCESS", "Video Editor")
        self.player_card.opened.connect(self.open_player_requested)
        self.editor_card.opened.connect(self.open_editor_requested)
        self.player_card.files.connect(self.play_files)
        self.editor_card.files.connect(self.edit_files)
        cards = QHBoxLayout()
        cards.setSpacing(20)
        cards.addWidget(self.player_card, 1)
        cards.addWidget(self.editor_card, 1)
        root.addLayout(cards, 1)

    def bind(self, preferences, library) -> None:
        self._preferences, self._library = preferences, library
        for card, key in ((self.player_card, "recent_player"), (self.editor_card, "recent_editor")):
            card.toggle.setChecked(preferences.get(key))
            card.strip.setVisible(preferences.get(key))
            card.toggle.toggled.connect(lambda on, c=card, k=key: self._show_recent(c, k, on))

    def apply_theme(self, theme: str) -> None:
        palette = PALETTES["light" if theme == "light" else "dark"]
        self.setStyleSheet(STYLE.format(green=GREEN, orange=ORANGE, **palette))

    def _show_recent(self, card: Card, key: str, shown: bool) -> None:
        self._preferences.set(key, shown)
        self._preferences.sync()
        card.strip.setVisible(shown)
        self.refresh()

    def refresh(self) -> None:
        if self._library is None:
            return
        self._queue = []
        for card, paths, signal in (
                (self.player_card, [m.path for m in self._library.media()], self.play_files),
                (self.editor_card, editor_recents(), self.edit_files)):
            while card.tiles.count():
                widget = card.tiles.takeAt(0).widget()
                if widget:
                    widget.hide()
                    widget.deleteLater()
            if not card.toggle.isChecked():
                continue
            found = [p for p in paths if p.suffix.lower() in VIDEO_EXT and p.is_file()][:5]
            for path in found:
                tile = Tile()
                tile.setToolTip(path.name)
                tile.setAccessibleName(path.name)
                tile.setProperty("path", str(path))
                if path in self._thumbs:
                    tile.setIcon(self._thumbs[path])
                else:
                    tile.setText("▶")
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
            image.loadFromData(bytes(process.readAllStandardOutput()))
            self._process = None
            process.deleteLater()
            if not image.isNull():
                self._thumbs[path] = QIcon(image)
                for tile in self.findChildren(QToolButton):
                    if tile.property("path") == str(path):
                        tile.setText("")
                        tile.setIcon(self._thumbs[path])
            self._next_thumbnail()

        process.finished.connect(done)
        process.errorOccurred.connect(
            lambda error: done() if error == QProcess.ProcessError.FailedToStart else None)
        process.start(ffmpeg, ["-v", "error", "-i", str(path), "-frames:v", "1", "-vf",
                               "scale=336:208:force_original_aspect_ratio=increase,crop=336:208",
                               "-f", "image2pipe", "-c:v", "png", "-"])
