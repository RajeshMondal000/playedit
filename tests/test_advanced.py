import subprocess
import tempfile
import unittest
from pathlib import Path

from desktop_app.runtime import find_tool
from desktop_app.services.export import Settings, build_command, probe
from desktop_app.styles import accented, set_accent


class AdvancedTests(unittest.TestCase):
    def test_accent(self):
        set_accent("blue")
        self.assertNotIn("#1fb58a", accented("a: #1fb58a;"))
        set_accent("green")
        self.assertEqual(accented("a: #1fb58a;"), "a: #1fb58a;")

    @unittest.skipUnless(find_tool("ffmpeg") and find_tool("ffprobe"), "FFmpeg needed")
    def test_advanced_exports(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, song = root / "v.mp4", root / "m.mp3"
            ffmpeg = [find_tool("ffmpeg"), "-v", "error"]
            subprocess.run([*ffmpeg, "-f", "lavfi", "-i", "testsrc=d=6:s=320x180", "-f", "lavfi", "-i",
                            "sine=d=6", str(source)], check=True)
            subprocess.run([*ffmpeg, "-f", "lavfi", "-i", "sine=f=200:d=1", str(song)], check=True)
            info = probe(source)
            command, seconds = build_command([(info, [(0, 3), (3, 6)])], Settings(edits=dict(
                transition="fadeblack", transition_s=1.0, reverse=True, stabilize=True,
                temperature=30, tint=10, exposure=20, shadows=30, highlights=-30, curve="vintage",
                pip_file=str(source), key_color="green", key_bg=str(source), music=str(song))),
                root / "out.mp4")
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
            self.assertEqual(seconds, 5)
            self.assertAlmostEqual(probe(root / "out.mp4").duration, 5, delta=0.2)
