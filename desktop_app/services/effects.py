"""Export edits (effects, crop, audio, subtitles, overlays) as FFmpeg filters. No Qt."""
from __future__ import annotations

import math
import re
import subprocess
from functools import lru_cache

from desktop_app.runtime import find_tool

DEFAULTS = {
    "speed": 1.0, "encoder": "",
    "brightness": 0, "contrast": 100, "saturation": 100, "gamma": 100, "blur": 0, "sharpen": 0,
    "grayscale": False, "vignette": False,
    "rotate": 0, "flip_h": False, "flip_v": False,
    "crop_left": 0, "crop_top": 0, "crop_right": 0, "crop_bottom": 0,
    "aspect": "", "size": "", "out_w": 0, "out_h": 0, "fit": "pad",
    "volume": 100, "mute": False, "normalize": False, "fade_in": 0.0, "fade_out": 0.0,
    "audio_file": "",
    "subs": "", "sub_track": 0, "sub_file": "",
    "text": "", "text_pos": "bottom", "text_size": 7, "text_from": 0.0, "text_to": 0.0,
    "image": "", "image_pos": "top_right", "image_width": 15, "image_opacity": 100,
    "cover": False, "cover_at": 0.0,
    "temperature": 0, "tint": 0, "exposure": 0, "shadows": 0, "highlights": 0, "curve": "",
    "reverse": False, "stabilize": False, "transition": "", "transition_s": 1.0, "transitions": [], "lut_file": "", "wheels": [],
    "pip_file": "", "pip_pos": "bottom_right", "pip_width": 30,
    "key_color": "", "key_strength": 30, "key_bg": "",
    "music": "", "music_volume": 40, "duck": True,
    "audio_delay": 0.0, "filters": [], "sub_size": 0, "sub_color": "", "sub_margin": 0,
}
# Picture filters that can be reordered or switched off, in their default order.
FILTERS = {"color": "Brightness and contrast", "blur": "Blur",
           "sharpen": "Sharpen", "balance": "Temperature / tint", "exposure": "Exposure",
           "tone": "Shadows / highlights", "wheels": "Color wheels", "curve": "Curve", "lut": "LUT file",
           "grayscale": "Grayscale",
           "vignette": "Vignette"}


def filter_order(saved) -> list[list]:
    """Every filter once, as [name, enabled], in the saved order."""
    found: dict = {}
    for entry in saved if isinstance(saved, list) else ():
        if (isinstance(entry, (list, tuple)) and len(entry) == 2
                and isinstance(entry[0], str) and entry[0] in FILTERS):
            found.setdefault(entry[0], bool(entry[1]))
    for name in FILTERS:
        found.setdefault(name, True)
    return [[name, on] for name, on in found.items()]
POSITIONS = {
    "top_left": ("W*0.03", "H*0.03"), "top": ("(W-w)/2", "H*0.04"),
    "top_right": ("W-w-W*0.03", "H*0.03"), "center": ("(W-w)/2", "(H-h)/2"),
    "bottom_left": ("W*0.03", "H-h-H*0.03"), "bottom": ("(W-w)/2", "H-h-H*0.06"),
    "bottom_right": ("W-w-W*0.03", "H-h-H*0.03"),
}
HARDWARE = ("h264_nvenc", "hevc_nvenc", "h264_qsv", "hevc_qsv", "h264_amf", "hevc_amf")
TEN_BIT_HARDWARE = ("hevc_nvenc", "hevc_qsv", "hevc_amf")


def clean_edits(data) -> dict:
    """Defaults, overridden by the values of the right type in ``data``."""
    result = dict(DEFAULTS)
    for key, value in (data.items() if isinstance(data, dict) else ()):
        default = DEFAULTS.get(key)
        if default is None:
            continue
        if isinstance(default, float) and type(value) is int:
            value = float(value)
        if type(value) is type(default):
            result[key] = value
    if not 0.25 <= result["speed"] <= 4:
        result["speed"] = 1.0
    if not -30 <= result["audio_delay"] <= 30:
        result["audio_delay"] = 0.0
    if not re.fullmatch(r"&H[0-9A-F]{8}", result["sub_color"]):
        result["sub_color"] = ""
    cuts = [c if isinstance(c, str) and re.fullmatch(r"[a-z]*", c) else ""
            for c in result["transitions"]]
    while cuts and not cuts[-1]:
        cuts.pop()
    result["transitions"] = cuts
    for key, pattern in (("aspect", r"[1-9]\d{0,2}:[1-9]\d{0,2}"),
                         ("size", r"[1-9]\d{1,3}x[1-9]\d{1,3}")):
        if not re.fullmatch(pattern, result[key]):
            result[key] = ""
    wheels = result["wheels"]
    if not (len(wheels) == 6 and any(wheels) and all(
            isinstance(v, (int, float)) and -1 <= v <= 1 for v in wheels)):
        result["wheels"] = []
    order = filter_order(result["filters"])
    result["filters"] = [] if order == filter_order([]) else order
    return result


