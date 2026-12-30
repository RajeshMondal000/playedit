"""Ten saved editor projects in one JSON file."""
from __future__ import annotations

import json
import os
from pathlib import Path

SLOTS = 10
EXTENSION = ".playedit"


def clean(project) -> dict | None:
    """Drop malformed fields so a hand-edited or damaged project cannot crash a load."""
    if not isinstance(project, dict) or not isinstance(project.get("clips"), list):
        return None

    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    clips = []
    for clip in project["clips"]:
        if not isinstance(clip, dict) or not isinstance(clip.get("path"), str):
            continue
        clip = dict(clip)
        markers, selected = clip.get("markers"), clip.get("selected")
        clip["markers"] = sorted(filter(number, markers)) if isinstance(markers, list) else []
        clip["selected"] = [bool(v) for v in selected] if isinstance(selected, list) else []
        if "speeds" in clip:  # older projects have none
            speeds = clip["speeds"]
            clip["speeds"] = [float(v) if number(v) and 0.25 <= v <= 4 else 1.0
                              for v in speeds] if isinstance(speeds, list) else []
        if "muted" in clip:
            muted = clip["muted"]
            clip["muted"] = [v if v is True or v == "fade" or (type(v) is int and 1 < v <= 400)
                             else False for v in muted] if isinstance(muted, list) else []
        if clip.get("mode") not in ("cut", "keep"):
            clip["mode"] = "cut"
        preset = clip.get("preset")
        if not (isinstance(preset, list) and len(preset) == 2 and type(preset[1]) is int
                and isinstance(preset[0], list) and len(preset[0]) == 6
                and all(type(i) is int and i >= 0 for i in preset[0])):
            clip["preset"] = None
        clips.append(clip)
    if not clips:
        return None
    result = {**project, "clips": clips}
    if not isinstance(result.get("thumb", ""), str):
        del result["thumb"]
    for key, valid in (("current", lambda v: type(v) is int and v >= 0), ("value", number),
                       ("stamp", number), ("settings", lambda v: isinstance(v, list))):
        if key in result and not valid(result[key]):
            del result[key]
    return result


def load_slots(path: Path) -> list[dict | None]:
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
        slots = [clean(s) for s in saved][:SLOTS]
    except FileNotFoundError:
        slots = []
    except (OSError, ValueError, TypeError):
        try:  # keep the damaged file for recovery
            os.replace(path, f"{path}.bak")
        except OSError:
            pass
        slots = []
    return slots + [None] * (SLOTS - len(slots))


def save_slot(path: Path, slot: int, project: dict | None) -> None:
    """Store (or with None, delete) one project without risking the others."""
    path = Path(path)
    slots = load_slots(path)
    slots[slot] = project
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(slots, indent=1), encoding="utf-8")
    os.replace(temporary, path)


def pick_slot(slots: list[dict | None], keep: int | None = None) -> int:
    """First empty slot, else the oldest auto-saved one, else the oldest of all."""
    for number, project in enumerate(slots):
        if project is None and number != keep:
            return number
    return min((n for n in range(len(slots)) if n != keep),
               key=lambda n: (not slots[n].get("auto"), slots[n].get("stamp", 0)))


def write_project(path: Path, project: dict) -> None:
    """A portable project file: sources are also stored relative to it."""
    path = Path(path)
    clips = []
    for clip in project["clips"]:
        try:
            relative = Path(os.path.relpath(clip["path"], path.parent)).as_posix()
        except ValueError:  # another Windows drive
            relative = None
        clips.append({**clip, "relative": relative})
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps({**project, "version": 1, "clips": clips}, indent=1),
                         encoding="utf-8")
    os.replace(temporary, path)


def read_project(path: Path) -> dict | None:
    path = Path(path)
    try:
        project = clean(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None
    for clip in project["clips"] if project else ():
        relative = clip.pop("relative", None)
        if isinstance(relative, str) and not Path(clip["path"]).is_file() \
                and (path.parent / relative).is_file():
            clip["path"] = os.path.normpath(path.parent / relative)
    return project
