import subprocess
import tempfile
import unittest
from pathlib import Path

from desktop_app.editor.models import Clip
from desktop_app.runtime import find_tool
from desktop_app.services import effects
from desktop_app.services.export import (
    MediaInfo, Settings, build_command, extract_audio_command, probe)


def clip(markers=(), speeds=(1.0,), selected=None, mode="cut"):
    item = Clip(MediaInfo("a.mp4", 10, 320, 240, 30, True))
    item.markers[:], item.speeds[:], item.mode = list(markers), list(speeds), mode
    item.selected[:] = selected or [False] * (len(markers) + 1)
    return item


class PieceTests(unittest.TestCase):
    def test_equal_speeds_join_and_different_ones_split(self):
        self.assertEqual(clip([4], [1, 1]).pieces(), [(0.0, 10, 1)])
        self.assertEqual(clip([4], [1, 2]).pieces(), [(0.0, 4, 1), (4, 10, 2)])

    def test_removed_sections_are_not_joined(self):
        item = clip([3, 6], [2, 1, 2], [False, True, False])
        self.assertEqual(item.pieces(), [(0.0, 3, 2), (6, 10, 2)])

    def test_undo_state_keeps_speeds(self):
        item = clip([4], [1, 2])
        state = item.state()
        item.speeds[0] = 4
        item.restore(state)
        self.assertEqual(item.speeds, [1, 2])


@unittest.skipUnless(find_tool("ffmpeg"), "FFmpeg is needed")
class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.source = str(Path(cls.folder.name) / "a.mp4")
        subprocess.run([find_tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:d=6",
                        "-f", "lavfi", "-i", "sine=d=6", "-shortest", "-pix_fmt", "yuv420p", cls.source],
                       check=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def export(self, clips, **options):
        target = str(Path(self.folder.name) / "out.mp4")
        command, seconds = build_command(clips, Settings(**options), target)
        subprocess.run([command[0], "-y", *command[1:]], check=True, capture_output=True)
        return probe(target), seconds

    def test_section_speed_changes_the_length(self):
        info = probe(self.source)
        result, seconds = self.export([(info, [(0, 2, 1.0), (2, 4, 2.0), (4, 6, 0.25)])])
        self.assertAlmostEqual(seconds, 11)
        self.assertAlmostEqual(result.duration, 11, delta=0.2)

    def test_section_speed_with_transition_and_overall_speed(self):
        info = probe(self.source)
        result, seconds = self.export([(info, [(0, 3, 0.5), (3, 6, 2.0)])],
                                      edits={"speed": 1.5, "transition": "fade", "transition_s": 0.5})
        self.assertAlmostEqual(seconds, (6 + 1.5 - 0.5) / 1.5)
        self.assertAlmostEqual(result.duration, seconds, delta=0.2)

    def test_copy_mode_refuses_section_speed(self):
        with self.assertRaises(ValueError):
            build_command([(probe(self.source), [(0, 2, 2.0)])], Settings(mode="copy"), "o.mp4")

    def test_extracted_audio_follows_section_speed(self):
        command, seconds = extract_audio_command(
            [(probe(self.source), [(0, 2, 2.0), (2, 4, 1.0)])], Settings(),
            str(Path(self.folder.name) / "o.wav"))
        subprocess.run(command, check=True, capture_output=True)
        self.assertEqual(seconds, 3)

    @unittest.skipUnless(effects.can_tonemap(), "FFmpeg without zscale")
    def test_hdr_is_converted_to_sdr(self):
        for transfer in effects.HDR_TRANSFERS:
            source = str(Path(self.folder.name) / f"{transfer}.mp4")
            subprocess.run(
                [find_tool("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:d=1",
                 "-vf", "format=yuv420p10le", "-c:v", "libx265", "-color_primaries", "bt2020",
                 "-color_trc", transfer, "-colorspace", "bt2020nc", source], check=True)
            info = probe(source)
            self.assertEqual(info.color[0], transfer)
            result, _ = self.export([(info, [(0, 1)])])
            self.assertEqual(result.color, ("bt709", "bt709", "bt709"))
            self.export([(info, [(0, 1)])], edits={"cover": True})  # the cover is converted too


if __name__ == "__main__":
    unittest.main()
