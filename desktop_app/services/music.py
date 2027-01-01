"""Music tags and cover art through the bundled ffprobe/ffmpeg, read off the UI thread."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from desktop_app.playlist.service import AUDIO_EXT
from desktop_app.runtime import find_tool

_QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ScanError(Exception):
    """The file exists but holds no readable audio."""


def audio_files(paths, cancelled=lambda: False) -> list[Path]:
    """Audio files among ``paths``; folders are searched recursively."""
    found: dict[Path, None] = {}
    for path in map(Path, paths):
        walk = os.walk(path) if path.is_dir() else [(path.parent, [], [path.name])]
        for root, folders, names in walk:
            if cancelled():
                return list(found)
            folders.sort()
            for name in sorted(names):
                file = Path(root) / name
                if file.suffix.lower() in AUDIO_EXT and file.is_file():
                    found[file.resolve()] = None
    return list(found)


def _run(args, cancelled=lambda: False) -> bytes:
    """Run a bundled tool; it is killed on cancel or after 30 seconds."""
    deadline = time.monotonic() + 30
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=_QUIET) as process:
        try:
            while True:
                try:
                    out, err = process.communicate(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    if cancelled() or time.monotonic() > deadline:
                        raise
        finally:
            if process.poll() is None:
                process.kill()
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, args, out, err)
    return out


def _number(text) -> int:
    match = re.match(r"\s*(\d+)", str(text or ""))
    return int(match[1]) if match else 0


def read_track(path: Path, covers: Path, cancelled=lambda: False, artwork=True) -> dict:
    """Tags of one file. Missing tags get defaults; a damaged file raises ScanError.

    Without ffprobe nothing can be checked, so the defaults are used.
    """
    stat = path.stat()
    info: dict = {}
    try:
        info = json.loads(_run([find_tool("ffprobe") or "ffprobe", "-v", "error", "-of", "json",
                                "-show_format", "-show_streams", str(path)], cancelled))
    except FileNotFoundError:
        logging.warning("ffprobe is missing; tags not read: %s", path)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ScanError(str(path)) from exc
    streams = info.get("streams", [])
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    if info and not audio:
        raise ScanError(str(path))
    tags = {k.lower(): v for part in (audio, info.get("format", {}))  # Ogg tags sit on the stream
            for k, v in part.get("tags", {}).items()}
    artist = tags.get("artist") or "Unknown artist"
    album = tags.get("album") or "Unknown album"
    album_artist = tags.get("album_artist") or artist
    cover = ""
    if artwork and any(s.get("codec_type") == "video" for s in streams):
        key = hashlib.sha1(f"{path}|{stat.st_mtime_ns}|{stat.st_size}".encode()).hexdigest()
        target = covers / f"{key}.jpg"
        try:
            covers.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                _run([find_tool("ffmpeg") or "ffmpeg", "-v", "error", "-y", "-i", str(path),
                      "-an", "-frames:v", "1", "-vf", "scale=320:-2", str(target)], cancelled)
            cover = str(target)
        except (OSError, subprocess.SubprocessError):
            target.unlink(missing_ok=True)  # never keep a half-written cover
            logging.warning("No cover: %s", path, exc_info=True)
    if artwork and not cover:  # artwork kept beside the songs
        try:
            images = {f.name.lower(): f for f in path.parent.iterdir()}
            cover = next((str(images[n + e]) for n in ("cover", "folder", "front")
                          for e in (".jpg", ".jpeg", ".png") if n + e in images), "")
        except OSError:
            pass
    return {"path": path, "size": stat.st_size, "mtime": stat.st_mtime, "mtime_ns": stat.st_mtime_ns,
            "duration": float(info.get("format", {}).get("duration") or 0),
            "title": tags.get("title") or path.stem, "artist": artist, "album": album,
            "album_artist": album_artist, "genre": tags.get("genre") or "",
            "year": _number(tags.get("date") or tags.get("year")),
            "track_number": _number(tags.get("track")), "disc_number": _number(tags.get("disc")),
            "codec": audio.get("codec_name", ""), "cover_path": cover}


def write_tags(path: Path, tags: dict) -> None:
    """Rewrite tags without re-encoding; the original is replaced only on success."""
    temp = path.with_name(f"{path.stem}.tagging{path.suffix}")
    flag = "-metadata:s:a:0" if path.suffix.lower() in (".ogg", ".opus") else "-metadata"
    args = [find_tool("ffmpeg") or "ffmpeg", "-v", "error", "-y", "-i", str(path),
            "-map", "0", "-map_metadata", "0", "-c", "copy"]
    for key, value in tags.items():
        args += [flag, f"{key}={value}"]
    try:
        _run([*args, str(temp)])
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class Scanner(QThread):
    track = Signal(dict)  # saved by the receiver: SQLite stays on the UI thread
    progress = Signal(int, int)
    failed = Signal(int)  # unreadable files, reported once at the end

    def __init__(self, paths, covers: Path, known: dict, parent=None) -> None:
        super().__init__(parent)
        self._paths, self._covers, self._known = list(paths), covers, known
        self.artwork = True

    def run(self) -> None:
        files = audio_files(self._paths, self.isInterruptionRequested)
        failures = 0
        for index, path in enumerate(files, 1):
            if self.isInterruptionRequested():
                return
            try:
                stat = path.stat()
                if self._known.get(str(path)) != (stat.st_mtime_ns, stat.st_size):
                    track = read_track(path, self._covers, self.isInterruptionRequested,
                                       self.artwork)
                    if self.isInterruptionRequested():
                        return  # may lack its cover; read it again next time
                    self.track.emit(track)
            except (OSError, ScanError):
                if self.isInterruptionRequested():
                    return
                failures += 1
                logging.warning("Skipped %s", path, exc_info=True)
            self.progress.emit(index, len(files))
        self.failed.emit(failures)
