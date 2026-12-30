"""FFmpeg processing for the native editor (no Qt, no web server)."""
from __future__ import annotations

import json
import math
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from desktop_app.runtime import find_tool

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class MediaInfo:
    path: str
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    audio_kbps: int = 128
    details: tuple = ()      # (section, ((label, value), ...))
    codecs: tuple = ()       # (video, audio): Copy mode cannot mix these
    channels: tuple = ()     # channel count of each audio stream


class Cancelled(RuntimeError):
    pass


def run_tool(args: list, timeout: float, cancel: threading.Event | None = None) -> bytes:
    """Run a helper and return stdout; the process is killed on cancel or timeout."""
    if cancel is not None and cancel.is_set():
        raise Cancelled("Cancelled")
    process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                return process.communicate(timeout=0.1)[0]
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    raise Cancelled("Cancelled") from None
                if time.monotonic() > deadline:
                    raise
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


def describe(data: dict) -> tuple:
    """Readable facts from ffprobe output; unknown values are left out."""
    def rows(*pairs):
        return tuple((k, str(v)) for k, v in pairs if v not in (None, "", "unknown", "N/A", "0/0"))

    def rate(value):
        return f"{int(value) / 1000:,.0f} kb/s" if str(value).isdigit() else None

    box = data.get("format", {})
    sections = [("File", rows(("Format", box.get("format_long_name")),
                              ("Overall bitrate", rate(box.get("bit_rate")))))]
    for s in data.get("streams", []):
        kind, tags = s.get("codec_type"), s.get("tags", {})
        if s.get("disposition", {}).get("attached_pic"):
            continue
        common = [("Codec", s.get("codec_long_name") or s.get("codec_name")),
                  ("Profile", s.get("profile")), ("Bitrate", rate(s.get("bit_rate"))),
                  ("Language", tags.get("language")), ("Title", tags.get("title"))]
        if kind == "video":
            common += [("Resolution", f"{s.get('width')}×{s.get('height')}"),
                       ("Aspect ratio", s.get("display_aspect_ratio")),
                       ("Frame rate", s.get("avg_frame_rate")),
                       ("Pixel format", s.get("pix_fmt")), ("Color space", s.get("color_space")),
                       ("Frames", s.get("nb_frames"))]
        elif kind == "audio":
            common += [("Sample rate", f"{s['sample_rate']} Hz" if s.get("sample_rate") else None),
                       ("Channels", s.get("channels")), ("Layout", s.get("channel_layout"))]
        sections.append((f"{str(kind).title()} stream {s.get('index', '')}", rows(*common)))
    return tuple(sections)


def estimate_mb(ratio_mb, codec, mode, value, height, source_height) -> float:
    """Rough output size, using the factors of the original web editor."""
    if mode == "copy":
        return ratio_mb
    if mode == "size":
        return float(value)
    factor = {"libx265": 0.6, "libvpx-vp9": 0.6, "libaom-av1": 0.5, "libvpx": 1.15,
              "prores_ks": 6.0, "dnxhd": 4.5}.get(codec, 1.0)
    if height:
        factor *= max(0.2, min(1.5, height / source_height))
    quality = value / 100 if mode == "quality" else 0.5 ** ((value - 22) / 6)
    return ratio_mb * factor * max(0.1, min(2.0, quality))


@dataclass
class Settings:
    video_codec: str = "libx264"
    audio_codec: str = "aac"
    crf: int = 23
    height: int = 0          # 0 = same as the first clip
    audio_kbps: int = 128
    target_mb: float = 0.0
    mode: str = "crf"        # crf | copy | size
    fps: float = 0.0         # 0 = same as the first clip
    all_audio: bool = False  # keep every audio track (re-encode; Copy always does)
    surround: bool = False   # keep 5.1 / 7.1 instead of mixing down to stereo
    subtitles: bool = False  # Copy mode into MKV only


def _tool(name: str) -> str:
    path = find_tool(name)
    if not path:
        raise RuntimeError(f"{name} was not found.")
    return path


