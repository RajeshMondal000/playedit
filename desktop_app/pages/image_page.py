"""Image Editor: canvas, editing panel, undo history and export."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QIcon, QImageReader, QImage, QKeySequence, QPainter, QPen, QPixmap,
                           QShortcut, QUndoCommand, QUndoStack)
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QScrollArea, QButtonGroup, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QMenu, QMessageBox, QPushButton, QSlider, QSpinBox,
                               QVBoxLayout, QWidget)

from desktop_app.app_mode import IMAGE_PATTERNS
from desktop_app.services import image_ops as ops
from desktop_app.widgets.icons import icon
from desktop_app.widgets.image_tools import Advanced, Layers
from desktop_app.widgets.settings_tabs import SettingsTabs
from desktop_app.widgets.tool_style import button, card, style_tool

PREVIEW = 1400


class Document:
    def __init__(self, path: Path) -> None:
        self.path, self.source, self.small, self.keep = path, None, None, {}
        self.state = self.saved = ops.State()
        self.history = QUndoStack()
        self.stamp = None

    def open(self) -> None:
        if self.source is None:
            self.source, self.keep = ops.load(self.path)
            self.stamp = self.stamp or self.path.stat().st_mtime_ns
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
    gesture = Signal(str, tuple)  # mode, points as fractions

    def __init__(self) -> None:
        super().__init__()
        self.pixmap, self.full = QPixmap(), (1, 1)
        self.zoom, self.pan = None, QPointF()  # None means fit
        self.cropping, self._start, self._box = False, None, QRectF()
        self.ratio = None  # crop width / height
        self.mode, self.points = None, []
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
            painter.setPen(QColor("#d0d8e2"))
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
        if self.mode:
            self.points.append(self._fraction(event.position()))

    def _fraction(self, at):
        area = self.rect_on_screen()
        return ((at.x() - area.left()) / area.width(), (at.y() - area.top()) / area.height())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._start is None:
            return
        if self.mode:
            if self.mode in ("brush", "erase"):
                self.points.append(self._fraction(event.position()))
            return
        if self.cropping:
            area, start, end = self.rect_on_screen(), self._start, event.position()
            if self.ratio:
                dx, dy = (max(area.left(), min(end.x(), area.right())) - start.x(),
                          max(area.top(), min(end.y(), area.bottom())) - start.y())
                w = min(abs(dx), abs(dy) * self.ratio)
                end = start + QPointF(w if dx > 0 else -w, (w if dy > 0 else -w) / self.ratio)
            self._box = QRectF(start, end).normalized() & area
        else:
            self.pan += event.position() - self._start
            self._start = event.position()
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._start = None
        if self.mode and self.points:
            if self.mode == "move":
                self.points.append(self._fraction(event.position()))
            if self.mode != "corners" or len(self.points) == 4:
                points, self.points = tuple(self.points), []
                mode = self.mode
                if mode == "corners":
                    self.mode = None
                self.gesture.emit(mode, points)
            return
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
        self.recent = QMenu(self)
        self.recent.aboutToShow.connect(self._fill_recent)
        recent = button(None, "Recent", name="")
        recent.setMenu(self.recent)
        self.header_buttons = [button(None, "＋ Add Image", self.browse, "accent"), recent]
        columns = QHBoxLayout(self)
        columns.setContentsMargins(8, 4, 8, 8)
        left = QVBoxLayout()
        columns.addLayout(left, 1)
        stage = card("stage")
        self.canvas = Canvas()
        self.canvas.cropped.connect(lambda box: self.apply(self.document.state.cropped(box)))
        self.canvas.zoomed.connect(lambda: self.timer.start())
        QVBoxLayout(stage).addWidget(self.canvas)
        left.addWidget(stage, 1)

        tools = card()  # toolbar and picture strip, like the editor's timeline card
        below = QVBoxLayout(tools)
        row = QHBoxLayout()
        self._icons = []
        def tool(text, name, action):
            widget = button(row, text, action)
            self._icons.append((widget, name))
        tool("Undo", "undo", self.undo)
        tool("Redo", "redo", self.redo)
        tool("Crop", "tab-frame", self._crop)
        self.ratio = QComboBox(editable=True)
        self.ratio.addItems(["Free", "1:1", "4:5", "3:2", "4:3", "16:9", "9:16"])
        self.ratio.setToolTip("Crop ratio. You can type your own, such as 7:5")
        row.addWidget(self.ratio)
        self.comparing = False
        compare = button(row, "Hold: Before", lambda: None)
        compare.pressed.connect(lambda: self._compare(True))
        compare.released.connect(lambda: self._compare(False))
        row.addStretch(1)
        tool("", "zoom-out", lambda: self._zoom(1 / 1.25))
        tool("", "zoom-in", lambda: self._zoom(1.25))
        tool("Fit", "fit", lambda: self.canvas.set_zoom(None))
        button(row, "100%", lambda: self.canvas.set_zoom(1.0))
        below.addLayout(row)
        self.files = QListWidget()
        self.files.setFlow(QListWidget.Flow.LeftToRight)
        self.files.setIconSize(QSize(96, 54))
        self.files.setFixedHeight(92)
        self.files.currentRowChanged.connect(self.select)
        below.addWidget(self.files)
        self.status = QLabel()
        below.addWidget(self.status)
        left.addWidget(tools)

        right = card()
        right.setFixedWidth(360)
        outer = QVBoxLayout(right)
        self.tabs = SettingsTabs()
        heading = QHBoxLayout()
        title = QLabel("Settings")
        title.setStyleSheet("font-size:13pt; font-weight:700;")
        heading.addWidget(title)
        heading.addStretch(1)
        heading.addWidget(self.tabs.menu_button)
        outer.addLayout(heading)
        outer.addWidget(self.tabs, 1)
        columns.addWidget(right)
        self.panel = self.tabs

        def page(name, image):
            content = QWidget()
            layout = QVBoxLayout(content)
            scroll = QScrollArea(widgetResizable=True)
            scroll.setWidget(content)
            self.tabs.addTab(scroll, name, image)
            return layout

        adjust, transform, filters = (page("Adjust", "tab-color"), page("Transform", "tab-frame"),
                                      page("Filters", "tab-effects"))
        self.histogram = QLabel(scaledContents=True)
        self.histogram.setFixedHeight(70)
        adjust.addWidget(self.histogram)
        self.names = ops.SLIDERS
        self.sliders, self.labels = [], []
        for index, name in enumerate(ops.SLIDERS):
            label, slider = QLabel(), QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0 if name in ops.ONE_SIDED else -100, 100)
            slider.valueChanged.connect(lambda v, i=index: self._slide(i, v))
            slider.sliderReleased.connect(self._commit)
            adjust.addWidget(label)
            adjust.addWidget(slider)
            self.sliders.append(slider)
            self.labels.append(label)
        adjust.addStretch(1)
        for text, name in (("Rotate left", "left"), ("Rotate right", "right"),
                           ("Flip horizontal", "flip_h"), ("Flip vertical", "flip_v")):
            button(transform, text, lambda name=name: self.apply(self.document.state.turned(name)))
        self.width_box, self.height_box = QSpinBox(), QSpinBox()
        for text, box in (("Width", self.width_box), ("Height", self.height_box)):
            box.setRange(1, 30000)
            box.setKeyboardTracking(False)
            transform.addWidget(QLabel(text))
            transform.addWidget(box)
        self.width_box.valueChanged.connect(lambda v: self._ratio(v, 0))
        self.height_box.valueChanged.connect(lambda v: self._ratio(v, 1))
        self.lock = QCheckBox("Keep aspect ratio", checked=True)
        transform.addWidget(self.lock)
        button(transform, "Resize", lambda: self.apply(replace(
            self.document.state, size=(self.width_box.value(), self.height_box.value()))))
        self.resample = QComboBox()
        self.resample.addItems(ops.RESAMPLING)
        self.resample.textActivated.connect(
            lambda t: self.apply(replace(self.document.state, resample=t)))
        transform.addWidget(self.resample)
        button(transform, "Resize canvas (keeps pixels)", lambda: self.apply(
            self.document.state.canvased(self.width_box.value(), self.height_box.value())))
        angle = QDoubleSpinBox()
        angle.setRange(-180, 180)
        angle.setSuffix("°")
        transform.addWidget(QLabel("Straighten / rotate (clockwise)"))
        transform.addWidget(angle)
        button(transform, "Apply angle", lambda: angle.value() and self.apply(
            self.document.state.straightened(angle.value())))
        transform.addStretch(1)
        self.advanced = Advanced(self, page("Advanced", "tab-color"))
        self.layers = Layers(self, page("Layers", "tab-frame"))
        self.canvas.gesture.connect(self._gesture)
        self.filters = QButtonGroup(self)
        for name in ops.FILTERS:
            choice = button(filters, name, lambda name=name: self.apply(
                replace(self.document.state, filter=name)), "option")
            choice.setCheckable(True)
            self.filters.addButton(choice)
        filters.addStretch(1)
        self.actions_ = [button(outer, "Export Image", self.export, "blue"),
                         button(outer, "Batch Export All", self.export_all),
                         button(outer, "Save Project", self.save_project),
                         button(outer, "Reset", lambda: self.apply(ops.State()))]
        button(outer, "Open Project", self.open_project)
        button(outer, "Export with Preset", self.export_preset)
        button(outer, "Metadata", self.metadata)
        self.files.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.files.customContextMenuRequested.connect(self._file_menu)
        self.recovery, self._offered = recent_file.with_name("image-recovery.json"), False
        self.watch = QTimer(self, interval=5000)
        self.watch.timeout.connect(self._tick)
        QShortcut(QKeySequence("Escape"), self, lambda: self.set_mode(None))
        for keys, name in (("R", "right"), ("Shift+R", "left"), ("H", "flip_h"), ("V", "flip_v")):
            QShortcut(QKeySequence(keys), self, lambda name=name: self.document and self.apply(
                self.document.state.turned(name)), context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.timer = QTimer(self, singleShot=True, interval=40)  # coalesces slider moves
        self.timer.timeout.connect(self._render)
        for keys, action in ((QKeySequence.StandardKey.Undo, self.undo),
                             (QKeySequence.StandardKey.Redo, self.redo),
                             (QKeySequence.StandardKey.Open, self.browse),
                             (QKeySequence.StandardKey.Save, self.export)):
            QShortcut(QKeySequence(keys), self, action,
                      context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.sync()

    def apply_theme(self, theme: str) -> None:
        ink = style_tool(self, theme)
        for widget, name in self._icons:
            widget.setIcon(icon(name, ink))
        self.tabs.set_ink(ink)

    def _zoom(self, factor: float) -> None:
        self.canvas.set_zoom(self.canvas.rect_on_screen().width() / self.canvas.full[0] * factor)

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
                reader = QImageReader(str(path))
                reader.setAutoTransform(True)
                size = reader.size()
                if size.isValid():
                    reader.setScaledSize(size.scaled(192, 108, Qt.AspectRatioMode.KeepAspectRatio))
                self.files.addItem(path.name)
                self.files.item(self.files.count() - 1).setIcon(
                    QIcon(QPixmap.fromImage(reader.read())))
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

    def set_mode(self, mode) -> None:
        self.canvas.mode, self.canvas.points, self.canvas.cropping = mode, [], False
        self.canvas.setCursor(Qt.CursorShape.CrossCursor if mode else Qt.CursorShape.ArrowCursor)
        if mode:
            self.status.setText({"corners": "Click top-left, top-right, bottom-right, bottom-left"}.get(
                mode, f"{mode.title()} mode. Press Esc to stop."))

    def _gesture(self, mode: str, points: tuple) -> None:
        if not self.document:
            return
        if mode == "corners":
            self.set_mode(None)
            state = self.document.state
            self.apply(replace(state, geometry=(*state.geometry, ("perspective", *points))))
        elif mode == "move":
            self.layers.move(points[-1][0] - points[0][0], points[-1][1] - points[0][1])
        else:
            self.layers.stroke(points, mode == "erase")

    def _crop(self) -> None:
        self.set_mode(None)
        text = self.ratio.currentText()
        try:
            w, h = (float(n) for n in text.split(":")) if text != "Free" else (0, 1)
            self.canvas.ratio = w / h if w > 0 and h > 0 else None
        except (ValueError, ZeroDivisionError):
            QMessageBox.warning(self, "Crop ratio", "Type a ratio such as 7:5.")
            return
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
        for widget in (self.panel, *self.actions_):
            widget.setEnabled(self.document is not None)
        state = self.document.state if self.document else ops.State()
        for index, (slider, value) in enumerate(zip(self.sliders, state.values)):
            slider.blockSignals(True)
            slider.setValue(value)
            slider.blockSignals(False)
            self.labels[index].setText(f"{ops.SLIDERS[index].title()}: {value}")
        self.filters.buttons()[ops.FILTERS.index(state.filter)].setChecked(True)
        if self.document:
            size = ops.output_size(self.document.source.size, state)
            for box, value in zip((self.width_box, self.height_box), size):
                box.blockSignals(True)
                box.setValue(value)
                box.blockSignals(False)
            self.resample.setCurrentText(state.resample)
            self.advanced.sync()
            self.layers.sync()
            self.canvas.full = size
            self._render()

    def _render(self) -> None:
        document = self.document
        if document is None:
            return
        state = replace(document.state, values=self._values())
        if self.comparing:  # same framing, no colour edits
            state = replace(state, values=ops.State().values, filter="None",
                            curves=ops.State().curves, hsl=ops.State().hsl, layers=(), mask=())
        scale = document.small.width / document.source.width
        dragging = any(s.isSliderDown() for s in self.sliders)
        # Full resolution only when zoomed past what the preview can show
        detail = (not dragging and self.canvas.zoom is not None
                  and self.canvas.zoom > scale * 1.01)
        try:
            image = ops.render(document.source if detail else document.small, state,
                               1.0 if detail else scale).convert("RGBA")
        except OSError as exc:  # e.g. an image layer's file has gone
            self.status.setText(str(exc))
            return
        data = image.tobytes()
        self.canvas.pixmap = QPixmap.fromImage(QImage(
            data, image.width, image.height, image.width * 4, QImage.Format.Format_RGBA8888))
        self.canvas.update()
        self._draw_histogram(image)
        mark = "• " if document.state != document.saved else ""
        self.files.item(self.documents.index(document)).setText(mark + document.path.name)
        w, h = self.canvas.full
        edited = " · edited, not exported" if document.state != document.saved else ""
        self.status.setText(f"{document.path.name} · {w} × {h}{edited}")

    def _compare(self, on: bool) -> None:
        self.comparing = on
        self._render()

    def _draw_histogram(self, image) -> None:
        counts = image.convert("RGB").histogram()
        top = max(sorted(counts)[-8], 1)  # ignore a few clipped spikes
        pixmap = QPixmap(256, 70)
        pixmap.fill(QColor("#111418"))
        painter = QPainter(pixmap)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        for channel, colour in enumerate(("#a00000", "#00a000", "#0000c0")):
            painter.setPen(QColor(colour))
            for x in range(256):
                painter.drawLine(x, 70, x, 70 - min(70, counts[channel * 256 + x] * 70 // top))
        painter.end()
        self.histogram.setPixmap(pixmap)

    def save_project(self) -> None:
        document = self.document
        if document is None:
            return
        name, _ = QFileDialog.getSaveFileName(self, "Save project", str(
            document.path.with_suffix(".peimg")), "PlayEdit image project (*.peimg)")
        if name:
            try:
                ops.save_project(Path(name), document.path, document.state)
                document.saved = document.state
                self._render()
                self.status.setText(f"Saved project {name}")
            except OSError as exc:
                QMessageBox.warning(self, "Save failed", str(exc))

    def open_project(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Open project", "", "PlayEdit image project (*.peimg)")
        if not name:
            return
        try:
            source, state = ops.load_project(Path(name))
            if not source.is_file():
                raise FileNotFoundError(f"Source picture is missing: {source}")
            self.open_files([source])
            if self.document and self.document.path == source.resolve():
                self.apply(state)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            QMessageBox.warning(self, "Could not open project", str(exc))

    def export_all(self) -> None:
        suffix, ok = QInputDialog.getItem(self, "Batch export", "Format",
                                          [".jpg", ".png", ".webp", ".tif", ".bmp"], 0, False)
        if not ok:
            return
        edge, ok = QInputDialog.getInt(self, "Batch export", "Longest side in pixels (0 = keep)", 0, 0, 30000)
        if not ok:
            return
        quality, ok = QInputDialog.getInt(self, "Batch export", "Quality (JPEG/WebP)", 85, 1, 100)
        folder = QFileDialog.getExistingDirectory(self, "Export to") if ok else ""
        if not folder:
            return
        failed = []
        for row, document in enumerate(self.documents):
            try:
                source, keep = ops.load(document.path)
                image = ops.render(source, document.state)
                if edge:
                    image.thumbnail((edge, edge), ops.Image.Resampling.LANCZOS)
                ops.export(image, ops.free_name(Path(folder), document.path.stem, suffix),
                           ops.with_meta(keep, document.state.meta), quality)
                document.saved = document.state
                self.files.item(row).setText(document.path.name)
            except Exception as exc:  # keep going; report at the end
                failed.append(f"{document.path.name}: {exc}")
        QMessageBox.information(self, "Batch export", "\n".join(failed) or "All pictures exported.")

    # --- workflow ---
    def export_preset(self) -> None:
        document = self.document
        if document is None:
            return
        name, ok = QInputDialog.getItem(self, "Export preset", "Preset", list(ops.PRESETS), 0, False)
        if not ok:
            return
        mark, ok = QInputDialog.getText(self, "Watermark", "Watermark text (blank for none)")
        folder = QFileDialog.getExistingDirectory(self, "Export to") if ok else ""
        if not folder:
            return
        suffix, edge, quality = ops.PRESETS[name]
        try:
            image = ops.render(document.source, document.state)
            if edge:
                image.thumbnail((edge, edge))
            if mark.strip():
                image = ops.watermark(image, mark.strip())
            target = ops.free_name(Path(folder), document.path.stem, suffix)
            ops.export(image, target, ops.with_meta(document.keep, document.state.meta), quality)
        except Exception as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        document.saved = document.state
        self._render()
        self.status.setText(f"Exported {target}")

    def metadata(self) -> None:
        document = self.document
        if document is None:
            return
        tags = {"Artist": 315, "Copyright": 33432, "Description": 270}
        exif = ops.Image.Exif()
        if document.keep.get("exif"):
            exif.load(document.keep["exif"])
        now = {**exif, **dict(document.state.meta)}
        text = "\n".join(f"{name}={now.get(tag, '')}" for name, tag in tags.items())
        info = f"{document.path}\n{document.path.stat().st_size // 1024} KB, {len(exif)} EXIF tags\n" \
               "Edit the values. They are written to JPEG, PNG and WebP exports."
        text, ok = QInputDialog.getMultiLineText(self, "Metadata", info, text)
        if ok:
            pairs = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
            meta = tuple((tag, pairs[name]) for name, tag in tags.items() if name in pairs)
            self.apply(replace(document.state, meta=meta))

    def _file_menu(self, at) -> None:
        item = self.files.itemAt(at)
        if item is None:
            return
        row = self.files.row(item)
        menu = QMenu(self)
        menu.addAction("Rename file…", lambda: self._rename(row))
        menu.addAction("Close", lambda: self.close_document(row))
        menu.exec(self.files.mapToGlobal(at))

    def _rename(self, row: int) -> None:
        document = self.documents[row]
        name, ok = QInputDialog.getText(self, "Rename file", "New name", text=document.path.stem)
        if not ok or not name.strip():
            return
        target = document.path.with_name(name.strip() + document.path.suffix)
        try:
            if target.exists() or target.parent != document.path.parent:
                raise OSError("That name is invalid or already used.")
            document.path.rename(target)
        except OSError as exc:
            QMessageBox.warning(self, "Rename failed", str(exc))
            return
        document.path = target
        self.files.item(row).setText(target.name)
        self._render()

    def close_document(self, row: int) -> None:
        document = self.documents[row]
        if document.state != document.saved:
            keys = QMessageBox.StandardButton
            answer = QMessageBox.question(self, "Unsaved edits", f"Save {document.path.name} as a project?",
                                          keys.Save | keys.Discard | keys.Cancel)
            if answer == keys.Cancel:
                return
            if answer == keys.Save:
                self.files.setCurrentRow(row)
                self.save_project()
                if document.state != document.saved:
                    return
        self.files.blockSignals(True)
        self.documents.pop(row)
        self.files.takeItem(row)
        self.files.blockSignals(False)
        if document is self.document:
            self.document = None
            self.canvas.pixmap = QPixmap()
            self.histogram.clear()
            self.status.clear()
            self.canvas.update()
            if self.documents:
                self.files.setCurrentRow(0)
                self.select(0)
            self.sync()

    def confirm_close(self) -> bool:
        """Save (as projects), discard or cancel; False keeps the window open."""
        keys = QMessageBox.StandardButton
        if self.unsaved:
            answer = QMessageBox.question(self, "Unsaved pictures", "Save edited pictures as projects?",
                                          keys.Save | keys.Discard | keys.Cancel)
            if answer == keys.Cancel:
                return False
            if answer == keys.Save:
                for row, document in enumerate(self.documents):
                    if document.state != document.saved:
                        self.files.setCurrentRow(row)
                        self.save_project()
                        if document.state != document.saved:
                            return False
        if self._offered:  # never delete a recovery that has not been offered yet
            self.watch.stop()
            self.discard_recovery()
        return True

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._offered:
            self._offered = True
            QTimer.singleShot(0, self._recover)

    def _recover(self) -> None:
        if self.recovery.exists() and QMessageBox.question(
                self, "Recover edits", "Restore unsaved picture edits from last time?") \
                == QMessageBox.StandardButton.Yes:
            for part in sorted(self.recovery.parent.glob("image-recovery-*.peimg")):
                try:
                    source, state = ops.load_project(part)
                    self.open_files([source])
                    if self.document and self.document.path == source.resolve():
                        self.apply(state)
                except (OSError, ValueError, KeyError, TypeError):
                    logging.warning("Could not recover %s", part, exc_info=True)
        self.discard_recovery()
        self.watch.start()

    def discard_recovery(self) -> None:
        for path in (self.recovery, *self.recovery.parent.glob("image-recovery-*.peimg")):
            path.unlink(missing_ok=True)

    def _tick(self) -> None:
        try:
            self.discard_recovery()
            dirty = [d for d in self.documents if d.state != d.saved]
            for i, document in enumerate(dirty):
                ops.save_project(self.recovery.with_name(f"image-recovery-{i}.peimg"),
                                 document.path, document.state)
            if dirty:
                self.recovery.write_text("", encoding="utf-8")
        except OSError:
            logging.warning("Auto-recovery failed", exc_info=True)
        document = self.document
        if not (document and self.isVisible() and document.path.is_file()):
            return
        stamp = document.path.stat().st_mtime_ns
        if document.stamp and stamp != document.stamp:
            document.stamp = stamp
            if QMessageBox.question(self, "File changed", f"{document.path.name} changed on disk. Reload it? "
                                    "Your edits are kept.") == QMessageBox.StandardButton.Yes:
                document.release()
                self.select(self.documents.index(document))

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
            "PNG (*.png);;JPEG (*.jpg *.jpeg);;WebP (*.webp);;TIFF (*.tif);;BMP (*.bmp);;"
            "GIF (*.gif);;Icon (*.ico)")
        if not name:
            return
        target, quality = Path(name), 92
        if target.resolve() == document.path and QMessageBox.question(
                self, "Replace original?", "This overwrites the source picture. Continue?") \
                != QMessageBox.StandardButton.Yes:
            return
        limit = 0
        if target.suffix.lower() in (".jpg", ".jpeg", ".webp"):
            limit, ok = QInputDialog.getInt(self, "Compress", "Maximum size in KB (0 = choose quality)", 0, 0, 100000)
            if not ok:
                return
        if target.suffix.lower() in (".jpg", ".jpeg", ".webp") and not limit:
            quality, ok = QInputDialog.getInt(self, "Quality", "1 (smallest) to 100 (best)", 92, 1, 100)
            if not ok:
                return
        try:
            image = ops.render(document.source, document.state)
            if limit:
                quality = ops.quality_for(image, target.suffix, document.keep, limit)
            ops.export(image, target, ops.with_meta(document.keep, document.state.meta), quality)
        except Exception as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        if target.resolve() == document.path:  # the file now holds the edits
            document.release()
            document.stamp = None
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
