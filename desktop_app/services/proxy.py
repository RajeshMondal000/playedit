"""Lightweight editing copies of large videos. Exports always use the originals."""
from __future__ import annotations

import hashlib
from pathlib import Path

from desktop_app.runtime import data_dir, find_tool
from desktop_app.services.effects import HDR_TRANSFERS


def proxy_path(source) -> Path:
    stat = Path(source).stat()
    key = f"{Path(source).resolve()}|{stat.st_size}|{stat.st_mtime_ns}"
    return data_dir() / "proxies" / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.mkv"


def proxy_command(info, target: Path) -> list[str]:
    hdr = bool(info.color) and info.color[0] in HDR_TRANSFERS
    return [find_tool("ffmpeg") or "ffmpeg", "-y", "-v", "error", "-i", info.path,
            "-map", "0:v:0", "-map", "0:a?", "-vf", "scale=-2:'min(540,ih)'",
            "-pix_fmt", "yuv420p10le" if hdr else "yuv420p", "-c:v", "libx264",
            "-preset", "veryfast", "-crf", "28", "-g", "30", "-c:a", "aac", "-b:a", "128k",
            str(target)]
