"""Playlist sidebar. Displays a PlaylistService and reports user intent as signals."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QProcess, QRect, QSize, QVariantAnimation, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtWidgets import QLineEdit
from PySide6.QtWidgets import (QWidget, QAbstractItemView, QFrame, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMenu, QStyle,
                               QStyledItemDelegate,
                               QToolButton, QVBoxLayout)

from desktop_app.services.media import URL
from desktop_app.widgets.theme_switch import MenuButton
from desktop_app.styles import color

from desktop_app.runtime import find_tool


def format_time(seconds: float) -> str:
    total = max(0, int(seconds))
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def dropped_paths(event) -> list[str]:
    return [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]


class _List(QListWidget):
    reordered = Signal(list)
    files_dropped = Signal(list)
    delete_requested = Signal(int)

    def event(self, event):
        # Keep arrow keys for list navigation instead of the volume shortcuts.
        if event.type() == QEvent.Type.ShortcutOverride and event.key() in (
                Qt.Key.Key_Up, Qt.Key.Key_Down):
            event.accept()
            return True
        return super().event(event)

    @staticmethod
    def delete_rect(rect: QRect) -> QRect:
        return QRect(rect.right() - 30, rect.center().y() - 12, 24, 24)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        item = self.itemAt(event.position().toPoint())
        if item is not None and event.button() == Qt.MouseButton.LeftButton:
            if self.delete_rect(self.visualItemRect(item)).contains(event.position().toPoint()):
                self.delete_requested.emit(self.row(item))
                event.accept()
                return
        super().mousePressEvent(event)

    def dragEnterEvent(self, event):  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.files_dropped.emit(dropped_paths(event))
            return
        super().dropEvent(event)
        self.reordered.emit([self.item(i).data(Qt.ItemDataRole.UserRole)
                             for i in range(self.count())])


PANEL_STYLE = """
QFrame#playlist { background: transparent; }
QFrame#playlist QLabel { background: transparent; color: #f1f1f1; }
QFrame#playlist QScrollBar:vertical { background: transparent; width: 8px; margin: 0; }
QFrame#playlist QScrollBar::handle:vertical { background: rgba(128,140,145,120); border-radius: 4px; min-height: 30px; }
QFrame#playlist QScrollBar::add-line:vertical, QFrame#playlist QScrollBar::sub-line:vertical { height: 0; }
QFrame#playlist QScrollBar::add-page:vertical, QFrame#playlist QScrollBar::sub-page:vertical { background: transparent; }
QFrame#playlist QListWidget { background: transparent; border: none; padding: 0; }
QFrame#playlist QToolButton { background: #272727; color: #f1f1f1; border: 1px solid #3f3f3f;
    border-radius: 8px; padding: 0 12px; min-height: 30px; min-width: 14px; font-weight: 600; }
