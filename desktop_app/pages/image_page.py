"""Image Editor: canvas, editing panel, undo history and export."""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import sys
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QIcon, QImageReader, QImage, QKeySequence, QPainter, QPen, QPixmap,
                           QShortcut, QUndoCommand, QUndoStack)
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QScrollArea, QButtonGroup, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QFormLayout, QGridLayout, QListWidget, QMenu, QMessageBox, QPushButton, QSpinBox, QSplitter,
                               QSlider, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from desktop_app.app_mode import IMAGE_PATTERNS
from desktop_app.services import background
from desktop_app.widgets.media_dialogs import busy
from desktop_app.services import image_ops as ops
from desktop_app.widgets.icons import icon
from desktop_app.widgets.editor_icons import pixmap as tool_pixmap, tool_icon
from desktop_app.widgets.image_controls import AdjustRow, NoWheel, Section
from desktop_app.widgets.image_tools import Advanced, Layers, grid
from desktop_app.widgets.export_dialog import ExportDialog
from desktop_app.preferences import TOOL_SHORTCUTS
from desktop_app.widgets.tool_style import button, card, style_tool

PREVIEW = 1400
PAINTING = ("brush", "erase")

# ink, muted ink, panel, border, canvas backdrop, hover
PALETTES = {"dark": ("#eaf0f7", "#93a0b3", "rgba(10,18,30,110)",
                      "rgba(255,255,255,30)", "rgba(0,0,0,70)", "rgba(255,255,255,24)"),
            "light": ("#1c2430", "#5f6b7a", "rgba(255,255,255,125)",
                      "rgba(30,80,65,45)", "rgba(255,255,255,70)", "rgba(23,168,122,35)")}


def editor_style(theme: str) -> str:
    ink, muted, panel, border, stage, hover = PALETTES[theme]
    return f"""
QFrame#card, QFrame#topbar, QFrame#rail {{ background:{panel}; border:1px solid {border}; border-radius:0; }}
QFrame#stage {{ background:{stage}; border:1px solid {border}; border-radius:0; }}
QFrame#topbar QPushButton, QFrame#rail QPushButton {{ background:transparent; border:1px solid transparent;
    border-radius:5px; padding:5px 10px; min-height:20px; color:{ink}; }}
QFrame#rail QPushButton {{ padding:0; min-width:38px; max-width:38px; min-height:36px; max-height:36px; }}
QFrame#topbar QPushButton:hover, QFrame#rail QPushButton:hover {{ background:{hover}; }}
QFrame#rail QPushButton:checked {{ background:#f07816; border-color:#f07816; color:white; }}
QFrame#topbar QPushButton#blue {{ background:#f07816; border-color:#f07816; color:white; font-weight:600; padding:5px 20px; }}
QFrame#topbar QPushButton:disabled, QFrame#rail QPushButton:disabled {{ color:{muted}; }}
QPushButton#section {{ color:{ink}; }}
QListWidget {{ background:transparent; border:0; color:{ink}; }}
QListWidget::item:selected {{ background:rgba(240,120,22,75); color:{ink}; border:1px solid #f07816; border-radius:4px; }}
QTabWidget::pane {{ border:none; }}
QTabBar {{ background:transparent; border:none; qproperty-drawBase:0; }}
QTabBar::tab {{ background:{hover}; color:{ink}; border:1px solid {border}; border-radius:7px;
    padding:7px 9px; margin:2px 3px; min-height:20px; }}
QTabBar::tab:hover {{ background:{panel}; }}
QTabBar::tab:selected {{ background:#f07816; color:#ffffff; border-color:#f07816; }}
QTabBar::tab:selected:hover {{ background:#df690b; border-color:#df690b; }}
QPushButton:checked, QToolButton:checked {{ background:#f07816; color:#ffffff; border-color:#f07816; }}
QSlider::handle:horizontal {{ background:#f07816; border:1px solid #df690b; }}
QSlider::sub-page:horizontal {{ background:#f07816; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background:transparent; }}
QSplitter, QWidget#imageEditorRoot {{ background:transparent; }}
QSplitter::handle {{ background:{border}; }}
"""


LARGE = 8_000_000  # pixels: open these off the UI thread


