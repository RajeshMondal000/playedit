"""Where bundled tools and writable data live, in development and in the EXE."""
from __future__ import annotations

import logging
import os
import shutil
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)


def bundle_root() -> Path:
    """Folder holding read-only application files (_internal when frozen)."""
    if FROZEN:
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[1]


def portable_dir() -> Path | None:
    """With a portable.txt beside the application, data is kept there too."""
    root = Path(sys.executable).parent if FROZEN else bundle_root()
    return root / "PlayEditData" if (root / "portable.txt").is_file() else None


def data_dir() -> Path:
    """Writable per-user folder, or the portable folder."""
    if portable := portable_dir():
        return portable
    base = os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share"
    return Path(base) / "PlayEdit"


def migrate_old_data() -> None:
    """Copy data saved under the app's previous name, once. The old folders are kept."""
    if portable_dir():
        return
    old = "Video Trimmer " + "& Compressor"
    for variable, source, target in (
            ("LOCALAPPDATA", "VideoTrimmer" + "Compressor", "PlayEdit"),
            ("APPDATA", f"{old}/{old}", "PlayEdit/PlayEdit")):
        base = os.environ.get(variable)
        if base and (Path(base) / source).is_dir() and not (Path(base) / target).exists():
            try:
                shutil.copytree(Path(base) / source, Path(base) / target)
            except OSError:  # start fresh rather than fail to open; the old folder is kept
                logging.exception("Could not copy old data from %s", Path(base) / source)


def find_tool(name: str) -> str | None:
    """Bundled ffmpeg/ffprobe first, then PATH, then C:\\ffmpeg."""
    exe = f"{name}.exe" if os.name == "nt" else name
    bundled = bundle_root() / "resources" / "ffmpeg" / "bin" / exe
    if bundled.is_file():
        return str(bundled)
    found = shutil.which(name)
    if found:
        return found
    fallback = Path("C:/ffmpeg/bin") / f"{name}.exe"
    return str(fallback) if fallback.is_file() else None
