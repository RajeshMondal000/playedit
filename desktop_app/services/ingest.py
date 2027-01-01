"""Probe videos and make thumbnails off the UI thread.

Results arrive as soon as they are ready, each with its position in the order added.
"""
from __future__ import annotations

import io
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageStat
from PySide6.QtCore import QObject, QTimer, Signal

from desktop_app.runtime import find_tool
from desktop_app.services.export import probe, run_tool


def thumbnail_png(path: Path, cancel: threading.Event | None = None) -> bytes:
    """A frame with something to see, as PNG bytes; empty if none can be made.

    Intros are often black, so several moments are tried. A time past the end gives
    nothing and is skipped. If every frame is dark or flat, the best one is used.
    """
    best, best_score = b"", -1.0
    for second in (10, 45, 120, 3, 1, 0):
        if cancel is not None and cancel.is_set():
            return b""
        try:
            data = run_tool(
                [find_tool("ffmpeg"), "-v", "error", "-ss", str(second), "-i", str(path),
                 "-frames:v", "1", "-vf", "scale=336:-2", "-f", "image2pipe", "-c:v", "png", "-"],
                10, cancel)
            if not data:
                continue
            with Image.open(io.BytesIO(data)) as picture:
                seen = ImageStat.Stat(picture.convert("L"))
        except (OSError, TypeError, subprocess.SubprocessError):
            continue
        brightness, detail = seen.mean[0], seen.stddev[0]
        if brightness >= 35 and detail >= 20:
            return data
        if brightness + 2 * detail > best_score:
            best, best_score = data, brightness + 2 * detail
    return best


CACHE_SIZE = 100


class MediaIngestion(QObject):
    loaded = Signal(object, object, bytes, int)  # path, MediaInfo, thumbnail, order
    failed = Signal(object, str)
    progress = Signal(int, int)             # done, total
    idle = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pool = ThreadPoolExecutor(max_workers=3)
        self._queue: list = []  # (order, path, future)
        self._order = 0
        self._stop = threading.Event()
        self._cache: dict = {}
        self._done = self._total = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._collect)

    @property
    def busy(self) -> bool:
        return bool(self._queue)

    def pending(self) -> list[Path]:
        return [path for _, path, _ in self._queue]

    def pending_items(self) -> list[tuple[int, Path]]:
        return [(order, path) for order, path, _ in self._queue]

    def _read(self, path: Path, stop: threading.Event):
        stat = path.stat()
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        found = self._cache.get(key)
        if found is None:
            found = probe(path, stop), thumbnail_png(path, stop)
            self._cache[key] = found
            for old in list(self._cache)[:-CACHE_SIZE]:  # oldest first
                self._cache.pop(old, None)
        return found

    def add(self, paths) -> None:
        for path in paths:
            self._order += 1
            self._queue.append((self._order, path, self._pool.submit(self._read, path, self._stop)))
            self._total += 1
        if self._queue:
            self.progress.emit(self._done, self._total)
            self._timer.start(40)
        else:
            self.idle.emit()

    def _collect(self) -> None:
        self._timer.stop()  # a slot may open a dialog, which runs the event loop
        while (ready := next((n for n, item in enumerate(self._queue) if item[2].done()), None)) is not None:
            order, path, future = self._queue.pop(ready)
            self._done += 1
            try:
                info, image = future.result()
            except Exception as exc:
                self.failed.emit(path, str(exc))
            else:
                self.loaded.emit(path, info, image, order)
            self.progress.emit(self._done, self._total)
        if self._queue:
            self._timer.start(40)
        elif self._total:
            self._done = self._total = 0
            self.idle.emit()

    def cancel(self) -> None:
        self._timer.stop()
        self._stop.set()  # kills FFmpeg/FFprobe already running
        self._stop = threading.Event()
        for _, _, future in self._queue:
            future.cancel()
        self._queue.clear()
        self._done = self._total = 0

    def shutdown(self) -> None:
        self.cancel()
        self._pool.shutdown(wait=False, cancel_futures=True)
