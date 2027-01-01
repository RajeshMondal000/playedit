"""Application preferences in an INI file under the application-data directory."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings

DEFAULTS = {
    "mini_opacity": 75,  # click-through mini player, percent
    "volume": 70, "speed": "1.0", "hold_speed": "2.0", "subtitle_language": "", "audio_language": "",
    "subtitles_on": True, "resume": "ask", "repeat": "off", "theme": "dark", "accent": "green", "ambient": True, "playlist_visible": True,
    "recent_player": True, "recent_editor": True, "recent_music": True, "recent_image": True,
    "home_hidden_items": "{}",
    "image_quality": 92, "editor_proxies": False,
    "startup_page": "home", "music_artwork": True, "image_preview": 1400, "export_profile": "",
}
# action id -> (label, default key)
SHORTCUTS = {
    "play": ("Play / pause", "Space"), "back": ("Seek back", "Left"),
    "forward": ("Seek forward", "Right"), "volume_up": ("Volume up", "Up"),
    "volume_down": ("Volume down", "Down"), "mute": ("Mute", "M"),
    "fullscreen": ("Fullscreen", "F"), "exit_fullscreen": ("Exit fullscreen", "Escape"),
    "next": ("Next file", "N"), "previous": ("Previous file", "P"),
    "settings": ("Playback settings", "S"), "screenshot": ("Screenshot", "C"),
    "frame_next": ("Next frame", "."), "frame_previous": ("Previous frame", ","),
    "loop_a": ("Set loop A", "["), "loop_b": ("Set loop B", "]"),
    "loop_clear": ("Clear loop", "\\"), "subtitle_earlier": ("Subtitles earlier", "Z"),
    "subtitle_later": ("Subtitles later", "X"), "bookmark": ("Add bookmark", "B"),
    "favorite": ("Toggle favorite", "D"), "library": ("Open library", "L"),
}

# tool -> action id -> (label, default key; "|" separates alternatives)
TOOL_SHORTCUTS = {
    "image": {
        "brush": ("Brush", "B"), "erase": ("Eraser", "E"), "crop": ("Crop", "C"),
        "smaller": ("Smaller brush", "["), "larger": ("Larger brush", "]"),
        "right": ("Rotate right", "R"), "left": ("Rotate left", "Shift+R"),
        "flip_h": ("Flip horizontally", "H"), "flip_v": ("Flip vertically", "V"),
    },
    "editor": {
        "play": ("Play / pause", "Space"), "mark": ("Mark range", "A|M"),
        "delete": ("Delete range", "Delete"), "undo": ("Undo", "Ctrl+Z"),
        "redo": ("Redo", "Ctrl+Y|Ctrl+Shift+Z"), "back": ("Back 1 s", "Left"),
        "forward": ("Forward 1 s", "Right"), "back_far": ("Back 10 s", "Shift+Left"),
        "forward_far": ("Forward 10 s", "Shift+Right"), "frame_back": ("Previous frame", ","),
        "frame_next": ("Next frame", "."), "jump_back": ("Previous mark", "Up"),
        "jump_next": ("Next mark", "Down"), "zoom_in": ("Zoom in", "+|="),
        "zoom_out": ("Zoom out", "-"), "fit": ("Fit timeline", "0"),
        "frame": ("Save frame", "S"), "save": ("Quick save", "Ctrl+S"),
    },
}


class Preferences:
    def __init__(self, path: str | Path) -> None:
        self._store = QSettings(str(path), QSettings.Format.IniFormat)

    def get(self, key: str) -> Any:
        default = DEFAULTS[key]
        try:
            return self._store.value(key, default, type=type(default))
        except (TypeError, ValueError):
            return default

    def set(self, key: str, value) -> None:
        self._store.setValue(key, value)

    def shortcut(self, action: str) -> str:
        return str(self._store.value(f"shortcuts/{action}", SHORTCUTS[action][1]))

    def set_shortcuts(self, keys: dict[str, str]) -> None:
        used = [k.lower() for k in keys.values() if k]
        if len(used) != len(set(used)):
            raise ValueError("Two actions use the same key.")
        for action, key in keys.items():
            self._store.setValue(f"shortcuts/{action}", key)

    def reset_shortcuts(self) -> None:
        self._store.remove("shortcuts")

    def tool_key(self, tool: str, action: str) -> str:
        return str(self._store.value(f"keys_{tool}/{action}", TOOL_SHORTCUTS[tool][action][1]))

    def set_tool_key(self, tool: str, action: str, key: str) -> None:
        if key == TOOL_SHORTCUTS[tool][action][1]:
            self._store.remove(f"keys_{tool}/{action}")
        else:
            self._store.setValue(f"keys_{tool}/{action}", key)

    def blob(self, key: str):
        return self._store.value(key)

    def sync(self) -> None:
        self._store.sync()
