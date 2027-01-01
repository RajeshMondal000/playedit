"""Spectrum frames, lyrics and system-wide media keys for the Music Player."""
from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QThread, Signal

from desktop_app.runtime import find_tool

BARS, ROWS, RATE = 48, 64, 20
_QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Spectrum(QThread):
    """ffmpeg draws the spectrum of the whole song as tiny grey frames."""
    ready = Signal(str, bytes)

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self.path, self._process, self._stopped = path, None, False

    def stop(self) -> None:
        """Quitting must not wait for a long analysis."""
        self._stopped = True
        if self._process is not None:
            self._process.kill()

    def run(self) -> None:
        graph = (f"showfreqs=s={BARS}x{ROWS}:mode=bar:fscale=log:ascale=log:rate={RATE},"
                 "format=gray")
        try:
            self._process = subprocess.Popen(
                [find_tool("ffmpeg") or "ffmpeg", "-v", "error", "-i", self.path, "-vn",
                 "-filter_complex", f"[0:a:0]{graph}", "-t", "1200", "-f", "rawvideo", "-"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=_QUIET)
            if self._stopped:
                self._process.kill()
            data = self._process.communicate(timeout=120)[0]
            if self._process.returncode == 0 and not self._stopped:
                self.ready.emit(self.path, data)
        except (OSError, subprocess.SubprocessError):
            if self._process is not None:
                self._process.kill()
            logging.warning("No visualizer for %s", self.path, exc_info=True)


class Lyrics(QThread):
    ready = Signal(str, list)

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self.path = path

    def run(self) -> None:
        try:
            self.ready.emit(self.path, load_lyrics(Path(self.path)))
        except OSError:
            logging.warning("No lyrics: %s", self.path, exc_info=True)


def levels(data: bytes, position: float) -> list[float]:
    size = BARS * ROWS
    start = int(position * RATE) * size
    frame = data[start:start + size]
    if len(frame) < size:
        return [0.0] * BARS
    return [sum(v > 16 for v in frame[x::BARS]) / ROWS for x in range(BARS)]


def parse_lyrics(text: str) -> list[tuple[float | None, str]]:
    """LRC lines in time order; plain text keeps its lines without times."""
    timed = []
    for line in text.splitlines():
        stamps = re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", line)
        words = re.sub(r"\[[^\]]*\]", "", line).strip()
        timed += [(int(m) * 60 + float(s), words) for m, s in stamps]
    return sorted(timed) if timed else [(None, line) for line in text.splitlines()]


def load_lyrics(path: Path) -> list[tuple[float | None, str]]:
    """A .lrc or .txt file beside the song, else the lyrics tag inside it."""
    for side in (path.with_suffix(".lrc"), path.with_suffix(".txt")):
        if side.is_file():
            return parse_lyrics(side.read_text(encoding="utf-8-sig", errors="replace"))
    try:
        out = subprocess.run([find_tool("ffprobe") or "ffprobe", "-v", "error", "-of", "json",
                              "-show_format", "-show_streams", str(path)], capture_output=True,
                             timeout=10, check=True, creationflags=_QUIET).stdout
        info = json.loads(out)
        for part in (info.get("format", {}), *info.get("streams", [])):
            for key, value in part.get("tags", {}).items():
                if key.lower().startswith(("lyrics", "unsyncedlyrics")):
                    return parse_lyrics(value)
    except (OSError, ValueError, subprocess.SubprocessError):
        logging.warning("No lyrics: %s", path, exc_info=True)
    return []


class MediaKeys(QAbstractNativeEventFilter):
    """Windows hotkeys, so the keys work while other programs are focused."""

    def __init__(self, actions: dict) -> None:  # virtual key code -> callable
        super().__init__()
        self.actions, self.registered = actions, []
        if sys.platform != "win32":
            return
        import ctypes
        for key in actions:  # fails quietly if another program owns the key
            if ctypes.windll.user32.RegisterHotKey(None, key, 0x4000, key):
                self.registered.append(key)
        QCoreApplication.instance().installNativeEventFilter(self)

    def nativeEventFilter(self, kind, message):  # noqa: N802
        if bytes(kind) == b"windows_generic_MSG":
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312 and msg.wParam in self.registered:
                self.actions[msg.wParam]()
                return True, 0
        return False, 0

    def close(self) -> None:
        if self.registered:
            import ctypes
            for key in self.registered:
                ctypes.windll.user32.UnregisterHotKey(None, key)
            self.registered = []
