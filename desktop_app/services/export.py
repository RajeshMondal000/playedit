"""FFmpeg processing for the native editor (no Qt, no web server)."""
from __future__ import annotations

import json
import math
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from desktop_app.runtime import find_tool
from desktop_app.services import effects
from desktop_app.services import tracks as tracks_model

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
    color: tuple = ()        # (transfer, primaries, matrix) as tagged in the video
    tracks: tuple = ()       # (language, title) of each audio stream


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
    edits: dict = field(default_factory=dict)  # see services/effects.py
    ten_bit: bool = False    # 10-bit output (H.264, H.265, VP9, AV1)
    layers: list = field(default_factory=list)  # extra tracks, see services/tracks.py
    keep_hdr: bool = False   # keep PQ / HLG instead of converting to SDR


PROFILES = {  # name -> (extension, settings), shared by the Editor and Batch convert
    "Compatible MP4 (H.264 / AAC)": ("mp4", Settings()),
    "Smaller MP4 (H.265)": ("mp4", Settings(video_codec="libx265", crf=28)),
    "Web (WebM VP9 / Opus)": ("webm", Settings("libvpx-vp9", "libopus", 32)),
    "Archive (10-bit H.265 / FLAC, MKV)": ("mkv", Settings("libx265", "flac", 16, ten_bit=True)),
    "High quality (H.265)": ("mp4", Settings("libx265", crf=20)),
    "Social vertical 9:16": ("mp4", Settings(edits={"aspect": "9:16", "size": "1080x1920",
                                                    "fit": "fill"})),
    "Social square 1:1": ("mp4", Settings(edits={"aspect": "1:1", "size": "1080x1080",
                                                 "fit": "fill"})),
    "Professional (ProRes HQ, MOV)": ("mov", Settings("prores_ks", audio_kbps=320)),
    "Audio only (MP3)": ("mp3", Settings(audio_kbps=192)),
}
TEN_BIT = ("libx264", "libx265", "libvpx-vp9", "libaom-av1")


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
                     tuple(int(s.get("channels") or 2) for s in streams if s.get("codec_type") == "audio"),
                     tuple("" if video.get(k) in (None, "unknown") else video[k]
                           for k in ("color_transfer", "color_primaries", "color_space")),
                     tuple(stream_tags(s) for s in streams if s.get("codec_type") == "audio"))


def stream_tags(stream: dict) -> tuple[str, str]:
    tags = stream.get("tags", {})
    language = str(tags.get("language", "")).lower()
    return "" if language == "und" else language, str(tags.get("title", "")).strip()


def match_audio(infos) -> list[dict]:
    """Group the audio streams of the parts into output tracks: by language and title,
    then language, then title, then position when one side is untagged."""
    slots: list[dict] = []
    rules = (
        lambda a, b, same: all(a) and (a[0], a[1].lower()) == (b[0], b[1].lower()),
        lambda a, b, same: a[0] and a[0] == b[0],
        lambda a, b, same: a[1] and a[1].lower() == b[1].lower(),
        lambda a, b, same: same and (not any(a) or not any(b)),
    )
    for p, info in enumerate(infos):
        count = max(len(info.channels), int(info.has_audio))
        tags = [info.tracks[t] if t < len(info.tracks) else ("", "") for t in range(count)]
        free = list(range(count))
        for rule in rules:
            for t in list(free):
                for n, slot in enumerate(slots):
                    if slot["streams"][p] is None and rule(tags[t], slot["tags"], n == t):
                        slot["streams"][p] = t
                        free.remove(t)
                        break
        for t in free:
            streams = [None] * len(infos)
            streams[p] = t
            slots.append({"tags": tags[t], "streams": streams})
    return slots


def cut_transitions(edits: dict, parts: int) -> list[str]:
    """The transition at each cut between parts ("" = hard cut)."""
    chosen = edits.get("transitions") or []
    found = []
    for n in range(max(0, parts - 1)):
        name = (chosen[n] if n < len(chosen) else "") or edits.get("transition", "")
        found.append("" if name == "none" else name)
    return found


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


