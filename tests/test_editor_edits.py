import subprocess
import tempfile
import unittest
from pathlib import Path

from desktop_app.runtime import find_tool
from desktop_app.services.export import Settings, build_command, extract_audio_command, probe
from desktop_app.services.projects import read_project, write_project


@unittest.skipUnless(find_tool("ffmpeg") and find_tool("ffprobe"), "FFmpeg needed")
class EditTests(unittest.TestCase):
    def test_edited_exports(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, srt, logo = root / "it's a, [test];.mkv", root / "s.srt", root / "logo.png"
            ffmpeg = [find_tool("ffmpeg"), "-v", "error"]
            srt.write_text("1\n00:00:00,100 --> 00:00:03,000\nhello\n")
            subprocess.run([*ffmpeg, "-f", "lavfi", "-i", "testsrc=d=4:s=320x180", "-f", "lavfi", "-i",
                            "sine=d=4", "-i", str(srt), "-map", "0", "-map", "1", "-map", "2",
                            "-c:a", "aac", str(source)], check=True)
            subprocess.run([*ffmpeg, "-f", "lavfi", "-i", "color=red:s=60x40", "-frames:v", "1",
                            str(logo)], check=True)
            info = probe(source)

            def run(name, build=build_command, clips=None, **edits):
                command, seconds = build(clips or [(info, [(1, 3)])], Settings(edits=edits), root / name)
                subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
                return seconds

            self.assertEqual(run("a.mp4", speed=2.0, brightness=10, contrast=120, blur=1, sharpen=20,
                                 grayscale=True, vignette=True, rotate=90, aspect="1:1", volume=50,
                                 normalize=True, fade_in=0.2, fade_out=0.2, subs="burn",
                                 image=str(logo), cover=True, fit="fill", size="1080x1080"), 1.0)
            self.assertEqual((probe(root / "a.mp4").width, probe(root / "a.mp4").height), (1080, 1080))
            run("b.mkv", subs="burn", sub_file=str(srt), crop_left=10, audio_file=str(source),
                text_image=str(logo), text="x", speed=0.25)
            run("c.mkv", clips=[(info, [(0, info.duration)])], subs="copy", mute=True)
            run("d.gif")
            run("e.mp3", extract_audio_command, speed=1.5)
            with self.assertRaises(ValueError):
                run("f.mp4", subs="copy")

    def test_project_file_follows_moved_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            old, new = Path(folder) / "old", Path(folder) / "new"
            old.mkdir()
            (old / "v.mp4").write_text("")
            write_project(old / "p.playedit", {"clips": [{"path": str(old / "v.mp4")}]})
            old.rename(new)
            clip = read_project(new / "p.playedit")["clips"][0]
            self.assertEqual(Path(clip["path"]), new / "v.mp4")
