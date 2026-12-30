import tempfile
import unittest
from pathlib import Path

from desktop_app.library.database import Library
from desktop_app.playlist.service import PlaylistService
from desktop_app.services.media import URL, is_url, nearby_subtitles


class StreamTests(unittest.TestCase):
    def test_playlist_round_trip_keeps_streams(self):
        address = "rtsp://user:secret@example.com/live/cam.m3u8"
        with tempfile.TemporaryDirectory() as folder:
            first, second = PlaylistService(), PlaylistService()
            first.add([address])
            first.save(Path(folder) / "p.m3u8")
            item = second.load(Path(folder) / "p.m3u8")[0]
        self.assertEqual((item.path, item.kind, item.missing), (address, "Stream", False))
        self.assertNotIn("secret", item.name)
        self.assertFalse(is_url(r"C:\Videos\a.mp4"))

    def test_bookmark_note_and_subtitle_search(self):
        with tempfile.TemporaryDirectory() as folder:
            library = Library(Path(folder) / "a.db")
            library.add_bookmark(URL("https://example.com/v.mp4"), 3, "one", "a note")
            mark = library.bookmarks("note")[0]
            library.close()
            (Path(folder) / "Subs").mkdir()
            (Path(folder) / "Subs" / "film.en.srt").write_text("")
            found = nearby_subtitles(Path(folder) / "film.mkv", {".srt"})
        self.assertEqual((mark.note, type(mark.path), found[0].name), ("a note", URL, "film.en.srt"))
