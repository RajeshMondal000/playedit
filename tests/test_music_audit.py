"""Scanner outcomes, cancellation and the metadata cache key."""
import shutil
import tempfile
import unittest
from pathlib import Path

from desktop_app.library.database import Library
from desktop_app.services.music import ScanError, audio_files, read_track


class ScanTests(unittest.TestCase):
    def test_walk_stops_when_cancelled(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a.mp3").touch()
            self.assertEqual(audio_files([folder], lambda: True), [])
            self.assertEqual(len(audio_files([folder])), 1)

    @unittest.skipUnless(shutil.which("ffprobe"), "needs ffmpeg")
    def test_unreadable_file_is_not_a_track(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "bad.mp3"
            bad.write_bytes(b"not audio")
            with self.assertRaises(ScanError):
                read_track(bad, Path(folder))

    def test_cache_key_is_stored(self):
        with tempfile.TemporaryDirectory() as folder:
            library = Library(Path(folder) / "a.db")
            track = dict(path=Path(folder) / "a.mp3", duration=1.0, size=7, title="t", artist="a",
                         album="b", album_artist="a", genre="", year=0, track_number=0,
                         disc_number=0, codec="", cover_path="", mtime=1.5,
                         mtime_ns=1_700_000_000_123_456_789)
            library.save_track(track, 0)
            saved = library.tracks()[0]
            library.close()
            self.assertEqual((saved["mtime_ns"], saved["size"]), (1_700_000_000_123_456_789, 7))
