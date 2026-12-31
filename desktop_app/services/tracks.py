"""Extra timeline tracks: video/image overlays (V2, V3) and audio (A2, A3).

An item is a plain dict, so it can be saved in a project as it is. "start" is the time on the
finished video; "in" and "length" pick the part of the source file.
"""
from __future__ import annotations

from pathlib import Path

VIDEO_TRACKS = ("V2", "V3")
AUDIO_TRACKS = ("A2", "A3")
IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
MIN_LENGTH = 0.1
# key: (default, lowest, highest)
NUMBERS = {
    "start": (0.0, 0.0, 86400.0), "in": (0.0, 0.0, 86400.0),
    "length": (5.0, MIN_LENGTH, 86400.0), "duration": (0.0, 0.0, 86400.0),
    "x": (100.0, 0.0, 100.0), "y": (0.0, 0.0, 100.0), "scale": (35.0, 5.0, 100.0),
    "opacity": (100.0, 0.0, 100.0), "volume": (100.0, 0.0, 400.0), "fade": (0.0, 0.0, 30.0),
}


def new_item(track: str, path, kind: str, start: float, duration: float,
             has_audio: bool) -> dict:
    item = {key: default for key, (default, _, _) in NUMBERS.items()}
    item.update(track=track, path=str(path), kind=kind, start=max(0.0, start),
                duration=duration, length=duration or 5.0, audio=has_audio, muted=False)
    return item


def clean(items) -> list[dict]:
    """Drop or repair anything a damaged project file could hold."""
    result = []
    for raw in items if isinstance(items, list) else ():
        if not isinstance(raw, dict) or not isinstance(raw.get("path"), str):
            continue
        kind = raw.get("kind")
        allowed = AUDIO_TRACKS if kind == "audio" else VIDEO_TRACKS
        if kind not in ("video", "image", "audio") or raw.get("track") not in allowed:
            continue
        item = {"track": raw["track"], "path": raw["path"], "kind": kind,
                "audio": bool(raw.get("audio")), "muted": bool(raw.get("muted"))}
        for key, (default, low, high) in NUMBERS.items():
            value = raw.get(key, default)
            valid = isinstance(value, (int, float)) and not isinstance(value, bool)
            item[key] = min(high, max(low, float(value))) if valid and value == value else default
        result.append(item)
    return result


def split(item: dict, time: float) -> list[dict]:
    """Cut an item at a time on the finished video; unchanged if the time is not inside it."""
    first = time - item["start"]
    if not MIN_LENGTH <= first <= item["length"] - MIN_LENGTH:
        return [item]
    return [{**item, "length": first},
            {**item, "start": time, "length": item["length"] - first,
             "in": item["in"] if item["kind"] == "image" else item["in"] + first}]


def visible(items, total: float) -> list[dict]:
    """The items that reach the finished video, cut to its end, lower tracks first."""
    result = []
    for item in sorted(clean(items), key=lambda i: (i["track"], i["start"])):
        length = min(item["length"], total - item["start"])
        if length < MIN_LENGTH:
            continue
        if not Path(item["path"]).is_file():
            raise ValueError(f"A file on track {item['track']} is missing:\n{item['path']}")
        result.append({**item, "length": length})
    return result


def has_sound(item: dict) -> bool:
    return item["kind"] != "image" and item["audio"] and not item["muted"] and item["volume"] > 0


def input_args(item: dict) -> list[str]:
    head = ["-loop", "1"] if item["kind"] == "image" else ["-ss", f"{item['in']:.3f}"]
    return [*head, "-t", f"{item['length']:.3f}", "-i", item["path"]]


def fades(item: dict) -> float:
    return min(item["fade"], item["length"] / 2)


def picture(item: dict, number: int, base: str, width: int, fps: float, deep: str) -> list[str]:
    """Filters that draw input `number` over [base]; the result is [t{number}]."""
    size = max(2, int(width * item["scale"] / 100) // 2 * 2)
    chain = [f"fps={fps:.3f}", f"scale={size}:-2", "setsar=1", "format=rgba",
             f"colorchannelmixer=aa={item['opacity'] / 100}"]
    ramp, start, length = fades(item), item["start"], item["length"]
    if ramp:
        chain += [f"fade=t=in:st=0:d={ramp:.3f}:alpha=1",
                  f"fade=t=out:st={length - ramp:.3f}:d={ramp:.3f}:alpha=1"]
    chain.append(f"setpts=PTS-STARTPTS+{start:.3f}/TB")
    return [f"[{number}:v:0]{','.join(chain)}[p{number}]",
            f"[{base}][p{number}]overlay=x='(W-w)*{item['x'] / 100}':y='(H-h)*{item['y'] / 100}':"
            f"eof_action=pass:enable='gte(t,{start:.3f})*lt(t,{start + length:.3f})'{deep}"
            f"[t{number}]"]


def sound(item: dict, number: int, layout: str, label: str) -> str:
    """The filter chain that places the sound of input `number` on the timeline as [label]."""
    chain = ["aresample=48000", f"aformat=channel_layouts={layout}",
             f"volume={item['volume'] / 100}"]
    ramp = fades(item)
    if ramp:
        chain += [f"afade=t=in:d={ramp:.3f}",
                  f"afade=t=out:st={item['length'] - ramp:.3f}:d={ramp:.3f}"]
    if item["start"]:
        chain.append(f"adelay={round(item['start'] * 1000)}:all=1")
    return f"[{number}:a:0]{','.join(chain)}[{label}]"
