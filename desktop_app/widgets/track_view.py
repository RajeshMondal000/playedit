"""The multi-track strip: move, trim and edit items on V2, V3, A2 and A3."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QProcess, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QMenu, QToolTip, QWidget)

from desktop_app.runtime import find_tool
from desktop_app.services import tracks

ROWS = ("V3", "V2", "V1", "A1", "A2", "A3")
LABEL, RULER, ROW, EDGE, SNAP = 34, 16, 22, 6, 8
PROPERTIES = {"x": "Left to right %", "y": "Top to bottom %", "scale": "Width % of the video",
              "opacity": "Opacity %", "volume": "Volume %"}
WAVE_WIDTH = 2000
FILL = {"video": "#2f7fbf", "image": "#8a5fc4", "audio": "#2f9e6f"}


def properties(item: dict) -> list[str]:
    """What can be set, and animated, on this item."""
    names = [] if item["kind"] == "audio" else ["x", "y", "scale", "opacity"]
    return names + (["volume"] if item["kind"] != "image" and item["audio"] else [])


class _Form(QDialog):
    """Number boxes with each name above its box."""

    def __init__(self, title: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(300)
        self.form = QFormLayout(self)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.boxes: dict[str, QDoubleSpinBox] = {}

    def number(self, key: str, label: str, value: float, low: float, high: float) -> None:
        box = self.boxes[key] = QDoubleSpinBox()
        box.setRange(low, high)
        box.setDecimals(3 if key == "speed" else 2)
        box.setValue(value)
        self.form.addRow(label, box)

    def finish(self) -> None:
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.form.addRow(buttons)


class KeyDialog(_Form):
    """The values of one keyframe."""

    def __init__(self, item: dict, at: float, parent: QWidget) -> None:
        super().__init__("Keyframe", parent)
        self.number("t", "Time from the item's start (s)", at, 0.0, item["length"])
        for name in properties(item):
            self.number(name, PROPERTIES[name], tracks.value_at(item, name, at),
                        *tracks.NUMBERS[name][1:])
        self.finish()

    def values(self) -> dict:
        return {k: b.value() for k, b in self.boxes.items()}


class ItemDialog(_Form):
    """Exact values for one item."""

    def __init__(self, item: dict, parent: QWidget) -> None:
        super().__init__(Path(item["path"]).name, parent)
        rows = [("start", "Starts at (s)"), ("length", "Length (s)")]
        if item["kind"] != "image":
            rows += [("in", "Start inside the file (s)"), ("speed", "Speed (×)")]
        if not item["keys"]:  # keyframed values are edited on the keyframes
            rows += [(name, PROPERTIES[name]) for name in properties(item)]
        rows.append(("fade", "Fade in and out (s)"))
        for key, label in rows:
            self.number(key, label, item[key], *tracks.NUMBERS[key][1:])
        self.ease = QCheckBox("Smooth motion between keyframes")
        self.ease.setChecked(item["ease"])
        if item["keys"]:
            self.form.addRow(self.ease)
        self.muted = QCheckBox("Mute this item")
        self.muted.setChecked(item["muted"])
        if "volume" in properties(item):
            self.form.addRow(self.muted)
        self.finish()

    def values(self, item: dict) -> dict:
        new = {**item, **{k: b.value() for k, b in self.boxes.items() if k != "speed"}}
        new.update(muted=self.muted.isChecked(), ease=self.ease.isChecked())
        if item["kind"] != "image":
            speed = self.boxes["speed"].value()
            if abs(speed - item["speed"]) > 0.001:
                new = tracks.retime(new, speed)
            if item["duration"]:  # stay inside the source file
                new["in"] = min(new["in"], max(0.0, item["duration"] - tracks.MIN_LENGTH))
                new["length"] = min(new["length"], (item["duration"] - new["in"]) / new["speed"])
        return new


class TrackView(QWidget):
    def __init__(self, page) -> None:
        super().__init__(page)
        self.page = page
        self.selected: dict | None = None
        self._drag = None  # (what, mouse time, item as it was)
        self._moved = False
        self._zoom, self._offset = 1.0, 0.0
        self._waves: dict[str, QPixmap | None] = {}  # waveform picture per source file
        self._wave_queue: list[str] = []
        self._wave: QProcess | None = None
        self.setFixedHeight(RULER + ROW * len(ROWS) + 2)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setToolTip("")
        timer = QTimer(self)  # follows the playhead and edits made elsewhere
        timer.timeout.connect(lambda: self.isVisible() and self.update())
        timer.start(100)

    # --- geometry ---
    def _span(self) -> float:
        ends = [i["start"] + i["length"] for i in self.page.layers]
        return max([10.0, self.page.output_length(), *ends]) * 1.05

    def _scale(self) -> float:
        return max(1, self.width() - LABEL) / self._span() * self._zoom

    def _x(self, time: float) -> float:
        return LABEL + (time - self._offset) * self._scale()

    def _time(self, x: float) -> float:
        return max(0.0, (x - LABEL) / self._scale() + self._offset)

    def _rect(self, item: dict) -> QRectF:
        row = ROWS.index(item["track"])
        return QRectF(self._x(item["start"]), RULER + row * ROW + 2,
                      item["length"] * self._scale(), ROW - 3)

    def _diamonds(self, item: dict) -> list[tuple[int, QPointF]]:
        rect = self._rect(item)
        return [(n, QPointF(self._x(item["start"] + k["t"]), rect.bottom() - 5))
                for n, k in enumerate(item["keys"]) if -0.001 <= k["t"] <= item["length"] + 0.001]

    def _key_at(self, item: dict, point) -> int | None:
        return next((n for n, centre in self._diamonds(item)
                     if abs(point.x() - centre.x()) <= 5 and abs(point.y() - centre.y()) <= 6), None)

    # --- waveforms ---
    def _waveform(self, p, path: str, rect: QRectF, start: float, span: float,
                  duration: float) -> None:
        if path not in self._waves:
            self._waves[path] = None
            self._wave_queue.append(path)
            self._next_wave()
        picture = self._waves[path]
        if picture is not None and duration > 0:
            p.setOpacity(0.45)
            p.drawPixmap(rect, picture, QRectF(start / duration * picture.width(), 0,
                                               span / duration * picture.width(),
                                               picture.height()))
            p.setOpacity(1.0)

    def _next_wave(self) -> None:
        ffmpeg = find_tool("ffmpeg")
        if not ffmpeg or self._wave is not None or not self._wave_queue:
            return
        path = self._wave_queue.pop(0)
        process = self._wave = QProcess(self)

        def done(*_):
            picture = QPixmap()
            if picture.loadFromData(process.readAllStandardOutput()):
                self._waves[path] = picture
            self._wave = None
            process.deleteLater()
            self.update()
            self._next_wave()

        process.finished.connect(done)
        process.errorOccurred.connect(
            lambda error: done() if error == QProcess.ProcessError.FailedToStart else None)
        process.start(ffmpeg, [
            "-v", "error", "-i", path, "-filter_complex",
            f"[0:a:0]aformat=channel_layouts=mono,showwavespic=s={WAVE_WIDTH}x40:colors=white",
            "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"])

    def stop(self) -> None:
        self._wave_queue.clear()
        if self._wave is not None:
            self._wave.finished.disconnect()
            self._wave.kill()
            self._wave.waitForFinished(1000)
            self._wave = None

    def _hit(self, point) -> tuple[dict | None, str]:
        for item in reversed(self.page.layers):
            rect = self._rect(item)
            if rect.adjusted(-2, 0, 2, 0).contains(point):
                edge = min(EDGE, rect.width() / 3)
                if point.x() - rect.left() <= edge:
                    return item, "left"
                return item, "right" if rect.right() - point.x() <= edge else "move"
        return None, ""

    # --- painting ---
    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        ink = QColor(getattr(self.page, "_ink", "#888888"))  # follows the editor's theme
        line = QColor(ink)
        line.setAlpha(45)
        font = p.font()
        font.setPointSize(8)
        p.setFont(font)
        for n, name in enumerate(ROWS):
            top = RULER + n * ROW
            p.setPen(line)
            p.drawLine(0, top, self.width(), top)
            p.setPen(ink)
            p.drawText(QRectF(4, top, LABEL - 6, ROW), Qt.AlignmentFlag.AlignVCenter, name)
        p.setClipRect(LABEL, 0, self.width() - LABEL, self.height())
        step = next((s for s in (1, 2, 5, 10, 30, 60, 300, 600, 1800, 3600)
                     if s * self._scale() >= 56), 7200)
        t = int(self._offset // step) * step
        while self._x(t) < self.width():
            p.setPen(line)
            p.drawLine(int(self._x(t)), RULER - 4, int(self._x(t)), self.height())
            p.setPen(ink)
            p.drawText(int(self._x(t)) + 3, RULER - 4, f"{int(t // 60)}:{int(t % 60):02d}")
            t += step
        for start, length, name, muted, source in self.page.main_blocks():
            for row, text, fill in ((2, name, "#2f7fbf"), (3, "muted" if muted else "audio",
                                                           "#2f9e6f")):
                rect = QRectF(self._x(start), RULER + row * ROW + 2,
                              length * self._scale(), ROW - 3)
                self._block(p, rect, text, "#777777" if row == 3 and muted else fill, False)
                if row == 3 and not muted and source:
                    self._waveform(p, source[0], rect, *source[1:])
        for item in self.page.layers:
            name = Path(item["path"]).name + (" (muted)" if item["muted"] else "")
            fill = "#777777" if item["muted"] and item["kind"] == "audio" else FILL[item["kind"]]
            rect = self._rect(item)
            self._block(p, rect, name, fill, item is self.selected)
            if item["kind"] == "audio":
                self._waveform(p, item["path"], rect, item["in"],
                               item["length"] * item["speed"], item["duration"])
            p.setPen(QPen(QColor("#7a4a00"), 1))
            p.setBrush(QColor("#ffd257"))
            for _, c in self._diamonds(item):
                p.drawPolygon(QPolygonF([c + QPointF(0, -4), c + QPointF(4, 0),
                                         c + QPointF(0, 4), c + QPointF(-4, 0)]))
        x = int(self._x(self.page.output_position()))
        p.setPen(QPen(QColor("#f07816"), 2))
        p.drawLine(x, 0, x, self.height())

    def _block(self, p, rect: QRectF, text: str, fill: str, chosen: bool) -> None:
        p.setBrush(QColor(fill))
        p.setPen(QPen(QColor("#f07816" if chosen else fill).lighter(120), 2 if chosen else 1))
        p.drawRoundedRect(rect, 4, 4)
        if rect.width() > 24:
            p.setPen(QColor("white"))
            p.drawText(rect.adjusted(5, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight,
                                                  int(rect.width()) - 9))

    # --- mouse ---
    def mousePressEvent(self, event) -> None:  # noqa: N802
        point = event.position()
        item, what = self._hit(point)
        self.selected = item
        self.page.show_selection(item)
        if event.button() == Qt.MouseButton.LeftButton:
            if item:
                key = self._key_at(item, point)
                if key is not None:
                    what = key  # an int: dragging this keyframe
                self._drag, self._moved = (what, self._time(point.x()), dict(item)), False
            elif point.x() >= LABEL:
                self.page.seek_output(self._time(point.x()))
        self.update()

    def _snap(self, time: float, item: dict) -> float:
        marks = [0.0, self.page.output_position()]
        for other in self.page.layers:
            if other is not item:
                marks += [other["start"], other["start"] + other["length"]]
        for start, length, *_ in self.page.main_blocks():
            marks += [start, start + length]
        near = min(marks, key=lambda m: abs(m - time))
        return near if abs(near - time) * self._scale() <= SNAP else time

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        point = event.position()
        if not self._drag or not self.selected:
            item, what = self._hit(point)
            self.setCursor(Qt.CursorShape.SizeHorCursor if what in ("left", "right")
                           else Qt.CursorShape.OpenHandCursor if item
                           else Qt.CursorShape.ArrowCursor)
            return
        what, grabbed, old = self._drag
        item, delta = self.selected, self._time(point.x()) - grabbed
        if not self._moved:
            if abs(delta) * self._scale() < 3 and what == "move" \
                    and (isinstance(what, int) or self._row(point.y()) == old["track"]):
                return
            self._moved = True
            self.page.remember_layers()
        limit = old["duration"] if old["kind"] != "image" else 0
        speed = old["speed"]
        if isinstance(what, int):
            keys = old["keys"]
            low = keys[what - 1]["t"] + 0.05 if what else 0.0
            high = keys[what + 1]["t"] - 0.05 if what + 1 < len(keys) else old["length"]
            at = max(low, min(high, keys[what]["t"] + delta))
            item["keys"] = [{**k, "t": at} if n == what else k for n, k in enumerate(keys)]
        elif what == "move":
            start = max(0.0, old["start"] + delta)
            snapped = self._snap(start, item)
            if snapped == start:  # else try the right edge
                snapped = self._snap(start + old["length"], item) - old["length"]
            item["start"] = max(0.0, snapped)
            row = self._row(point.y())
            family = tracks.AUDIO_TRACKS if old["kind"] == "audio" else tracks.VIDEO_TRACKS
            if row in family:
                item["track"] = row
        elif what == "left":
            end = old["start"] + old["length"]
            start = self._snap(old["start"] + delta, item)
            lowest = max(0.0, old["start"] - old["in"] / speed) if limit else 0.0
            item["start"] = min(end - tracks.MIN_LENGTH, max(lowest, start))
            item["length"] = end - item["start"]
            moved = item["start"] - old["start"]
            item["keys"] = tracks.shift_keys(old["keys"], -moved)
            if limit:
                item["in"] = old["in"] + moved * speed
        else:
            end = self._snap(old["start"] + old["length"] + delta, item)
            length = max(tracks.MIN_LENGTH, end - old["start"])
            item["length"] = min(length, (limit - old["in"]) / speed) if limit else length
        QToolTip.showText(event.globalPosition().toPoint(),
                          f"{item['start']:.2f}s, {item['length']:.2f}s long", self)
        self.update()

    def _row(self, y: float) -> str:
        return ROWS[max(0, min(len(ROWS) - 1, int((y - RULER) // ROW)))]

    def mouseReleaseEvent(self, _event) -> None:  # noqa: N802
        self._drag = None

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        item, _ = self._hit(event.position())
        if item:
            self._drag = None
            key = self._key_at(item, event.position())
            if key is None:
                self.page.edit_layer(item)
            else:
                self.page.edit_key(item, key)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        item, _ = self._hit(event.pos())
        if not item:
            return
        self.selected, self._drag = item, None
        menu = QMenu(self)
        menu.addAction("Properties…").triggered.connect(lambda *_: self.page.edit_layer(item))
        key = self._key_at(item, QPointF(event.pos()))
        if key is not None:
            menu.addAction("Edit keyframe…").triggered.connect(
                lambda *_: self.page.edit_key(item, key))
            menu.addAction("Delete keyframe").triggered.connect(
                lambda *_: self.page.delete_key(item, key))
        if properties(item):
            menu.addAction("Add keyframe at the playhead…").triggered.connect(
                lambda *_: self.page.add_keyframe(item))
        if item["keys"]:
            menu.addAction("Remove all keyframes").triggered.connect(
                lambda *_: self.page.delete_key(item, None))
        if item["kind"] == "video" and item["audio"] and not item["muted"]:
            menu.addAction("Detach audio").triggered.connect(
                lambda *_: self.page.detach_item(item))
        menu.addAction("Split at the playhead").triggered.connect(
            lambda *_: self.page.split_layer(item))
        menu.addAction("Duplicate").triggered.connect(lambda *_: self.page.duplicate_layer(item))
        menu.addAction("Delete\tDel").triggered.connect(lambda *_: self.page.delete_layer(item))
        menu.exec(event.globalPos())
        menu.deleteLater()

    def wheelEvent(self, event) -> None:  # noqa: N802
        step = event.angleDelta().y() / 120 or event.angleDelta().x() / 120
        x = event.position().x()
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._offset -= step * self._span() / self._zoom / 10
        else:  # zoom around the mouse
            anchor = self._time(x)
            self._zoom = min(40.0, max(1.0, self._zoom * 1.25 ** step))
            self._offset = anchor - (x - LABEL) / self._scale()
        visible = max(1, self.width() - LABEL) / self._scale()
        self._offset = max(0.0, min(self._offset, self._span() - visible))
        self.update()

    def event(self, event) -> bool:
        delete = (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
        if self.selected and event.type() == QEvent.Type.ShortcutOverride and event.key() in delete:
            event.accept()  # Delete removes the item here, not a marker
            return True
        if self.selected and event.type() == QEvent.Type.KeyPress and event.key() in delete:
            self.page.delete_layer(self.selected)
            return True
        return super().event(event)
