"""Histogram, waveform and vectorscope of the frame at the playhead, drawn by FFmpeg."""
from __future__ import annotations

from PySide6.QtCore import QProcess, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout

from desktop_app.runtime import find_tool
from desktop_app.services import effects


def scope_command(path: str, position: float, chain: str) -> list[str]:
    graph = (f"[0:v:0]{chain + ',' if chain else ''}scale=640:360,format=yuv444p,split=3[a][b][c];"
             "[a]histogram=level_height=200,scale=320:300,format=yuv444p[h];"
             "[b]waveform=intensity=0.1:components=1,scale=320:300,format=yuv444p[w];"
             "[c]vectorscope=mode=color3,scale=300:300,format=yuv444p[v];"
             "[h][w][v]hstack=3[out]")
    return [find_tool("ffmpeg") or "ffmpeg", "-v", "error", "-ss", f"{position:.3f}", "-i", path,
            "-filter_complex", graph, "-map", "[out]", "-frames:v", "1",
            "-f", "image2pipe", "-c:v", "png", "pipe:1"]


class ScopesDialog(QDialog):
    def __init__(self, page) -> None:
        super().__init__(page.window())
        self.page, self._shown = page, None
        self.setWindowTitle("Scopes: histogram, waveform, vectorscope")
        layout = QVBoxLayout(self)
        self.image = QLabel("Reading the frame…")
        self.image.setMinimumSize(940, 300)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.image)
        self.process = QProcess(self)
        self.process.finished.connect(self._done)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)

    def refresh(self) -> None:
        clip = self.page.clip
        if not clip or self.process.state() != QProcess.ProcessState.NotRunning:
            return
        info = clip.info
        chain = effects.preview_filters(self.page.edits, info.width, info.height, info.fps)
        wanted = (info.path, round(self.page.timeline.position, 1), chain)
        if wanted != self._shown:
            self._shown = wanted
            command = scope_command(*wanted)
            self.process.start(command[0], command[1:])

    def _done(self, code: int, _) -> None:
        picture = QPixmap()
        if code == 0 and picture.loadFromData(bytes(self.process.readAllStandardOutput())):
            self.image.setPixmap(picture)
        else:
            self.image.setText("The scopes could not be drawn for this frame.")

    def done(self, result: int) -> None:
        self.timer.stop()
        self.process.kill()
        self.process.waitForFinished(1000)
        super().done(result)
