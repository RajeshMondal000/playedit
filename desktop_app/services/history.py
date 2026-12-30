"""Past playlists, one .m3u8 file per session."""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from desktop_app.services.media import URL, is_url

KEEP = 30


def _entries(path: Path) -> list[Path]:
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    return [URL(line.strip()) if is_url(line) else path.parent / line.strip()
            for line in lines if line.strip() and not line.startswith("#")]


class History:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def sessions(self) -> list[tuple[Path, str, list[Path]]]:
        """Newest first: (file, title, videos)."""
        found = []
        try:
            files = sorted(self.folder.glob("session-*.m3u8"))
            for number, file in reversed(list(enumerate(files, 1))):
                when = datetime.strptime(file.stem[8:23], "%Y%m%d-%H%M%S")
                found.append((file, f"{when:%d %b %Y, %H:%M}", _entries(file)))
        except (OSError, ValueError):
            logging.warning("Could not read history", exc_info=True)
        return found

    def add(self, playlist) -> None:
        """Store the playlist unless it is empty or the same as the newest session."""
        paths = [item.path for item in playlist.items]
        if not paths:
            return
        newest = self.sessions()[:1]
        if newest and newest[0][2] == paths:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            playlist.save(self.folder / f"session-{datetime.now():%Y%m%d-%H%M%S-%f}.m3u8")
            for old in sorted(self.folder.glob("session-*.m3u8"))[:-KEEP]:
                old.unlink()
        except OSError:
            logging.warning("Could not save history", exc_info=True)

    def clear(self) -> None:
        for file in self.folder.glob("session-*.m3u8"):
            file.unlink(missing_ok=True)
