"""Media sources: local files (Path) and network streams (URL). No Qt, no libmpv."""
from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlparse

SCHEMES = ("http", "https", "rtsp", "rtsps", "rtmp", "rtmps", "udp", "srt")
SUBTITLE_FOLDERS = ("sub", "subs", "subtitle", "subtitles")


def is_url(value) -> bool:
    scheme, separator, rest = str(value).strip().partition("://")
    return bool(separator and rest and scheme.lower() in SCHEMES)


class URL(str):
    """A stream address with the few Path-like members the player uses."""

    @property
    def _tail(self) -> PurePosixPath:
        return PurePosixPath(unquote(urlparse(self).path))

    @property
    def host(self) -> str:
        try:
            return urlparse(self).hostname or "stream"
        except ValueError:
            return "stream"

    @property
    def name(self) -> str:  # never contains a user name or password
        return f"{self._tail.name} ({self.host})" if self._tail.name else self.host

    @property
    def stem(self) -> str:  # safe to use in a file name
        return re.sub(r'[\\/:*?"<>|]+', "_", self._tail.stem or self.host)

    @property
    def suffix(self) -> str:
        return self._tail.suffix

    def is_file(self) -> bool:
        return True  # reachability is only known once the player opens it


def source(value):
    return URL(str(value).strip()) if is_url(value) else Path(value)


def nearby_subtitles(media: Path, formats, limit: int = 30) -> list[Path]:
    """Subtitle files beside a video and in its subtitle folders, best name match first."""
    try:
        folders = [media.parent, *(p for p in media.parent.iterdir()
                                   if p.is_dir() and p.name.lower() in SUBTITLE_FOLDERS)]
        found = [p for folder in folders for p in folder.iterdir()
                 if p.suffix.lower() in formats and p.is_file()]
    except OSError:
        return []
    stem = media.stem.casefold()
    return sorted(found, key=lambda p: (stem not in p.stem.casefold(), p.name.casefold()))[:limit]
