"""Non-destructive image edits: a small state applied to an untouched original."""
from __future__ import annotations

import io
import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from desktop_app.services import background
from desktop_app.services.image_layers import Layer, compose, font, perspective, tone

SLIDERS = ("brightness", "contrast", "saturation", "exposure", "temperature", "shadows", "highlights",
           "tint", "red", "green", "blue", "hue", "vibrance", "gamma", "black_point", "white_point",
           "clarity", "denoise", "sharpness", "vignette")
ONE_SIDED = SLIDERS[SLIDERS.index("black_point"):]  # these run 0..100
RESAMPLING = ("Lanczos", "Bicubic", "Bilinear", "Nearest")
FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP",
           ".tif": "TIFF", ".tiff": "TIFF", ".bmp": "BMP", ".gif": "GIF", ".ico": "ICO"}
FILTERS = ("None", "Grayscale", "Sepia", "Invert", "Blur", "Sharpen")
TURNS = {"left": Image.Transpose.ROTATE_90, "right": Image.Transpose.ROTATE_270,
         "flip_h": Image.Transpose.FLIP_LEFT_RIGHT, "flip_v": Image.Transpose.FLIP_TOP_BOTTOM}


@dataclass(frozen=True)
class State:
    geometry: tuple = ()  # in order: ("left",) or ("crop", x0, y0, x1, y1) as fractions
    size: tuple | None = None  # output resize
    values: tuple = (0,) * len(SLIDERS)
    filter: str = "None"
    resample: str = "Lanczos"
    curves: tuple = ((), (), (), ())  # RGB, red, green, blue
    hsl: tuple = (0,) * 18
    layers: tuple = ()
    mask: tuple = ()
    meta: tuple = ()  # (exif tag, text)
    cutout: bool = False  # background removed

    def turned(self, name: str) -> "State":
        size = self.size[::-1] if self.size and name in ("left", "right") else self.size
        return replace(self, geometry=(*self.geometry, (name,)), size=size)

    def straightened(self, degrees: float) -> "State":
        return replace(self, geometry=(*self.geometry, ("straighten", degrees)), size=None)

    def canvased(self, width: int, height: int) -> "State":
        done = (("resize", *self.size),) if self.size else ()
        return replace(self, geometry=(*self.geometry, *done, ("canvas", width, height)), size=None)

    def cropped(self, box: tuple) -> "State":
        return replace(self, geometry=(*self.geometry, ("crop", *box)), size=None)


def load(path: Path) -> tuple[Image.Image, dict]:
    """The upright picture (EXIF orientation applied) and the metadata worth keeping."""
    with Image.open(path) as opened:
        image = ImageOps.exif_transpose(opened)
        alpha = "A" in image.getbands() or "transparency" in image.info
        keep = {k: image.info[k] for k in ("icc_profile", "exif", "dpi") if image.info.get(k)}
        if image.mode == "CMYK":
            keep.pop("icc_profile", None)  # it no longer describes the pixels
        image = image.convert("RGBA" if alpha else "RGB")
    stat = os.stat(path)
    image.info["source_id"] = (str(path), stat.st_mtime_ns, stat.st_size)
    return image, keep


def flatten(image: Image.Image, colour: str = "white") -> Image.Image:
    """Transparent areas become ``colour``, for formats without transparency."""
    if image.mode != "RGBA":
        return image
    flat = Image.new("RGB", image.size, colour)
    flat.paste(image, mask=image.getchannel("A"))
    return flat


def profile_name(keep: dict) -> str:
    if not keep.get("icc_profile"):
        return "None embedded (viewers assume sRGB)"
    try:
        from PIL import ImageCms
        profile = ImageCms.ImageCmsProfile(io.BytesIO(keep["icc_profile"]))
        return f"{ImageCms.getProfileDescription(profile).strip()} (embedded if the format allows)"
    except Exception:
        return "Embedded profile (name unreadable)"


def export_pictures(jobs: list, options: dict, cancel, report, results: list) -> None:
    """Export (path, state, target or None) jobs, off the UI thread. No Qt here.

    Appends (job number, target, error) to ``results``; stops before the next write
    once ``cancel`` is set.
    """
    suffix = options["suffix"]
    for number, (path, state, target) in enumerate(jobs):
        if cancel.is_set():
            return
        report(number, path.name)
        try:
            source, keep = load(path)
            image = render(source, state)
            if options["edge"]:
                image.thumbnail((options["edge"], options["edge"]))
            if options["mark"]:
                image = watermark(image, options["mark"])
            if suffix in (".jpg", ".bmp"):
                image = flatten(image, options["background"])
            keep = with_meta(keep, state.meta)
            quality = options["quality"]
            if options["limit"] and suffix in (".jpg", ".webp"):
                quality = quality_for(image, suffix, keep, options["limit"])
            if cancel.is_set():
                return
            target = target or free_name(options["folder"], path.stem, suffix)
            export(image, target, keep, quality)
            results.append((number, target, ""))
        except Exception as exc:  # keep going; reported at the end
            results.append((number, None, str(exc)))


