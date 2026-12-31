"""Extra timeline tracks: video/image overlays (V2, V3) and audio (A2, A3).

An item is a plain dict, so it can be saved in a project as it is. "start" is the time on the
finished video, "length" the time it lasts there, "in" where it begins in the source file and
"speed" how fast that file plays. "keys" are keyframes: values at a time counted from the item's
start, blended between neighbours. Never change a keys list in place; replace it.
"""
from __future__ import annotations

from pathlib import Path

from desktop_app.services.effects import tempo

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
    "speed": (1.0, 0.0625, 16.0),
}
ANIMATED = ("x", "y", "scale", "opacity", "volume")
MAX_KEYS = 50


def new_item(track: str, path, kind: str, start: float, duration: float,
             has_audio: bool) -> dict:
    item = {key: default for key, (default, _, _) in NUMBERS.items()}
    item.update(track=track, path=str(path), kind=kind, start=max(0.0, start),
                duration=duration, length=duration or 5.0, audio=has_audio, muted=False,
                keys=[], ease=False)
    return item


def _number(value, default: float, low: float, high: float) -> float:
    valid = isinstance(value, (int, float)) and not isinstance(value, bool) and value == value
    return min(high, max(low, float(value))) if valid else default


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
                "audio": bool(raw.get("audio")), "muted": bool(raw.get("muted")),
                "ease": bool(raw.get("ease"))}
        for key, limits in NUMBERS.items():
            item[key] = _number(raw.get(key), *limits)
        keys = {}
        for key in raw.get("keys") if isinstance(raw.get("keys"), list) else ():
            if isinstance(key, dict):
                at = _number(key.get("t"), 0.0, -86400.0, 86400.0)
                keys[at] = {"t": at, **{n: _number(key.get(n), item[n], *NUMBERS[n][1:])
                                        for n in ANIMATED}}
        item["keys"] = [keys[at] for at in sorted(keys)][:MAX_KEYS]
        result.append(item)
    return result


def value_at(item: dict, name: str, time: float) -> float:
    """A property `time` seconds after the item's start."""
    keys = item["keys"]
    if not keys:
        return item[name]
    if time <= keys[0]["t"]:
        return keys[0][name]
    for a, b in zip(keys, keys[1:]):
        if time < b["t"]:
            p = (time - a["t"]) / (b["t"] - a["t"])
            if item["ease"]:
                p = p * p * (3 - 2 * p)
            return a[name] + (b[name] - a[name]) * p
    return keys[-1][name]


def animated(item: dict, name: str) -> bool:
    return len({key[name] for key in item["keys"]}) > 1


def constant(item: dict, name: str) -> float:
    return item["keys"][0][name] if item["keys"] else item[name]


def expression(item: dict, name: str, var: str) -> str:
    """value_at() written as an FFmpeg expression of the time `var`."""
    keys = item["keys"]
    out = f"{keys[-1][name]:g}"
    for a, b in reversed(list(zip(keys, keys[1:]))):
        p = f"(({var})-({a['t']:.3f}))/{max(0.001, b['t'] - a['t']):.3f}"
        if item["ease"]:
            p = f"({p})*({p})*(3-2*({p}))"
        out = f"if(lt({var},{b['t']:.3f}),{a[name]:g}+({b[name] - a[name]:g})*{p},{out})"
    return f"if(lt({var},{keys[0]['t']:.3f}),{keys[0][name]:g},{out})"


def set_key(item: dict, time: float, values: dict) -> list[dict]:
    """The item's keys with one added at `time`, replacing any within 0.05 s of it."""
    key = {"t": time, **{n: values.get(n, value_at(item, n, time)) for n in ANIMATED}}
    others = [k for k in item["keys"] if abs(k["t"] - time) > 0.05]
    return sorted([*others, key], key=lambda k: k["t"])[:MAX_KEYS]


def shift_keys(keys: list[dict], by: float) -> list[dict]:
    return [{**k, "t": k["t"] + by} for k in keys]


