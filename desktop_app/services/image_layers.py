"""Layers, masks, curves, HSL and perspective. Positions are fractions of the canvas."""
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

BANDS = ("Red", "Yellow", "Green", "Cyan", "Blue", "Magenta")


@dataclass(frozen=True)
class Layer:
    kind: str  # image, text, rectangle, ellipse, line, paint
    name: str
    content: str = ""  # text, or image path
    colour: str = "#ffffff"
    x: float = .5
    y: float = .5
    size: float = .3  # fraction of canvas width
    angle: float = 0
    opacity: int = 100
    visible: bool = True
    strokes: tuple = ()  # (colour or "" to erase, width, ((x, y), ...))


def _strokes(image, strokes):
    w, h = image.size
    for colour, width, points in strokes:
        xy = [(x * w, y * h) for x, y in points]
        px = max(1, round(width * w))
        draw = ImageDraw.Draw(image)  # RGBA drawing replaces pixels, so it erases too
        fill = colour or (0, 0, 0, 0)
        draw.line(xy, fill=fill, width=px, joint="curve")
        for x, y in (xy[0], xy[-1]):
            draw.ellipse((x - px / 2, y - px / 2, x + px / 2, y + px / 2), fill=fill)


@lru_cache(maxsize=4)
def _picture(path):
    with Image.open(path) as opened:
        return ImageOps.exif_transpose(opened).convert("RGBA")


def font(size):
    try:
        return ImageFont.truetype("arial.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


def _item(layer, width):
    target = max(1, round(layer.size * width))
    if layer.kind == "image":
        picture = _picture(layer.content)
        return picture.resize((target, max(1, round(target * picture.height / picture.width))))
    if layer.kind == "text":  # size is the width of the whole text block
        probe = ImageDraw.Draw(Image.new("L", (1, 1)))
        box = probe.multiline_textbbox((0, 0), layer.content, font=font(100))
        f = font(max(1, round(100 * target / max(1, box[2] - box[0]))))
        box = probe.multiline_textbbox((0, 0), layer.content, font=f)
        item = Image.new("RGBA", (max(1, int(box[2] - box[0])), max(1, int(box[3] - box[1]))))
        ImageDraw.Draw(item).multiline_text((-box[0], -box[1]), layer.content, layer.colour, f)
        return item
    height = max(2, target // 20) if layer.kind == "line" else target
    item = Image.new("RGBA", (target, height))
    draw = ImageDraw.Draw(item)
    shape = draw.ellipse if layer.kind == "ellipse" else draw.rectangle
    shape((0, 0, target - 1, height - 1), fill=layer.colour)
    return item


def compose(base, layers, mask):
    if not layers and not mask:
        return base
    result = base.convert("RGBA")
    _strokes(result, mask)
    for layer in layers:
        if not layer.visible:
            continue
        sheet = Image.new("RGBA", result.size)
        if layer.kind != "paint":
            item = _item(layer, result.width)
            if layer.angle:
                item = item.rotate(-layer.angle, Image.Resampling.BICUBIC, expand=True)
            sheet.paste(item, (round(layer.x * result.width - item.width / 2),
                               round(layer.y * result.height - item.height / 2)))
        _strokes(sheet, layer.strokes)
        if layer.opacity < 100:
            sheet.putalpha(sheet.getchannel("A").point(lambda a: a * layer.opacity // 100))
        result.alpha_composite(sheet)
    return result


def curve_table(points):
    if not points:
        return list(range(256))
    pts = sorted(points)
    pts = [(0, pts[0][1]), *pts, (255, pts[-1][1])]
    table = []
    for i in range(256):
        (x0, y0), (x1, y1) = next((a, b) for a, b in zip(pts, pts[1:]) if a[0] <= i <= b[0])
        table.append(round(y0 + (y1 - y0) * (i - x0) / max(1, x1 - x0)))
    return table


def tone(image, curves, hsl):
    """RGB curve then per-channel curves, followed by per-colour-band HSL."""
    if any(curves):
        master = curve_table(curves[0])
        image = image.point([curve_table(c)[v] for c in curves[1:] for v in master])
    if not any(hsl):
        return image
    h, s, v = image.convert("HSV").split()
    original = h
    for band in range(6):
        dh, ds, dl = hsl[band * 3:band * 3 + 3]
        if not (dh or ds or dl):
            continue
        centre = band * 256 / 6
        weight = [max(0, 1 - min(abs(i - centre), 256 - abs(i - centre)) / (256 / 6)) for i in range(256)]
        mask = original.point([round(255 * k) for k in weight])
        if dh:
            h = ImageChops.add_modulo(h, original.point([round(k * dh * .43) % 256 for k in weight]))
        if ds:
            s = Image.composite(s.point(lambda p: round(p * (1 + ds / 100))), s, mask)
        if dl:
            v = Image.composite(v.point(lambda p: round(p * (1 + dl / 200))), v, mask)
    return Image.merge("HSV", (h, s, v)).convert("RGB")


def perspective(image, corners):
    """Stretch the quad (top-left, top-right, bottom-right, bottom-left) to the full frame."""
    w, h = image.size
    rows = []
    for (x, y), (u, v) in zip(((0, 0), (w, 0), (w, h), (0, h)), corners):
        u, v = u * w, v * h
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y, u], [0, 0, 0, x, y, 1, -v * x, -v * y, v]]
    for c in range(8):
        pivot = max(range(c, 8), key=lambda r: abs(rows[r][c]))
        rows[c], rows[pivot] = rows[pivot], rows[c]
        if abs(rows[c][c]) < 1e-9:
            return image
        rows[c] = [n / rows[c][c] for n in rows[c]]
        for r in range(8):
            if r != c:
                rows[r] = [a - rows[r][c] * b for a, b in zip(rows[r], rows[c])]
    return image.transform((w, h), Image.Transform.PERSPECTIVE, [r[8] for r in rows],
                           Image.Resampling.BICUBIC)
