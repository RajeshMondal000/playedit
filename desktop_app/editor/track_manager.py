"""The extra tracks of the editor: adding, editing, undo and a rendered preview."""
from __future__ import annotations

import tempfile
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from desktop_app.editor.models import clock
from desktop_app.widgets.media_dialogs import busy
from desktop_app.services import tracks
from desktop_app.services.export import cut_transitions, probe, probe_audio
from desktop_app.widgets.track_view import ItemDialog, KeyDialog, TrackView, properties
from desktop_app.widgets.edit_dialog import TRANSITIONS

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
                ("◆ Keyframe", self.add_keyframe,
                 "Set the selected item's position, size, opacity or volume at the playhead"),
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

    def choose_transitions(self) -> None:
        parts = self._parts()
        if len(parts) < 2:
            QMessageBox.information(self, "Transitions", "There is no cut yet.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Transition at each cut")
        dialog.resize(420, 420)
        page = QWidget()
        form = QFormLayout(page)
        saved, boxes = self.edits["transitions"], []
        for n in range(len(parts) - 1):
            box = QComboBox()
            for text, data in [("Default", ""), ("Hard cut", "none"),
                               *[t for t in TRANSITIONS if t[1]]]:
                box.addItem(text, data)
            box.setCurrentIndex(max(0, box.findData(saved[n] if n < len(saved) else "")))
            form.addRow(f"Cut {n + 1}: {clock(parts[n + 1][0])}", box)
            boxes.append(box)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(scroll)
        layout.addWidget(buttons)
        if dialog.exec():
            self.set_edits({**self.edits, "transitions": [b.currentData() for b in boxes]})

    # --- the main track (what the cut/keep editor produces) ---
    def _parts(self) -> list[tuple]:
        """(output start, output length, clip, source start, source speed, audio setting)."""
        overall = self.edits["speed"]
        cuts = cut_transitions(self.edits, sum(len(c.pieces()) for c in self.clips))
        result, cursor = [], 0.0
        for clip in self.clips:
            for a, b, speed, *own in clip.pieces():
                seconds = (b - a) / speed
                result.append((cursor / overall, seconds / overall, clip, a, speed,
                               own[0] if own else False))
                n = len(result) - 1  # a transition starts the next section inside this one
                cursor += seconds - (self.edits["transition_s"]
                                     if n < len(cuts) and cuts[n] else 0)
        return result

    def main_blocks(self) -> list[tuple]:
        return [(start, length, Path(clip.info.path).name, own is True,
                 (str(clip.info.path), a, length * speed * self.edits["speed"], clip.info.duration)
                 if clip.info.has_audio else None)
                for start, length, clip, a, speed, own in self._parts()]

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
        def read(cancel):  # FFprobe runs off the UI thread
            found = []
            for path in files:
                if cancel.is_set():
                    break
                try:
                    if audio:
                        details = "audio", probe_audio(path).duration, True
                    elif Path(path).suffix.lower() in tracks.IMAGES:
                        details = "image", 0.0, False
                    else:
                        info = probe(path)
                        details = "video", info.duration, info.has_audio
                except Exception as exc:
                    details = exc
                found.append((path, details))
            return found

        found = busy(self, "Reading files…", read, abandon=True)
        if found is None:
            return
        self.remember_layers()
        start, errors = self.output_position(), []
        for path, details in found:
            if isinstance(details, Exception):
                errors.append(f"{Path(path).name}: {details}")
                continue
            kind, duration, sound = details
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
        """Turn the main video's sound into audio items that can be edited on their own."""
        if self.edits["reverse"]:
            QMessageBox.information(self, "Detach audio", "Turn off reverse first.")
            return
        parts = self._parts()
        found = [(n, p) for n, p in enumerate(parts) if p[2].info.has_audio and p[5] is not True]
        if not found:
            QMessageBox.information(self, "Detach audio", "There is no sound left to detach.")
            return
        clips = {id(p[2]): p[2] for _, p in found}.values()
        self.remember_layers([(c, list(c.fitted_muted())) for c in clips])
        overall = self.edits["speed"]
        cuts = cut_transitions(self.edits, len(parts))
        fade = self.edits["transition_s"] / overall
        for n, (start, length, clip, a, speed, own) in found:
            track = self._free_track(tracks.AUDIO_TRACKS, start + 0.001, length - 0.002)
            item = tracks.new_item(track, clip.info.path, "audio", start, clip.info.duration, True)
            level = own if not isinstance(own, (bool, str)) else 100
            item.update({"in": a, "length": length, "speed": speed * overall,
                         "volume": min(400.0, level * self.edits["volume"] / 100)})
            if own == "fade":
                item["fade"] = min(1.0, length / 2)
            before = fade if n and cuts[n - 1] else 0
            after = fade if n < len(cuts) and cuts[n] else 0
            if before or after:  # crossfade with the neighbours, as the transition does
                full = item["volume"]
                ends = []
                if before:
                    ends += [(0.0, 0.0), (before, full)]
                if after:
                    ends += [(length - after, full), (length, 0.0)]
                for at, volume in ends:
                    item["keys"] = tracks.set_key(item, at, {"volume": volume})
            self.layers.append(item)
        for clip in clips:
            clip.muted[:] = [True] * len(clip.fitted_muted())
        self._layers_changed()

    def detach_item(self, item: dict) -> None:
        """The same for a video on V2 or V3."""
        track = self._free_track(tracks.AUDIO_TRACKS, item["start"], item["length"])
        self._replace_layer(item, [{**item, "muted": True},
                                   {**item, "kind": "audio", "track": track, "muted": False}])

    # --- keyframes ---
    def add_keyframe(self, item: dict | None = None) -> None:
        item = item or self.track_view.selected
        if item is None or not properties(item):
            QMessageBox.information(self, "Keyframe", "Click an item on V2, V3, A2 or A3 first.")
            return
        at = self.output_position() - item["start"]
        if not -0.001 <= at <= item["length"] + 0.001:
            QMessageBox.information(self, "Keyframe", "Put the playhead over the selected item. "
                                    "Click the track timeline to move it.")
            return
        self._key_dialog(item, max(0.0, min(item["length"], at)), None)

    def edit_key(self, item: dict, index: int) -> None:
        self._key_dialog(item, item["keys"][index]["t"], index)

    def _key_dialog(self, item: dict, at: float, replaced: int | None) -> None:
        dialog = KeyDialog(item, at, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            values = dialog.values()
            self.remember_layers()
            if replaced is not None:
                item["keys"] = [k for n, k in enumerate(item["keys"]) if n != replaced]
            item["keys"] = tracks.set_key(item, values.pop("t"), values)
            self.track_view.selected = item
            self._layers_changed()
        dialog.deleteLater()

    def delete_key(self, item: dict, index: int | None) -> None:
        """Remove one keyframe, or all of them when index is None."""
        self.remember_layers()
        kept = [] if index is None else [k for n, k in enumerate(item["keys"]) if n != index]
        if not kept and item["keys"]:  # stay as the picture looked
            item.update({n: item["keys"][0 if index is None else index][n]
                         for n in tracks.ANIMATED})
        item["keys"] = kept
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
                        mode="crf", ten_bit=False, keep_hdr=False, edits={**base.edits, "encoder": "", "subs": (
                            "" if base.edits["subs"] == "copy" else base.edits["subs"])})
        for old in Path(tempfile.gettempdir()).glob(f"{PREVIEW_PREFIX}*.mp4"):
            try:
                old.unlink()
            except OSError:
                pass  # still open in the Player
        target = Path(tempfile.gettempdir()) / f"{PREVIEW_PREFIX}{int(time.time())}.mp4"
        self.start([(list(self.clips), target)], quick)