def _inner(w: int, h: int, degrees: float) -> tuple:
    """Largest upright w:h rectangle inside the rotated picture, so no empty corners."""
    s, c = abs(math.sin(math.radians(degrees))), abs(math.cos(math.radians(degrees)))
    k = min(w / (w * c + h * s), h / (w * s + h * c))
    return max(1, int(w * k)), max(1, int(h * k))


def _geometry(image: Image.Image, state: State, scale: float) -> Image.Image:
    for name, *args in state.geometry:
        w, h = image.size
        if name == "crop":
            x0, y0 = min(round(args[0] * w), w - 1), min(round(args[1] * h), h - 1)
            image = image.crop((x0, y0, max(x0 + 1, round(args[2] * w)), max(y0 + 1, round(args[3] * h))))
        elif name == "perspective":
            image = perspective(image, args)
        elif name == "straighten":
            iw, ih = _inner(w, h, args[0])
            turned = image.rotate(-args[0], Image.Resampling.BICUBIC, expand=True)
            x, y = (turned.width - iw) // 2, (turned.height - ih) // 2
            image = turned.crop((x, y, x + iw, y + ih))
        elif name in ("resize", "canvas"):
            size = tuple(max(1, round(v * scale)) for v in args)
            if name == "resize":
                image = image.resize(size, Image.Resampling[state.resample.upper()])
            else:
                canvas = Image.new(image.mode, size, "white" if image.mode == "RGB" else (0, 0, 0, 0))
                canvas.paste(image, ((size[0] - w) // 2, (size[1] - h) // 2))
                image = canvas
        else:
            image = image.transpose(TURNS[name])
    return image


def output_size(size: tuple, state: State) -> tuple:
    if state.size:
        return state.size
    w, h = size
    for name, *box in state.geometry:
        if name in ("left", "right"):
            w, h = h, w
        elif name == "crop":
            w = max(1, round(box[2] * w) - round(box[0] * w))
            h = max(1, round(box[3] * h) - round(box[1] * h))
        elif name == "straighten":
            w, h = _inner(w, h, box[0])
        elif name in ("resize", "canvas"):
            w, h = box
    return w, h


def _table(values: dict, shift: float) -> list[int]:
    table = []
    for i in range(256):
        v = i / 255 * 2 ** (values["exposure"] / 100) + values["brightness"] / 200
        v = (v - .5) * (1 + values["contrast"] / 100) + .5
        low, high = values["black_point"] / 250, 1 - values["white_point"] / 250
        v = min(1.0, max(0.0, (v - low) / (high - low))) ** (2 ** (-values["gamma"] / 100))
        v += .006 * v * (1 - v) * (values["shadows"] * (1 - v) + values["highlights"] * v)
        table.append(round(255 * min(1.0, max(0.0, v + shift))))
    return table


def render(source: Image.Image, state: State, scale: float = 1.0) -> Image.Image:
    """``scale`` is preview size / original size, so previews match the export."""
    image = _geometry(source, state, scale)
    if state.size:
        image = image.resize((max(1, round(state.size[0] * scale)),
                              max(1, round(state.size[1] * scale))), Image.Resampling[state.resample.upper()])
    alpha = image.getchannel("A") if image.mode == "RGBA" else None
    image = image.convert("RGB")
    version = source.info.get("source_id")
    frame = (version, state.geometry, state.size, state.resample) if version else None
    if state.cutout and background.ready():  # found before the colour edits
        found = background.matte(image, frame)
        alpha = found if alpha is None else ImageChops.multiply(alpha, found)
    values = dict(zip(SLIDERS, state.values))
    if any(state.values):
        warm = values["temperature"] / 100 * .15
        image = image.point(_table(values, warm + values["tint"] / 2000)
                            + _table(values, -values["tint"] / 1000)
                            + _table(values, -warm + values["tint"] / 2000))
        image = ImageEnhance.Color(image).enhance(1 + values["saturation"] / 100)
    if values["red"] or values["green"] or values["blue"]:
        image = image.point([min(255, round(i * (1 + values[c] / 100)))
                             for c in ("red", "green", "blue") for i in range(256)])
    image = tone(image, state.curves, state.hsl)
    if values["hue"]:
        h, s, v = image.convert("HSV").split()
        shift = round(values["hue"] * 1.28)
        image = Image.merge("HSV", (h.point(lambda p: (p + shift) % 256), s, v)).convert("RGB")
    if values["vibrance"]:  # acts mostly on the muted colours
        muted = ImageChops.invert(image.convert("HSV").getchannel("S"))
        image = Image.composite(ImageEnhance.Color(image).enhance(1 + values["vibrance"] / 100), image, muted)
    if values["denoise"]:
        image = Image.blend(image, image.filter(ImageFilter.MedianFilter(3)), values["denoise"] / 100)
    if values["clarity"]:
        image = image.filter(ImageFilter.UnsharpMask(max(1, 30 * scale), round(values["clarity"] * .8), 0))
    if values["sharpness"]:
        image = image.filter(ImageFilter.UnsharpMask(max(.5, 2 * scale), values["sharpness"] * 2, 2))
    if state.filter == "Grayscale":
        image = image.convert("L").convert("RGB")
    elif state.filter == "Sepia":
        image = ImageOps.colorize(image.convert("L"), "#1e1208", "#fff0d2", mid="#a27c56")
    elif state.filter == "Invert":
        image = ImageOps.invert(image)
    elif state.filter == "Blur":
        image = image.filter(ImageFilter.GaussianBlur(4 * scale))
    elif state.filter == "Sharpen":
        image = image.filter(ImageFilter.UnsharpMask(radius=max(.5, 2 * scale), percent=150))
    if values["vignette"]:
        strength = values["vignette"] / 100
        mask = Image.radial_gradient("L").resize(image.size).point(
            lambda p: round(strength * 230 * (p / 255) ** 2))
        image = Image.composite(Image.new("RGB", image.size), image, mask)
    if alpha is not None:
        image.putalpha(alpha)
    return compose(image, state.layers, state.mask)


def _prepared(image: Image.Image, kind: str, keep: dict) -> tuple:
    if kind in ("JPEG", "BMP") and image.mode == "RGBA":  # no transparency: use white
        flat = Image.new("RGB", image.size, "white")
        flat.paste(image, mask=image.getchannel("A"))
        image = flat
    if kind in ("TIFF", "BMP", "GIF", "ICO"):
        keep = {k: v for k, v in keep.items() if k != "exif"}
    return image, keep


def quality_for(image: Image.Image, suffix: str, keep: dict, max_kb: int) -> int:
    """Highest JPEG/WebP quality that fits in ``max_kb``."""
    kind = FORMATS[suffix.lower()]
    image, keep = _prepared(image, kind, keep)
    low, high, best = 1, 100, 0
    while low <= high:
        middle, buffer = (low + high) // 2, io.BytesIO()
        image.save(buffer, kind, quality=middle, **keep)
        if buffer.tell() <= max_kb * 1024:
            best, low = middle, middle + 1
        else:
            high = middle - 1
    if not best:
        raise ValueError(f"Cannot fit in {max_kb} KB. Resize the picture first.")
    return best


def export(image: Image.Image, target: Path, keep: dict, quality: int = 92) -> None:
    """Write any of FORMATS; a failed write leaves any existing file untouched."""
    kind = FORMATS.get(target.suffix.lower())
    if kind is None:
        raise ValueError("Unsupported format. Use " + ", ".join(FORMATS))
    image, keep = _prepared(image, kind, keep)
    if kind == "ICO":
        image = image.copy()
        image.thumbnail((256, 256))
    handle, temp = tempfile.mkstemp(dir=target.parent, suffix=target.suffix)
    os.close(handle)
    try:
        image.save(temp, kind, quality=quality, optimize=True, **keep)
        os.replace(temp, target)
    finally:
        Path(temp).unlink(missing_ok=True)


PRESETS = {"Web JPEG (2048 px)": (".jpg", 2048, 82), "Social (1080 px)": (".jpg", 1080, 88),
           "Full-size PNG": (".png", 0, 92), "Small WebP (1280 px)": (".webp", 1280, 75)}


def watermark(image: Image.Image, text: str) -> Image.Image:
    sheet = Image.new("RGBA", image.size)
    edge = max(12, image.width // 35)
    ImageDraw.Draw(sheet).text((image.width - edge // 2, image.height - edge // 2), text,
                               (255, 255, 255, 170), font(edge), anchor="rd",
                               stroke_width=1, stroke_fill=(0, 0, 0, 170))
    result = Image.alpha_composite(image.convert("RGBA"), sheet)
    return result if image.mode == "RGBA" else result.convert("RGB")


def with_meta(keep: dict, meta: tuple) -> dict:
    if not meta:
        return keep
    exif = Image.Exif()
    if keep.get("exif"):
        exif.load(keep["exif"])
    for tag, text in meta:
        exif[tag] = text
    return {**keep, "exif": exif.tobytes()}


def free_name(folder: Path, stem: str, suffix: str) -> Path:
    target, n = folder / f"{stem}{suffix}", 2
    while target.exists():
        target, n = folder / f"{stem}-{n}{suffix}", n + 1
    return target


def save_project(path: Path, source: Path, state: State) -> None:
    data = {"version": 2, "sliders": SLIDERS, "source": str(source), "state": asdict(state)}
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(temp, path)


def load_project(path: Path) -> tuple[Path, State]:
    data = json.loads(path.read_text(encoding="utf-8"))
    s = {k: _tuples(v) for k, v in data["state"].items() if k != "layers"}
    old = data.get("sliders") or [n for n in SLIDERS if n not in ("red", "green", "blue")]
    named = dict(zip(old, s["values"]))
    s["values"] = tuple(named.get(n, 0) for n in SLIDERS)
    layers = tuple(Layer(**{k: _tuples(v) for k, v in d.items()}) for d in data["state"].get("layers", ()))
    return Path(data["source"]), State(**s, layers=layers)


def _tuples(value):
    return tuple(_tuples(v) for v in value) if isinstance(value, list) else value
