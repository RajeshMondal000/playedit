"""A small file manager for the master folder, shared by both players."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from desktop_app.playlist.service import AUDIO_EXT

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QActionGroup, QColor, QIcon, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import (QFileDialog, QAbstractItemView, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QVBoxLayout, QWidget)

ROLE = Qt.ItemDataRole.UserRole
VIEWS = {"Extra large icons": 192, "Large icons": 128, "Medium icons": 80, "Small icons": 48,
         "List": 24}
SORTS = ("Name", "Date modified", "Type", "Size")


def _icon(kind: str) -> QIcon:
    """Drawn large, so it stays sharp at every view size."""
    picture = QPixmap(256, 256)
    picture.fill(Qt.GlobalColor.transparent)
    p = QPainter(picture)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)

    def box(color, x, y, w, h, r=14):
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(x, y, w, h), r, r)

    if kind == "folder":
        box("#e8a815", 20, 40, 100, 50)
        box("#e8a815", 20, 60, 216, 150)
        box("#ffd257", 20, 82, 216, 134)
    else:
        box("#e4e9f0", 48, 20, 160, 216)
        box("#f07816" if kind == "video" else "#17a87e", 68, 78, 120, 100, 18)
        p.setBrush(QColor("white"))
        if kind == "video":
            p.drawPolygon(QPolygonF([QPointF(110, 100), QPointF(110, 156), QPointF(156, 128)]))
        else:
            p.drawEllipse(QRectF(98, 132, 34, 28))
            p.drawRect(QRectF(122, 96, 10, 50))
            p.drawRect(QRectF(122, 96, 36, 14))
    p.end()
    return QIcon(picture)


def media_in(folder: Path, extensions: set) -> list[str]:
    """Every matching file in ``folder`` and its subfolders, in name order."""
    found = []
    for root, folders, names in os.walk(folder):
        folders.sort(key=str.lower)
        found += [os.path.join(root, n) for n in sorted(names, key=str.lower)
                  if os.path.splitext(n)[1].lower() in extensions]
    return found


class FolderBrowser(QWidget):
    """``play(files, index)`` opens one file; ``play_all(files)`` queues a whole folder."""

    def __init__(self, setting: Path, extensions: set, play, play_all, theme=None,
                 parent=None) -> None:
        super().__init__(parent)
        self.setting, self.extensions, self.play, self.theme = setting, extensions, play, theme
        self.master: Path | None = None
        self.here: Path | None = None
        self.words = ""
        self.play_all = play_all
        self.options = setting.with_name("folder_view.json")
        try:
            saved = json.loads(self.options.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        self.view = saved.get("view") if saved.get("view") in VIEWS else "Large icons"
        self.sort = saved.get("sort") if saved.get("sort") in SORTS else "Name"
        self.descending = bool(saved.get("descending"))
        self.icons: dict = {}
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
        for title, names, key in (("Sort", SORTS, "sort"), ("View", tuple(VIEWS), "view")):
            button, menu = QPushButton(title), QMenu(self)
            group = QActionGroup(menu)
            for name in names:
                action = menu.addAction(name, lambda k=key, n=name: self._set(k, n))
                action.setCheckable(True)
                action.setChecked(getattr(self, key) == name)
                group.addAction(action)
            if key == "sort":
                menu.addSeparator()
                order = menu.addAction("Descending")
                order.setCheckable(True)
                order.setChecked(self.descending)
                order.toggled.connect(lambda on: self._set("descending", on))
            button.setMenu(menu)
            top.addWidget(button)
        top.addWidget(choose)
        layout.addLayout(top)
        self.list = QListWidget()
        self.list.itemActivated.connect(self._activate)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        layout.addWidget(self.list, 1)
        self._arrange()
        self._style_list("")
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
            f"QPushButton {{ background:{button}; color:{ink}; border:0; border-radius:8px;"
            " padding:7px 14px; }")
        self._style_list(f"color:{ink};")

    def _style_list(self, color: str) -> None:
        # On the list itself, so no page sheet can put an outline back round an item.
        self.list.setStyleSheet(
            f"QListWidget {{ background:transparent; border:0; outline:0; {color} }}"
            f"QListWidget::item {{ border:0; outline:0; border-radius:8px; padding:4px; {color} }}"
            "QListWidget::item:hover { background:rgba(23,168,122,30); }"
            f"QListWidget::item:selected {{ background:rgba(23,168,122,70); border:0; {color} }}")

    def _arrange(self) -> None:
        size, grid = VIEWS[self.view], self.view != "List"
        self.list.setViewMode(QListWidget.ViewMode.IconMode if grid
                              else QListWidget.ViewMode.ListMode)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setWordWrap(grid)
        self.list.setIconSize(QSize(size, size))
        self.list.setGridSize(QSize(max(size + 40, 110), size + 58) if grid else QSize())

    def _set(self, key: str, value) -> None:
        setattr(self, key, value)
        try:
            self.options.parent.mkdir(parents=True, exist_ok=True)
            self.options.write_text(json.dumps(
                {"view": self.view, "sort": self.sort, "descending": self.descending}),
                encoding="utf-8")
        except OSError:
            logging.warning("Could not save the folder view", exc_info=True)
        self._arrange()
        self.open(self.here)

    def _menu(self, point) -> None:
        item = self.list.itemAt(point)
        if item is None:
            return
        is_dir, path = item.data(ROLE)
        menu = QMenu(self)
        if is_dir:
            menu.addAction("Open", lambda: self.open(Path(path)))
            menu.addAction("Play folder as playlist", lambda: self._play_folder(Path(path)))
        else:
            menu.addAction("Play", lambda: self._activate(item))
        menu.exec(self.list.viewport().mapToGlobal(point))

    def _play_folder(self, folder: Path) -> None:
        files = media_in(folder, self.extensions)
        if files:
            self.play_all(files)
        else:
            self.path.setText(f"Nothing to play in {folder.name}")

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
        entries = []
        try:
            with os.scandir(folder) as found:
                for e in found:
                    is_dir, ext = e.is_dir(), os.path.splitext(e.name)[1].lower()
                    if e.name.startswith(".") or not (is_dir or ext in self.extensions):
                        continue
                    info = e.stat()
                    rank = {"Name": 0, "Date modified": info.st_mtime, "Type": ext,
                            "Size": 0 if is_dir else info.st_size}[self.sort]
                    entries.append((is_dir, rank, e.name.lower(), e.name, ext))
        except OSError:
            self.path.setText(f"Cannot open {folder}")
            return
        self.path.setText(str(folder))
        entries.sort(key=lambda e: e[1:3], reverse=self.descending)
        entries.sort(key=lambda e: not e[0])  # folders stay first
        for is_dir, _, _, name, ext in entries:
            kind = "folder" if is_dir else "audio" if ext in AUDIO_EXT else "video"
            if kind not in self.icons:
                self.icons[kind] = _icon(kind)
            item = QListWidgetItem(self.icons[kind], name, self.list)
            item.setData(ROLE, (is_dir, str(folder / name)))
            item.setToolTip(name)
            if self.view != "List":
                item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.filter(self.words)

    def _activate(self, item) -> None:
        is_dir, path = item.data(ROLE)
        if is_dir:
            self.open(Path(path))
            return
        rows = (self.list.item(i).data(ROLE) for i in range(self.list.count()))
        files = [p for d, p in rows if not d]
        self.play(files, files.index(path))
