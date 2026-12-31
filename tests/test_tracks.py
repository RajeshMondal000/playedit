import tempfile
import unittest
from pathlib import Path

from desktop_app.services import projects, tracks
from desktop_app.services.export import Settings, build_command
from tests.test_speed_hdr import clip


class TrackTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "music.mp3"
        self.path.write_bytes(b"x")

    def item(self):
        return tracks.new_item("A2", self.path, "audio", 2, 8, True)

    def test_split_keeps_source_position(self):
        first, second = tracks.split(self.item(), 5)
        self.assertEqual((first["length"], second["start"], second["in"], second["length"]),
                         (3, 5, 3, 5))

    def test_keyframes_blend_and_reach_ffmpeg(self):
        item = self.item()
        item["keys"] = tracks.set_key(item, 0, {"volume": 0})
        item["keys"] = tracks.set_key(item, 4, {"volume": 100})
        self.assertEqual(tracks.value_at(item, "volume", 2), 50)
        self.assertIn("eval=frame", tracks.sound(item, 1, "stereo", "x"))
        second = tracks.split(item, 4)[1]  # 2 s into the item
        self.assertEqual(tracks.value_at(second, "volume", 0), 50)

    def test_speed_keeps_the_same_source_part(self):
        fast = tracks.retime(self.item(), 2)
        self.assertEqual((fast["length"], tracks.input_args(fast)[3]), (4, "8.000"))

    def test_bad_saved_items_are_dropped(self):
        bad = [{"path": "a", "kind": "audio", "track": "V2"}, 5, {"kind": "video"}]
        self.assertEqual(tracks.clean(bad), [])

    def test_audio_item_is_mixed(self):
        item = clip([], [1])
        command, _ = build_command([(item.info, item.pieces())],
                                   Settings(layers=[self.item()]), "o.mp4")
        graph = command[command.index("-filter_complex") + 1]
        self.assertIn("adelay=2000", graph)
        self.assertIn("amix=inputs=2", graph)

    def test_project_file_keeps_items(self):
        target = Path(self.folder.name) / "p.playedit"
        projects.write_project(target, {"clips": [{"path": str(self.path)}],
                                        "layers": [self.item()]})
        self.assertEqual(projects.read_project(target)["layers"], [self.item()])


if __name__ == "__main__":
    unittest.main()
