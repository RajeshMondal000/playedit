"""Image Editor: canvas, editing panel, undo history and export."""
from __future__ import annotations

import json
import logging
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QImage, QKeySequence, QPainter, QPen, QPixmap,
                           QShortcut, QUndoCommand, QUndoStack)
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QMenu, QMessageBox, QPushButton, QSlider, QSpinBox,
                               QVBoxLayout, QWidget)

from desktop_app.app_mode import IMAGE_PATTERNS
from desktop_app.services import image_ops as ops
from desktop_app.widgets.window_frame import WindowButtons

PREVIEW = 1400


def _button(layout, text: str, action) -> QPushButton:
    button = QPushButton(text)
    button.clicked.connect(lambda *_: action())
    layout.addWidget(button)
    return button


class Document:
    def __init__(self, path: Path) -> None:
        self.path, self.source, self.small, self.keep = path, None, None, {}
        self.state = self.saved = ops.State()
        self.history = QUndoStack()

    def open(self) -> None:
        if self.source is None:
            self.source, self.keep = ops.load(self.path)
            self.small = self.source.copy()
            self.small.thumbnail((PREVIEW, PREVIEW))

    def release(self) -> None:  # only the picture on screen stays in memory
        self.source = self.small = None


class _Edit(QUndoCommand):
    def __init__(self, page, document: Document, after) -> None:
        super().__init__("edit")
        self.page, self.document, self.before, self.after = page, document, document.state, after

    def redo(self) -> None:
        self.document.state = self.after
        self.page.sync()

    def undo(self) -> None:
        self.document.state = self.before
        self.page.sync()


class Canvas(QWidget):
    """Wheel zooms, dragging pans; in crop mode dragging selects."""
    cropped = Signal(tuple)
    zoomed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.pixmap, self.full = QPixmap(), (1, 1)
        self.zoom, self.pan = None, QPointF()  # None means fit
        self.cropping, self._start, self._box = False, None, QRectF()
        self.setMinimumSize(200, 200)

    def rect_on_screen(self) -> QRectF:
        w, h = self.full
        zoom = self.zoom or min(self.width() / w, self.height() / h)
        box = QRectF(0, 0, w * zoom, h * zoom)
        box.moveCenter(QPointF(self.width() / 2, self.height() / 2) + self.pan)
        return box

    def set_zoom(self, zoom) -> None:
        self.zoom = zoom and max(.02, min(16.0, zoom))
        if zoom is None:
            self.pan = QPointF()
        self.update()
        self.zoomed.emit()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        if self.pixmap.isNull():
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Open or drop a picture")
            return
        box = self.rect_on_screen()
        painter.fillRect(box, QBrush(QColor("#888888"), Qt.BrushStyle.Dense4Pattern))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, (self.zoom or 0) < 2)
        painter.drawPixmap(box, self.pixmap, QRectF(self.pixmap.rect()))
        if not self._box.isEmpty():
            painter.setPen(QPen(QColor("#22c55e"), 2, Qt.PenStyle.DashLine))
            painter.drawRect(self._box)

    def wheelEvent(self, event) -> None:  # noqa: N802
        current = self.rect_on_screen().width() / self.full[0]
        self.set_zoom(current * 1.2 ** (event.angleDelta().y() / 120))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._start = event.position()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._start is None:
            return
        if self.cropping:
            self._box = QRectF(self._start, event.position()).normalized() & self.rect_on_screen()
        else:
            self.pan += event.position() - self._start
            self._start = event.position()
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._start = None
        box, area = self._box, self.rect_on_screen()
        self._box = QRectF()
        if self.cropping and box.width() > 4 and box.height() > 4:
            self.cropping = False
            self.unsetCursor()
            self.cropped.emit(((box.left() - area.left()) / area.width(),
                               (box.top() - area.top()) / area.height(),
                               (box.right() - area.left()) / area.width(),
                               (box.bottom() - area.top()) / area.height()))
        self.update()


