import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from desktop_app.playlist.service import PlaylistService
from desktop_app.services.music import read_track, write_tags


class MusicTests(unittest.TestCase):
    def test_shuffled_queue_order_is_the_playback_order(self):
        queue = PlaylistService()
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / f"{n}.mp3" for n in range(4)]
            for path in paths:
                path.touch()
            queue.add(paths)
            queue.select(0)
            queue.shuffle = True
            queue.reorder_queue([0, 3, 2, 1])
            expected = queue.play_order[1]
            self.assertIs(queue.next(), expected)
            queue.queue_next([paths[0]])
            self.assertEqual(queue.next().path, paths[0])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
    def test_tags_and_folder_art(self):
        with tempfile.TemporaryDirectory() as folder:
            song = Path(folder) / "a.mp3"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", str(song)],
                           check=True)
            (Path(folder) / "Cover.jpg").touch()
            write_tags(song, {"title": "New", "date": "2020"})
            track = read_track(song, Path(folder) / "covers")
            self.assertEqual((track["title"], track["year"]), ("New", 2020))
            self.assertTrue(track["cover_path"].endswith("Cover.jpg"))