def timed_parts(clips) -> list:
    """[(info, start, length, speed)]; a segment may be (start, end) or (start, end, speed)."""
    return [(info, s[0], s[1] - s[0], s[2] if len(s) > 2 else 1.0)
            for info, segments in clips for s in segments]


def part_sounds(clips) -> list:
    """Each part's own audio setting (False = unchanged), in the order of timed_parts()."""
    return [s[3] if len(s) > 3 else False for _, segments in clips for s in segments]


def sound_filter(value, seconds: float) -> str:
    """The filters for one part's audio setting, each followed by a comma."""
    if value is True:
        return "volume=0,"
    if value == "fade":
        ramp = min(1.0, seconds / 2)
        return f"afade=t=in:d={ramp:.3f},afade=t=out:st={seconds - ramp:.3f}:d={ramp:.3f},"
    return f"volume={value / 100}," if value else ""


def faststart(container: str) -> list[str]:
    """Put the index at the start, so MP4 and MOV can play while still downloading."""
    return ["-movflags", "+faststart"] if container in ("mp4", "mov") else []


def probe_audio(path) -> MediaInfo:
    """An audio file as a source for extract_audio_command (used to merge files)."""
    output = run_tool([_tool("ffprobe"), "-v", "error", "-select_streams", "a:0", "-show_entries",
                       "stream=codec_type,channels:format=duration", "-of", "json", str(path)], 60)
    data = json.loads(output.decode("utf-8", "replace") or "{}")
    duration = float(data.get("format", {}).get("duration") or 0)
    if not data.get("streams") or duration <= 0:
        raise ValueError(f"{Path(path).name} has no readable audio.")
    return MediaInfo(str(path), duration, 0, 0, 30, True,
                     channels=(int(data["streams"][0].get("channels") or 2),))