def probe(path, cancel: threading.Event | None = None) -> MediaInfo:
    output = run_tool([_tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_streams",
                       "-show_format", str(path)], 60, cancel)
    data = json.loads(output.decode("utf-8", "replace") or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    duration = float(data.get("format", {}).get("duration") or 0)
    if not video or duration <= 0:
        raise ValueError(f"{Path(path).name} is not a readable video.")
    width, height = video["width"], video["height"]
    wide, _, tall = str(video.get("sample_aspect_ratio", "")).partition(":")
    if wide.isdigit() and tall.isdigit() and int(wide) and int(tall):
        width = round(width * int(wide) / int(tall))
    turn = next((d["rotation"] for d in video.get("side_data_list", []) if "rotation" in d),
                video.get("tags", {}).get("rotate", 0))
    if abs(int(float(turn))) % 180 == 90:
        width, height = height, width
    top, _, bottom = video.get("avg_frame_rate", "0/0").partition("/")
    fps = float(top) / float(bottom) if float(bottom or 0) else 0
    rate = next((int(s["bit_rate"]) // 1000 for s in streams
                 if s.get("codec_type") == "audio" and s.get("bit_rate", "").isdigit()), 128)
    return MediaInfo(str(path), duration, width, height, fps if 0 < fps <= 240 else 30,
                     any(s.get("codec_type") == "audio" for s in streams), max(32, min(512, rate)), describe(data),
                     tuple(next((s.get("codec_name") for s in streams
                                 if s.get("codec_type") == kind), None) for kind in ("video", "audio")),
                     tuple(int(s.get("channels") or 2) for s in streams if s.get("codec_type") == "audio"))


def kept_segments(duration: float, ranges, mode: str = "cut") -> list[tuple[float, float]]:
    """Turn marked ranges into the parts that will be exported."""
    merged: list[list[float]] = []
    for start, end in sorted(ranges):
        start, end = max(0.0, start), min(duration, end)
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    if not merged:
        return [(0.0, duration)]
    if mode == "cut":
        edges = [0.0, *(x for pair in merged for x in pair), duration]
        merged = [list(edges[i:i + 2]) for i in range(0, len(edges), 2)]
    return [(a, b) for a, b in merged if b - a > 0.05]


UNSUPPORTED = {  # codecs FFmpeg cannot write into the container
    "mp4": {"libvpx", "prores_ks", "dnxhd"},
    "mov": {"libvpx", "libvpx-vp9", "libaom-av1", "libopus", "flac"},
}


def keyframe_before(path, seconds: float) -> float | None:
    """Time of the keyframe that a stream copy starting at `seconds` really starts on."""
    result = subprocess.run(
        [_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-read_intervals",
         f"{seconds:.3f}%+#1", "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
        timeout=60)
    try:
        return float(result.stdout.split()[0].strip(","))
    except (IndexError, ValueError):
        return None


def join_overlaps(parts: list) -> list:
    """Join neighbouring sections of one file when copying them would overlap."""
    joined: list = []
    for info, start, length in parts:
        if joined and joined[-1][0] is info:
            _, first, previous = joined[-1]
            key = keyframe_before(info.path, start)
            if key is not None and first <= start and key < first + previous:
                joined[-1] = (info, first, start + length - first)
                continue
        joined.append((info, start, length))
    return joined


def build_command(clips, settings: Settings, output) -> tuple[list[str], float]:
    """clips: [(MediaInfo, [(start, end), ...])]. Returns (command, output seconds)."""
    parts = [(info, a, b - a) for info, segments in clips for a, b in segments]
    if not parts:
        raise ValueError("Everything is cut out. Nothing to export.")
    first = parts[0][0]
    container = Path(output).suffix.lower().lstrip(".")
    if settings.mode == "copy":  # no re-encode: cuts land on keyframes
        if len({(i.width, i.height, round(i.fps, 2), i.has_audio, i.codecs) for i, _ in clips}) > 1:
            raise ValueError("These videos differ in size, frame rate, codec or audio, so they cannot "
                             "be merged in Copy mode. Choose Quality, Size or CRF instead.")
        parts = join_overlaps(parts)
        listing = Path(f"{output}.txt")
        listing.write_text("".join(
            "file '{}'\ninpoint {:.3f}\noutpoint {:.3f}\n".format(
                Path(i.path).resolve().as_posix().replace("'", "'\\''"), a, a + n)
            for i, a, n in parts), encoding="utf-8")
        return ([_tool("ffmpeg"), "-y", "-v", "error", "-nostats", "-progress", "pipe:1",
                 "-f", "concat", "-safe", "0", "-i", str(listing), "-map", "0:v:0",
                 "-map", "0:a?", *(["-map", "0:s?"] if settings.subtitles and container == "mkv" else []),
                 "-c", "copy", str(output)], sum(n for _, _, n in parts))
    height = settings.height or first.height
    height -= height % 2
    width = round(first.width * height / first.height / 2) * 2
    total = sum(length for _, _, length in parts)
    audio = any(info.has_audio for info, _, _ in parts)
    webm = container == "webm"
    video, sound = settings.video_codec, settings.audio_codec
    if webm:
        video = video if video in ("libvpx", "libvpx-vp9", "libaom-av1") else "libvpx-vp9"
        sound = sound if sound in ("libopus", "libvorbis") else "libopus"
    counts = [max(len(i.channels), int(i.has_audio)) for i, _, _ in parts]
    tracks = (max(counts) if settings.all_audio else 1) if audio else 0
    most = max((c for i, _, _ in parts for c in i.channels), default=2)
    layout = "stereo"
    if settings.surround and sound != "libmp3lame" and most >= 6:  # MP3 has no surround
        layout = "7.1" if most >= 8 else "5.1"
    fps = settings.fps or first.fps
    command = [_tool("ffmpeg"), "-y", "-v", "error", "-nostats", "-progress", "pipe:1"]
    filters, pads = [], ""
    for i, (info, start, length) in enumerate(parts):
        command += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", info.path]
        filters.append(
            f"[{i}:v:0]scale='if(gt(sar,0),trunc(iw*sar/2)*2,iw)':ih,setsar=1,"
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps:.3f},"
            f"format=yuv420p[v{i}]")
        pads += f"[v{i}]"
        for t in range(tracks):  # a clip without this track contributes silence
            source = (f"[{i}:a:{t}]aresample=48000,aformat=channel_layouts={layout},apad,"
                      if t < counts[i] else f"anullsrc=r=48000:cl={layout},")
            filters.append(f"{source}atrim=duration={length:.3f}[a{i}_{t}]")
            pads += f"[a{i}_{t}]"
    outputs = "".join(f"[a{t}]" for t in range(tracks))
    filters.append(f"{pads}concat=n={len(parts)}:v=1:a={tracks}[v]{outputs}")
    bad = UNSUPPORTED.get(container, set()) & ({video, sound} if audio else {video})
    if bad:
        names = ", ".join(sorted(n.removeprefix("lib").removesuffix("_ks") for n in bad))
        raise ValueError(f"{container.upper()} cannot hold {names}. Choose MKV or another codec.")
    command += ["-filter_complex", ";".join(filters), "-map", "[v]", "-c:v", video]
    if video == "prores_ks":
        command += ["-profile:v", "3", "-pix_fmt", "yuv422p10le"]
    elif video == "dnxhd":
        command += ["-profile:v", "dnxhr_lb"]
    elif settings.mode == "size":
        spare = settings.audio_kbps * tracks
        rate = int(settings.target_mb * 8192 / total - spare)
        if rate < 50:
            smallest = math.ceil((50 + spare) * total / 8192 * 10) / 10
            raise ValueError(f"Target size is too small for this length. Use at least {smallest} MB.")
        command += ["-b:v", f"{rate}k", "-maxrate", f"{rate}k", "-bufsize", f"{rate * 2}k"]
    else:
        command += ["-crf", str(max(4, settings.crf) if video == "libvpx" else settings.crf)]
        if video in ("libvpx", "libvpx-vp9", "libaom-av1"):
            command += ["-b:v", "2M" if video == "libvpx" else "0"]
    if video == "libaom-av1":
        command += ["-cpu-used", "4"]
    if audio:
        for t in range(tracks):
            command += ["-map", f"[a{t}]"]
        command += ["-c:a", sound]
        if sound != "flac":
            command += ["-b:a", f"{settings.audio_kbps}k"]
    return command + [str(output)], total
