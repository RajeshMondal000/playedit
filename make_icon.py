"""Turn a square PNG into a multi-size assets/icon.ico. Usage: python make_icon.py assets/logo.png

Windows picks the closest stored size. With only a 256 px image it shrinks that
itself for menus and the taskbar, which looks jagged.
"""
import struct
import sys

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRect, Qt
from PySide6.QtGui import QImage

SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def trimmed(image: QImage) -> QImage:
    """Cut away empty margins (keeping it square), so small icons stay legible."""
    image = image.convertToFormat(QImage.Format.Format_ARGB32)
    xs, ys = [], []
    for y in range(image.height()):
        for x in range(image.width()):
            if image.pixelColor(x, y).alpha() > 16:
                xs.append(x)
                ys.append(y)
    if not xs:
        return image
    side = max(max(xs) - min(xs), max(ys) - min(ys)) + 1
    side = round(side * 1.04)
    return image.copy(QRect((min(xs) + max(xs) + 1 - side) // 2,
                            (min(ys) + max(ys) + 1 - side) // 2, side, side))


def png(image: QImage, size: int) -> bytes:
    # Halve step by step first: one big jump skips pixels and aliases.
    while image.width() >= size * 2:
        image = image.scaled(image.width() // 2, image.height() // 2,
                             Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    image = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return data.data()


def main(source: str) -> None:
    image = QImage(source)
    if image.isNull():
        raise SystemExit(f"Could not read {source}")
    image = trimmed(image)
    images = [png(image, size) for size in SIZES]
    offset = 6 + 16 * len(SIZES)
    entries = b""
    for size, data in zip(SIZES, images):
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    with open("assets/icon.ico", "wb") as out:
        out.write(struct.pack("<HHH", 0, 1, len(SIZES)) + entries + b"".join(images))
    print("Saved assets/icon.ico")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "assets/logo.png")
