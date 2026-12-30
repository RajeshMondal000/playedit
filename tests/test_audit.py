import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from desktop_app.runtime import find_tool
from desktop_app.services.export import Settings, build_command, probe
from desktop_app.services.projects import clean
from desktop_app.services.subtitles import SubtitleService


class AuditTests(unittest.TestCase):
    def test_bad_preset_is_dropped(self):
        for preset in ([["x"], 1], [[0] * 5, 1], [None, 1]):
            self.assertIsNone(clean({"clips": [{"path": "a", "preset": preset}]})["clips"][0]["preset"])

    def test_track_memory_round_trip(self):
        first, second = SubtitleService(), SubtitleService()
        first.memory(Path("a.mkv")).update(sid=2, delay=0.5)
        second.load(first.dump())
        self.assertEqual(second.memory(Path("a.mkv")), first.memory(Path("a.mkv")))

    @unittest.skipUnless(find_tool("ffmpeg") and find_tool("ffprobe"), "FFmpeg needed")
    def test_export_keeps_tracks_surround_and_subtitles(self):
        with tempfile.TemporaryDirectory() as folder:
            source, out, srt = (Path(folder) / n for n in ("in.mkv", "out.mkv", "s.srt"))
            srt.write_text("1\n00:00:00,100 --> 00:00:01,000\nhi\n")
            subprocess.run([find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc=d=2:s=160x90",
                            "-f", "lavfi", "-i", "anullsrc=cl=5.1", "-i", str(srt), "-map", "0",
                            "-map", "1", "-map", "1", "-map", "2", "-t", "2", "-c:a", "aac",
                            str(source)], check=True)
            info = probe(source)
            for codec in ("aac", "libopus"):
                command, _ = build_command([(info, [(0, 1)])], Settings(
                    audio_codec=codec, all_audio=True, surround=True, fps=24), out)
                subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
                self.assertEqual(probe(out).channels, (6, 6))
            command, _ = build_command([(info, [(0, 2)])], Settings(mode="copy", subtitles=True), out)
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
            self.assertIn("Subtitle", str(probe(out).details))


if __name__ == "__main__":
    unittest.main()
