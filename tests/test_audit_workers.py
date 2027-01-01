"""Folder scan/copy workers, batch export and the background-matte cache key."""
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image

from desktop_app.services import image_ops as ops
from desktop_app.services.file_ops import Collect, Transfer


class WorkerTests(unittest.TestCase):
    def test_collect_copy_and_cancel(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "src" / "in").mkdir(parents=True)
            (root / "src" / "in" / "a.mp3").write_bytes(b"x" * 10)
            (root / "out").mkdir()
            scan = Collect(root / "src", {".mp3"})
            scan.run()
            self.assertEqual(len(scan.files), 1)
            stopped = Transfer([str(root / "src")], root / "out", False)
            stopped.cancel.set()
            stopped.run()
            self.assertEqual(list((root / "out").iterdir()), [])
            Transfer([str(root / "src")], root / "out", False).run()
            self.assertTrue((root / "out" / "src" / "in" / "a.mp3").is_file())

    def test_export_reports_each_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            Image.new("RGBA", (20, 10), (0, 0, 0, 0)).save(root / "a.png")
            (root / "bad.png").write_bytes(b"no")
            options = dict(suffix=".jpg", edge=0, mark="", quality=90, limit=0,
                           background="black", folder=root)
            results = []
            ops.export_pictures([(root / n, ops.State(), None) for n in ("a.png", "bad.png")],
                                options, threading.Event(), lambda *_: None, results)
            self.assertEqual([bool(error) for _, _, error in results], [False, True])
            with Image.open(results[0][1]) as saved:
                self.assertLess(saved.getpixel((5, 5))[0], 10)

    def test_loaded_pictures_carry_a_file_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.png"
            Image.new("RGB", (8, 8)).save(path)
            self.assertEqual(ops.load(path)[0].info["source_id"][0], str(path))