def build_command(clips, settings: Settings, output) -> tuple[list[str], float]:
    """clips: [(MediaInfo, [(start, end), ...])]. Returns (command, output seconds)."""
    parts = timed_parts(clips)
    if not parts:
        raise ValueError("Everything is cut out. Nothing to export.")
    sounds = part_sounds(clips)
    first = parts[0][0]
    container = Path(output).suffix.lower().lstrip(".")
    e = effects.clean_edits(settings.edits)
    gif = container == "gif"
    if settings.mode == "copy" and not gif:  # no re-encode: cuts land on keyframes
        if settings.layers:
            raise ValueError("Extra tracks need re-encoding. Choose Quality, Size or CRF "
                             "instead of Copy.")
        if effects.changed(e):
            raise ValueError("Edits need re-encoding. Choose Quality, Size or CRF instead of Copy.")
        if len({(i.width, i.height, round(i.fps, 2), i.has_audio, i.codecs, i.channels,
                 tuple(language for language, _ in i.tracks)) for i, _ in clips}) > 1:
            raise ValueError("These videos differ in size, frame rate, codec or audio, so they cannot "
                             "be merged in Copy mode. Choose Quality, Size or CRF instead.")
        if any(speed != 1 for *_, speed in parts):
            raise ValueError("A speed change needs re-encoding. Choose Quality, Size or CRF "
                             "instead of Copy.")
        if any(sounds):
            raise ValueError("A section audio change needs re-encoding. Choose Quality, Size or CRF "
                             "instead of Copy.")
        parts = join_overlaps([part[:3] for part in parts])
        listing = Path(f"{output}.txt")
        listing.write_text("".join(
            "file '{}'\ninpoint {:.3f}\noutpoint {:.3f}\n".format(
                Path(i.path).resolve().as_posix().replace("'", "'\\''"), a, a + n)
            for i, a, n in parts), encoding="utf-8")
        return ([_tool("ffmpeg"), "-y", "-v", "error", "-nostats", "-progress", "pipe:1",
                 "-f", "concat", "-safe", "0", "-i", str(listing), "-map", "0:v:0",
                 "-map", "0:a?", *(["-map", "0:s?"] if settings.subtitles and container == "mkv" else []),
                 "-c", "copy", *faststart(container), str(output)], sum(n for _, _, n in parts))
    width, height = effects.geometry(e, first.width, first.height, settings.height)
    source_seconds = sum(length for _, _, length, _ in parts)
    lengths = [length / speed for _, _, length, speed in parts]  # after section speeds
    hdr = [bool(i.color) and i.color[0] in effects.HDR_TRANSFERS for i, *_ in parts]
    keep = settings.keep_hdr and any(hdr) and not gif
    if keep and (not all(hdr) or len({i.color[0] for i, *_ in parts}) > 1):
        raise ValueError("Keeping HDR needs every section to be the same kind of HDR (PQ or HLG). "
                         "Turn off Keep HDR to convert to SDR.")
    if any(hdr) and not keep and not effects.can_tonemap():
        raise ValueError("This video is HDR and your FFmpeg cannot convert it (no zscale filter). "
                         "Install a full FFmpeg build, or use Copy mode.")
    cuts = cut_transitions(e, len(parts))
    overlaps = [e["transition_s"] if name else 0 for name in cuts]
    edges = [0, *overlaps, 0]
    if any(max(edges[i:i + 2]) and lengths[i] <= 2 * max(edges[i:i + 2])
           for i in range(len(parts))):
        raise ValueError("Every section must be more than twice as long as the transition.")
    if e["reverse"] and source_seconds > 120:  # reversing holds all frames in memory
        raise ValueError("Reverse is limited to 2 minutes of video. Keep a shorter section.")
    total = (sum(lengths) - sum(overlaps)) / e["speed"]
    music = "" if e["mute"] or gif else e["music"]
    replaced = bool(e["audio_file"]) and not e["mute"] and not gif
    audio = not (gif or e["mute"]) and (replaced or bool(music)
                                      or any(i.has_audio for i, *_ in parts))
    if e["subs"] == "copy" and not (len(parts) == 1 and e["speed"] == 1 and not e["reverse"] and parts[0][1] < 0.05
                                    and parts[0][2] >= first.duration - 0.05 and parts[0][3] == 1
                                    and container in ("mkv", "mp4", "mov")):
        raise ValueError("Copying subtitles while re-encoding needs one uncut video at normal speed "
                         "in MKV, MP4 or MOV. Burn them in, or use Copy mode with MKV.")
    if e["subs"] == "burn" and e["sub_file"] and len({i.path for i, *_ in parts}) > 1:
        raise ValueError("A subtitle file can only be burned into a single video.")
    layers = tracks_model.visible(settings.layers, total)
    layered = not (gif or e["mute"]) and any(tracks_model.has_sound(x) for x in layers)
    audio = audio or layered
    webm = container == "webm"
    video, sound = settings.video_codec, settings.audio_codec
    if webm:
        video = video if video in ("libvpx", "libvpx-vp9", "libaom-av1") else "libvpx-vp9"
        sound = sound if sound in ("libopus", "libvorbis") else "libopus"
    counts = [max(len(i.channels), int(i.has_audio)) for i, *_ in parts]
    slots = match_audio([i for i, *_ in parts])
    tracks = (max(1, len(slots)) if settings.all_audio and not replaced else 1) if audio else 0
    picked = []  # per output track: the stream used in each part (None = silence)
    for t in range(tracks):
        streams = list(slots[t]["streams"]) if t < len(slots) else [None] * len(parts)
        if not settings.all_audio:  # a file without a match still uses its first track
            streams = [0 if s is None and counts[i] else s for i, s in enumerate(streams)]
        picked.append(streams)

    def layout_for(channels) -> str:
        most = max(channels, default=2)
        if settings.surround and sound != "libmp3lame" and most >= 6:  # MP3 has no surround
            return "7.1" if most >= 8 else "5.1"
        return "stereo"

    layouts = [layout_for([parts[i][0].channels[s] for i, s in enumerate(streams)
                           if s is not None and s < len(parts[i][0].channels)])
               for streams in picked]
    if replaced:
        layouts = [layout_for([c for i, *_ in parts for c in i.channels])] * tracks
    fps = settings.fps or first.fps
    pixel = "yuv420p"
    if (settings.ten_bit or keep) and not gif:
        chip = e["encoder"] if e["encoder"] in effects.HARDWARE else ""
        if chip and chip not in effects.TEN_BIT_HARDWARE:
            raise ValueError("This hardware encoder cannot write 10-bit. "
                             "Choose a 10-bit HEVC encoder or Software.")
        if keep and not chip and video not in ("libx265", "libvpx-vp9", "libaom-av1"):
            raise ValueError("Keeping HDR needs H.265, VP9 or AV1.")
        if chip:
            pixel = "yuv420p10le"
        elif video in TEN_BIT:
            pixel = "yuv420p10le"
            formats = effects.pixel_formats(video)
            if formats and pixel not in formats:
                raise ValueError(f"Your FFmpeg build cannot write 10-bit video with {video}. "
                                 "Turn off 10-bit or choose another codec.")
    deep = ":format=yuv420p10" if pixel != "yuv420p" else ""  # overlay defaults to 8-bit
    command = [_tool("ffmpeg"), "-y", "-v", "error", "-nostats", "-progress", "pipe:1"]
    filters, pads = [], ""
    for i, (info, start, length, speed) in enumerate(parts):
        command += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", info.path]
        chain = ["scale='if(gt(sar,0),trunc(iw*sar/2)*2,iw)':ih", "setsar=1"]
        if hdr[i] and not keep:  # before anything is drawn on the picture
            chain += effects.tonemap(*info.color, pixel=pixel)
        if e["subs"] == "burn":  # shift to source time so the cues line up
            burn = (f"filename={effects.escape(e['sub_file'])}" if e["sub_file"] else
                    f"filename={effects.escape(Path(info.path).resolve())}"
                    f":si={max(0, e['sub_track'] - 1)}")
            burn += effects.subtitle_style(e)
            chain += [f"setpts=PTS+{start:.3f}/TB", f"subtitles={burn}", "setpts=PTS-STARTPTS"]
        chain += ["deshake"] * e["stabilize"] + ["reverse"] * e["reverse"]
        chain += [*effects.shape(e), effects.resize(e, width, height), "setsar=1",
                  *([f"setpts=(PTS-STARTPTS)/{speed}"] if speed != 1 else []),
                  f"fps={fps:.3f}", f"format={pixel}", *(["settb=AVTB"] if any(overlaps) else [])]
        filters.append(f"[{i}:v:0]{','.join(chain)}[v{i}]")
        pads += f"[v{i}]"
        for t in range(0 if replaced else tracks):  # a missing track contributes silence
            backwards = "areverse," if e["reverse"] else ""
            faster = "".join(f"{step}," for step in effects.tempo(speed))
            stream, layout = picked[t][i], layouts[t]
            source = (f"[{i}:a:{stream}]{backwards}aresample=48000,aformat=channel_layouts={layout},"
                      f"{faster}apad,"
                      if stream is not None else f"anullsrc=r=48000:cl={layout},")
            own = sound_filter(sounds[i], lengths[i])
            filters.append(f"{source}{own}atrim=duration={lengths[i]:.3f}[a{i}_{t}]")
            pads += f"[a{i}_{t}]"
    joined = 0 if replaced else tracks
    if any(overlaps):
        video_label, end = "v0", lengths[0]
        for i in range(1, len(parts)):
            overlap = overlaps[i - 1]
            join = (f"xfade=transition={cuts[i - 1]}:duration={overlap}:offset={end - overlap:.3f}"
                    if overlap else f"concat=n=2:v=1:a=0,fps={fps:.3f},settb=AVTB")
            filters.append(f"[{video_label}][v{i}]{join}[x{i}]")
            video_label, end = f"x{i}", end + lengths[i] - overlap
        filters.append(f"[{video_label}]null[vc]")
        for t in range(joined):  # delayed and mixed: acrossfade followed by amix can hang FFmpeg
            for i, length in enumerate(lengths):
                offset = sum(lengths[:i]) - sum(overlaps[:i])
                steps = [f"afade=t=in:d={edges[i]}"] if edges[i] else []
                if edges[i + 1]:
                    steps.append(f"afade=t=out:st={length - edges[i + 1]:.3f}:d={edges[i + 1]}")
                if i:
                    steps.append(f"adelay={round(offset * 1000)}:all=1")
                filters.append(f"[a{i}_{t}]{','.join(steps) or 'anull'}[f{i}_{t}]")
            faded = "".join(f"[f{i}_{t}]" for i in range(len(parts)))
            filters.append(f"{faded}amix=inputs={len(parts)}:duration=longest:normalize=0[ac{t}]")
    else:
        filters.append(f"{pads}concat=n={len(parts)}:v=1:a={joined}[vc]"
                       + "".join(f"[ac{t}]" for t in range(joined)))
    number = len(parts)  # index of the next extra input
    last = "vc"
    steps = effects.picture(e, fps)
    if steps:
        filters.append(f"[{last}]{','.join(steps)}[fx]")
        last = "fx"
    if e["key_color"] and e["key_bg"]:  # green screen: put the video over a new background
        still = Path(e["key_bg"]).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp")
        command += [*(["-loop", "1"] if still else ["-stream_loop", "-1"]), "-i", e["key_bg"]]
        filters.append(f"[{number}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                       f"crop={width}:{height},setsar=1,fps={fps:.3f}[bg]")
        filters.append(f"[{last}]{effects.chroma(e)}[keyed]")
        filters.append(f"[bg][keyed]overlay=shortest=1{deep}[kb]")
        last, number = "kb", number + 1
    if e["pip_file"]:
        command += ["-i", e["pip_file"]]
        x, y = effects.POSITIONS.get(e["pip_pos"], effects.POSITIONS["center"])
        key = f",{effects.chroma(e)}" if e["key_color"] and not e["key_bg"] else ""
        filters.append(f"[{number}:v]setpts=PTS-STARTPTS,scale={max(2, width * e['pip_width'] // 100)}:-2,"
                       f"setsar=1{key}[pip]")
        filters.append(f"[{last}][pip]overlay=x={x}:y={y}:eof_action=pass{deep}[pb]")
        last, number = "pb", number + 1
    heard = []  # (item, input number) of extra tracks with sound
    for item in layers:
        picture = item["kind"] != "audio"
        sounding = layered and tracks_model.has_sound(item)
        if not (picture or sounding):
            continue
        command += tracks_model.input_args(item)
        if picture:
            filters += tracks_model.picture(item, number, last, width, fps, deep)
            last = f"t{number}"
        if sounding:
            heard.append((item, number))
        number += 1
    overlays = []
    if e["text"] and settings.edits.get("text_image"):
        overlays.append((settings.edits["text_image"], e["text_pos"], None, 100,
                         e["text_from"], e["text_to"]))
    if e["image"]:
        overlays.append((e["image"], e["image_pos"], e["image_width"], e["image_opacity"], 0, 0))
    for path, position, percent, opacity, begin, end in overlays:
        command += ["-i", str(path)]
        x, y = effects.POSITIONS.get(position, effects.POSITIONS["center"])
        size = f"scale={max(2, width * percent // 100)}:-1," if percent else ""
        filters.append(f"[{number}:v]{size}format=rgba,colorchannelmixer=aa={opacity / 100}[o{number}]")
        when = f":enable='between(t,{begin},{end or total + 1})'" if begin or end else ""
        filters.append(f"[{last}][o{number}]overlay=x={x}:y={y}{when}{deep}[m{number}]")
        last = f"m{number}"
        number += 1
    if gif:
        filters.append(f"[{last}]fps=12,scale='min(480,iw)':-2:flags=lanczos,split[g1][g2];"
                       "[g1]palettegen[pal];[g2][pal]paletteuse[v]")
    else:
        deep_chip = e["encoder"] in effects.HARDWARE and pixel != "yuv420p"
        filters.append(f"[{last}]format={'p010le' if deep_chip else pixel}[v]")
    if replaced:
        command += ["-i", e["audio_file"]]
        # Trimmed to the length before the speed change, which effects.sound() applies below.
        filters.append(f"[{number}:a:0]aresample=48000,aformat=channel_layouts={layouts[0]},apad,"
                       f"atrim=duration={total * e['speed']:.3f}[ac0]")
        number += 1
    for t in range(tracks):
        steps = effects.sound(e, total) or ["anull"]
        filters.append(f"[ac{t}]{','.join(steps)}[{'main' if music else 'a'}{t}]")
    if music:  # looped to the video's length, optionally ducked under the main sound
        command += ["-stream_loop", "-1", "-i", music]
        filters.append(f"[{number}:a:0]aresample=48000,"
                       f"volume={e['music_volume'] / 100},atrim=duration={total:.3f},asplit={tracks}"
                       + "".join(f"[mu{t}]" for t in range(tracks)))
        number += 1
        for t in range(tracks):
            filters.append(f"[mu{t}]aformat=channel_layouts={layouts[t]}[mf{t}]")
            bed, main = f"mf{t}", f"main{t}"
            if e["duck"]:
                filters.append(f"[{main}]asplit[mm{t}][sc{t}]")
                filters.append(f"[{bed}][sc{t}]sidechaincompress=threshold=0.03:ratio=8:"
                               f"attack=20:release=400[dk{t}]")
                bed, main = f"dk{t}", f"mm{t}"
            filters.append(f"[{main}][{bed}]amix=inputs=2:duration=first:normalize=0[a{t}]")
    mixed = "a"  # label prefix of the finished audio tracks
    if heard:
        for item, index in heard:
            split = "" if tracks == 1 else f";[s{index}]asplit={tracks}" + "".join(
                f"[s{index}_{t}]" for t in range(tracks))
            label = f"s{index}_0" if tracks == 1 else f"s{index}"
            widest = max(layouts, key=["stereo", "5.1", "7.1"].index)
            filters.append(tracks_model.sound(item, index, widest, label) + split)
        for t in range(tracks):
            for _, index in heard:
                filters.append(f"[s{index}_{t}]aformat=channel_layouts={layouts[t]}[f_s{index}_{t}]")
            beds = "".join(f"[f_s{index}_{t}]" for _, index in heard)
            filters.append(f"[a{t}]{beds}amix=inputs={len(heard) + 1}:duration=first:"
                           f"normalize=0[mix{t}]")
        mixed = "mix"
    if gif:
        return command + ["-filter_complex", ";".join(filters), "-map", "[v]", str(output)], total
    hardware = e["encoder"] if e["encoder"] in effects.HARDWARE else ""
    if hardware:
        if webm:
            raise ValueError("WebM cannot hold H.264 or H.265. Choose MP4 or MKV.")
        video = hardware
    cover = e["cover"] and container in ("mp4", "mov")
    if cover:
        at = min(e["cover_at"], max(0, first.duration - 0.1))
        command += ["-ss", f"{at:.3f}", "-i", first.path]
    bad = UNSUPPORTED.get(container, set()) & ({video, sound} if audio else {video})
    if bad:
        names = ", ".join(sorted(n.removeprefix("lib").removesuffix("_ks") for n in bad))
        raise ValueError(f"{container.upper()} cannot hold {names}. Choose MKV or another codec.")
    command += ["-filter_complex", ";".join(filters), "-map", "[v]", "-c:v", video]
    if settings.ten_bit or keep:
        if hardware:
            command += ["-profile:v", "main10"]
    if keep:
        command += ["-color_primaries", "bt2020", "-color_trc", first.color[0],
                    "-colorspace", "bt2020nc"]
    elif any(hdr):  # the output is SDR now; say so instead of keeping the HDR tags
        command += ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    if cover:
        command += ["-map", f"{number}:v:0", "-c:v:1", "png", "-frames:v:1", "1",
                    "-disposition:v:1", "attached_pic"]
        if hdr[0]:
            command += ["-filter:v:1", ",".join(effects.tonemap(*first.color))]
    if e["subs"] == "copy":
        track = f":{e['sub_track'] - 1}" if e["sub_track"] else ""
        command += ["-map", f"0:s{track}?", "-c:s", "copy" if container == "mkv" else "mov_text"]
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
    elif hardware:
        command += effects.quality_args(video, settings.crf)
    else:
        command += ["-crf", str(max(4, settings.crf) if video == "libvpx" else settings.crf)]
        if video in ("libvpx", "libvpx-vp9", "libaom-av1"):
            command += ["-b:v", "2M" if video == "libvpx" else "0"]
    if video == "libaom-av1":
        command += ["-cpu-used", "4"]
    if audio:
        for t in range(tracks):
            command += ["-map", f"[{mixed}{t}]"]
            if not replaced and t < len(slots):
                for name, value in zip(("language", "title"), slots[t]["tags"]):
                    if value:
                        command += [f"-metadata:s:a:{t}", f"{name}={value}"]
        command += ["-c:a", sound]
        if sound != "flac":
            command += ["-b:a", f"{settings.audio_kbps}k"]
    if layers:  # an overlay must not make the video longer
        command += ["-t", f"{total:.3f}"]
    return command + [*faststart(container), str(output)], total


AUDIO_OUTPUTS = {"mp3": "libmp3lame", "m4a": "aac", "wav": "pcm_s16le", "flac": "flac"}


def extract_audio_command(clips, settings: Settings, output) -> tuple[list[str], float]:
    """The first audio track of the kept sections, with the audio edits applied."""
    parts = timed_parts(clips)
    total = sum(n / speed for _, _, n, speed in parts) / settings.edits.get("speed", 1)
    layers = [x for x in tracks_model.visible(settings.layers, total)
              if tracks_model.has_sound(x)]
    if not layers and not any(info.has_audio for info, *_ in parts):
        raise ValueError("There is no audio to extract.")
    e = effects.clean_edits(settings.edits)
    total = sum(n / speed for _, _, n, speed in parts) / e["speed"]
    sounds = part_sounds(clips)
    command = [_tool("ffmpeg"), "-y", "-v", "error", "-nostats", "-progress", "pipe:1"]
    filters = []
    codec = AUDIO_OUTPUTS[Path(output).suffix.lower().lstrip(".")]
    most = max((i.channels[0] for i, *_ in parts if i.channels), default=2)
    layout = ("stereo" if not settings.surround or codec == "libmp3lame" or most < 6
              else "7.1" if most >= 8 else "5.1")
    for i, (info, start, length, speed) in enumerate(parts):
        command += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", info.path]
        head = f"[{i}:a:0]aresample=48000,aformat=channel_layouts={layout},apad," if info.has_audio \
            else f"anullsrc=r=48000:cl={layout},"
        faster = "".join(f"{step}," for step in effects.tempo(speed)) if info.has_audio else ""
        own = sound_filter(sounds[i], length / speed)
        filters.append(f"{head}{faster}apad,{own}atrim=duration={length / speed:.3f}[a{i}]")
    filters.append("".join(f"[a{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[ac]")
    filters.append(f"[ac]{','.join(effects.sound(e, total) or ['anull'])}[{'main' if layers else 'a'}]")
    for k, item in enumerate(layers):
        command += tracks_model.input_args(item)
        filters.append(tracks_model.sound(item, len(parts) + k, layout, f"s{k}"))
    if layers:
        beds = "".join(f"[s{k}]" for k in range(len(layers)))
        filters.append(f"[main]{beds}amix=inputs={len(layers) + 1}:duration=first:normalize=0[a]")
    rate = ["-b:a", f"{settings.audio_kbps}k"] if codec in ("libmp3lame", "aac") else []
    return command + ["-filter_complex", ";".join(filters), "-map", "[a]", "-c:a", codec, *rate,
                      str(output)], total
