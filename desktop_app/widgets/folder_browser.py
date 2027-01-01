"""A small file manager for the master folder, shared by both players."""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from desktop_app.playlist.service import AUDIO_EXT
from desktop_app.services.file_ops import Collect, Thumbnails, Transfer, free_name

from PySide6.QtCore import (QEvent, QFile, QFileSystemWatcher, QMimeData, QPointF, QRectF, QSize,
                            Qt, QTimer, QUrl)
from PySide6.QtGui import (QActionGroup, QColor, QDesktopServices, QIcon, QKeySequence, QPainter,
                           QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QApplication, QInputDialog, QMessageBox, QFileDialog, QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QProgressBar,
                               QListWidgetItem, QMenu, QPushButton, QVBoxLayout, QWidget)

ROLE = Qt.ItemDataRole.UserRole
EFFECT = 'application/x-qt-windows-mime;value="Preferred DropEffect"'  # Explorer's cut/copy flag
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


def _arrow(turn: int) -> QIcon:
    """A bold arrow: 0 points left, 90 up, 180 right. Grey when it cannot be used."""
    icon = QIcon()
    for mode, color in ((QIcon.Mode.Normal, QColor("#0f9b73")),
                        (QIcon.Mode.Disabled, QColor(140, 140, 140, 130))):
        picture = QPixmap(96, 96)
        picture.fill(Qt.GlobalColor.transparent)
        p = QPainter(picture)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(48, 48)
        p.rotate(turn)
        p.setPen(QPen(color, 13, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(QPolygonF([QPointF(-4, -28), QPointF(-32, 0), QPointF(-4, 28)]))
        p.drawLine(QPointF(-30, 0), QPointF(32, 0))
        p.end()
        icon.addPixmap(picture, mode)
    return icon


class FolderBrowser(QWidget):
    """``play(files, index)`` opens one file; ``play_all(files)`` queues a whole folder."""

    def __init__(self, setting: Path, extensions: set, play, play_all, theme=None,
                 parent=None) -> None:
        super().__init__(parent)
        self.setting, self.extensions, self.play, self.theme = setting, extensions, play, theme
        self.master: Path | None = None
        self.here: Path | None = None
        self.words = ""
        self.job = None  # one scan or copy at a time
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
        self.up.clicked.connect(lambda: self.go(self.here.parent))
        self.past: list = []
        self.future: list = []
        self.thumbs = None
        self.watcher = QFileSystemWatcher(self)
        self.changed = QTimer(self, singleShot=True, interval=500)
        self.changed.timeout.connect(lambda: self.open(self.here))
        self.watcher.directoryChanged.connect(lambda *_: self.changed.start())
        self.previous, self.next = QPushButton("←"), QPushButton("→")
        self.previous.clicked.connect(lambda *_: self.back())
        self.next.clicked.connect(lambda *_: self.forward())
        self.up.setText("↑")
        for control, tip, turn in ((self.previous, "Back", 0), (self.next, "Forward", 180),
                                   (self.up, "Up", 90)):
            control.setToolTip(tip)
            control.setText("")
            control.setIcon(_arrow(turn))
            control.setIconSize(QSize(24, 24))
            control.setFixedSize(48, 40)
            # Set on the button, so both players' folder views look the same.
            control.setStyleSheet(
                "QPushButton { background:rgba(23,168,122,45); border:0; border-radius:10px;"
                " padding:0; }"
                "QPushButton:hover { background:rgba(23,168,122,95); }"
                "QPushButton:disabled { background:rgba(140,140,140,30); }")
        self.path = QLabel()
        self.path.setTextFormat(Qt.TextFormat.PlainText)
        choose = QPushButton("Set master folder")
        choose.clicked.connect(self.choose)
        for control in (self.previous, self.next, self.up):
            top.addWidget(control)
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
        self.find = QLineEdit(placeholderText="Filter this folder by name")
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(lambda *_: self.filter(self.words))
        layout.addWidget(self.find)
        layout.addWidget(self.list, 1)
        self.job_row = QWidget()
        row = QHBoxLayout(self.job_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.job_text, self.job_bar = QLabel(), QProgressBar()
        stop = QPushButton("Cancel")
        stop.clicked.connect(lambda *_: self.job and self.job.cancel.set())
        row.addWidget(self.job_text, 1)
        row.addWidget(self.job_bar)
        row.addWidget(stop)
        self.job_row.hide()
        layout.addWidget(self.job_row)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.installEventFilter(self)
        self._arrange()
        self._style_list("")
        if parent is not None:  # laid over its parent, following its size
            parent.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is getattr(self, "list", None):
            return self._key(event)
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

    def _selected(self) -> list:
        return [i.data(ROLE)[1] for i in self.list.selectedItems()]

    def _menu(self, point) -> None:
        if self.here is None:
            return
        item, menu = self.list.itemAt(point), QMenu(self)
        if item is not None:
            if not item.isSelected():
                self.list.clearSelection()
                item.setSelected(True)
            is_dir, path = item.data(ROLE)
            if is_dir:
                menu.addAction("Open", lambda: self.go(Path(path)))
                menu.addAction("Play folder as playlist", lambda: self._play_folder(Path(path)))
            else:
                menu.addAction("Play", lambda: self._activate(item))
            menu.addSeparator()
            menu.addAction("Cut", lambda: self._copy(True))
            menu.addAction("Copy", lambda: self._copy(False))
            menu.addAction("Copy as path", lambda: QApplication.clipboard().setText(
                "\n".join(self._selected())))
        paste = menu.addAction("Paste", self._paste)
        paste.setEnabled(QApplication.clipboard().mimeData().hasUrls())
        if item is not None:
            menu.addSeparator()
            menu.addAction("Rename", lambda: self._rename(Path(path)))
            menu.addAction("Delete (to Recycle Bin)", self._delete)
        menu.addAction("New folder", self._new_folder)
        menu.addSeparator()
        target = Path(path) if item is not None else self.here
        menu.addAction("Show in File Explorer", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(target.parent if item is not None else target))))
        menu.addAction("Properties", lambda: self._properties(target))
        menu.exec(self.list.viewport().mapToGlobal(point))

    def _key(self, event) -> bool:
        if event.type() not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        chosen = self._selected()
        actions = ((QKeySequence.StandardKey.Copy, lambda: self._copy(False)),
                   (QKeySequence.StandardKey.Cut, lambda: self._copy(True)),
                   (QKeySequence.StandardKey.Paste, self._paste),
                   (QKeySequence.StandardKey.Delete, self._delete),
                   (QKeySequence.StandardKey.Back, self.back),
                   (QKeySequence.StandardKey.Forward, self.forward))
        action = next((run for key, run in actions if event.matches(key)), None)
        if event.key() == Qt.Key.Key_F2 and chosen:
            action = lambda: self._rename(Path(chosen[0]))
        if action is None:
            return False
        if event.type() == QEvent.Type.KeyPress:
            action()
        event.accept()  # keeps the player's shortcuts off these keys
        return True

    def _copy(self, cut: bool) -> None:
        if not self._selected():
            return
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(p) for p in self._selected()])
        data.setData(EFFECT, (2 if cut else 5).to_bytes(4, "little"))
        QApplication.clipboard().setMimeData(data)

    def _paste(self) -> None:
        data = QApplication.clipboard().mimeData()
        sources = [u.toLocalFile() for u in data.urls() if u.isLocalFile()]
        if not sources or self.here is None or self._busy():
            return
        move = bytes(data.data(EFFECT))[:1] == b"\x02"
        worker = Transfer(sources, self.here, move, self)
        worker.failed.connect(self._warn)
        self._run(worker, lambda: self.open(self.here))
        if move:
            QApplication.clipboard().clear()

    def _warn(self, text: str) -> None:
        QMessageBox.warning(self, "Folder", text)

    def _rename(self, path: Path) -> None:
        name, ok = QInputDialog.getText(self, "Rename", "Name", text=path.name)
        name = name.strip()
        if not ok or not name or name == path.name:
            return
        target = path.with_name(name) if Path(name).name == name else None
        if target is None or (target.exists() and name.lower() != path.name.lower()):
            self._warn("That name is not valid or is already used.")
            return
        try:
            path.rename(target)
        except OSError as exc:
            self._warn(str(exc))
        self.open(self.here)

    def _delete(self) -> None:
        chosen = self._selected()
        if not chosen or QMessageBox.question(
                self, "Delete", f"Move {len(chosen)} item(s) to the Recycle Bin?") \
                != QMessageBox.StandardButton.Yes:
            return
        failed = []
        for path in chosen:
            result = QFile.moveToTrash(path)
            if not (result[0] if isinstance(result, tuple) else result):
                failed.append(Path(path).name)
        if failed:
            self._warn("Could not move to the Recycle Bin:\n" + "\n".join(failed[:5]))
        self.open(self.here)

    def _new_folder(self) -> None:
        try:
            free_name(self.here / "New folder").mkdir()
        except OSError as exc:
            self._warn(str(exc))
        self.open(self.here)

    def _properties(self, path: Path) -> None:
        try:
            info = path.stat()
            if path.is_dir():
                inside = list(os.scandir(path))
                folders = sum(e.is_dir() for e in inside)
                detail = f"Contains: {len(inside) - folders} files, {folders} folders"
            else:
                detail = f"Size: {info.st_size / 1048576:,.2f} MB ({info.st_size:,} bytes)"
        except OSError as exc:
            self._warn(str(exc))
            return
        when = time.strftime("%d %b %Y, %H:%M", time.localtime(info.st_mtime))
        QMessageBox.information(self, "Properties", f"Name: {path.name}\n"
                                f"Type: {'Folder' if path.is_dir() else path.suffix[1:].upper()}\n"
                                f"Location: {path.parent}\n{detail}\nModified: {when}")

    def _play_folder(self, folder: Path) -> None:
        if self._busy():
            return
        worker = Collect(folder, self.extensions, self)

        def done():
            if worker.cancel.is_set():
                return
            if worker.files:
                self.play_all(worker.files)
            else:
                self.path.setText(f"Nothing to play in {folder.name}")

        self._run(worker, done)

    def _busy(self) -> bool:
        if self.job is not None:
            self._warn("Wait for the current task to finish, or cancel it.")
        return self.job is not None

    def _run(self, worker, done) -> None:
        self.job = worker

        def finished():
            self.job = None
            self.job_row.hide()
            done()
            worker.deleteLater()

        worker.progress.connect(self._job_progress)
        worker.finished.connect(finished)
        self.job_bar.setRange(0, 0)
        self.job_text.clear()
        self.job_row.show()
        worker.start()

    def _job_progress(self, percent: int, text: str) -> None:
        self.job_bar.setRange(0, 0 if percent < 0 else 100)
        self.job_bar.setValue(max(0, percent))
        self.job_text.setText(text)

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
            self.past, self.future = [], []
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
            name = item.text().lower()
            item.setHidden(self.words not in name or self.find.text().lower() not in name)

    def open(self, folder: Path | None) -> None:
        keep = {i.data(ROLE)[1] for i in self.list.selectedItems()}
        scroll = self.list.verticalScrollBar().value() if folder == self.here else 0
        self._stop_thumbnails()
        self.list.clear()
        self.here = folder
        if self.watcher.directories():
            self.watcher.removePaths(self.watcher.directories())
        if folder is not None and folder.is_dir():
            self.watcher.addPath(str(folder))
        self.previous.setEnabled(bool(self.past))
        self.next.setEnabled(bool(self.future))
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
        videos = []
        for item in (self.list.item(i) for i in range(self.list.count())):
            is_dir, path = item.data(ROLE)
            item.setSelected(path in keep)
            if not is_dir and os.path.splitext(path)[1].lower() not in AUDIO_EXT:
                videos.append(path)
        self.list.verticalScrollBar().setValue(scroll)
        if videos:
            self.thumbs = Thumbnails(videos, self.setting.with_name("folder-thumbnails"), self)
            self.thumbs.ready.connect(self._thumbnail)
            self.thumbs.finished.connect(self.thumbs.deleteLater)
            self.thumbs.start()

    def _thumbnail(self, path: str, data: bytes) -> None:
        picture = QPixmap()
        if not picture.loadFromData(data):
            return
        picture = picture.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        square = QPixmap(256, 256)  # same height as a folder, so names line up
        square.fill(Qt.GlobalColor.transparent)
        painter = QPainter(square)
        painter.drawPixmap((256 - picture.width()) // 2, (256 - picture.height()) // 2, picture)
        painter.end()
        for row in range(self.list.count()):
            if self.list.item(row).data(ROLE)[1] == path:
                self.list.item(row).setIcon(QIcon(square))

    def _stop_thumbnails(self) -> None:
        if self.thumbs is not None:
            self.thumbs.cancel.set()  # it ends by itself; never block the UI for it
            self.thumbs = None

    def shutdown(self) -> None:
        self._stop_thumbnails()
        if self.job is not None:
            self.job.cancel.set()
        for worker in [*self.findChildren(Thumbnails), *self.findChildren(Transfer),
                       *self.findChildren(Collect)]:
            worker.wait()

    # --- history ---
    def go(self, folder: Path) -> None:
        if folder != self.here:
            self.past.append(self.here)
            self.future.clear()
            self.open(folder)

    def back(self) -> None:
        if self.past:
            self.future.append(self.here)
            folder = self.past.pop()
            self.open(folder)

    def forward(self) -> None:
        if self.future:
            self.past.append(self.here)
            folder = self.future.pop()
            self.open(folder)

    def _activate(self, item) -> None:
        is_dir, path = item.data(ROLE)
        if is_dir:
            self.go(Path(path))
            return
        rows = (self.list.item(i).data(ROLE) for i in range(self.list.count()))
        files = [p for d, p in rows if not d]
        self.play(files, files.index(path))
