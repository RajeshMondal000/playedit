"""Turn a square PNG into assets/icon.ico. Usage: python make_icon.py my_logo.png"""
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

image = QImage(sys.argv[1] if len(sys.argv) > 1 else "assets/logo.png")
if image.isNull() or image.width() != image.height():
    raise SystemExit("Give a square PNG, ideally 512x512.")
small = image.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio,
                     Qt.TransformationMode.SmoothTransformation)
if not small.save("assets/icon.ico"):
    raise SystemExit("Could not write assets/icon.ico")
print("Saved assets/icon.ico")
