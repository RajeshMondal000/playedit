from desktop_app.playlist.service import PlaylistService
from desktop_app.services import export


def test_m3u_file_link_is_decoded_once(tmp_path):
    playlist = tmp_path / "p.m3u8"
    playlist.write_text("file:///tmp/100%2520done.mp4\n", encoding="utf-8")
    assert PlaylistService().load(playlist)[0].name == "100%20done.mp4"


def test_copy_sections_that_overlap_are_joined(monkeypatch):
    monkeypatch.setattr(export, "keyframe_before", lambda path, seconds: 0.0)
    info = type("Info", (), {"path": "a.mp4"})()
    assert export.join_overlaps([(info, 0, 2), (info, 3, 2)]) == [(info, 0, 5)]


def test_copy_sections_with_their_own_keyframe_stay_apart(monkeypatch):
    monkeypatch.setattr(export, "keyframe_before", lambda path, seconds: seconds)
    info = type("Info", (), {"path": "a.mp4"})()
    parts = [(info, 0, 2), (info, 3, 2)]
    assert export.join_overlaps(parts) == parts
