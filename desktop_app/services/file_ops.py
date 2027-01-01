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
                stamp = f"v2|{path}|{os.stat(path).st_mtime_ns}".encode()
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


class Cancelled(Exception):
    pass


class Collect(QThread):
    """Recursive enumeration for "Play folder as playlist"."""
    progress = Signal(int, str)  # percent (-1 = unknown), message

    def __init__(self, folder: Path, extensions: set, parent=None) -> None:
        super().__init__(parent)
        self.folder, self.extensions = folder, extensions
        self.cancel, self.files = threading.Event(), []

    def run(self) -> None:
        for root, folders, names in os.walk(self.folder):
            if self.cancel.is_set():
                return
            folders.sort(key=str.lower)
            self.files += [os.path.join(root, n) for n in sorted(names, key=str.lower)
                           if os.path.splitext(n)[1].lower() in self.extensions]
            self.progress.emit(-1, f"Scanning… {len(self.files)} files found")


class Transfer(QThread):
    failed = Signal(str)
    progress = Signal(int, str)

    def __init__(self, sources: list, folder: Path, move: bool, parent=None) -> None:
        super().__init__(parent)
        self.sources, self.folder, self.move = sources, folder, move
        self.cancel = threading.Event()
        self._total = self._done = 0

    def run(self) -> None:
        errors = []
        self.progress.emit(-1, "Preparing…")
        try:
            for source in self.sources:
                self._total += self._size(Path(source))
            for source in map(Path, self.sources):
                self._check()
                try:
                    self._one(source)
                except (OSError, shutil.Error) as exc:
                    errors.append(f"{source.name}: {exc}")
        except Cancelled:
            pass
        if errors:
            self.failed.emit("\n".join(errors[:5]))

    def _check(self) -> None:
        if self.cancel.is_set():
            raise Cancelled

    def _size(self, path: Path) -> int:
        total = 0
        try:
            if path.is_file():
                return path.stat().st_size
            for root, _, names in os.walk(path):
                self._check()
                total += sum(os.path.getsize(os.path.join(root, n)) for n in names)
        except OSError:
            pass  # only the progress bar depends on this
        return total

    def _one(self, source: Path) -> None:
        if self.folder.resolve().is_relative_to(source.resolve()):
            raise OSError("a folder cannot go inside itself")
        if self.move and source.parent.resolve() == self.folder.resolve():
            return
        target = free_name(self.folder / source.name)
        if self.move:
            try:
                os.rename(source, target)  # instant on the same drive
                return
            except OSError:
                pass
        try:
            if source.is_dir():
                shutil.copytree(source, target, copy_function=self._copy_file)
            else:
                self._copy_file(source, target)
        except Cancelled:  # remove only the half-made copy; the source is untouched
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            else:
                target.unlink(missing_ok=True)
            raise
        if self.move:
            shutil.rmtree(source) if source.is_dir() else source.unlink()

    def _copy_file(self, source, target):
        name, shown = Path(source).name, -1
        with open(source, "rb") as read, open(target, "xb") as write:
            while block := read.read(1 << 20):
                self._check()
                write.write(block)
                self._done += len(block)
                percent = min(100, self._done * 100 // max(1, self._total))
                if percent != shown:
                    shown = percent
                    self.progress.emit(percent, f"{'Moving' if self.move else 'Copying'} {name}")
        shutil.copystat(source, target)
        return target
