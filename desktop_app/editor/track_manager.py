"""The extra tracks of the editor: adding, editing, undo and a rendered preview."""
from __future__ import annotations

import tempfile
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from desktop_app.services import tracks
from desktop_app.services.export import probe, probe_audio
from desktop_app.widgets.track_view import ItemDialog, TrackView

PREVIEW_PREFIX = "playedit_preview_"


class TracksMixin:
    """Part of EditorPage."""

    def build_tracks(self, box) -> None:
        self.tracks_toggle = QCheckBox("Multi-track")
        self.track_panel = QWidget()
        column = QVBoxLayout(self.track_panel)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        bar = QHBoxLayout()
        for text, slot, tip in (
                ("+ Video / image", self.add_video_layer, "Put a video or picture over the video"),
                ("+ Audio", self.add_audio_layer, "Add music, voice or effects"),
                ("Detach audio", self.detach_audio, "Move the video's own sound to an audio track"),
                ("Undo", self.undo_layers, "Undo the last track change"),
                ("Render preview", self.render_preview, "Make a quick low-quality copy to watch")):
            button = QPushButton(text)
            button.setObjectName("plain")
            button.setToolTip(tip)
            button.clicked.connect(lambda *_, s=slot: s())
            bar.addWidget(button)
        bar.addStretch(1)
        column.addLayout(bar)
        self.track_view = TrackView(self)
        column.addWidget(self.track_view)
        self.track_panel.hide()
        self.tracks_toggle.toggled.connect(self.track_panel.setVisible)
        box.addWidget(self.tracks_toggle)
        box.addWidget(self.track_panel)

    # --- the main track (what the cut/keep editor produces) ---
    def _parts(self) -> list[tuple]:
        """(output start, output length, clip, source start, source speed, audio setting)."""
        result, cursor = [], 0.0
        for clip in self.clips:
            for a, b, speed, *own in clip.pieces():
                length = (b - a) / speed / self.edits["speed"]
                result.append((cursor, length, clip, a, speed, own[0] if own else False))
                cursor += length
        overlap = self.edits["transition_s"] if self.edits["transition"] else 0
        return [(start - n * overlap, *rest) for n, (start, *rest) in enumerate(result)]

    def main_blocks(self) -> list[tuple]:
        return [(start, length, Path(clip.info.path).name, own is True)
                for start, length, clip, _, _, own in self._parts()]

    def output_length(self) -> float:
        parts = self._parts()
        return parts[-1][0] + parts[-1][1] if parts else 0.0

    def output_position(self) -> float:
        """Where the preview's playhead falls on the finished video."""
        position, best = self.timeline.position, 0.0
        for start, length, clip, a, speed, _ in self._parts():
            if clip is self.clip and position >= a:
                best = start + min(length, (position - a) / speed / self.edits["speed"])
        return best

    def seek_output(self, seconds: float) -> None:
        for start, length, clip, a, speed, _ in self._parts():
            if start <= seconds <= start + length:
                if clip is not self.clip:
                    self.list.setCurrentRow(self.clips.index(clip))
                self.seek(a + (seconds - start) * speed * self.edits["speed"])
                return

    # --- items ---
    def set_layers(self, items) -> None:
        self.layers = tracks.clean(items)
        self._layer_history.clear()
        self.track_view.selected = None
        if self.layers:
            self.tracks_toggle.setChecked(True)

    def remember_layers(self, mutes=()) -> None:
        self._layer_history = self._layer_history[-49:] + [
            ([dict(x) for x in self.layers], list(mutes))]

    def undo_layers(self) -> None:
        if not self._layer_history:
            return
        self.layers, mutes = self._layer_history.pop()
        for clip, muted in mutes:
            clip.muted[:] = muted
        self.track_view.selected = None
        self._layers_changed()

    def _layers_changed(self) -> None:
        if self.clip:
            self.refresh()
        self.track_view.update()

    def _free_track(self, family, start: float, length: float) -> str:
        for name in family:
            if not any(x["track"] == name and x["start"] < start + length
                       and start < x["start"] + x["length"] for x in self.layers):
                return name
        return family[-1]

    def _add_files(self, title: str, kinds: str, audio: bool) -> None:
        if not self.clips:
            QMessageBox.information(self, title, "Add a main video first.")
            return
        files = QFileDialog.getOpenFileNames(self, title, "", kinds)[0]
        if not files:
            return
        self.remember_layers()
        start, errors = self.output_position(), []
        for path in files:
            try:
                if audio:
                    kind, duration, sound = "audio", probe_audio(path).duration, True
                elif Path(path).suffix.lower() in tracks.IMAGES:
                    kind, duration, sound = "image", 0.0, False
                else:
                    info = probe(path)
                    kind, duration, sound = "video", info.duration, info.has_audio
            except Exception as exc:
                errors.append(f"{Path(path).name}: {exc}")
                continue
            family = tracks.AUDIO_TRACKS if audio else tracks.VIDEO_TRACKS
            track = self._free_track(family, start, duration or 5.0)
            self.layers.append(tracks.new_item(track, path, kind, start, duration, sound))
        self._layers_changed()
        if errors:
            QMessageBox.warning(self, title, "\n".join(errors))

    def add_video_layer(self) -> None:
        self._add_files("Add video or image", "Video or image (*.mp4 *.mkv *.mov *.webm *.avi "
                        "*.png *.jpg *.jpeg *.webp *.bmp)", False)

    def add_audio_layer(self) -> None:
        self._add_files("Add audio",
                        "Audio (*.mp3 *.m4a *.aac *.wav *.flac *.ogg *.opus *.wma)", True)

    def detach_audio(self) -> None:
        parts = self._parts()
        if self.edits["speed"] != 1 or self.edits["transition"] or self.edits["reverse"] \
                or any(speed != 1 for *_, speed, _ in parts):
            QMessageBox.information(self, "Detach audio", "Set speed to 1× and turn off "
                                    "transitions and reverse first, so the sound stays in step.")
            return
        found = [p for p in parts if p[2].info.has_audio and p[5] is not True]
        if not found:
            QMessageBox.information(self, "Detach audio", "There is no sound left to detach.")
            return
        clips = {id(p[2]): p[2] for p in found}.values()
        self.remember_layers([(c, list(c.fitted_muted())) for c in clips])
        for start, length, clip, a, _, own in found:
            track = self._free_track(tracks.AUDIO_TRACKS, start + 0.001, length - 0.002)
            item = tracks.new_item(track, clip.info.path, "audio", start, clip.info.duration, True)
            item.update({"in": a, "length": length})
            if own == "fade":
                item["fade"] = min(1.0, length / 2)
            elif own:
                item["volume"] = float(own)
            self.layers.append(item)
        for clip in clips:
            clip.muted[:] = [True] * len(clip.fitted_muted())
        self._layers_changed()

    def edit_layer(self, item: dict) -> None:
        dialog = ItemDialog(item, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.remember_layers()
            item.update(dialog.values(item))
            self._layers_changed()
        dialog.deleteLater()

    def _replace_layer(self, item: dict, new: list[dict]) -> None:
        index = next((n for n, x in enumerate(self.layers) if x is item), None)
        if index is None:
            return
        self.remember_layers()
        self.layers[index:index + 1] = new
        self.track_view.selected = None
        self._layers_changed()

    def split_layer(self, item: dict) -> None:
        parts = tracks.split(item, self.output_position())
        if len(parts) > 1:
            self._replace_layer(item, parts)

    def duplicate_layer(self, item: dict) -> None:
        start = item["start"] + item["length"]
        self._replace_layer(item, [item, {**item, "start": start}])

    def delete_layer(self, item: dict) -> None:
        self._replace_layer(item, [])

    def render_preview(self) -> None:
        if not self.clips:
            return
        if self.is_exporting:
            QMessageBox.information(self, "Preview", "Wait for the current export to finish.")
            return
        self.store_preset()
        base = self.settings(self.clips[0])
        quick = replace(base, video_codec="libx264", audio_codec="aac", crf=32, height=480,
                        mode="crf", ten_bit=False, edits={**base.edits, "encoder": "", "subs": (
                            "" if base.edits["subs"] == "copy" else base.edits["subs"])})
        target = Path(tempfile.gettempdir()) / f"{PREVIEW_PREFIX}{int(time.time())}.mp4"
        self.start([(list(self.clips), target)], quick)
