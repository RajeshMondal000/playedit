"""Layer and advanced-colour panels for the Image Editor."""
from dataclasses import replace

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QColorDialog, QComboBox, QFileDialog, QFormLayout, QGridLayout,
                               QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QPushButton,
                               QSlider, QSpinBox, QVBoxLayout, QWidget)

from desktop_app.app_mode import IMAGE_PATTERNS
from desktop_app.services.image_layers import BANDS, Layer, curve_table
from desktop_app.widgets.tool_style import button


def heading(layout, title):
    label = QLabel(title)
    label.setStyleSheet("font-weight:700; margin-top:8px;")
    layout.addWidget(label)


def grid(layout, title, actions):
    """A titled group of buttons, two to a row."""
    if title:
        heading(layout, title)
    cells = QGridLayout()
    layout.addLayout(cells)
    for n, (text, action) in enumerate(actions):
        cell = QVBoxLayout()
        cells.addLayout(cell, n // 2, n % 2)
        button(cell, text, action)


class Curve(QWidget):
    """Click to add or drag a point; right-click removes it."""
    def __init__(self, done):
        super().__init__()
        self.points, self.drag, self.done = [], None, done
        self.setFixedSize(256, 256)

    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#111418"))
        p.setPen(QPen(QColor("#22c55e"), 2))
        table = curve_table(self.points)
        p.drawPolyline([QPoint(i, 255 - v) for i, v in enumerate(table)])
        for x, y in self.points:
            p.drawEllipse(QPoint(x, 255 - y), 4, 4)

    def _at(self, event):
        clamp = lambda n: max(0, min(255, int(n)))  # noqa: E731
        return clamp(event.position().x()), clamp(255 - event.position().y())

    def mousePressEvent(self, event):  # noqa: N802
        at = self._at(event)
        near = next((i for i, p in enumerate(self.points) if abs(p[0] - at[0]) < 9), None)
        if event.button() == Qt.MouseButton.RightButton:
            if near is not None:
                self.points.pop(near)
                self.done()
        elif near is None:
            self.points.append(at)
            self.drag = len(self.points) - 1
        else:
            self.drag = near
        self.update()

    def mouseMoveEvent(self, event):  # noqa: N802
        if self.drag is not None:
            self.points[self.drag] = self._at(event)
            self.update()

    def mouseReleaseEvent(self, event):  # noqa: N802
        if self.drag is not None:
            self.drag = None
            self.done()


class Advanced:
    def __init__(self, page, white, curve, mixer):
        self.page = page
        presets = {"Temperature preset": None, "Daylight": (0, 0), "Cloudy": (20, 5), "Shade": (35, 8),
                   "Tungsten": (-45, 0), "Fluorescent": (-20, 25)}
        box = QComboBox()
        box.addItems(presets)
        box.textActivated.connect(lambda name: presets[name] and self.temperature(*presets[name]))
        self.channel = QComboBox()
        self.channel.addItems(["Curve: RGB", "Curve: Red", "Curve: Green", "Curve: Blue"])
        self.channel.currentIndexChanged.connect(self.sync)
        self.curve = Curve(self.commit_curve)
        self.band = QComboBox()
        self.band.addItems(BANDS)
        self.band.currentIndexChanged.connect(self.sync)
        white.insertWidget(0, box)
        curve.addWidget(self.channel)
        curve.addWidget(self.curve, 0, Qt.AlignmentFlag.AlignHCenter)
        self.band.hide()  # holds the choice; the coloured buttons drive it
        mixer.addWidget(self.band)
        swatches, self.swatches = QHBoxLayout(), QButtonGroup(mixer)
        for i, name in enumerate(BANDS):
            swatch = QPushButton()
            swatch.setCheckable(True)
            swatch.setChecked(i == 0)
            swatch.setToolTip(name)
            swatch.setAccessibleName(name)
            swatch.setStyleSheet(f"QPushButton {{ background:{name.lower()}; border:2px solid transparent;"
                                 " border-radius:12px; min-width:20px; max-width:20px; min-height:20px;"
                                 " max-height:20px; padding:0; } QPushButton:checked { border-color:white; }")
            swatch.clicked.connect(lambda *_, i=i: self.band.setCurrentIndex(i))
            self.swatches.addButton(swatch, i)
            swatches.addWidget(swatch)
        mixer.addLayout(swatches)
        self.band.currentIndexChanged.connect(lambda i: self.swatches.button(i).setChecked(True))
        self.hsl = []
        for i, name in enumerate(("Hue", "Saturation", "Lightness")):
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(-100, 100)
            slider.setTracking(False)
            slider.valueChanged.connect(lambda v, i=i: self.commit_hsl(i, v))
            mixer.addWidget(QLabel(name))
            mixer.addWidget(slider)
            self.hsl.append(slider)

    def temperature(self, warm, tint):
        values = list(self.page.document.state.values)
        values[self.page.names.index("temperature")] = warm
        values[self.page.names.index("tint")] = tint
        self.page.apply(replace(self.page.document.state, values=tuple(values)))

    def commit_curve(self):
        curves = list(self.page.document.state.curves)
        curves[self.channel.currentIndex()] = tuple(sorted(self.curve.points))
        self.page.apply(replace(self.page.document.state, curves=tuple(curves)))

    def commit_hsl(self, index, value):
        hsl = list(self.page.document.state.hsl)
        hsl[self.band.currentIndex() * 3 + index] = value
        self.page.apply(replace(self.page.document.state, hsl=tuple(hsl)))

    def sync(self, *_):
        if not self.page.document:
            return
        state = self.page.document.state
        self.curve.points = list(state.curves[self.channel.currentIndex()])
        self.curve.update()
        for i, slider in enumerate(self.hsl):
            slider.blockSignals(True)
            slider.setValue(state.hsl[self.band.currentIndex() * 3 + i])
            slider.blockSignals(False)


class Layers:
    def __init__(self, page, layout):
        self.page, self.colour = page, "#ff3b30"
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self.sync_fields)
        self.list.setFixedHeight(150)
        self.list.itemChanged.connect(self._ticked)
        layout.addWidget(self.list)
        grid(layout, "Add", [("Text", self.text), ("Image", self.image),
             ("Paint layer", lambda: self.add(Layer("paint", "Paint"))),
             ("Rectangle", lambda: self.shape("rectangle")), ("Ellipse", lambda: self.shape("ellipse")),
             ("Line", lambda: self.shape("line"))])
        grid(layout, "Arrange", [("Up", lambda: self.order(1)), ("Down", lambda: self.order(-1)),
             ("Duplicate", self.duplicate), ("Delete", self.delete)])
        heading(layout, "Properties")
        self.form = form = QFormLayout()
        layout.addLayout(form)
        self.edit = button(None, "Edit text…", self.retext)
        self.swatch = button(None, "Colour…", self.pick)
        form.addRow(self.edit)
        form.addRow(self.swatch)
        self.fields = {}
        for key, label, low, high in (("size", "Size %", 1, 300), ("x", "Position X %", -100, 200),
                                      ("y", "Position Y %", -100, 200), ("angle", "Angle °", -180, 180),
                                      ("opacity", "Opacity %", 0, 100)):
            spin = QSpinBox()
            spin.setRange(low, high)
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(
                lambda v, k=key: self.change(**{k: v / 100 if k in ("size", "x", "y") else v}))
            form.addRow(label, spin)
            self.fields[key] = spin
        self.width = QSpinBox()
        self.width.setRange(1, 30)
        self.width.setValue(2)
        form.addRow("Brush width %", self.width)
        layout.addStretch(1)

    def shape(self, kind):
        self.add(Layer(kind, kind.title(), colour=self.colour))

    def retext(self):
        i = self.index()
        if i is None:
            return
        old = self.page.document.state.layers[i]
        text, ok = QInputDialog.getMultiLineText(self.page, "Text layer", "Text", old.content)
        if ok and text.strip():
            self.change(content=text, name=text.split("\n")[0][:20])

    def _ticked(self, item):
        layers = self.page.document.state.layers
        i = len(layers) - 1 - self.list.row(item)
        if 0 <= i < len(layers):
            changed = list(layers)
            changed[i] = replace(changed[i], visible=item.checkState() == Qt.CheckState.Checked)
            # Applied after the click has finished: sync() rebuilds the list.
            QTimer.singleShot(0, lambda: self.put(changed, i))

    # rows are top layer first, with "Background" last
    def index(self):
        count = len(self.page.document.state.layers)
        i = count - 1 - self.list.currentRow()
        return i if 0 <= i < count else None

    def put(self, layers, select=None):
        self.page.apply(replace(self.page.document.state, layers=tuple(layers)))
        if select is not None:
            self.list.setCurrentRow(len(layers) - 1 - select)

    def add(self, layer):
        layers = [*self.page.document.state.layers, layer]
        self.put(layers, len(layers) - 1)

    def change(self, **changes):
        i = self.index()
        if i is not None:
            layers = list(self.page.document.state.layers)
            layers[i] = replace(layers[i], **changes)
            self.put(layers, i)

    def text(self):
        text, ok = QInputDialog.getMultiLineText(self.page, "Text layer", "Text")
        if ok and text.strip():
            self.add(Layer("text", text.split("\n")[0][:20], text, self.colour))

    def image(self):
        path, _ = QFileDialog.getOpenFileName(self.page, "Image layer", "", f"Images ({IMAGE_PATTERNS})")
        if path:
            self.add(Layer("image", path.replace("\\", "/").split("/")[-1], path))

    def pick(self):
        colour = QColorDialog.getColor(QColor(self.colour), self.page)
        if colour.isValid():
            self.colour = colour.name()
            self.change(colour=self.colour)

    def toggle(self):
        i = self.index()
        if i is not None:
            self.change(visible=not self.page.document.state.layers[i].visible)

    def duplicate(self):
        i = self.index()
        if i is not None:
            self.add(self.page.document.state.layers[i])

    def delete(self):
        i = self.index()
        if i is not None:
            layers = list(self.page.document.state.layers)
            del layers[i]
            self.put(layers)

    def order(self, step):
        i = self.index()
        layers = list(self.page.document.state.layers)
        if i is not None and 0 <= i + step < len(layers):
            layers[i], layers[i + step] = layers[i + step], layers[i]
            self.put(layers, i + step)

    def move(self, dx, dy):
        i = self.index()
        if i is not None:
            layer = self.page.document.state.layers[i]
            self.change(x=layer.x + dx, y=layer.y + dy)

    def stroke(self, points, erase):
        state, i = self.page.document.state, self.index()
        width = self.width.value() / 100
        item = ("" if erase else self.colour, width, points)
        if not erase and (i is None or state.layers[i].kind != "paint"):
            self.add(Layer("paint", "Paint", strokes=(item,)))
        elif i is None:
            self.page.apply(replace(state, mask=(*state.mask, item)))
        else:
            self.change(strokes=(*state.layers[i].strokes, item))

    def sync(self):
        if not self.page.document:
            return
        row = max(0, self.list.currentRow())
        self.list.blockSignals(True)
        self.list.clear()
        for layer in reversed(self.page.document.state.layers):
            item = QListWidgetItem(f"{layer.name}  ·  {layer.kind}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if layer.visible else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self.list.addItem("Background")
        self.list.setCurrentRow(min(row, self.list.count() - 1))
        self.list.blockSignals(False)
        self.sync_fields()

    def sync_fields(self, *_):
        i = self.index() if self.page.document else None
        layer = None if i is None else self.page.document.state.layers[i]
        kind = layer.kind if layer else ""
        self.form.setRowVisible(self.edit, kind == "text")
        self.form.setRowVisible(self.swatch, kind != "image")
        self.form.setRowVisible(self.width, kind in ("", "paint"))
        for key, spin in self.fields.items():
            # A paint layer covers the whole picture, so only its opacity applies.
            self.form.setRowVisible(spin, layer is not None and (kind != "paint" or key == "opacity"))
            if layer is not None:
                value = getattr(layer, key)
                spin.blockSignals(True)
                spin.setValue(round(value * 100 if key in ("size", "x", "y") else value))
                spin.blockSignals(False)
