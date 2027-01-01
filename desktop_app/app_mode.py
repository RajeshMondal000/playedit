"""The four tools of PlayEdit; Home is the absence of a mode."""
from __future__ import annotations

from enum import Enum
from pathlib import Path

from desktop_app.playlist.service import AUDIO_EXT
from desktop_app.services.tracks import IMAGES


class AppMode(Enum):
    VIDEO_PLAYER = "video_player"
    MUSIC_PLAYER = "music_player"
    IMAGE_EDITOR = "image_editor"
    VIDEO_EDITOR = "video_editor"


def split_drop(paths) -> tuple[list, list]:
    """(pictures and image projects, everything else) among dropped or opened files."""
    pictures = [p for p in paths if Path(p).suffix.lower() in (*IMAGES, ".peimg")]
    return pictures, [p for p in paths if p not in pictures]


AUDIO_PATTERNS = " ".join(f"*{ext}" for ext in sorted(AUDIO_EXT))
IMAGE_PATTERNS = " ".join(f"*{ext}" for ext in IMAGES)
