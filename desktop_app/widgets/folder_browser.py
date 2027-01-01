"""A small file manager for the master folder, shared by both players."""
from __future__ import annotations

import logging
import os
from pathlib import Path

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (QFileDialog, QFileIconProvider, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

ROLE = Qt.ItemDataRole.UserRole


class FolderBrowser(QWidget):
    """``play(files, index)`` receives the chosen folder's media and the clicked one."""

    def __init__(self, setting: Path, extensions: set, play, theme=None, parent=None) -> None:
        super().__init__(parent)
        self.setting, self.extensions, self.play, self.theme = setting, extensions, play, theme
        self.master: Path | None = None
        self.here: Path | None = None
        self.words = ""
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName("folderBrowser")
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.up = QPushButton("← Up")
        self.up.clicked.connect(lambda: self.open(self.here.parent))
        self.path = QLabel()
        self.path.setTextFormat(Qt.TextFormat.PlainText)
        choose = QPushButton("Set master folder")
        choose.clicked.connect(self.choose)
        top.addWidget(self.up)
        top.addWidget(self.path, 1)
        top.addWidget(choose)
        layout.addLayout(top)
        self.list = QListWidget()
        self.list.itemActivated.connect(self._activate)
        layout.addWidget(self.list, 1)
        if parent is not None:  # laid over its parent, following its size
            parent.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(watched.rect())
        return False

    def restyle(self) -> None:
        if self.theme is None:
            return  # inherits the page's sheet
        back, ink, button = (("#eef4f1", "#1c2430", "#ffffff") if self.theme() == "light"
                             else ("#101823", "#eaf0f7", "#1f2b3d"))
        self.setStyleSheet(
            f"#folderBrowser {{ background:{back}; }} QLabel {{ color:{ink}; }}"
            f"QListWidget {{ background:transparent; border:0; color:{ink}; }}"
            "QListWidget::item { padding:7px; }"
            f"QPushButton {{ background:{button}; color:{ink}; border:0; border-radius:8px;"
            " padding:7px 14px; }")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.restyle()
        self.reload()

    def reload(self) -> None:
        try:
            saved = self.setting.read_text(encoding="utf-8").strip()
        except OSError:
            saved = ""
        master = Path(saved) if saved else None
        if master != self.master:  # changed here or in the other player
            self.master = self.here = master
        self.open(self.here)

    def choose(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Set master folder",
                                                  str(self.master or Path.home()))
        if not folder:
            return
        try:
            self.setting.parent.mkdir(parents=True, exist_ok=True)
            self.setting.write_text(folder, encoding="utf-8")
        except OSError:
            logging.warning("Could not save the master folder", exc_info=True)
            self.path.setText("Could not save the master folder")
            return
        self.reload()

    def filter(self, text: str) -> None:
        self.words = text.lower()
        for row in range(self.list.count()):
            item = self.list.item(row)
            item.setHidden(self.words not in item.text().lower())

    def open(self, folder: Path | None) -> None:
        self.list.clear()
        self.here = folder
        self.up.setEnabled(bool(folder and folder != self.master))
        if folder is None:
            self.path.setText("No master folder yet. Press “Set master folder”.")
            return
        try:
            with os.scandir(folder) as found:
                entries = [(e.is_dir(), e.name) for e in found if not e.name.startswith(".")]
        except OSError:
            self.path.setText(f"Cannot open {folder}")
            return
        self.path.setText(str(folder))
        icons = QFileIconProvider()
        pictures = (icons.icon(QFileIconProvider.IconType.File),
                    icons.icon(QFileIconProvider.IconType.Folder))
        for is_dir, name in sorted(entries, key=lambda e: (not e[0], e[1].lower())):
            if is_dir or os.path.splitext(name)[1].lower() in self.extensions:
                item = QListWidgetItem(pictures[is_dir], name, self.list)
                item.setData(ROLE, (is_dir, str(folder / name)))
        self.filter(self.words)

    def _activate(self, item) -> None:
        is_dir, path = item.data(ROLE)
        if is_dir:
            self.open(Path(path))
            return
        rows = (self.list.item(i).data(ROLE) for i in range(self.list.count()))
        files = [p for d, p in rows if not d]
        self.play(files, files.index(path))