def retime(item: dict, speed: float) -> dict:
    """The same part of the source at another speed; keyframes move with the picture."""
    ratio = item["speed"] / speed
    return {**item, "speed": speed, "length": max(MIN_LENGTH, item["length"] * ratio),
            "keys": [{**k, "t": k["t"] * ratio} for k in item["keys"]]}


def split(item: dict, time: float) -> list[dict]:
    """Cut an item at a time on the finished video; unchanged if the time is not inside it."""
    first = time - item["start"]
    if not MIN_LENGTH <= first <= item["length"] - MIN_LENGTH:
        return [item]
    return [{**item, "length": first},
            {**item, "start": time, "length": item["length"] - first,
             "keys": shift_keys(item["keys"], -first),
             "in": item["in"] if item["kind"] == "image" else item["in"] + first * item["speed"]}]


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
    loudest = max((k["volume"] for k in item["keys"]), default=item["volume"])
    return item["kind"] != "image" and item["audio"] and not item["muted"] and loudest > 0


def input_args(item: dict) -> list[str]:
    if item["kind"] == "image":
        return ["-loop", "1", "-t", f"{item['length']:.3f}", "-i", item["path"]]
    return ["-ss", f"{item['in']:.3f}", "-t", f"{item['length'] * item['speed']:.3f}",
            "-i", item["path"]]


def fades(item: dict) -> float:
    return min(item["fade"], item["length"] / 2)


def picture(item: dict, number: int, base: str, width: int, fps: float, deep: str) -> list[str]:
    """Filters that draw input `number` over [base]; the result is [t{number}]."""
    def pixels(percent: float) -> int:
        return max(2, int(width * percent / 100) // 2 * 2)

    ramp, start, length = fades(item), item["start"], item["length"]
    speed = item["speed"] if item["kind"] == "video" else 1
    growing = animated(item, "scale")
    biggest = max(k["scale"] for k in item["keys"]) if growing else constant(item, "scale")
    chain = [f"setpts=(PTS-STARTPTS)/{speed:g}", f"fps={fps:.3f}",
             f"scale={pixels(biggest)}:-2", "setsar=1", "format=rgba"]
    if animated(item, "opacity"):  # per pixel, so only used when the opacity really changes
        chain.append("geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':"
                     f"a='alpha(X,Y)*({expression(item, 'opacity', 'T')})/100'")
    else:
        chain.append(f"colorchannelmixer=aa={constant(item, 'opacity') / 100}")
    if ramp:
        chain += [f"fade=t=in:st=0:d={ramp:.3f}:alpha=1",
                  f"fade=t=out:st={length - ramp:.3f}:d={ramp:.3f}:alpha=1"]
    if growing:
        chain.append(f"scale=w='max(2,2*trunc({width}*({expression(item, 'scale', 't')})/200))':"
                     "h=-2:eval=frame")
    chain.append(f"setpts=PTS+{start:.3f}/TB")
    since = f"(t-{start:.3f})"
    x, y = (f"({expression(item, n, since)})" if animated(item, n) else f"{constant(item, n):g}"
            for n in ("x", "y"))
    return [f"[{number}:v:0]{','.join(chain)}[p{number}]",
            f"[{base}][p{number}]overlay=x='(W-w)*{x}/100':y='(H-h)*{y}/100':"
            f"eof_action=pass:enable='gte(t,{start:.3f})*lt(t,{start + length:.3f})'{deep}"
            f"[t{number}]"]


def sound(item: dict, number: int, layout: str, label: str) -> str:
    """The filter chain that places the sound of input `number` on the timeline as [label]."""
    level = (f"volume='({expression(item, 'volume', 't')})/100':eval=frame"
             if animated(item, "volume") else f"volume={constant(item, 'volume') / 100}")
    chain = ["aresample=48000", f"aformat=channel_layouts={layout}",
             *tempo(item["speed"]), level]
    ramp = fades(item)
    if ramp:
        chain += [f"afade=t=in:d={ramp:.3f}",
                  f"afade=t=out:st={item['length'] - ramp:.3f}:d={ramp:.3f}"]
    if item["start"]:
        chain.append(f"adelay={round(item['start'] * 1000)}:all=1")
    return f"[{number}:a:0]{','.join(chain)}[{label}]"
