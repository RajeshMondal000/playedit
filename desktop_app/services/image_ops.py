"""Non-destructive image edits: a small state applied to an untouched original."""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

SLIDERS = ("brightness", "contrast", "saturation", "exposure", "temperature", "shadows", "highlights")
FILTERS = ("None", "Grayscale", "Sepia", "Invert", "Blur", "Sharpen")
TURNS = {"left": Image.Transpose.ROTATE_90, "right": Image.Transpose.ROTATE_270,
         "flip_h": Image.Transpose.FLIP_LEFT_RIGHT, "flip_v": Image.Transpose.FLIP_TOP_BOTTOM}


@dataclass(frozen=True)
class State:
    geometry: tuple = ()  # in order: ("left",) or ("crop", x0, y0, x1, y1) as fractions
    size: tuple | None = None  # output resize
    values: tuple = (0,) * len(SLIDERS)
    filter: str = "None"

    def turned(self, name: str) -> "State":
        size = self.size[::-1] if self.size and name in ("left", "right") else self.size
        return replace(self, geometry=(*self.geometry, (name,)), size=size)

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
        return image.convert("RGBA" if alpha else "RGB"), keep


def _geometry(image: Image.Image, state: State) -> Image.Image:
    for name, *box in state.geometry:
        if name != "crop":
            image = image.transpose(TURNS[name])
            continue
        w, h = image.size
        x0, y0 = min(round(box[0] * w), w - 1), min(round(box[1] * h), h - 1)
        image = image.crop((x0, y0, max(x0 + 1, round(box[2] * w)), max(y0 + 1, round(box[3] * h))))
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
    return w, h


def _table(values: dict, shift: float) -> list[int]:
    table = []
    for i in range(256):
        v = i / 255 * 2 ** (values["exposure"] / 100) + values["brightness"] / 200
        v = (v - .5) * (1 + values["contrast"] / 100) + .5
        v = min(1.0, max(0.0, v))
        v += .006 * v * (1 - v) * (values["shadows"] * (1 - v) + values["highlights"] * v)
        table.append(round(255 * min(1.0, max(0.0, v + shift))))
    return table


def render(source: Image.Image, state: State, scale: float = 1.0) -> Image.Image:
    """``scale`` is preview size / original size, so previews match the export."""
    image = _geometry(source, state)
    if state.size:
        image = image.resize((max(1, round(state.size[0] * scale)),
                              max(1, round(state.size[1] * scale))), Image.Resampling.LANCZOS)
    alpha = image.getchannel("A") if image.mode == "RGBA" else None
    image = image.convert("RGB")
    values = dict(zip(SLIDERS, state.values))
    if any(state.values):
        warm = values["temperature"] / 100 * .15
        image = image.point(_table(values, warm) + _table(values, 0) + _table(values, -warm))
        image = ImageEnhance.Color(image).enhance(1 + values["saturation"] / 100)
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
    if alpha is not None:
        image.putalpha(alpha)
    return image


def export(image: Image.Image, target: Path, keep: dict, quality: int = 92) -> None:
    """Write PNG, JPEG or WebP; a failed write leaves any existing file untouched."""
    kind = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}.get(target.suffix.lower())
    if kind is None:
        raise ValueError("Choose a .png, .jpg or .webp file name.")
    if kind == "JPEG" and image.mode == "RGBA":  # no transparency in JPEG: use white
        flat = Image.new("RGB", image.size, "white")
        flat.paste(image, mask=image.getchannel("A"))
        image = flat
    handle, temp = tempfile.mkstemp(dir=target.parent, suffix=target.suffix)
    os.close(handle)
    try:
        image.save(temp, kind, quality=quality, **keep)
        os.replace(temp, target)
    finally:
        Path(temp).unlink(missing_ok=True)
