import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from desktop_app.services import export
from desktop_app.services.projects import load_slots


class HardeningTests(unittest.TestCase):
    def test_damaged_project_fields_are_cleaned(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "p.json"
            path.write_text(json.dumps([
                {"clips": "oops"},
                {"clips": [{"path": "a", "markers": ["x", 3], "mode": 9}, 5], "current": "1"}]))
            first, second = load_slots(path)[:2]
        self.assertIsNone(first)
        self.assertEqual(second["clips"], [{"path": "a", "markers": [3], "mode": "cut",
                                            "selected": [], "preset": None}])
        self.assertNotIn("current", second)

    def test_impossible_target_size_is_reported(self):
        info = export.MediaInfo("a.mp4", 600.0, 640, 360, 30, False)
        settings = export.Settings(mode="size", target_mb=1)
        with mock.patch.object(export, "_tool", lambda name: name):
            with self.assertRaisesRegex(ValueError, "at least 3.7 MB"):
                export.build_command([(info, [(0, 600)])], settings, "out.mp4")
