import tempfile
import unittest
from pathlib import Path

from PIL import Image

from desktop_app.services import image_ops as ops


class ImageOpsTests(unittest.TestCase):
    def test_edit_and_export_keep_original_and_alpha(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.png"
            Image.new("RGBA", (40, 20), (200, 10, 10, 128)).save(path)
            before = path.read_bytes()
            source, keep = ops.load(path)
            state = ops.State().turned("right").cropped((0, 0, 1, .5))
            self.assertEqual(ops.output_size(source.size, state), (20, 20))
            result = ops.render(source, state)
            self.assertEqual((result.size, result.getpixel((0, 0))[3]), ((20, 20), 128))
            for name in ("b.png", "b.jpg", "b.webp"):
                ops.export(result, Path(folder) / name, keep)
            self.assertEqual(path.read_bytes(), before)
