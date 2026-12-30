"""Recent editor videos, project files and exports (the player's come from the library)."""
import json
from pathlib import Path

from desktop_app.runtime import data_dir


def _read(name: str) -> list[Path]:
    try:
        return [Path(p) for p in json.loads((data_dir() / f"{name}.json").read_text("utf-8"))]
    except (OSError, ValueError, TypeError):
        return []


def _add(name: str, path) -> None:
    items = [str(path), *(str(p) for p in _read(name) if p != Path(path))][:20]
    try:
        data_dir().mkdir(parents=True, exist_ok=True)
        (data_dir() / f"{name}.json").write_text(json.dumps(items), "utf-8")
    except OSError:
        pass  # a convenience only


def editor_recents() -> list[Path]:
    return _read("recent_editor")


def add_editor_recent(path) -> None:
    _add("recent_editor", path)


def recent_projects() -> list[Path]:
    return _read("recent_projects")


def add_recent_project(path) -> None:
    _add("recent_projects", path)


def recent_exports() -> list[Path]:
    return _read("recent_exports")


def add_recent_export(path) -> None:
    _add("recent_exports", path)
