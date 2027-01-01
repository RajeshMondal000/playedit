"""Gaps named by the audit: routing, transitions, cancellation, parity, encoders, navigation."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PIL import Image, ImageChops, ImageStat
from PySide6.QtWidgets import QApplication

from desktop_app.runtime import find_tool
from desktop_app.services import effects, music
from desktop_app.services import image_ops as ops
from desktop_app.services.export import Settings, build_command, probe
from desktop_app.services.file_ops import Transfer
from desktop_app.services.image_layers import Layer, compose
from desktop_app.services.transitions import Transitions
from desktop_app.window.navigation import NavigationMixin

app = QApplication.instance() or QApplication([])
FFMPEG = find_tool("ffmpeg")
ROOT = Path(__file__).resolve().parent.parent


class Folder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)


class DropTests(unittest.TestCase):
    def test_every_file_reaches_its_tool(self):
        window = mock.Mock()
        NavigationMixin.open_by_type(window, ["a.png", "b.mp4", "c.mp3", "d.peimg", "e.playedit"])
        window.open_images.assert_called_once_with(["a.png", "d.peimg"])
        window.player_page.open_paths.assert_called_once_with(["b.mp4", "c.mp3"])
        window.open_project_file.assert_called_once_with("e.playedit")


class TransitionTests(unittest.TestCase):
    def make(self, mode, position):
        controller = mock.Mock(is_loaded=True, is_paused=False, duration=100.0, position=position)
        controller.get_property.return_value = ""
        upcoming = NS(path=Path("b.mp3"), name="b")
        playlist = NS(current="a", _gap=None, next=lambda auto: upcoming)
        from PySide6.QtCore import QObject
        player = QObject()
        vars(player).update(controller=controller, playlist=playlist, current_file=Path("a.mp3"),
                            volume_slider=NS(value=lambda: 80), _muted=False,
                            tracker=NS(position=5.0), _play_item=mock.Mock())
        transitions = Transitions(player, mode)
        transitions.timer.stop()
        return transitions, controller, player

    def test_gapless_preloads_the_next_song_once(self):
        transitions, controller, _ = self.make(0, 95.0)
        transitions._step()
        transitions._step()
        controller.queue_next.assert_called_once_with(Path("b.mp3"))

    def test_crossfade_starts_and_stop_restores_volume(self):
        transitions, controller, player = self.make(3, 95.0)
        with mock.patch("desktop_app.services.transitions.load_mpv_module") as mpv:
            transitions._step()  # prepares the outgoing copy
            controller.position = 98.0
            transitions._step()
        tail = mpv.return_value.MPV.return_value
        self.assertFalse(tail.pause)
        player._play_item.assert_called_once()
        controller.set_volume.assert_called_with(0)
        transitions.stop_fade()
        controller.set_volume.assert_called_with(80)


class ScanTests(Folder):
    def test_large_library_is_found_and_cancels(self):
        for folder in range(20):
            (self.folder / str(folder)).mkdir()
            for song in range(100):
                (self.folder / str(folder) / f"{song}.mp3").touch()
        self.assertEqual(len(music.audio_files([self.folder])), 2000)
        calls = iter([False, False])
        self.assertLess(len(music.audio_files([self.folder], lambda: next(calls, True))), 2000)

    def test_running_probe_is_killed_on_cancel(self):
        started = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            music._run([sys.executable, "-c", "import time; time.sleep(20)"], lambda: True)
        self.assertLess(time.monotonic() - started, 5)


class TransferTests(Folder):
    def test_cancel_removes_the_half_copy_and_keeps_the_source(self):
        source, target = self.folder / "big.bin", self.folder / "out"
        source.write_bytes(b"x" * (4 << 20))
        target.mkdir()
        for move in (False, True):
            job = Transfer([source], target, move)
            job.progress.connect(lambda percent, _: percent >= 0 and job.cancel.set())
            with mock.patch("os.rename", side_effect=OSError):  # as across drives
                job.run()
            self.assertEqual(list(target.iterdir()), [])
            self.assertEqual(source.stat().st_size, 4 << 20)


class ImageTests(Folder):
    def test_large_picture_exports_at_full_size(self):
        picture = ops.render(Image.new("RGB", (8000, 6000), "red"), ops.State().turned("right"))
        ops.export(picture, self.folder / "big.jpg", {})
        with Image.open(self.folder / "big.jpg") as saved:
            self.assertEqual(saved.size, (6000, 8000))

    def test_layer_order_visibility_and_opacity(self):
        base = Image.new("RGB", (100, 100), "black")
        red = Layer("rectangle", "r", colour="#ff0000", size=.5)
        blue = Layer("rectangle", "b", colour="#0000ff", size=.5)
        middle = lambda *layers: compose(base, layers, ()).convert("RGB").getpixel((50, 50))
        self.assertEqual(middle(red, blue), (0, 0, 255))
        self.assertEqual(middle(blue, red), (255, 0, 0))
        hidden = Layer("rectangle", "h", colour="#0000ff", size=.5, visible=False)
        self.assertEqual(middle(red, hidden), (255, 0, 0))
        half = Layer("rectangle", "o", colour="#ff0000", size=.5, opacity=50)
        self.assertAlmostEqual(middle(half)[0], 127, delta=2)


@unittest.skipUnless(FFMPEG and find_tool("ffprobe"), "FFmpeg needed")
class VideoTests(Folder):
    def run_ffmpeg(self, *args):
        subprocess.run([FFMPEG, "-v", "error", "-y", *map(str, args)], check=True,
                       stdin=subprocess.DEVNULL)

    def test_export_looks_like_the_preview(self):
        source, out = self.folder / "in.mp4", self.folder / "out.mp4"
        self.run_ffmpeg("-f", "lavfi", "-i", "testsrc=s=320x240:d=1", "-pix_fmt", "yuv420p", source)
        edits = {"flip_h": True, "grayscale": True, "brightness": 10}
        info = probe(source)
        command, _ = build_command([(info, [(0, info.duration)])],
                                   Settings(crf=12, edits=edits), out)
        subprocess.run(command, check=True, capture_output=True, stdin=subprocess.DEVNULL)
        self.run_ffmpeg("-i", source, "-vf", effects.preview_filters(edits, 320, 240, 25),
                        "-frames:v", "1", self.folder / "preview.png")
        self.run_ffmpeg("-i", out, "-frames:v", "1", self.folder / "export.png")
        with Image.open(self.folder / "preview.png") as a, Image.open(self.folder / "export.png") as b:
            difference = ImageStat.Stat(ImageChops.difference(a.convert("L"), b.convert("L")))
        self.assertLess(difference.mean[0], 5)

    def test_every_working_hardware_encoder_accepts_its_quality_options(self):
        found = effects.hardware_encoders()
        if not found:
            self.skipTest("no hardware encoder on this machine")
        for encoder in found:
            with self.subTest(encoder):
                self.run_ffmpeg("-f", "lavfi", "-i", "color=s=256x256:d=0.2", "-c:v", encoder,
                                *effects.quality_args(encoder, 23), "-pix_fmt", "yuv420p",
                                self.folder / f"{encoder}.mp4")


class NavigationTests(unittest.TestCase):
    def test_every_page_and_back_again(self):
        from desktop_app.main_window import MainWindow
        from desktop_app.pages.player_page import PlayerPage
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home, \
                mock.patch.dict(os.environ, {"HOME": home, "APPDATA": home, "LOCALAPPDATA": home}), \
                mock.patch.object(PlayerPage, "_initialize_controller", lambda self: None):
            window = MainWindow()
            self.addCleanup(window.deleteLater)
            steps = [window.show_player, window.show_music, window.show_image_editor,
                     window.show_editor, window.show_home]
            seen = []
            for step in steps:
                step()
                seen.append(window.stack.currentWidget())
            self.assertEqual(len(set(seen)), 5)
            for page in reversed(seen[:-1]):
                window.travel(False)
                self.assertIs(window.stack.currentWidget(), page)
            window.close()


class InstallerTests(unittest.TestCase):
    def test_every_opened_format_is_offered_by_the_installer(self):
        from desktop_app.playlist.service import AUDIO_EXT
        from desktop_app.services.tracks import IMAGES
        text = (ROOT / "installer.iss").read_text(encoding="utf-8")
        for extension in (*AUDIO_EXT, *IMAGES, ".peimg", ".playedit"):
            self.assertIn(f"\\{extension}", text)


if __name__ == "__main__":
    unittest.main()