class ImageEditorPage(QWidget):
    home_requested = Signal()

    def __init__(self, recent_file: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.recent_file, self.documents, self.document = recent_file, [], None
        self.setAcceptDrops(True)
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 4, 6, 10)
        top = QHBoxLayout()
        _button(top, "← PlayEdit", self.home_requested.emit)
        _button(top, "Open", self.browse)
        self.recent = QMenu(self)
        self.recent.aboutToShow.connect(self._fill_recent)
        _button(top, "Recent", lambda: None).setMenu(self.recent)
        _button(top, "Undo", self.undo)
        _button(top, "Redo", self.redo)
        _button(top, "Reset", lambda: self.apply(ops.State()))
        top.addStretch(1)
        _button(top, "Fit", lambda: self.canvas.set_zoom(None))
        _button(top, "100%", lambda: self.canvas.set_zoom(1.0))
        _button(top, "Export…", self.export)
        top.addWidget(WindowButtons())
        root.addLayout(top)

        body = QHBoxLayout()
        self.files = QListWidget()
        self.files.setFixedWidth(170)
        self.files.currentRowChanged.connect(self.select)
        body.addWidget(self.files)
        self.canvas = Canvas()
        self.canvas.cropped.connect(lambda box: self.apply(self.document.state.cropped(box)))
        self.canvas.zoomed.connect(lambda: self.timer.start())
        body.addWidget(self.canvas, 1)

        self.panel = QWidget()
        self.panel.setFixedWidth(250)
        side = QVBoxLayout(self.panel)
        for row_items in ((("Rotate left", "left"), ("Rotate right", "right")),
                          (("Flip horizontal", "flip_h"), ("Flip vertical", "flip_v"))):
            row = QHBoxLayout()
            for text, name in row_items:
                _button(row, text, lambda name=name: self.apply(self.document.state.turned(name)))
            side.addLayout(row)
        _button(side, "Crop (drag on picture)", self._crop)
        row = QHBoxLayout()
        self.width_box, self.height_box = QSpinBox(), QSpinBox()
        for box in (self.width_box, self.height_box):
            box.setRange(1, 30000)
            box.setKeyboardTracking(False)
            row.addWidget(box)
        self.width_box.valueChanged.connect(lambda v: self._ratio(v, 0))
        self.height_box.valueChanged.connect(lambda v: self._ratio(v, 1))
        side.addLayout(row)
        self.lock = QCheckBox("Keep aspect ratio", checked=True)
        side.addWidget(self.lock)
        _button(side, "Resize", lambda: self.apply(replace(
            self.document.state, size=(self.width_box.value(), self.height_box.value()))))
        self.sliders, self.labels = [], []
        for index, name in enumerate(ops.SLIDERS):
            label, slider = QLabel(), QSlider(Qt.Orientation.Horizontal)
            slider.setRange(-100, 100)
            slider.valueChanged.connect(lambda v, i=index: self._slide(i, v))
            slider.sliderReleased.connect(self._commit)
            side.addWidget(label)
            side.addWidget(slider)
            self.sliders.append(slider)
            self.labels.append(label)
        side.addWidget(QLabel("Filter"))
        self.filter = QComboBox()
        self.filter.addItems(ops.FILTERS)
        self.filter.textActivated.connect(
            lambda name: self.apply(replace(self.document.state, filter=name)))
        side.addWidget(self.filter)
        side.addStretch(1)
        body.addWidget(self.panel)
        root.addLayout(body, 1)
        self.status = QLabel()
        root.addWidget(self.status)
        self.timer = QTimer(self, singleShot=True, interval=40)  # coalesces slider moves
        self.timer.timeout.connect(self._render)
        for keys, action in ((QKeySequence.StandardKey.Undo, self.undo),
                             (QKeySequence.StandardKey.Redo, self.redo),
                             (QKeySequence.StandardKey.Open, self.browse),
                             (QKeySequence.StandardKey.Save, self.export)):
            QShortcut(QKeySequence(keys), self, action,
                      context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.sync()

    # --- files ---
    def browse(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Open images", "", f"Images ({IMAGE_PATTERNS})")
        if paths:
            self.open_files(paths)

    def open_files(self, paths: list) -> None:
        first = None
        for path in (Path(p).resolve() for p in paths):
            row = next((i for i, d in enumerate(self.documents) if d.path == path), None)
            if row is None:
                if not path.is_file():
                    continue
                self.documents.append(Document(path))
                self.files.addItem(path.name)
                row = len(self.documents) - 1
                self._remember(path)
            first = row if first is None else first
        if first is not None:
            self.files.setCurrentRow(first)

    def select(self, row: int) -> None:
        document = self.documents[row]
        try:
            document.open()
        except Exception as exc:  # Pillow raises many types for damaged files
            QMessageBox.warning(self, "Could not open picture", f"{document.path.name}\n{exc}")
            return
        if self.document not in (None, document):
            self.document.release()
        self.document = document
        self.canvas.set_zoom(None)
        self.sync()

    def _recent(self) -> list:
        try:
            return json.loads(self.recent_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def _remember(self, path: Path) -> None:
        names = [str(path), *(n for n in self._recent() if n != str(path))][:10]
        try:
            self.recent_file.parent.mkdir(parents=True, exist_ok=True)
            self.recent_file.write_text(json.dumps(names), encoding="utf-8")
        except OSError:
            logging.warning("Could not save recent images", exc_info=True)

    def _fill_recent(self) -> None:
        self.recent.clear()
        for name in self._recent():
            self.recent.addAction(Path(name).name, lambda name=name: self.open_files([name]))

    # --- editing ---
    def apply(self, state) -> None:
        if self.document is not None and state != self.document.state:
            self.document.history.push(_Edit(self, self.document, state))

    def undo(self) -> None:
        if self.document:
            self.document.history.undo()

    def redo(self) -> None:
        if self.document:
            self.document.history.redo()

    def _crop(self) -> None:
        self.canvas.cropping = True
        self.canvas.setCursor(Qt.CursorShape.CrossCursor)

    def _ratio(self, value: int, axis: int) -> None:
        if not (self.document and self.lock.isChecked()):
            return
        size = ops.output_size(self.document.source.size, self.document.state)
        other = (self.width_box, self.height_box)[1 - axis]
        other.blockSignals(True)
        other.setValue(round(value * size[1 - axis] / size[axis]))
        other.blockSignals(False)

    def _values(self) -> tuple:
        return tuple(s.value() for s in self.sliders)

    def _slide(self, index: int, value: int) -> None:
        self.labels[index].setText(f"{ops.SLIDERS[index].title()}: {value}")
        if self.sliders[index].isSliderDown():
            self.timer.start()
        else:  # keyboard or click on the groove
            self._commit()

    def _commit(self) -> None:
        if self.document:
            self.apply(replace(self.document.state, values=self._values()))

    def sync(self) -> None:
        """Show the current document's state in the controls and on the canvas."""
        self.panel.setEnabled(self.document is not None)
        state = self.document.state if self.document else ops.State()
        for index, (slider, value) in enumerate(zip(self.sliders, state.values)):
            slider.blockSignals(True)
            slider.setValue(value)
            slider.blockSignals(False)
            self.labels[index].setText(f"{ops.SLIDERS[index].title()}: {value}")
        self.filter.setCurrentText(state.filter)
        if self.document:
            size = ops.output_size(self.document.source.size, state)
            for box, value in zip((self.width_box, self.height_box), size):
                box.blockSignals(True)
                box.setValue(value)
                box.blockSignals(False)
            self.canvas.full = size
            self._render()

    def _render(self) -> None:
        document = self.document
        if document is None:
            return
        state = replace(document.state, values=self._values())
        scale = document.small.width / document.source.width
        dragging = any(s.isSliderDown() for s in self.sliders)
        # Full resolution only when zoomed past what the preview can show
        detail = (not dragging and self.canvas.zoom is not None
                  and self.canvas.zoom > scale * 1.01)
        image = ops.render(document.source if detail else document.small, state,
                           1.0 if detail else scale).convert("RGBA")
        data = image.tobytes()
        self.canvas.pixmap = QPixmap.fromImage(QImage(
            data, image.width, image.height, image.width * 4, QImage.Format.Format_RGBA8888))
        self.canvas.update()
        w, h = self.canvas.full
        edited = " · edited, not exported" if document.state != document.saved else ""
        self.status.setText(f"{document.path.name} · {w} × {h}{edited}")

    # --- export ---
    @property
    def unsaved(self) -> bool:
        return any(d.state != d.saved for d in self.documents)

    def export(self) -> None:
        document = self.document
        if document is None:
            return
        suffix = document.path.suffix.lower()
        suffix = suffix if suffix in (".png", ".jpg", ".jpeg", ".webp") else ".png"
        name, _ = QFileDialog.getSaveFileName(
            self, "Export image", str(document.path.with_name(f"{document.path.stem}-edited{suffix}")),
            "PNG (*.png);;JPEG (*.jpg *.jpeg);;WebP (*.webp)")
        if not name:
            return
        target, quality = Path(name), 92
        if target.resolve() == document.path and QMessageBox.question(
                self, "Replace original?", "This overwrites the source picture. Continue?") \
                != QMessageBox.StandardButton.Yes:
            return
        if target.suffix.lower() != ".png":
            quality, ok = QInputDialog.getInt(self, "Quality", "1 (smallest) to 100 (best)", 92, 1, 100)
            if not ok:
                return
        try:
            ops.export(ops.render(document.source, document.state), target, document.keep, quality)
        except Exception as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        if target.resolve() == document.path:  # the file now holds the edits
            document.release()
            document.open()
            document.history.clear()
            document.state = ops.State()
        document.saved = document.state
        self.sync()
        self.status.setText(f"Exported {target}")

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        if paths := [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]:
            event.acceptProposedAction()
            self.open_files(paths)
