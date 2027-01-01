"""File work for the folder view, off the UI thread: thumbnails, copy and move."""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import threading
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from desktop_app.services.ingest import thumbnail_png


class Thumbnails(QThread):
    ready = Signal(str, bytes)

    def __init__(self, paths: list, cache: Path, parent=None) -> None:
        super().__init__(parent)
        self.paths, self.cache, self.cancel = paths, cache, threading.Event()

    def run(self) -> None:
        for path in self.paths:
            if self.cancel.is_set():
                return
            try:
                stamp = f"{path}|{os.stat(path).st_mtime_ns}".encode()
                saved = self.cache / f"{hashlib.sha1(stamp).hexdigest()}.png"
                if saved.is_file():
                    data = saved.read_bytes()
                else:
                    data = thumbnail_png(Path(path), self.cancel)
                    if data:
                        self.cache.mkdir(parents=True, exist_ok=True)
                        saved.write_bytes(data)
                if data:
                    self.ready.emit(path, data)
            except OSError:
                logging.warning("No thumbnail: %s", path, exc_info=True)


def free_name(target: Path) -> Path:
    """``target``, or "name (2)" and so on, so nothing is ever overwritten."""
    number, found = 2, target
    while found.exists():
        found = target.with_name(f"{target.stem} ({number}){target.suffix}")
        number += 1
    return found


class Transfer(QThread):
    failed = Signal(str)

    def __init__(self, sources: list, folder: Path, move: bool, parent=None) -> None:
        super().__init__(parent)
        self.sources, self.folder, self.move = sources, folder, move

    def run(self) -> None:
        errors = []
        for source in map(Path, self.sources):
            try:
                if self.folder.resolve().is_relative_to(source.resolve()):
                    raise OSError("a folder cannot go inside itself")
                if self.move and source.parent.resolve() == self.folder.resolve():
                    continue
                target = free_name(self.folder / source.name)
                if self.move:
                    shutil.move(source, target)
                elif source.is_dir():
                    shutil.copytree(source, target)
                else:
                    shutil.copy2(source, target)
            except (OSError, shutil.Error) as exc:
                errors.append(f"{source.name}: {exc}")
        if errors:
            self.failed.emit("\n".join(errors[:5]))