QFrame#playlist QToolButton:pressed { background: #2d2d2d; }
QFrame#playlist QToolButton:hover { background: #3f3f3f; }
QToolButton::menu-indicator { image: none; }
"""
# Item data roles
NAME, DETAIL, DURATION, CURRENT, THUMB = (Qt.ItemDataRole.UserRole + n for n in range(1, 6))


class _Card(QStyledItemDelegate):
    """One playlist row: thumbnail with duration badge, two-line title and detail."""

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(0, 80)

    def paint(self, p: QPainter, option, index) -> None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        card = option.rect.adjusted(0, 2, -2, -2)
        current = index.data(CURRENT)
        selected = option.state & QStyle.StateFlag.State_Selected
        hover = option.state & QStyle.StateFlag.State_MouseOver
        back = "#2d2d2d" if current or selected else "#1f1f1f" if hover else None
        p.setPen(Qt.PenStyle.NoPen)
        if back:
            p.setBrush(QColor(color(back)))
            p.drawRoundedRect(card, 10, 10)
        if current:
            p.setBrush(QColor("#14997a"))
            p.drawRoundedRect(QRect(card.left(), card.top() + 14, 3, card.height() - 28), 1, 1)

        box = QRect(card.left() + 8, card.top() + 7, 110, 62)
        clip = QPainterPath()
        clip.addRoundedRect(box, 7, 7)
        p.setClipPath(clip)
        p.fillRect(box, QColor(color("#272727")))
        image = index.data(THUMB)
        if image is not None and not image.isNull():
            scaled = image.size().scaled(box.size(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRect(0, 0, scaled.width(), scaled.height())
            target.moveCenter(box.center())
            p.drawPixmap(target, image)
        else:
            p.setPen(QColor(color("#717171")))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, "▶")
        font = QFont(option.font)
        font.setPointSizeF(8)
        p.setFont(font)
        duration = index.data(DURATION)
        if duration:
            width = p.fontMetrics().horizontalAdvance(duration) + 8
            badge = QRect(box.right() - width - 3, box.bottom() - 18, width, 16)
            p.fillRect(badge, QColor(0, 0, 0, 200))
            p.setPen(QColor("#ffffff"))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, duration)
        p.setClipping(False)

        left = box.right() + 10
        width = card.right() - left - 38
        font.setPointSizeF(9.5)
        font.setBold(True)
        p.setFont(font)
        metrics = p.fontMetrics()
        name, cut = index.data(NAME), 0
        while cut < len(name) and metrics.horizontalAdvance(name[:cut + 1]) <= width:
            cut += 1
        lines = [name[:cut]]
        if cut < len(name):
            lines.append(metrics.elidedText(name[cut:], Qt.TextElideMode.ElideMiddle, width))
        p.setPen(QColor(color("#f1f1f1")))
        y = card.top() + 8
        for line in lines:
            p.drawText(QRect(left, y, width, 18), Qt.AlignmentFlag.AlignVCenter, line)
            y += 18
        font.setBold(False)
        font.setPointSizeF(8.5)
        p.setFont(font)
        detail = index.data(DETAIL)
        p.setPen(QColor(color("#ff6b6b" if detail == "Missing file" else "#aaaaaa")))
        p.drawText(QRect(left, y + 2, width, 16), Qt.AlignmentFlag.AlignVCenter, detail)

        remove = _List.delete_rect(card)
        ink = QColor(color("#f1f1f1"))  # white in dark mode, black in light
        back = QColor(ink)
        back.setAlpha(28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(back)
        p.drawRoundedRect(remove, 6, 6)
        p.setPen(ink)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRect(remove.left() + 7, remove.top() + 8, 10, 10), 1, 1)
        p.drawLine(remove.left() + 6, remove.top() + 6,
                   remove.right() - 5, remove.top() + 6)
        p.drawLine(remove.left() + 9, remove.top() + 4,
                   remove.right() - 8, remove.top() + 4)
        p.drawLine(remove.left() + 10, remove.top() + 10,
                   remove.left() + 10, remove.bottom() - 4)
        p.drawLine(remove.left() + 14, remove.top() + 10,
                   remove.left() + 14, remove.bottom() - 4)
        p.restore()


class PlaylistPanel(QFrame):
    close_requested = Signal()
    play_requested = Signal(int)
    remove_requested = Signal(list)
    reorder_requested = Signal(list)
    files_dropped = Signal(list)
    add_files_requested = Signal()
    add_folder_requested = Signal()
    load_requested = Signal()
    save_requested = Signal()
    clear_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("playlist")
        self.setStyleSheet(PANEL_STYLE)
        self.setFixedWidth(320)
        self._thumbs: dict[str, QPixmap] = {}
        self._queue: list[str] = []
        self._process: QProcess | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        header = QHBoxLayout()
        layout.addLayout(header)

        def tool(text, tip, row):
            widget = QToolButton()
            widget.setText(text)
            widget.setToolTip(tip)
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            row.addWidget(widget)
            return widget

        add = tool("＋ Add", "Add media", header)
        add.setStyleSheet("QToolButton { font-size: 11pt; font-weight: 600; padding: 3px 10px; }")
        add.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        add_menu = QMenu(add)
        add_menu.addAction("Add files…").triggered.connect(self.add_files_requested)
        add_menu.addAction("Add folder…").triggered.connect(self.add_folder_requested)
        add_menu.addSeparator()
        add_menu.addAction("Playlist file…").triggered.connect(self.load_requested)
        self.history_menu = add_menu.addMenu("Previous sessions")
        add.setMenu(add_menu)

        self.title = QLabel("Playlist")
        self.title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.title, 1)
        more = MenuButton()
        more.setToolTip("Playlist options")
        more.setAccessibleName("Playlist options")
        header.addWidget(more)
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more_menu = QMenu(more)
        more_menu.addAction("Save playlist…").triggered.connect(self.save_requested)
        more_menu.addAction("Clear").triggered.connect(self.clear_requested)
        more.setMenu(more_menu)
        close = tool("×", "Close playlist", header)
        close.setStyleSheet("QToolButton { font-size: 18pt; padding: 0 0 3px 0; }")
        close.setFixedSize(40, 34)
        close.clicked.connect(lambda _=False: self.close_requested.emit())

        options = QMenu(self.title)
        options.addAction("Playlist file…").triggered.connect(self.load_requested)
        options.addAction("Save playlist…").triggered.connect(self.save_requested)
        options.addSeparator()
        options.addAction("Clear all", self.clear_requested)
        self.title.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.title.customContextMenuRequested.connect(
            lambda point: options.exec(self.title.mapToGlobal(point)))

        self.list = _List()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setItemDelegate(_Card(self.list))
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemDoubleClicked.connect(
            lambda item: self.play_requested.emit(self.list.row(item)))
        self.list.reordered.connect(self.reorder_requested)
        self.list.files_dropped.connect(self.files_dropped)
        self.list.delete_requested.connect(lambda row: self.remove_requested.emit([row]))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search: name, type, artist, >10 or <5 (min)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda *_: self._filter())
        self._meta: list[tuple[str, float]] = []
        layout.addWidget(self.search)
        layout.addWidget(self.list, 1)
        delete = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.list)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(self._remove_selected)

    def _remove_selected(self) -> None:
        rows = [self.list.row(item) for item in self.list.selectedItems()]
        if rows:
            self.remove_requested.emit(rows)

    def _filter(self) -> None:
        words = self.search.text().casefold().split()

        def matches(word, text, seconds):
            if word[0] in "<>" and word[1:].isdigit():
                limit = int(word[1:]) * 60
                return seconds > limit if word[0] == ">" else 0 < seconds < limit
            return word in text

        for row, (text, seconds) in enumerate(self._meta[:self.list.count()]):
            self.list.item(row).setHidden(not all(matches(w, text, seconds) for w in words))

    def refresh(self, items, current: int) -> None:
        scroll = self.list.verticalScrollBar().value()
        self.list.clear()
        self._queue = []
        self._meta = [(f"{i.name} {i.kind} {i.tags or ''}".casefold(), i.duration or 0) for i in items]
        for index, item in enumerate(items):
            missing = item.missing
            duration = format_time(item.duration) if item.duration else ""
            row = QListWidgetItem()
            row.setToolTip(item.name if isinstance(item.path, URL) else str(item.path))
            row.setData(Qt.ItemDataRole.UserRole, index)
            row.setData(NAME, item.name)
            row.setData(DETAIL, "Missing file" if missing
                        else "Now playing" if index == current else item.kind)
            row.setData(DURATION, duration.removeprefix("00:"))
            row.setData(CURRENT, index == current)
            key = str(item.path)
            if key in self._thumbs:
                row.setData(THUMB, self._thumbs[key])
            elif not missing and not isinstance(item.path, URL):
                self._queue.append(key)
            self.list.addItem(row)
        self._filter()
        self.list.verticalScrollBar().setValue(scroll)
        self.title.setText(f"Playlist · {len(items)}")
        self._next_thumbnail()

    # --- thumbnails, made one at a time in the background ---
    def _next_thumbnail(self, path: str = "", seek: str = "5") -> None:
        ffmpeg = find_tool("ffmpeg")
        if self._process is not None or not ffmpeg or not (path or self._queue):
            return
        path = path or self._queue.pop(0)
        process = self._process = QProcess(self)

        def done(*_):
            image = QPixmap()
            image.loadFromData(bytes(process.readAllStandardOutput()))
            self._process = None
            process.deleteLater()
            if image.isNull() and seek != "0":
                self._next_thumbnail(path, "0")  # shorter than the seek point
                return
            self._thumbs[path] = image
            for row in range(self.list.count()):
                item = self.list.item(row)
                if item.toolTip() == path:
                    item.setData(THUMB, image)
            self._next_thumbnail()

        process.finished.connect(done)
        process.errorOccurred.connect(
            lambda error: done() if error == QProcess.ProcessError.FailedToStart else None)
        process.start(ffmpeg, ["-v", "error", "-ss", seek, "-i", path, "-frames:v", "1",
                               "-vf", "scale=220:-2", "-f", "image2pipe", "-c:v", "png", "-"])

    def shutdown(self) -> None:
        self._queue = []
        if self._process is not None:
            self._process.blockSignals(True)
            self._process.kill()
            self._process.waitForFinished(1000)


class SlideDrawer(QWidget):
    """Slides the panel in from the right by growing a clipping box around it.

    The panel keeps its full width throughout, so its contents never squash.
    """

    sliding = Signal(int)  # about to animate; how much wider the drawer will get
    settled = Signal()

    def __init__(self, panel: QWidget) -> None:
        super().__init__()
        self.panel = panel
        self._width = panel.maximumWidth()
        self._open = True
        panel.setParent(self)
        self.setFixedWidth(self._width)
        self._slide = QVariantAnimation(self)
        self._slide.setDuration(240)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.valueChanged.connect(lambda value: self.setFixedWidth(int(value)))
        self._slide.finished.connect(self._settled)

    def _settled(self) -> None:
        self.setVisible(self._open)
        self.window().setProperty("sliding", False)
        self.settled.emit()

    def set_open(self, opened: bool, animate: bool = True) -> None:
        self._open = opened
        start = 0 if self.isHidden() else self.width()
        end = self._width if opened else 0
        self._slide.stop()
        self.window().setProperty("sliding", False)
        if not animate or not self.window().isVisible():
            self.setFixedWidth(end)
            self.setVisible(opened)
            self.settled.emit()
            return
        self.sliding.emit(end - start)
        self.setFixedWidth(start)
        self.setVisible(True)
        # The floating controls are separate windows that would trail behind the
        # resizing video, so they stay away until the panel has arrived.
        self.window().setProperty("sliding", True)
        for child in self.window().findChildren(QWidget):
            if type(child).__name__ == "ControlsOverlay":
                child.hide()
        self._slide.setStartValue(start)
        self._slide.setEndValue(end)
        self._slide.start()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.panel.setGeometry(0, 0, self._width, self.height())
