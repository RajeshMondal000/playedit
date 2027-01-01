"""Subtitle loading, delay, appearance and per-file track memory."""
from __future__ import annotations

from pathlib import Path

from desktop_app.services.media import source
from desktop_app.services.base import Service

FORMATS = {".srt", ".ass", ".ssa", ".vtt", ".sup", ".idx"}


class SubtitleService(Service):
    DEFAULTS = {
        "sub-font": "sans-serif", "sub-font-size": 55, "sub-color": "#FFFFFFFF",
        "sub-border-color": "#FF000000", "sub-border-size": 3.0,
        "sub-shadow-offset": 0.0, "sub-shadow-color": "#80000000",
        "sub-back-color": "#00000000", "sub-pos": 100, "sub-margin-x": 25,
        "sub-margin-y": 22, "sub-align-y": "bottom", "sub-scale": 1.0,
        "sub-ass-override": "scale",  # "force" also restyles ASS/SSA
    }

    def __init__(self, saved=None) -> None:
        super().__init__(saved)
        self.delay = 0.0
        self.off = False  # "subtitles off" lasts for the session
        self._memory: dict[Path, dict] = {}

    def apply(self) -> None:
        for name, value in self.state.items():
            self._set(name, value)
        # Newer mpv only draws sub-back-color with a box border style.
        opaque = not self.state["sub-back-color"].startswith("#00")
        self._set("sub-border-style", "background-box" if opaque else "outline-and-shadow")

    def set(self, name: str, value) -> None:
        if name in self.state:
            self.state[name] = value
            self.apply()

    def reset(self) -> None:
        self.state = dict(self.DEFAULTS)
        self.apply()

    def shift(self, seconds: float) -> None:
        self.set_delay(self.delay + seconds)

    def set_delay(self, seconds: float) -> None:
        self.delay = round(seconds, 1)
        self._set("sub-delay", self.delay)

    def memory(self, media: Path) -> dict:
        return self._memory.setdefault(
            media, {"sub": [], "audio": [], "sid": None, "aid": None, "delay": 0.0, "adelay": 0.0})

    def dump(self, limit: int = 500) -> dict:
        """Choices worth keeping between sessions, newest last."""
        used = [(str(media), {**e, "sub": [str(p) for p in e["sub"]],
                              "audio": [str(p) for p in e["audio"]]})
                for media, e in self._memory.items()
                if e["sub"] or e["audio"] or e["delay"] or e["adelay"]
                or e["sid"] is not None or e["aid"] is not None]
        return dict(used[-limit:])

    def load(self, data: dict) -> None:
        def track(value):
            return value if type(value) is int or value in ("no", "auto") else None

        for media, saved in data.items():
            if not isinstance(saved, dict):
                continue
            entry = self.memory(source(media))
            for kind in ("sub", "audio"):
                if isinstance(saved.get(kind), list):
                    entry[kind] = [Path(p) for p in saved[kind] if isinstance(p, str)]
            entry["sid"], entry["aid"] = track(saved.get("sid")), track(saved.get("aid"))
            if isinstance(saved.get("delay"), (int, float)):
                entry["delay"] = float(saved["delay"])
            if isinstance(saved.get("adelay"), (int, float)):
                entry["adelay"] = float(saved["adelay"])

    def add_file(self, media: Path, path: str | Path, kind: str = "sub") -> None:
        """Load an external subtitle (or audio) file and remember it."""
        path = Path(path).expanduser().resolve()
        label = "Subtitle" if kind == "sub" else "Audio"
        if not path.is_file():
            raise ValueError(f"{label} file does not exist: {path}")
        if kind == "sub" and path.suffix.lower() not in FORMATS:
            raise ValueError(f"Unsupported subtitle format: {path.name}")
        try:
            loaded = next((t["id"] for t in self.backend.get_property("track-list") or []
                           if t.get("external-filename")
                           and Path(t["external-filename"]).resolve() == path), None)
            if loaded is None:
                self.backend.command(f"{kind}-add", str(path), "select")
            else:  # already picked up automatically
                self._set("sid" if kind == "sub" else "aid", loaded)
        except Exception as exc:
            raise ValueError(f"{label} file is invalid or unsupported: {path.name}") from exc
        if path not in self.memory(media)[kind]:
            self.memory(media)[kind].append(path)

    def remove_track(self, media: Path, track: dict) -> None:
        kind = "sub" if track.get("type") == "sub" else "audio"
        self.backend.command(f"{kind}-remove", track["id"])
        removed = Path(track.get("external-filename") or "").resolve()
        entry = self.memory(media)
        entry[kind] = [p for p in entry[kind] if p != removed]
        entry["sid" if kind == "sub" else "aid"] = None

    def select(self, media: Path, key: str, track_id) -> bool:
        """False when libmpv refused the track; the choice is then not remembered."""
        if not self._set(key, track_id) and self.backend is not None:
            return False
        if key == "sid":
            self.off = track_id == "no"
            if self.off:
                return True
        self.memory(media)[key] = track_id
        return True

    def prepare(self, media: Path) -> None:
        """Before opening: stop the previous file's track choice carrying over."""
        self._set("sid", "no" if self.off else "auto")
        self._set("aid", "auto")
        if media in self._memory:
            self._memory[media] = self._memory.pop(media)  # most recently used last
        self.set_delay(self.memory(media)["delay"])

    def remember_delay(self, media: Path) -> None:
        self.memory(media)["delay"] = self.delay

    def restore(self, media: Path) -> list[str]:
        """After loading: re-add external files and reselect tracks."""
        entry, errors = self.memory(media), []
        for kind in ("sub", "audio"):
            for path in list(entry[kind]):
                try:
                    self.add_file(media, path, kind)
                except ValueError as exc:
                    entry[kind].remove(path)
                    errors.append(str(exc))
        if entry["aid"] is not None:
            self._set("aid", entry["aid"])
        if self.off:
            self._set("sid", "no")
        elif entry["sid"] is not None:
            self._set("sid", entry["sid"])
        return errors
