"""Plays the full result (overlays, transitions, mixed audio) while FFmpeg is still making it."""
from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QProcess, Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from desktop_app.editor.models import clock
from desktop_app.player.mpv_controller import LibMPVController
from desktop_app.pages.player_page import VideoSurface


class LivePreview(QDialog):
    def __init__(self, parent, command: list[str], total: float, folder) -> None:
        super().__init__(parent)
        self.setWindowTitle("Live preview")
        self.resize(860, 560)
        self.folder, self.total, self.controller, self.made = folder, total, None, 0.0
        self.target = Path(command[-1])
        layout = QVBoxLayout(self)
        self.surface = VideoSurface()
        self.surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.surface.setStyleSheet("background: black;")
        layout.addWidget(self.surface, 1)
        row = QHBoxLayout()
        for text, slot in (("Play / pause", lambda: self.controller.toggle_pause()),
                           ("Back 5 s", lambda: self.controller.seek(-5, relative=True)),
                           ("Forward 5 s", lambda: self.controller.seek(5, relative=True))):
            button = QPushButton(text)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, run=slot: self.controller and run())
            row.addWidget(button)
        self.status = QLabel("Starting…")
        row.addWidget(self.status, 1)
        layout.addLayout(row)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._progress)
        self.process.finished.connect(self._finished)
        self.process.start(command[0], command[1:])

    def _progress(self) -> None:
        for line in bytes(self.process.readAllStandardOutput()).decode("ascii", "replace").split():
            key, _, value = line.partition("=")
            if key == "out_time_us" and value.isdigit():
                self.made = int(value) / 1e6
        self.status.setText(f"Prepared {clock(self.made)[:8]} of {clock(self.total)[:8]}")
        if self.controller is None and self.made >= min(3.0, self.total / 2):
            self._open()

    def _open(self) -> None:
        if self.controller is not None or not self.target.is_file():
            return
        try:
            self.controller = LibMPVController(int(self.surface.winId()), self)
            self.controller.open(self.target, growing=self.process.state()
                                 != QProcess.ProcessState.NotRunning)
        except Exception as exc:
            self.status.setText(f"Preview unavailable: {exc}")

    def _finished(self, code: int, _) -> None:
        if code:
            error = bytes(self.process.readAllStandardError()).decode("utf-8", "replace")
            self.status.setText(f"Preview failed: {error[-200:]}")
        else:
            QTimer.singleShot(0, self._open)

    def done(self, result: int) -> None:
        self.process.kill()
        self.process.waitForFinished(3000)
        if self.controller is not None:
            self.controller.close()
            self.controller = None
        try:
            self.folder.cleanup()
        except OSError:
            pass
        super().done(result)


def preview_folder() -> tempfile.TemporaryDirectory:
    return tempfile.TemporaryDirectory(prefix="playedit_live_", ignore_cleanup_errors=True)
