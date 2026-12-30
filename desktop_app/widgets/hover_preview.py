"""A small frame that follows the pointer along a seek bar or timeline."""
from PySide6.QtCore import QEvent, QObject, QPoint, QProcess, Qt
from PySide6.QtGui import QPainter, QColor, QPixmap
from PySide6.QtWidgets import QWidget

from desktop_app.runtime import find_tool


class _Bubble(QWidget):
    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(188, 128)
        self.picture, self.text = QPixmap(), ""

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#111a24"))
        p.fillRect(4, 4, 180, 101, QColor("black"))
        if not self.picture.isNull():
            p.drawPixmap(4 + (180 - self.picture.width()) // 2,
                         4 + (101 - self.picture.height()) // 2, self.picture)
        p.setPen(QColor("white"))
        p.drawText(0, 106, 188, 20, Qt.AlignmentFlag.AlignCenter, self.text)


class HoverPreview(QObject):
    def __init__(self, target: QWidget, locate) -> None:
        """locate(x) returns (video path, seconds, total seconds), or None."""
        super().__init__(target)
        self.target, self.locate = target, locate
        self.bubble = _Bubble()
        self.cache: dict = {}
        self.wanted = None
        self.process = QProcess(self)
        self.process.finished.connect(self._done)
        self.busy = None
        target.setMouseTracking(True)
        target.installEventFilter(self)
        target.destroyed.connect(self.bubble.deleteLater)

    def hide(self) -> None:
        self.wanted = None
        self.bubble.hide()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        kind = event.type()
        if kind == QEvent.Type.MouseMove:
            self._show(int(event.position().x()))
        elif kind in (QEvent.Type.Leave, QEvent.Type.Hide):
            self.hide()
        return False

    def _show(self, x: int) -> None:
        found = self.locate(x)
        if not found or not found[0] or found[2] <= 0:
            self.bubble.hide()
            return
        path, seconds, total = str(found[0]), max(0.0, min(found[1], found[2] - 0.1)), found[2]
        step = max(1.0, total / 200)  # nearby positions share one frame
        self.wanted = (path, int(seconds / step) * step)
        whole = int(seconds)
        self.bubble.text = f"{whole // 3600:02}:{whole // 60 % 60:02}:{whole % 60:02}"
        if self.wanted in self.cache:
            self.bubble.picture = self.cache[self.wanted]
        elif self.bubble.picture.isNull() or (self.busy and self.busy[0] != path):
            self.bubble.picture = QPixmap()
        top = self.target.mapToGlobal(QPoint(x - 94, -134))
        area = self.target.screen().availableGeometry()
        top.setX(max(area.left(), min(top.x(), area.right() - 188)))
        self.bubble.move(top)
        self.bubble.show()
        self.bubble.update()
        self._fetch()

    def _fetch(self) -> None:
        ffmpeg = find_tool("ffmpeg")
        if (not ffmpeg or not self.wanted or self.wanted in self.cache
                or self.process.state() != QProcess.ProcessState.NotRunning):
            return
        self.busy = self.wanted
        self.process.start(ffmpeg, ["-v", "error", "-ss", f"{self.busy[1]:.2f}", "-i", self.busy[0],
                                    "-an", "-sn", "-frames:v", "1", "-vf",
                                    "scale=180:101:force_original_aspect_ratio=decrease",
                                    "-f", "image2pipe", "-c:v", "png", "-"])

    def _done(self, *_) -> None:
        picture = QPixmap()
        picture.loadFromData(bytes(self.process.readAllStandardOutput().data()))
        if len(self.cache) > 300:
            self.cache.clear()
        self.cache[self.busy] = picture  # a failed frame is not retried
        if self.wanted and self.wanted[0] == self.busy[0]:
            self.bubble.picture = picture
            self.bubble.update()
        self._fetch()  # the pointer may have moved on meanwhile
