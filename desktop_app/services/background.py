"""Local background removal with the IS-Net model. Pictures never leave the computer."""
from __future__ import annotations

import hashlib
import importlib.util
import os
import threading
import urllib.request
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from desktop_app.runtime import data_dir

URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx"
SHA256 = "60920e99c45464f2ba57bee2ad08c919a52bbf852739e96947fbb4358c0d964a"
MEGABYTES = 179
SIDE = 1024

_lock = threading.Lock()
_session = None
_done: list = []  # (32 x 32 fingerprint, shape, matte): previews and exports reuse the work


def model_path() -> Path:
    return data_dir() / "models" / "isnet-general-use.onnx"


def installed() -> bool:
    return all(importlib.util.find_spec(name) for name in ("onnxruntime", "numpy"))


def ready() -> bool:
    return installed() and model_path().is_file()


def download(cancel=None, target: Path | None = None) -> bool:
    """Fetch the model once; kept only if its checksum matches. False when cancelled."""
    target = target or model_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    part, digest = target.with_name(target.name + ".part"), hashlib.sha256()
    try:
        with urllib.request.urlopen(URL, timeout=60) as response, open(part, "wb") as stream:
            while block := response.read(1 << 18):
                if cancel is not None and cancel.is_set():
                    return False
                stream.write(block)
                digest.update(block)
        if digest.hexdigest() != SHA256:
            raise ValueError("The downloaded model is damaged. Please try again.")
        os.replace(part, target)
        return True
    finally:
        part.unlink(missing_ok=True)


def _infer(image: Image.Image) -> Image.Image:
    global _session
    import numpy as np
    import onnxruntime

    if _session is None:
        _session = onnxruntime.InferenceSession(str(model_path()),
                                                providers=["CPUExecutionProvider"])
    small = image.resize((SIDE, SIDE), Image.Resampling.LANCZOS)
    pixels = np.asarray(small, dtype=np.float32) / 255.0 - 0.5
    out = _session.run(None, {_session.get_inputs()[0].name:
                              pixels.transpose(2, 0, 1)[None]})[0][0, 0]
    out = (out - out.min()) / max(float(out.max() - out.min()), 1e-6)
    return Image.fromarray((out * 255).astype("uint8"), "L")


def matte(image: Image.Image) -> Image.Image:
    """How solid each pixel stays: white subject on a black background."""
    image = image.convert("RGB")
    key = image.resize((32, 32), Image.Resampling.BOX)
    shape = image.width / image.height
    with _lock:
        for other, ratio, found in _done:
            if abs(ratio - shape) < .02 and max(
                    ImageStat.Stat(ImageChops.difference(key, other)).mean) < 2:
                break
        else:
            found = _infer(image)
            _done.append((key, shape, found))
            del _done[:-4]
    return found.resize(image.size, Image.Resampling.BILINEAR)