def decode(path: Path) -> tuple:
    """Everything needed to show a picture. Safe to run on a worker thread."""
    source, keep = ops.load(path)
    small = source.copy()
    small.thumbnail((PREVIEW, PREVIEW))
    tiny = small.copy()
    tiny.thumbnail((PREVIEW // 2, PREVIEW // 2))
    return source, keep, small, tiny


class Document:
    def __init__(self, path: Path) -> None:
        self.path, self.source, self.small, self.keep = path, None, None, {}
        self.tiny = None  # lighter copy for smooth slider dragging
        self.state = self.saved = ops.State()
        self.history = QUndoStack()
        self.stamp = None
        self.written = ops.State()  # what the automatic project holds

    def open(self, data: tuple | None = None) -> None:
        if self.source is None:
            self.source, self.keep, self.small, self.tiny = data or decode(self.path)
            self.stamp = self.stamp or self.path.stat().st_mtime_ns

    def release(self) -> None:  # only the picture on screen stays in memory
        self.source = self.small = self.tiny = None


class _Edit(QUndoCommand):
    def __init__(self, page, document: Document, after) -> None:
        super().__init__("edit")
        self.page, self.document, self.before, self.after = page, document, document.state, after

    def redo(self) -> None:
        self.document.state = self.after
        self.page.sync()
        self.page.saver.start()

    def undo(self) -> None:
        self.document.state = self.before
        self.page.sync()
        self.page.saver.start()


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
        self.brush, self.colour, self.hover = .02, "#ff3b30", None
        self.hint = "#9da0a8"
        self.setMinimumSize(200, 200)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # so Ctrl+Z works after clicking the picture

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
            painter.setPen(QColor(self.hint))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Open or drop a picture")
            return
        box = self.rect_on_screen()
        painter.fillRect(box, QBrush(QColor("#888888"), Qt.BrushStyle.Dense4Pattern))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, (self.zoom or 0) < 2)
        painter.drawPixmap(box, self.pixmap, QRectF(self.pixmap.rect()))
        if self.mode in PAINTING:
            self._paint_brush(painter, box)
        if not self._box.isEmpty():
            painter.setPen(QPen(QColor("#22c55e"), 2, Qt.PenStyle.DashLine))
            painter.drawRect(self._box)
            painter.setPen(QPen(QColor(255, 255, 255, 120), 1))  # rule of thirds
            b = self._box
            for part in (1 / 3, 2 / 3):
                x, y = b.left() + b.width() * part, b.top() + b.height() * part
                painter.drawLine(QPointF(x, b.top()), QPointF(x, b.bottom()))
                painter.drawLine(QPointF(b.left(), y), QPointF(b.right(), y))

    def _paint_brush(self, painter, box) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = max(1.0, self.brush * box.width())
        if self.points:  # show the stroke while it is being drawn
            colour = QColor(255, 255, 255, 110) if self.mode == "erase" else QColor(self.colour)
            painter.setPen(QPen(colour, size, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            line = [QPointF(box.left() + x * box.width(), box.top() + y * box.height())
                    for x, y in self.points]
            if len(line) == 1:
                painter.drawPoint(line[0])
            else:
                painter.drawPolyline(line)
        if self.hover is None:
            return
        for colour, width in (("#000000", 3), ("#ffffff", 1)):  # visible on any picture
            painter.setPen(QPen(QColor(colour), width))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(self.hover, size / 2, size / 2)
        # the icon's tip (bottom left) sits just off the circle's upper right
        at = self.hover + QPointF(size * .36, -size * .36 - 22)
        for colour, width in (("#000000", 3.6), ("#ffffff", 1.6)):
            painter.drawPixmap(at, tool_pixmap(self.mode, colour, 22, width))

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.hover = None
        self.update()

    def wheelEvent(self, event) -> None:  # noqa: N802
        current = self.rect_on_screen().width() / self.full[0]
        self.set_zoom(current * 1.2 ** (event.angleDelta().y() / 120))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._start = event.position()
        if self.mode:
            self.points.append(self._fraction(event.position()))
            self.update()

    def _fraction(self, at):
        area = self.rect_on_screen()
        return ((at.x() - area.left()) / area.width(), (at.y() - area.top()) / area.height())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self.hover = event.position()
        if self.mode in PAINTING:
            self.update()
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
        if event.button() != Qt.MouseButton.LeftButton or self._start is None:
            return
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
            self.cropped.emit(((box.left() - area.left()) / area.width(),
                               (box.top() - area.top()) / area.height(),
                               (box.right() - area.left()) / area.width(),
                               (box.bottom() - area.top()) / area.height()))
        self.update()


class ImageEditorPage(QWidget):
    home_requested = Signal()
    _detail_ready = Signal(int, object)  # full-resolution render from a worker
    _thumb_ready = Signal(str, object)

    def __init__(self, recent_file: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("imageEditorRoot")
        self.recent_file, self.documents, self.document = recent_file, [], None
        self._render_id, self._detail_busy = 0, False
        self._detail_ready.connect(self._show_detail)
        self._thumb_ready.connect(self._set_thumb)
        self.setAcceptDrops(True)
        self.recent = QMenu(self)
        self.recent.aboutToShow.connect(self._fill_recent)
        recent = button(None, "Recent", name="")
        recent.setMenu(self.recent)
        project = QMenu(self)
        project.addAction("Open project…", self.open_project)
        project.addAction("Save a copy of the project…", self.save_project)
        project.addAction("Metadata…", self.metadata)
        project.addAction("Reset all edits", lambda: self.document and self.apply(ops.State()))
        project_button = button(None, "Project", name="")
        project_button.setMenu(project)
        project_button.setToolTip("Open, save, or reset the current image project")
        open_button = button(None, "Open", self.browse, name="")
        open_button.setToolTip("Open pictures (Ctrl+O)")
        recent.setToolTip("Open a picture you used recently")
        self.header_buttons = [open_button, project_button,
                               button(None, "＋ Add Image", self.browse, "accent"), recent]
        root = QVBoxLayout(self)
        self.header_buttons[2].setToolTip("Add another picture to this editing session")
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.theme = "dark"
        self._icons, self.actions_ = [], []

        top = card("topbar")  # file and view commands
        bar = QHBoxLayout(top)

        def tool(text, name, action, tip="", style="plain", always=False):
            widget = button(bar, text, action, style)
            if name:
                self._icons.append((widget, name))
            widget.setToolTip(tip or text)
            if not always:
                self.actions_.append(widget)
            return widget

        bar.addStretch(1)
        tool("Undo", "undo", self.undo, "Undo (Ctrl+Z)")
        tool("Redo", "redo", self.redo, "Redo (Ctrl+Y)")
        self.comparing = False
        compare = tool("Before", "", None, "Hold to see the picture without colour edits")
        compare.pressed.connect(lambda: self._compare(True))
        compare.released.connect(lambda: self._compare(False))
        bar.addSpacing(16)
        tool("", "zoom-out", lambda: self._zoom(1 / 1.25), "Zoom out")
        tool("", "zoom-in", lambda: self._zoom(1.25), "Zoom in")
        self.zoom_label = QLabel()
        self.zoom_label.setFixedWidth(46)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bar.insertWidget(bar.count() - 1, self.zoom_label)
        tool("Fit", "fit", lambda: self.canvas.set_zoom(None))
        tool("100%", "", lambda: self.canvas.set_zoom(1.0))
        tool("Export", "", self.export, "Export the picture (Ctrl+S)", "blue")
        root.addWidget(top)

        self.tool_label = QLabel()
        self.tool_label.setMinimumHeight(28)
        bar.insertWidget(0, self.tool_label)
        self.brush_options = QWidget()
        inner = QHBoxLayout(self.brush_options)
        inner.setContentsMargins(12, 0, 0, 0)
        inner.addWidget(QLabel("Size"))
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(1, 30)
        self.size_slider.setFixedWidth(180)
        self.size_slider.setToolTip("Set the brush or eraser size")
        inner.addWidget(self.size_slider)
        self.size_label = QLabel()
        self.size_label.setToolTip("Current brush or eraser size")
        inner.addWidget(self.size_label)
        self.colour_button = button(inner, "Colour", self._pick_colour)
        self.colour_button.setToolTip("Choose the paint colour")
        bar.insertWidget(1, self.brush_options)

        middle = QHBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        root.addLayout(middle, 1)
        rail = card("rail")  # tools that work directly on the picture
        rail.setFixedWidth(52)
        column = QVBoxLayout(rail)
        column.setContentsMargins(6, 6, 6, 6)
        self.tools, self.rail_icons = {}, []

        def pick(key, text, action, tip):
            widget = button(column, "", action, "option")
            self.rail_icons.append((key or {"Text": "text", "Shape": "shape", "Remove BG": "cutout"}[text], widget))
            widget.setIconSize(QSize(22, 22))
            widget.setAccessibleName(text)
            widget.setToolTip(f"{text}: {tip}")
            widget.setCheckable(key is not None)
            if key is not None:
                self.tools[key] = widget
            self.actions_.append(widget)
            return widget

        pick("pan", "Pan", lambda: self.set_mode(None), "Drag to move around the picture (Esc)")
        pick("move", "Move", lambda: self.set_mode("move"), "Drag the selected layer")
        pick("crop", "Crop", self._crop, "Drag a rectangle to keep")
        pick("corners", "Perspective", lambda: self.set_mode("corners"), "Click four corners")
        pick("brush", "Brush", lambda: self.set_mode("brush"), "Paint on a paint layer")
        pick("erase", "Eraser", lambda: self.set_mode("erase"), "Erase paint, or parts of the picture")
        pick("wb", "Picker", lambda: self.set_mode("wb"), "Click something grey to fix the white balance")
        pick(None, "Text", lambda: self.layers.text(), "Add a text layer")
        shapes = QMenu(self)
        for kind in ("rectangle", "ellipse", "line"):
            shapes.addAction(kind.title(), lambda kind=kind: self.layers.shape(kind))
        pick(None, "Shape", None, "Add a shape").setMenu(shapes)
        pick(None, "Remove BG", self.toggle_background,
             "Remove the picture background; click again to restore it")
        column.addStretch(1)
        middle.addWidget(rail)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(1)
        middle.addWidget(split, 1)
        center = QWidget()
        left = QVBoxLayout(center)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(0)
        stage = card("stage")
        self.canvas = Canvas()
        self.canvas.cropped.connect(self._cropped)
        self.canvas.zoomed.connect(lambda: self.timer.start())
        self.canvas.zoomed.connect(self._show_zoom)
        QVBoxLayout(stage).addWidget(self.canvas)
        left.addWidget(stage, 1)
        strip = card()
        below = QVBoxLayout(strip)
        self.files = QListWidget()
        self.files.setFlow(QListWidget.Flow.LeftToRight)
        self.files.setIconSize(QSize(96, 54))
        self.files.setFixedHeight(92)
        self.files.currentRowChanged.connect(self.select)
        below.addWidget(self.files)
        self.status = QLabel()
        below.addWidget(self.status)
        left.addWidget(strip)
        split.addWidget(center)

        right = card()
        right.setMinimumWidth(320)
        right.setMaximumWidth(560)
        outer = QVBoxLayout(right)
        outer.setContentsMargins(0, 0, 0, 0)
        self.tabs = self.panel = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setExpanding(True)
        self.tabs.tabBar().setUsesScrollButtons(False)
        outer.addWidget(self.tabs)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setSizes([900, 380])

        def page(name):
            content = QWidget()
            layout = QVBoxLayout(content)
            scroll = QScrollArea(widgetResizable=True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(content)
            self.tabs.addTab(scroll, name)
            tips = {
                "Adjust": "Tune brightness, contrast, highlights, shadows, and tonal range.",
                "Color": "Correct white balance and adjust colour intensity or channels.",
                "Effects": "Apply sharpening, noise reduction, vignette, or a preset look.",
                "Geometry": "Crop, rotate, straighten, flip, or resize the picture.",
                "Layers": "Add and arrange text, image, paint, and shape layers.",
            }
            self.tabs.tabBar().setTabToolTip(self.tabs.count() - 1, tips[name])
            return layout

        adjust, colour, effects, geometry, layers = (
            page(name) for name in ("Adjust", "Color", "Effects", "Geometry", "Layers"))
        self.names = ops.SLIDERS
        rows = {}
        for index, name in enumerate(ops.SLIDERS):
            rows[name] = AdjustRow(name, name in ops.ONE_SIDED,
                                   lambda _, i=index: self._slide(i), self._commit)
        self.rows = [rows[name] for name in ops.SLIDERS]
        self.sliders = [row.slider for row in self.rows]

        def section(layout, title, names=(), open_=True):
            group = Section(layout, title, open_)
            for name in names:
                group.layout_.addWidget(rows[name])
            if names:
                button(group.layout_, f"Reset {title.lower()}", lambda: self._reset(names))
            return group.layout_

        chart = section(adjust, "Histogram")
        self.histogram = QLabel(scaledContents=True)
        self.histogram.setFixedHeight(90)
        self.clipping = QLabel()
        chart.addWidget(self.histogram)
        chart.addWidget(self.clipping)
        section(adjust, "Light", ("exposure", "brightness", "contrast"))
        section(adjust, "Tone", ("highlights", "shadows", "white_point", "black_point", "gamma"))
        curve = section(adjust, "Tone curve", open_=False)
        adjust.addStretch(1)

        white = section(colour, "White balance", ("temperature", "tint"))
        section(colour, "Color intensity", ("saturation", "vibrance", "hue"))
        mixer = section(colour, "Color mixer")
        section(colour, "Color balance (advanced)", ("red", "green", "blue"), open_=False)
        colour.addStretch(1)
        self.advanced = Advanced(self, white, curve, mixer)

        section(effects, "Presence", ("clarity",))
        section(effects, "Sharpening", ("sharpness",))
        section(effects, "Noise reduction", ("denoise",))
        section(effects, "Vignette", ("vignette",))
        looks = QGridLayout()
        section(effects, "Looks").addLayout(looks)
        self.filters, self._thumbed = QButtonGroup(self), None
        for n, name in enumerate(ops.FILTERS):
            choice = QToolButton()
            choice.setText(name)
            choice.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            choice.setIconSize(QSize(72, 48))
            choice.setCheckable(True)
            choice.setToolTip(f"Apply the {name} look to the current picture")
            choice.clicked.connect(lambda *_, name=name: self.apply(
                replace(self.document.state, filter=name)))
            looks.addWidget(choice, n // 3, n % 3)
            self.filters.addButton(choice)
        effects.addStretch(1)

        crop = section(geometry, "Crop")
        self.ratio = QComboBox(editable=True)
        self.ratio.addItems(["Free", "Original", "1:1", "4:5", "3:2", "4:3", "16:9", "9:16"])
        self.ratio.setToolTip("Crop ratio. You can type your own, such as 7:5")
        crop.addWidget(self.ratio)
        self.ratio.textActivated.connect(lambda _: self.canvas.cropping and self._crop())
        draw_crop = button(crop, "Draw crop area", self._crop)
        draw_crop.setToolTip("Drag across the picture to choose the area to keep")
        turn = section(geometry, "Rotate and straighten")
        grid(turn, None, [
            (text, lambda name=name: self.apply(self.document.state.turned(name)))
            for text, name in (("Rotate left", "left"), ("Rotate right", "right"),
                               ("Flip horizontal", "flip_h"), ("Flip vertical", "flip_v"))])
        line = QHBoxLayout()
        line.addWidget(QLabel("Straighten angle"))
        angle = QDoubleSpinBox()
        angle.setRange(-180, 180)
        angle.setSuffix("°")
        angle.setToolTip("Enter a clockwise or counter-clockwise straighten angle")
        line.addWidget(angle, 1)
        straighten = button(line, "Apply", lambda: angle.value() and self.apply(
            self.document.state.straightened(angle.value())))
        straighten.setToolTip("Apply the entered straighten angle")
        turn.addLayout(line)
        view = section(geometry, "Perspective")
        perspective = button(view, "Click the 4 corners", lambda: self.set_mode("corners"))
        perspective.setToolTip("Select the four corners of a surface in the picture")
        size = section(geometry, "Resize and canvas")
        self.width_box, self.height_box = QSpinBox(), QSpinBox()
        form = QFormLayout()
        for text, box in (("Width (px)", self.width_box), ("Height (px)", self.height_box)):
            box.setRange(1, 30000)
            box.setKeyboardTracking(False)
            box.setToolTip(f"Set the output {text.lower()}")
            form.addRow(text, box)
        self.resample = QComboBox()
        self.resample.addItems(ops.RESAMPLING)
        self.resample.setToolTip("Choose the interpolation used when resizing")
        self.resample.textActivated.connect(lambda t: self.apply(replace(self.document.state, resample=t)))
        form.addRow("Resampling", self.resample)
        size.addLayout(form)
        self.width_box.valueChanged.connect(lambda v: self._ratio(v, 0))
        self.height_box.valueChanged.connect(lambda v: self._ratio(v, 1))
        self.lock = QCheckBox("Keep aspect ratio", checked=True)
        self.lock.setToolTip("Keep the picture’s proportions when changing its dimensions")
        size.addWidget(self.lock)
        grid(size, None, [
            ("Resize image", lambda: self.apply(replace(
                self.document.state, size=(self.width_box.value(), self.height_box.value())))),
            ("Resize canvas", lambda: self.apply(self.document.state.canvased(
                self.width_box.value(), self.height_box.value())))])
        for widget in size.findChildren(QPushButton):
            if not widget.toolTip():
                widget.setToolTip("Apply the entered dimensions to the image or canvas")
        geometry.addStretch(1)

        self.layers = Layers(self, layers)
        self.canvas.gesture.connect(self._gesture)
        self.size_slider.valueChanged.connect(self.layers.width.setValue)
        self.layers.width.valueChanged.connect(self._brush_changed)
        self._brush_changed()
        turn = lambda name: self.apply(self.document.state.turned(name))
        actions = {"brush": lambda: self.set_mode("brush"), "erase": lambda: self.set_mode("erase"),
                   "crop": self._crop, "smaller": lambda: self._resize_brush(-1),
                   "larger": lambda: self._resize_brush(1),
                   **{n: lambda n=n: turn(n) for n in ("right", "left", "flip_h", "flip_v")}}
        self.tool_keys = {}
        for name, action in actions.items():
            self.tool_keys[name] = QShortcut(
                QKeySequence(TOOL_SHORTCUTS["image"][name][1]), self,
                lambda action=action: self.document and action(),
                context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence("Escape"), self, lambda: self.set_mode(None),
                  context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.files.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.files.customContextMenuRequested.connect(self._file_menu)
        self.no_wheel = NoWheel(self)
        self.no_wheel.guard(self)
        self.saver = QTimer(self, singleShot=True, interval=800)
        self.saver.timeout.connect(self.autosave)
        self.watch = QTimer(self, interval=5000)
        self.watch.timeout.connect(self._tick)
        self.watch.start()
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
        self.theme = "light" if theme == "light" else "dark"
        style_tool(self, theme, editor_style(self.theme))  # one restyle, not two
        ink, muted = PALETTES[self.theme][:2]
        for widget, name in self._icons:
            widget.setIcon(icon(name, ink))
        for name, widget in self.rail_icons:
            widget.setIcon(tool_icon(name, ink))
        self.canvas.hint = muted
        self.canvas.update()

    def _mark_tool(self) -> None:
        active = "crop" if self.canvas.cropping else self.canvas.mode or "pan"
        for key, widget in self.tools.items():
            widget.setChecked(key == active)
        self.tool_label.setText({"pan": "Hand", "move": "Move layer", "crop": "Crop: drag over the picture",
                                 "corners": "Perspective: click four corners", "brush": "Brush",
                                 "erase": "Eraser", "wb": "White balance: click something grey"}[active])
        self.brush_options.setVisible(active in PAINTING)
        self.colour_button.setVisible(active == "brush")
        cursor = {"pan": Qt.CursorShape.OpenHandCursor, "move": Qt.CursorShape.SizeAllCursor,
                  "brush": Qt.CursorShape.BlankCursor, "erase": Qt.CursorShape.BlankCursor}
        self.canvas.setCursor(cursor.get(active, Qt.CursorShape.CrossCursor))
        self.canvas.update()

    def _brush_changed(self, *_) -> None:
        value = self.layers.width.value()
        self.size_slider.setValue(value)
        self.size_label.setText(f"{value}%")
        self.canvas.brush, self.canvas.colour = value / 100, self.layers.colour
        self.colour_button.setIcon(self._swatch(self.layers.colour))
        self.canvas.update()

    def _resize_brush(self, step: int) -> None:
        self.layers.width.setValue(self.layers.width.value() + step)

    def _swatch(self, colour: str) -> QIcon:
        square = QPixmap(16, 16)
        square.fill(QColor(colour))
        return QIcon(square)

    def _pick_colour(self) -> None:  # the brush only; existing layers keep their colour
        colour = QColorDialog.getColor(QColor(self.layers.colour), self)
        if colour.isValid():
            self.layers.colour = colour.name()
            self._brush_changed()

    def _show_zoom(self) -> None:
        zoom = self.canvas.zoom
        if zoom is None:
            zoom = self.canvas.rect_on_screen().width() / self.canvas.full[0]
        self.zoom_label.setText(f"{zoom:.0%}" if self.document else "")

    def _cropped(self, box: tuple) -> None:
        self.apply(self.document.state.cropped(box))
        self._mark_tool()

    def _reset(self, names) -> None:
        if self.document:
            values = list(self.document.state.values)
            for name in names:
                values[ops.SLIDERS.index(name)] = 0
            self.apply(replace(self.document.state, values=tuple(values)))

    def _pick_white(self, at: tuple) -> None:
        """Set temperature and tint so that the clicked spot becomes neutral."""
        state = self.document.state
        values = list(state.values)
        temp, tint = ops.SLIDERS.index("temperature"), ops.SLIDERS.index("tint")
        values[temp] = values[tint] = 0
        image = ops.render(self.document.small, replace(state, values=tuple(values), filter="None",
                                                        layers=()),
                           self.document.small.width / self.document.source.width).convert("RGB")
        if not (0 <= at[0] < 1 and 0 <= at[1] < 1):
            return
        x, y = int(at[0] * image.width), int(at[1] * image.height)
        area = image.crop((x - 2, y - 2, x + 3, y + 3)).resize((1, 1), ops.Image.Resampling.BOX)
        red, green, blue = (v / 255 for v in area.getpixel((0, 0)))
        values[temp] = max(-100, min(100, round((blue - red) / 2 / .15 * 100)))
        values[tint] = max(-100, min(100, round((green - (red + blue) / 2) * 2000 / 3)))
        self.apply(replace(state, values=tuple(values)))

    def _looks(self) -> None:
        """Small previews of each look on the current picture."""
        if self._thumbed is self.document:
            return
        self._thumbed = self.document
        small = self.document.small.copy()
        small.thumbnail((144, 96))
        for choice, name in zip(self.filters.buttons(), ops.FILTERS):
            image = ops.render(small, ops.State(filter=name),
                               small.width / self.document.source.width).convert("RGBA")
            choice.setIcon(QIcon(QPixmap.fromImage(QImage(
                image.tobytes(), image.width, image.height, image.width * 4,
                QImage.Format.Format_RGBA8888).copy())))

    def _zoom(self, factor: float) -> None:
        self.canvas.set_zoom(self.canvas.rect_on_screen().width() / self.canvas.full[0] * factor)

    # --- files ---
    def browse(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Open images", "", f"Images ({IMAGE_PATTERNS})")
        if paths:
            self.open_files(paths)

    def open_files(self, paths: list) -> None:
        first, thumbs = None, []
        for path in (Path(p).resolve() for p in paths):
            if path.suffix.lower() == ".peimg":
                if self.open_project_path(path) and first is None:
                    first = self.files.currentRow()
                continue
            row = next((i for i, d in enumerate(self.documents) if d.path == path), None)
            if row is None:
                if not path.is_file():
                    continue
                self.documents.append(Document(path))
                self.files.addItem(path.name)
                thumbs.append(path)
                row = len(self.documents) - 1
                self._restore(self.documents[row])
                self._remember(path)
            first = row if first is None else first
        if thumbs:
            threading.Thread(target=self._read_thumbs, args=(thumbs,), daemon=True).start()
        if first is not None:
            self.files.setCurrentRow(first)

    def _read_thumbs(self, paths: list) -> None:  # worker thread: QImage only
        for path in paths:
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid():
                reader.setScaledSize(size.scaled(192, 108, Qt.AspectRatioMode.KeepAspectRatio))
            try:
                self._thumb_ready.emit(str(path), reader.read())
            except RuntimeError:
                return  # the window closed

    def _set_thumb(self, path: str, image) -> None:
        for row, document in enumerate(self.documents):
            if str(document.path) == path:
                self.files.item(row).setIcon(QIcon(QPixmap.fromImage(image)))

    def select(self, row: int) -> None:
        document = self.documents[row]
        try:
            size = QImageReader(str(document.path)).size()
            if document.source is None and size.width() * size.height() > LARGE:
                path = document.path
                data = busy(self, f"Opening {path.name}…", lambda _: decode(path),
                            abandon=True, title="Could not open picture")
                if data is None:
                    if self.document in self.documents:
                        self.files.blockSignals(True)
                        self.files.setCurrentRow(self.documents.index(self.document))
                        self.files.blockSignals(False)
                    return
                document.open(data)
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

    def toggle_background(self) -> None:
        document = self.document
        if document is None:
            return
        state = document.state
        if state.cutout and background.ready():  # a second press brings it back
            self.apply(replace(state, cutout=False))
            return
        if not background.installed():
            QMessageBox.information(
                self, "Remove background",
                "This needs two Python packages. In the PlayEdit folder, run:\n\n"
                f'"{sys.executable}" -m pip install onnxruntime numpy')
            return
        if not background.ready():
            answer = QMessageBox.question(
                self, "Remove background",
                f"Download the model once ({background.MEGABYTES} MB)? "
                f"Your pictures stay on this computer.\n\nSaved to: {background.model_path()}\n"
                "If the download fails, press Remove BG to try again.")
            if answer != QMessageBox.StandardButton.Yes:
                return
            if not busy(self, "Downloading the model…", background.download,
                        title="Model download failed"):
                return
        cut = replace(state, cutout=True)
        scale = document.small.width / document.source.width
        # Run the model off the UI thread; the preview then reuses the result.
        if busy(self, "Removing the background…",
                lambda _: ops.render(document.small, cut, scale), abandon=True) is None:
            return
        if self.document is document:
            if state.cutout:  # restored from a project before the model was here
                self._render()
            else:
                self.apply(cut)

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
        self._mark_tool()

    def _gesture(self, mode: str, points: tuple) -> None:
        if not self.document:
            return
        if mode == "wb":
            self.set_mode(None)
            self._pick_white(points[0])
            return
        if mode == "corners":
            self.set_mode(None)
            state = self.document.state
            self.apply(replace(state, geometry=(*state.geometry, ("perspective", *points))))
        elif mode == "move":
            i = self.layers.index()
            if i is None or self.document.state.layers[i].kind == "paint":
                self.tabs.setCurrentIndex(self.tabs.count() - 1)
                self.status.setText("Select a text, image or shape layer first, then drag to move it.")
                return
            self.layers.move(points[-1][0] - points[0][0], points[-1][1] - points[0][1])
        else:
            self.layers.stroke(points, mode == "erase")

    def _crop(self) -> None:
        self.set_mode(None)
        text = self.ratio.currentText()
        if text == "Original" and self.document:
            w, h = ops.output_size(self.document.source.size, self.document.state)
            text = f"{w}:{h}"
        try:
            w, h = (float(n) for n in text.split(":")) if text != "Free" else (0, 1)
            self.canvas.ratio = w / h if w > 0 and h > 0 else None
        except (ValueError, ZeroDivisionError):
            QMessageBox.warning(self, "Crop ratio", "Type a ratio such as 7:5.")
            return
        self.canvas.cropping = True
        self._mark_tool()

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

    def _slide(self, index: int) -> None:
        if self.sliders[index].isSliderDown():
            self.timer.start()
        else:  # keyboard or click on the groove
            self._commit()

    def _commit(self) -> None:
        if self.document:
            self.apply(replace(self.document.state, values=self._values()))
            self.timer.start()  # back to the sharp preview

    # --- automatic projects ---
    def _auto_path(self, document) -> Path:
        key = hashlib.sha1(str(document.path).encode()).hexdigest()[:12]
        return self.recent_file.with_name("image-projects") / f"{document.path.stem}-{key}.peimg"

    def _restore(self, document) -> None:
        path = self._auto_path(document)
        if path.is_file():
            try:
                document.state = document.written = ops.load_project(path)[1]
            except (OSError, ValueError, KeyError, TypeError):
                logging.warning("Could not restore %s", path, exc_info=True)

    def autosave(self) -> bool:
        try:
            for document in self.documents:
                if document.state == document.written:
                    continue
                path = self._auto_path(document)
                if document.state == ops.State():
                    path.unlink(missing_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    ops.save_project(path, document.path, document.state)
                document.written = document.state
        except OSError as exc:
            logging.warning("Automatic save failed", exc_info=True)
            self.status.setText(f"Automatic save failed: {exc}")
            return False
        return True

    def sync(self) -> None:
        """Show the current document's state in the controls and on the canvas."""
        for widget in (self.panel, *self.actions_):
            widget.setEnabled(self.document is not None)
        state = self.document.state if self.document else ops.State()
        for row, value in zip(self.rows, state.values):
            row.show_value(value)
        self.filters.buttons()[ops.FILTERS.index(state.filter)].setChecked(True)
        self._mark_tool()
        if self.document:
            self._looks()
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
            self._show_zoom()

    def _render(self) -> None:
        document = self.document
        if document is None:
            return
        state = replace(document.state, values=self._values())
        if self.comparing:  # same framing, no colour edits
            state = replace(state, values=ops.State().values, filter="None",
                            curves=ops.State().curves, hsl=ops.State().hsl, layers=(), mask=(),
                            cutout=False)
        scale = document.small.width / document.source.width
        dragging = any(s.isSliderDown() for s in self.sliders)
        # Full resolution only when zoomed past what the preview can show
        detail = (not dragging and self.canvas.zoom is not None
                  and self.canvas.zoom > scale * 1.01)
        preview = document.tiny if dragging else document.small
        self._render_id += 1
        try:
            image = ops.render(preview, state, preview.width / document.source.width
                               ).convert("RGBA")
        except OSError as exc:  # e.g. an image layer's file has gone
            self.status.setText(str(exc))
            return
        self._show_image(image)
        if not dragging:
            self._draw_histogram(image)
        mark = "• " if document.state != document.saved else ""
        self.files.item(self.documents.index(document)).setText(mark + document.path.name)
        w, h = self.canvas.full
        edited = " · edited, not exported" if document.state != document.saved else ""
        self.status.setText(f"{document.path.name} · {w} × {h}{edited}")
        if detail:
            self.status.setText(f"{self.status.text()} · rendering full resolution…")
            if not self._detail_busy:
                self._detail_busy = True
                threading.Thread(target=self._detail, daemon=True,
                                 args=(self._render_id, document.source, state)).start()

    def _show_image(self, image) -> None:
        data = image.tobytes()
        self.canvas.pixmap = QPixmap.fromImage(QImage(
            data, image.width, image.height, image.width * 4, QImage.Format.Format_RGBA8888))
        self.canvas.update()

    def _detail(self, number: int, source, state) -> None:  # worker thread
        try:
            result = ops.render(source, state, 1.0).convert("RGBA")
        except Exception:
            logging.warning("Full-resolution render failed", exc_info=True)
            result = None
        try:
            self._detail_ready.emit(number, result)
        except RuntimeError:
            pass  # the window closed

    def _show_detail(self, number: int, image) -> None:
        self._detail_busy = False
        if number != self._render_id:
            self._render()  # edited meanwhile: render the newest state
        elif image is not None:
            self._show_image(image)
            self.status.setText(self.status.text().replace(" · rendering full resolution…", ""))

    def _compare(self, on: bool) -> None:
        self.comparing = on
        self._render()

    def _draw_histogram(self, image) -> None:
        counts = image.convert("RGB").histogram()
        light = image.convert("L").histogram()
        top = max(sorted(counts)[-8], sorted(light)[-3], 1)  # ignore a few clipped spikes
        pixmap = QPixmap(256, 90)
        pixmap.fill(QColor("#111418"))
        painter = QPainter(pixmap)
        painter.setPen(QColor("#5a626c"))  # luminance, behind the colour channels
        for x in range(256):
            painter.drawLine(x, 90, x, 90 - min(90, light[x] * 90 // top))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        for channel, colour in enumerate(("#900000", "#009000", "#0000b0")):
            painter.setPen(QColor(colour))
            for x in range(256):
                painter.drawLine(x, 90, x, 90 - min(90, counts[channel * 256 + x] * 90 // top))
        painter.end()
        self.histogram.setPixmap(pixmap)
        total = max(1, sum(light))
        self.clipping.setText(f"Clipped shadows {light[0] * 100 / total:.1f}%  ·  "
                              f"highlights {light[255] * 100 / total:.1f}%")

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
        if name:
            self.open_project_path(Path(name))

    def open_project_path(self, name: Path) -> bool:
        try:
            source, state = ops.load_project(name)
            if source.suffix.lower() == ".peimg" or not source.is_file():
                raise FileNotFoundError(f"Source picture is missing: {source}")
            self.open_files([source])
            if self.document and self.document.path == source.resolve():
                self.apply(state)
                return True
        except (OSError, ValueError, KeyError, TypeError) as exc:
            QMessageBox.warning(self, "Could not open project", str(exc))
        return False

    # --- workflow ---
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
            old = self._auto_path(document)
            document.path.rename(target)
            old.unlink(missing_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "Rename failed", str(exc))
            return
        document.path = target
        document.written = ops.State()
        self.autosave()
        self.files.item(row).setText(target.name)
        self._render()

    def close_document(self, row: int) -> None:
        document = self.documents[row]
        if not self.confirm_close():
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

    def _tick(self) -> None:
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
        scale = document.small.width / document.source.width
        try:
            sample = ops.render(document.small, document.state, scale)
        except OSError:
            sample = None
        dialog = ExportDialog(self, len(self.documents),
                              suffix if suffix in (".png", ".jpg", ".webp") else ".png",
                              sample, document.keep,
                              ops.output_size(document.source.size, document.state))
        if player := getattr(self.window(), "player_page", None):
            dialog.quality.setValue(player.preferences.get("image_quality"))
        if not dialog.exec():
            return
        suffix = dialog.format.currentText()
        every = dialog.scope.currentIndex() == 1
        items = list(self.documents) if every else [document]
        if any(d.state.cutout for d in items) and not background.ready():
            QMessageBox.warning(self, "Remove background",
                                "The background model is missing. Press Remove BG to get it.")
            return
        options = {"suffix": suffix, "edge": dialog.edge.value(), "mark": dialog.mark.text().strip(),
                   "quality": dialog.quality.value(), "limit": dialog.limit.value(),
                   "background": dialog.background.currentData(), "folder": None}
        target = None
        if every:
            folder = QFileDialog.getExistingDirectory(self, "Export to")
            if not folder:
                return
            options["folder"] = Path(folder)
        else:
            name, _ = QFileDialog.getSaveFileName(
                self, "Export image", str(document.path.with_name(f"{document.path.stem}-edited{suffix}")),
                f"{suffix[1:].upper()} (*{suffix})")
            if not name:
                return
            target = Path(name)
            if target.resolve() == document.path and QMessageBox.question(
                    self, "Replace original?", "This overwrites the source picture. Continue?") \
                    != QMessageBox.StandardButton.Yes:
                return
        jobs = [(d.path, d.state, target) for d in items]
        results, now = [], ["Exporting…", 0]

        def report(number, name):
            now[:] = f"Exporting {number + 1} of {len(jobs)}: {name}", number

        busy(self, "Exporting…",
             lambda cancel: ops.export_pictures(jobs, options, cancel, report, results),
             status=lambda: (now[0], now[1], len(jobs) + 1), title="Export failed")
        self._exported(items, results)

    def _exported(self, items: list, results: list) -> None:
        failed = []
        for number, target, error in results:
            item = items[number]
            row = self.files.item(self.documents.index(item))
            row.setForeground(QColor("#e5484d") if error else self.files.palette().text())
            row.setToolTip(f"Export failed: {error}" if error else "")
            if error:
                failed.append(f"{item.path.name}: {error}")
                continue
            if target.resolve() == item.path:  # the file now holds the edits
                item.release()
                item.stamp = None
                item.history.clear()
                item.state = ops.State()
                item.open()
            item.saved = item.state
            row.setText(item.path.name)
        self.autosave()
        self.sync()
        done = len(results) - len(failed)
        if failed:
            box = QMessageBox(QMessageBox.Icon.Warning, "Export finished with errors",
                              f"{done} exported, {len(failed)} failed (marked red below).", parent=self)
            box.setDetailedText("\n".join(failed))
            box.exec()
        else:
            self.status.setText(f"Exported {done} of {len(items)}" if done < len(items)
                                else "Export finished")

    def confirm_close(self) -> bool:
        """Edits are already kept; only ask if writing them failed."""
        return self.autosave() or QMessageBox.question(
            self, "Could not save", "Some edits could not be saved. Close anyway?") \
            == QMessageBox.StandardButton.Yes

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        if paths := [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]:
            event.acceptProposedAction()
            self.open_files(paths)
