"""Library scanning, duplicates, metadata and online subtitles (no Qt)."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path

from desktop_app.runtime import data_dir, find_tool

MEDIA = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".wmv", ".flv", ".ts",
         ".mp3", ".m4a", ".flac", ".wav", ".ogg", ".opus", ".aac"}
TAGS = ("title", "artist", "album", "date", "genre", "comment")
API = "https://api.opensubtitles.com/api/v1"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def scan(folder) -> list[Path]:
    return sorted(Path(root) / name for root, _, names in os.walk(folder)
                  for name in names if Path(name).suffix.lower() in MEDIA)


def find_duplicates(paths, cancel=None) -> list[list[Path]]:
    """Groups of files with identical contents (same size first, then SHA-256)."""
    sizes: dict = {}
    for path in {Path(p) for p in paths}:
        if path.is_file():
            sizes.setdefault(path.stat().st_size, []).append(path)
    groups = []
    for same in (g for g in sizes.values() if len(g) > 1):
        digests: dict = {}
        for path in same:
            digest = hashlib.sha256()
            try:
                with open(path, "rb") as stream:
                    while block := stream.read(1 << 20):
                        if cancel is not None and cancel.is_set():
                            return []
                        digest.update(block)
            except OSError:
                continue
            digests.setdefault(digest.digest(), []).append(path)
        groups += [sorted(g) for g in digests.values() if len(g) > 1]
    return groups


def read_tags(path) -> dict:
    out = subprocess.run([find_tool("ffprobe") or "ffprobe", "-v", "error", "-show_entries",
                          "format_tags", "-of", "json", str(path)], capture_output=True,
                         timeout=60, creationflags=NO_WINDOW).stdout
    data = json.loads(out.decode("utf-8", "replace") or "{}")
    found = {k.lower(): v for k, v in data.get("format", {}).get("tags", {}).items()}
    return {name: found.get(name, "") for name in TAGS}


def write_tags(path, tags: dict) -> None:
    """Rewrite the tags without re-encoding; the original is replaced only on success."""
    path = Path(path)
    temp = path.with_name(f"{path.stem}.tagging{path.suffix}")
    if temp.exists():
        raise ValueError(f"Remove {temp.name} first.")
    command = [find_tool("ffmpeg") or "ffmpeg", "-n", "-v", "error", "-i", str(path),
               "-map", "0", "-c", "copy", "-map_metadata", "0"]
    for name, value in tags.items():
        command += ["-metadata", f"{name}={value}"]
    try:
        done = subprocess.run([*command, str(temp)], capture_output=True, creationflags=NO_WINDOW)
        if done.returncode:
            raise ValueError(done.stderr.decode("utf-8", "replace")[-400:])
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def key_file() -> Path:
    return data_dir() / "opensubtitles.key"


def _request(url: str, key: str, body: dict | None = None) -> dict:
    request = urllib.request.Request(
        url, data=json.dumps(body).encode() if body else None,
        headers={"Api-Key": key, "User-Agent": "PlayEdit v1.0",
                 "Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def search_subtitles(query: str, language: str, key: str) -> list[tuple[str, int]]:
    """[(description, file id)] from OpenSubtitles."""
    params = urllib.parse.urlencode({"languages": language.lower(), "query": query.lower()})
    found = []
    for item in _request(f"{API}/subtitles?{params}", key).get("data", []):
        info = item.get("attributes", {})
        for file in info.get("files", [])[:1]:
            name = info.get("release") or file.get("file_name") or "Subtitle"
            found.append((f"{name}  ({info.get('language')}, "
                          f"{info.get('download_count', 0)} downloads)", file["file_id"]))
    return found


def download_subtitle(file_id: int, key: str, video, language: str) -> Path:
    """Save beside the video, never over an existing file."""
    link = _request(f"{API}/download", key, {"file_id": file_id, "sub_format": "srt"})["link"]
    if not link.startswith("https://"):
        raise ValueError("The download link is not secure.")
    with urllib.request.urlopen(link, timeout=30) as response:
        data = response.read(10_000_000)
    video, code = Path(video), "".join(c for c in language if c.isalnum() or c == "-")[:8]
    target, number = video.with_name(f"{video.stem}.{code}.srt"), 1
    while target.exists():
        number += 1
        target = video.with_name(f"{video.stem}.{code}.{number}.srt")
    target.write_bytes(data)
    return target
