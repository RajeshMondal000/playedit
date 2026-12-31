"""Cut timeline: markers split the video into sections that never overlap.

Left click seeks, left double-click adds a marker, right double-click selects a
section, drag moves a marker, wheel zooms and Shift+wheel scrolls.
"""
from bisect import bisect

from PySide6.QtCore import QProcess
from PySide6.QtGui import QPixmap
from desktop_app.widgets.hover_preview import HoverPreview
from desktop_app.runtime import find_tool
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from desktop_app.styles import color

GAP = 0.1  # seconds between markers
MIN_SPAN = 1.0  # most zoomed-in view
TICKS = (0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600)


def stamp(t: float) -> str:
    minutes, seconds = divmod(t, 60)
    hours, minutes = divmod(int(minutes), 60)
    return (f"{hours}:" if hours else "") + f"{minutes:02}:{seconds:04.1f}"


class Timeline(QWidget):
    seek = Signal(float)
    marker_requested = Signal(float)
    edit_started = Signal()
    edited = Signal()
    view_changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(100)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._jobs: list = []  # FFmpeg processes still drawing strips
        self._hover = HoverPreview(self, self._preview_at)  # one for the widget's lifetime
        self.set_media(0, [], [False], "cut")

    def set_media(self, duration, markers, selected, mode, speeds=(), muted=()) -> None:
        """markers and selected (one flag per section) are edited in place."""
        self.duration, self.markers, self.selected, self.mode = duration, markers, selected, mode
        self.speeds, self.muted = speeds, muted
        self.start, self.span = 0.0, duration or 1.0
        self.position, self._drag, self._moved = 0.0, None, False
        self._hover.hide()
        self.view_changed.emit()
        self.update()

    _media = ""
    _film = _wave = None

    # --- view ---
    def set_view(self, start: float, span: float | None = None) -> None:
        full = self.duration or 1.0
        self.span = max(min(MIN_SPAN, full), min(full, span or self.span))
        self.start = max(0.0, min(full - self.span, start))
        self.view_changed.emit()
        self.update()

    def zoom(self, factor: float, anchor: float | None = None) -> None:
        """factor < 1 zooms in; the anchor time stays where it is on screen."""
        if anchor is None:
            visible = self.start <= self.position <= self.start + self.span
            anchor = self.position if visible else self.start + self.span / 2
        ratio = (anchor - self.start) / self.span
        span = max(min(MIN_SPAN, self.duration), min(self.duration, self.span * factor))
        self.set_view(anchor - ratio * span, span)

    def fit(self) -> None:
        self.set_view(0.0, self.duration or 1.0)

    def follow(self) -> None:
        """Page along so that the playhead stays visible."""
        if self._drag is None and not self.start <= self.position <= self.start + self.span:
            self.set_view(self.position - self.span * 0.1)

    def _x(self, seconds):
        return (seconds - self.start) / self.span * self.width()

    def _time(self, x):
        return max(0.0, min(self.duration, self.start + x / max(1, self.width()) * self.span))

    def _marker_at(self, x):
        near = min(((abs(self._x(t) - x), i) for i, t in enumerate(self.markers)), default=None)
        return near[1] if near and near[0] <= 8 else None

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        if not self.duration:
            return
        # time ruler
        step = next((s for s in TICKS if s / self.span * self.width() >= 80), TICKS[-1])
        n = int(self.start / step)
        while n * step <= self.start + self.span:
            x = self._x(n * step)
            p.setPen(QColor("#6f847e"))
            p.drawLine(int(x), 16, int(x), 21)
            p.drawText(QRectF(x + 3, 4, 70, 16), Qt.AlignmentFlag.AlignLeft, stamp(n * step))
            n += 1
        track = QRectF(0, 30, self.width(), 44)
        p.fillRect(track, QColor(128, 145, 160, 45))
        self._strip(p, self._wave, track)
        bounds = [0.0, *self.markers, self.duration]
        for i, chosen in enumerate(self.selected):
            box = QRectF(self._x(bounds[i]), 30, self._x(bounds[i + 1]) - self._x(bounds[i]), 44)
            if not chosen:
                continue
            p.fillRect(box, QColor(23, 179, 125, 70))
            p.save()
            p.setClipRect(box)
            self._strip(p, self._film, track)
            p.restore()
            p.setPen(QPen(QColor("#17b37d"), 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box.adjusted(1.5, 1, -1.5, -1), 5, 5)
            for x in (box.left() + 2, box.right() - 8):
                p.fillRect(QRectF(x, 42, 6, 20), QColor("#17b37d"))
        for i, speed in enumerate(self.speeds[:len(bounds) - 1]):
            if speed != 1:
                left = max(0.0, self._x(bounds[i]))
                box = QRectF(left, 32, min(self.width(), self._x(bounds[i + 1])) - left, 16)
                if box.width() >= 30:
                    p.setPen(QColor(color("#eaf3f0")))
                    p.drawText(box, Qt.AlignmentFlag.AlignCenter, f"{speed:g}×")
        for i, quiet in enumerate(self.muted[:len(bounds) - 1]):
            left = max(0.0, self._x(bounds[i]))
            box = QRectF(left, 56, min(self.width(), self._x(bounds[i + 1])) - left, 16)
            if quiet and box.width() >= 30:
                p.setPen(QColor(color("#eaf3f0")))
                p.drawText(box, Qt.AlignmentFlag.AlignCenter,
                           "muted" if quiet is True else "fade" if quiet == "fade" else f"vol {quiet}%")
        for t in self.markers:
            p.setPen(QColor("#17b37d"))
            p.setBrush(QColor("#f6fefc"))
            p.drawRoundedRect(QRectF(self._x(t) - 2, 28, 4, 48), 2, 2)
        head = self._x(self.position)
        p.fillRect(QRectF(head - 1, 22, 2, 56), QColor(color("#eaf3f0")))
        badge = QRectF(max(0, min(self.width() - 92, head - 46)), 2, 92, 20)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#14a878"))
        p.drawRoundedRect(badge, 5, 5)
        p.setPen(QColor("#ffffff"))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, stamp(self.position))
        p.setPen(QColor(color("#95afa7")))
        p.drawText(QRectF(0, 80, self.width(), 18), Qt.AlignmentFlag.AlignCenter,
                   f"●  Selected range {'will be removed' if self.mode == 'cut' else 'will be kept'}"
                   "  •  Left double-click: marker  •  Right double-click: select")

    def _strip(self, p, image, track) -> None:
        """Draw the visible part of a picture that spans the whole video."""
        if image is not None and not image.isNull():
            unit = image.width() / self.duration
            p.drawPixmap(track, image, QRectF(self.start * unit, 0, self.span * unit, image.height()))

    def _preview_at(self, x: int):
        if not self._media or not self.duration or self.width() <= 0:
            return None
        return self._media, self.start + self.span * x / self.width(), self.duration

    def load_strips(self, path: str) -> None:
        """Make the filmstrip and waveform in the background with FFmpeg."""
        ffmpeg = find_tool("ffmpeg")
        if path == self._media or not ffmpeg or not self.duration:
            return
        self._media, self._film, self._wave = path, None, None
        for old in self._jobs:
            old.kill()
        film = ["-skip_frame", "nokey", "-i", path, "-an", "-vf",
                f"fps=24/{self.duration},scale=80:44:force_original_aspect_ratio=increase,"
                "crop=80:44,tile=24x1"]
        wave = ["-i", path, "-filter_complex", "showwavespic=s=1600x44:colors=0x7f93a8"]
        for name, arguments in (("_film", film), ("_wave", wave)):
            process = QProcess(self)

            self._jobs.append(process)

            def done(*_, process=process, name=name):
                if process in self._jobs:
                    self._jobs.remove(process)
                image = QPixmap()
                image.loadFromData(bytes(process.readAllStandardOutput()))
                if path == self._media and not image.isNull():
                    setattr(self, name, image)
                    self.update()
                process.deleteLater()

            process.finished.connect(done)
            process.start(ffmpeg, ["-v", "error", *arguments, "-frames:v", "1",
                                   "-f", "image2pipe", "-c:v", "png", "-"])

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        x = event.position().x()
        self._drag, self._moved = self._marker_at(x), False
        if self._drag is None:
            self.seek.emit(self._time(x))

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        x = event.position().x()
        time = self._time(x)
        if not event.buttons() & Qt.MouseButton.LeftButton:
            over = self._marker_at(x)
            self.setCursor(Qt.CursorShape.ArrowCursor if over is None
                           else Qt.CursorShape.SizeHorCursor)
            if self.duration:
                QToolTip.showText(event.globalPosition().toPoint(),
                                  stamp(time if over is None else self.markers[over]), self)
            return
        if self._drag is not None:
            if not self._moved:
                self._moved = True
                self.edit_started.emit()
            bounds = [0.0, *self.markers, self.duration]
            low, high = bounds[self._drag] + GAP, bounds[self._drag + 2] - GAP
            time = max(low, min(high, time))
            self.markers[self._drag] = time
            self.update()
        self.seek.emit(time)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            if self._moved:
                self.edited.emit()
            self._drag, self._moved = None, False

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if not self.duration:
            return
        x = event.position().x()
        if event.button() == Qt.MouseButton.LeftButton:
            if self._marker_at(x) is None:
                self.marker_requested.emit(self._time(x))
        elif event.button() == Qt.MouseButton.RightButton:
            self.edit_started.emit()
            index = bisect(self.markers, self._time(x))
            self.selected[index] = not self.selected[index]
            self.update()
            self.edited.emit()

    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().y() or event.angleDelta().x()
        if not self.duration or not delta:
            return
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.set_view(self.start - self.span * delta / 1200)
        else:
            self.zoom(0.8 if delta > 0 else 1.25, self._time(event.position().x()))
