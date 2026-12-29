"""Videos recently opened in the editor (the player's come from the library)."""
import json
from pathlib import Path

from desktop_app.runtime import data_dir


def editor_recents() -> list[Path]:
    try:
        return [Path(p) for p in json.loads((data_dir() / "recent_editor.json").read_text("utf-8"))]
    except (OSError, ValueError, TypeError):
        return []


def add_editor_recent(path) -> None:
    items = [str(path), *(str(p) for p in editor_recents() if p != Path(path))][:20]
    try:
        data_dir().mkdir(parents=True, exist_ok=True)
        (data_dir() / "recent_editor.json").write_text(json.dumps(items), "utf-8")
    except OSError:
        pass  # a convenience only
