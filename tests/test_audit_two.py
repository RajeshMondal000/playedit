import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from desktop_app.pages.editor_page import EditorPage
from desktop_app.runtime import find_tool
from desktop_app.services import effects
from desktop_app.services.export import MediaInfo, Settings, build_command, probe
from desktop_app.services.projects import load_slots, read_project
from desktop_app.widgets.background import run_in_background

APP = QApplication.instance() or QApplication([])


class GeometryTests(unittest.TestCase):
    def test_one_custom_side_keeps_the_shape(self):
        wide = effects.clean_edits({"out_w": 640})
        tall = effects.clean_edits({"out_h": 720})
        self.assertEqual(effects.geometry(wide, 1920, 1080, 0), (640, 360))
        self.assertEqual(effects.geometry(tall, 1920, 1080, 0), (1280, 720))
        self.assertIn("scale=640:360", effects.preview_filters({"out_w": 640}, 1920, 1080, 30))

    def test_unsupported_10_bit_is_refused(self):
        info = MediaInfo("a.mp4", 5, 320, 240, 30, False)
        with mock.patch.object(effects, "pixel_formats", return_value=("yuv420p",)):
            with self.assertRaisesRegex(ValueError, "10-bit"):
                build_command([(info, [(0, 5)])], Settings(ten_bit=True), "o.mp4")


@unittest.skipUnless(find_tool("ffmpeg"), "FFmpeg is needed")
class EditorTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.video = self.folder / "a.mp4"
        self.ffmpeg("-f", "lavfi", "-i", "testsrc=s=320x240:d=4", "-f", "lavfi", "-i", "sine=d=4",
                    "-shortest", "-pix_fmt", "yuv420p", str(self.video))
        self.editor = EditorPage()
        self.editor._engine_failed = True  # no libmpv needed here
        self.editor.project_file = self.folder / "slots.json"
        self.addCleanup(self.editor.shutdown)

    def ffmpeg(self, *args):
        subprocess.run([find_tool("ffmpeg"), "-v", "error", "-y", *args], check=True)

    def load(self):
        self.editor.add_files([self.video])
        self.wait(lambda: self.editor.clips and not self.editor.ingest.busy)

    def wait(self, done):
        deadline = time.monotonic() + 30
        while not done():
            APP.processEvents()
            time.sleep(0.02)
            self.assertLess(time.monotonic(), deadline)

    def test_autosave_during_the_first_import(self):
        self.editor.ingest._timer.timeout.disconnect()  # results are never collected
        self.editor.add_files([self.video])
        self.editor.autosave()
        saved = [s for s in load_slots(self.editor.project_file) if s]
        self.assertEqual([c["path"] for c in saved[0]["clips"]], [str(self.video)])

    def test_save_as_becomes_the_open_project(self):
        self.load()
        target = self.folder / "mine.playedit"
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")), \
                mock.patch("desktop_app.editor.project_manager.add_recent_project"):
            self.editor.save_as()
        self.editor.clip.markers.append(2.0)
        self.editor.clip.selected.append(False)
        self.editor.autosave()
        self.assertEqual(read_project(target)["clips"][0]["markers"], [2.0])
        copies = [s for s in load_slots(self.editor.project_file) if s and s.get("file")]
        self.assertEqual(len(copies), 1)

        # restoring the recovery copy links the file again, unless the file is newer
        for newer, expected in ((0, target), (-100, None)):
            data = {**copies[0], "stamp": copies[0]["stamp"] + newer}
            self.editor.open_project(data, 0)
            self.wait(lambda: not self.editor.ingest.busy)
            self.assertEqual(self.editor._file, expected)

    def test_replacement_audio_follows_the_speed(self):
        tone = self.folder / "beeps.wav"  # silent for 2 s, then a tone
        self.ffmpeg("-f", "lavfi", "-i", "sine=d=2", "-af", "adelay=2000:all=1", str(tone))
        out = self.folder / "out.mp4"
        command, seconds = build_command(
            [(probe(self.video), [(0, 4)])],
            Settings(edits={"speed": 2.0, "audio_file": str(tone)}), out)
        subprocess.run(command, check=True, capture_output=True)
        level = subprocess.run(
            [find_tool("ffmpeg"), "-ss", "1.2", "-i", str(out), "-af", "volumedetect", "-vn",
             "-f", "null", "-"], capture_output=True, text=True).stderr
        self.assertEqual(seconds, 2)
        # at 2x the tone starts at 1 s; unchanged speed would leave only silence
        self.assertGreater(float(level.split("max_volume:")[1].split()[0]), -40)

    def test_audio_profile_uses_its_bitrate(self):
        self.load()
        out = str(self.folder / "o.mp3")
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(out, "")), \
                mock.patch.object(self.editor, "start") as start:
            self.editor.apply_profile("Audio only (MP3)")
        self.assertEqual(start.call_args.args[1].audio_kbps, 192)

    def test_a_job_that_cannot_start_does_not_drop_the_queue(self):
        self.editor._jobs = [("job",)]
        self.editor._target = self.editor._part = self.folder / "x.mp4"
        self.editor.queue_status = {}
        from PySide6.QtCore import QProcess
        with mock.patch.object(self.editor, "next_job") as following, \
                mock.patch.object(QMessageBox, "warning"):
            self.editor.job_error(QProcess.ProcessError.FailedToStart)
        following.assert_called_once()
        self.assertEqual(len(self.editor._jobs), 1)
        self.editor._jobs = []

    def test_background_work_reports_each_item(self):
        results = run_in_background(None, "x", [self.video, self.folder / "no.mp4"], probe)
        self.assertEqual(results[0][1].width, 320)
        self.assertIsInstance(results[1][1], Exception)


if __name__ == "__main__":
    unittest.main()