def changed(edits: dict) -> list[str]:
    return [k for k, v in clean_edits(edits).items() if v != DEFAULTS[k]]


def escape(path) -> str:
    """A file name as a filter option inside -filter_complex (two escaping levels)."""
    text = re.sub(r"([\\':])", r"\\\1", str(path).replace("\\", "/"))
    return re.sub(r"([\\'\[\],;])", r"\\\1", text)


def geometry(e: dict, width: int, height: int, chosen_height: int) -> tuple[int, int]:
    w, h = (height, width) if e["rotate"] in (90, 270) else (width, height)
    w *= max(0.1, 1 - (e["crop_left"] + e["crop_right"]) / 100)
    h *= max(0.1, 1 - (e["crop_top"] + e["crop_bottom"]) / 100)
    if e["aspect"]:
        across, down = map(int, e["aspect"].split(":"))
        w, h = (h * across / down, h) if w / h > across / down else (w, w * down / across)
    if e["out_w"] or e["out_h"]:  # a missing side keeps the picture's shape
        w, h = e["out_w"] or e["out_h"] * w / h, e["out_h"] or e["out_w"] * h / w
    elif e["size"]:
        w, h = map(int, e["size"].split("x"))
    else:
        tall = chosen_height or int(h)
        tall -= tall % 2
        w, h = w * tall / h, tall
    return max(16, round(w / 2) * 2), max(16, int(h) // 2 * 2)


def shape(e: dict) -> list[str]:
    """Rotate, flip and crop: applied to each source before it is resized."""
    out = {90: ["transpose=1"], 180: ["hflip", "vflip"], 270: ["transpose=2"]}.get(e["rotate"], [])
    out += ["hflip"] * e["flip_h"] + ["vflip"] * e["flip_v"]
    left, top, right, bottom = (e[f"crop_{s}"] / 100 for s in ("left", "top", "right", "bottom"))
    if left or top or right or bottom:
        out.append(f"crop=iw*{max(0.1, 1 - left - right):.3f}:ih*{max(0.1, 1 - top - bottom):.3f}"
                   f":iw*{left:.3f}:ih*{top:.3f}")
    if e["aspect"]:
        ratio = e["aspect"].replace(":", "/")
        out.append(f"crop='min(iw,ih*{ratio})':'min(ih,iw/({ratio}))'")
    return out


def resize(e: dict, w: int, h: int) -> str:
    if e["fit"] == "fill":
        return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    return f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"


def picture(e: dict, fps: float) -> list[str]:
    steps: dict[str, str] = {}
    if any(e[k] != DEFAULTS[k] for k in ("brightness", "contrast", "saturation", "gamma")):
        steps["color"] = (f"eq=brightness={e['brightness'] / 200}:contrast={e['contrast'] / 100}:"
                          f"saturation={e['saturation'] / 100}:gamma={max(0.1, e['gamma'] / 100)}")
    if e["blur"]:
        steps["blur"] = f"gblur=sigma={e['blur']}"
    if e["sharpen"]:
        steps["sharpen"] = f"unsharp=5:5:{e['sharpen'] / 50}"
    warm, tint = e["temperature"] / 250, e["tint"] / 250
    if warm or tint:
        steps["balance"] = f"colorbalance=rm={warm}:gm={-tint}:bm={-warm}"
    if e["exposure"]:
        steps["exposure"] = f"exposure=exposure={e['exposure'] / 50}"
    if e["shadows"] or e["highlights"]:
        steps["tone"] = (f"curves=all='0/0 0.25/{0.25 + e['shadows'] / 800:.3f}"
                         f" 0.75/{0.75 + e['highlights'] / 800:.3f} 1/1'")
    if e["wheels"]:
        parts = []
        for n, band in enumerate("smh"):
            x, y = e["wheels"][2 * n:2 * n + 2]
            amount, angle = min(1.0, math.hypot(x, y)) / 2, math.atan2(y, x)
            parts += [f"{c}{band}={amount * math.cos(angle - i * math.tau / 3):.3f}"
                      for i, c in enumerate("rgb")]
        steps["wheels"] = "colorbalance=" + ":".join(parts)
    if e["curve"]:
        steps["curve"] = f"curves=preset={e['curve']}"
    if e["lut_file"]:
        steps["lut"] = f"lut3d=file={escape(e['lut_file'])}"
    if e["grayscale"]:
        steps["grayscale"] = "hue=s=0"
    if e["vignette"]:
        steps["vignette"] = "vignette"
    out = [f"setpts=PTS/{e['speed']}", f"fps={fps:.3f}"] if e["speed"] != 1 else []
    return out + [steps[name] for name, on in filter_order(e.get("filters")) if on and name in steps]


def subtitle_style(e: dict) -> str:
    """The force_style option of the subtitles filter ("" = leave the file's style)."""
    style = []
    if e["sub_size"]:
        style.append(f"FontSize={e['sub_size']}")
    if e["sub_color"]:
        style.append(f"PrimaryColour={e['sub_color']}")
    if e["sub_margin"]:  # SRT text is laid out on a 288 unit tall canvas
        style.append(f"MarginV={round(e['sub_margin'] * 2.88)}")
    return f":force_style='{','.join(style)}'" if style else ""


def preview_filters(edits: dict, width: int, height: int, fps: float) -> str:
    """The edits that change the picture, as one filter chain for the player ("" = none).

    Speed is left out: the player changes it itself.
    """
    e = {**clean_edits(edits), "speed": 1.0}
    chain = shape(e)
    if e["size"] or e["out_w"] or e["out_h"]:
        chain.append(resize(e, *geometry(e, width, height, 0)))
    return ",".join(chain + picture(e, fps))


@lru_cache(maxsize=16)
def pixel_formats(encoder: str) -> tuple[str, ...]:
    """What this FFmpeg build lets the encoder write; () when it cannot be told."""
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        return ()
    try:
        found = subprocess.run([ffmpeg, "-hide_banner", "-h", f"encoder={encoder}"],
                               capture_output=True, text=True, stdin=subprocess.DEVNULL,
                               timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return ()
    line = re.search(r"Supported pixel formats:(.*)", found.stdout)
    return tuple(line.group(1).split()) if line else ()


HDR_TRANSFERS = ("smpte2084", "arib-std-b67")  # PQ and HLG


def tonemap(transfer: str, primaries: str = "", matrix: str = "",
            pixel: str = "yuv420p") -> list[str]:
    """HDR to SDR BT.709. Missing tags are taken to be BT.2020, as HDR video is."""
    return [f"zscale=tin={transfer}:pin={primaries or 'bt2020'}:min={matrix or 'bt2020nc'}"
            ":t=linear:npl=100", "format=gbrpf32le", "zscale=p=bt709", "tonemap=hable:desat=0",
            "zscale=t=bt709:m=bt709:r=tv", f"format={pixel}"]


@lru_cache(maxsize=1)
def can_tonemap() -> bool:
    """zscale is only there when FFmpeg was built with libzimg."""
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        return False
    try:
        found = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True,
                               text=True, stdin=subprocess.DEVNULL, timeout=20,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return " zscale " in found.stdout


def tempo(speed: float) -> list[str]:
    """atempo filters for any speed (one filter cannot go below 0.5)."""
    out = []
    while speed < 0.5:
        out.append("atempo=0.5")
        speed /= 0.5
    return out + ([f"atempo={speed}"] if speed != 1 else [])


def chroma(e: dict) -> str:
    colour = "0x0000FF" if e["key_color"] == "blue" else "0x00FF00"
    return f"chromakey={colour}:{max(1, e['key_strength']) / 200}:0.05"


def sound(e: dict, seconds: float, speed: float | None = None) -> list[str]:
    speed = e["speed"] if speed is None else speed
    out = tempo(speed)
    delay = e["audio_delay"]
    if delay > 0:
        out.append(f"adelay={round(delay * 1000)}:all=1")
    elif delay < 0:
        out += [f"atrim=start={-delay:.3f}", "asetpts=PTS-STARTPTS"]
    if delay:  # keep the sound exactly as long as the picture
        out += ["apad", f"atrim=duration={seconds:.3f}"]
    if e["volume"] != 100:
        out.append(f"volume={e['volume'] / 100}")
    if e["normalize"]:
        out += ["loudnorm", "aresample=48000"]
    if e["fade_in"]:
        out.append(f"afade=t=in:d={e['fade_in']}")
    if e["fade_out"]:
        out.append(f"afade=t=out:st={max(0, seconds - e['fade_out']):.3f}:d={e['fade_out']}")
    return out


def quality_args(encoder: str, value: int) -> list[str]:
    if encoder.endswith("nvenc"):
        return ["-rc", "vbr", "-cq", str(value), "-b:v", "0"]
    if encoder.endswith("qsv"):
        return ["-global_quality", str(value)]
    return ["-rc", "cqp", "-qp_i", str(value), "-qp_p", str(value)]


@lru_cache(maxsize=2)
def hardware_encoders(ten_bit: bool = False) -> tuple[str, ...]:
    """Encoders that really work here: each one encodes a few blank frames."""
    ffmpeg = find_tool("ffmpeg")

    def works(name):
        try:
            return subprocess.run(
                [ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=s=256x256:d=0.2", "-c:v", name,
                 "-pix_fmt", "p010le" if ten_bit else "yuv420p",
                 *(["-profile:v", "main10"] if ten_bit else []), "-f", "null", "-"], stdin=subprocess.DEVNULL,
                capture_output=True, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    return tuple(n for n in (TEN_BIT_HARDWARE if ten_bit else HARDWARE) if ffmpeg and works(n))
