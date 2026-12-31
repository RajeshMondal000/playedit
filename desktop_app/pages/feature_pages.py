"""Music Player and Image Editor: the shell pages the two tools will be built into."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from desktop_app.app_mode import AUDIO_PATTERNS, IMAGE_PATTERNS
from desktop_app.widgets.window_frame import WindowButtons


class _FeaturePage(QWidget):
    home_requested = Signal()
    TITLE = NOTE = OPEN = PATTERNS = ""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 16)
        header = QHBoxLayout()  # the top 46 px also drag the window
        header.setContentsMargins(10, 4, 6, 4)
        home = QPushButton("← PlayEdit")
        home.clicked.connect(lambda *_: self.home_requested.emit())
        header.addWidget(home)
        header.addStretch(1)
        header.addWidget(WindowButtons())
        root.addLayout(header)
        title = QLabel(self.TITLE)
        title.setStyleSheet("font-size: 24pt; font-weight: 700;")
        self.view = QLabel(self.NOTE)
        self.view.setWordWrap(True)
        self.view.setMinimumSize(1, 1)
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        browse = QPushButton(self.OPEN)
        browse.clicked.connect(lambda *_: self.browse())
        root.addWidget(title, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addWidget(self.view, 1)
        root.addWidget(browse, 0, Qt.AlignmentFlag.AlignHCenter)

    def browse(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, self.OPEN, "", f"Files ({self.PATTERNS})")
        if paths:
            self.open_files(paths)

    def open_files(self, paths: list) -> None:
        raise NotImplementedError

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.open_files(paths)


class MusicPlayerPage(_FeaturePage):
    play_requested = Signal(list)  # until the music library exists
    TITLE = "Music Player"
    NOTE = ("Albums, artists and playlists are coming.\n"
            "For now, audio files play in the Video Player.")
    OPEN = "Open audio files…"
    PATTERNS = AUDIO_PATTERNS

    def open_files(self, paths: list) -> None:
        self.play_requested.emit(paths)


class ImageEditorPage(_FeaturePage):
    TITLE = "Image Editor"
    NOTE = "Cropping, resizing, adjustments and export are coming.\nOpen a picture to view it."
    OPEN = "Open image…"
    PATTERNS = IMAGE_PATTERNS
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.picture = QPixmap()  # needs the running application, so not at class level

    def open_files(self, paths: list) -> None:
        picture = QPixmap(str(paths[0]))
        if picture.isNull():
            self.view.setText(f"{Path(paths[0]).name} could not be opened as a picture.")
            self.picture = picture
            return
        self.picture = picture
        self._fit()

    def _fit(self) -> None:
        if not self.picture.isNull():
            self.view.setPixmap(self.picture.scaled(
                self.view.size(), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if not hasattr(self, "picture"):  # resized while still being built
            return
        self.layout().activate()
        self._fit()
