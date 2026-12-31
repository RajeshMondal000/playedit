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

    def test_new_edits_compression_and_project(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Image.effect_noise((80, 60), 60).convert("RGB")
            state = ops.State(values=(10,) * len(ops.SLIDERS)).straightened(7).canvased(100, 90)
            for scale in (1.0, .5):
                result = ops.render(source, state, scale)
                self.assertEqual(result.size, (round(100 * scale), round(90 * scale)))
            self.assertEqual(ops.output_size(source.size, state), (100, 90))
            quality = ops.quality_for(result, ".jpg", {}, 2)
            target = Path(folder) / "a.jpg"
            ops.export(result, target, {}, quality)
            self.assertLessEqual(target.stat().st_size, 2048)
            for suffix in ops.FORMATS:
                ops.export(result, Path(folder) / f"b{suffix}", {})
            project = Path(folder) / "p.peimg"
            ops.save_project(project, target, state)
            self.assertEqual(ops.load_project(project), (target, state))
