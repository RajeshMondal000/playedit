"""Adding, selecting, ordering and removing clips."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QFileDialog, QListWidgetItem, QMessageBox)

from desktop_app.services.recent import add_editor_recent
from desktop_app.services.export import (UNSUPPORTED)
from desktop_app.editor.models import Clip, VIDEO_FILTER


class ClipsMixin:
    """Part of EditorPage."""

    # --- clips ---
    def add_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add videos", "", VIDEO_FILTER)
        self.add_files(paths)

    def add_files(self, paths, done=None) -> None:
        """Queue videos for background loading; `done` runs when all are in."""
        paths = list(paths)
        project = next((p for p in paths if str(p).lower().endswith(".playedit")), None)
        if project is not None:  # a dropped or double-clicked project file
            self.open_project_path(Path(project))
            return
        if done:
            self._after_load.append(done)
        known = [Path(c.info.path) for c in self.clips]
        fresh = []
        for path in map(Path, paths):
            if path in known:
                self.list.setCurrentRow(known.index(path))
            elif path not in fresh and path not in self.ingest.pending():
                fresh.append(path)
        self.ingest.add(fresh)

    def media_loaded(self, path, info, data, order) -> None:
        image = QPixmap()
        image.loadFromData(data)
        clip = Clip(info)
        clip.seq = order
        row = next((i for i, c in enumerate(self.clips) if c.seq > order), len(self.clips))
        self.clips.insert(row, clip)
        item = QListWidgetItem(QIcon(image), path.name)
        item.setData(Qt.ItemDataRole.UserRole, clip)
        self.list.insertItem(row, item)
        add_editor_recent(path)
        self.arrange()
        if self.list.currentRow() < 0:
            self.list.setCurrentRow(row)

    def media_progress(self, done: int, total: int) -> None:
        self.loading.setText(f"Loading videos… {done} of {total}")
        self.loading_row.setVisible(done < total)
        for widget in self.export_buttons:  # during an export they add to the queue
            widget.setEnabled(done == total)
        self.project_button.setEnabled(done == total and self._process is None)

    def media_idle(self) -> None:
        errors, self._load_errors = self._load_errors, []
        callbacks, self._after_load = self._after_load, []
        for callback in callbacks:
            callback()
        if errors:
            QMessageBox.warning(self, "Some videos could not be added", "\n".join(errors))

    def cancel_loading(self) -> None:
        self.ingest.cancel()
        self._after_load.clear()
        self._load_errors.clear()
        self.media_progress(0, 0)

    def remove_clip(self) -> None:
        row = self.list.currentRow()
        if row >= 0 and self._process is None:
            if (self.clips[row].markers or any(s != 1 for s in self.clips[row].speeds) or any(self.clips[row].muted)) and QMessageBox.question(
                    self, "Remove clip", "Discard the cuts made on this clip?") \
                    != QMessageBox.StandardButton.Yes:
                return
            self.clip = None
            del self.clips[row]
            self.list.takeItem(row)
            self.arrange()
            self.select(self.list.currentRow())
            if not self.clips:  # the next video starts a new project
                self._slot = self._saved_state = self._file = None
                self.project_button.setText("Projects ▾")

    def arrange(self) -> None:
        # A preset choice only means something for a batch of two or more videos.
        shown = self.job_mode.currentData() == "batch" and len(self.clips) > 1
        if self.preset.label is not None:
            self.preset.label.setVisible(shown)
        self.preset.setVisible(shown)
        self.sync_options()

    def sync_options(self) -> None:
        """Show only the settings that affect the export as it is configured now."""
        if self._applying:
            return  # a stored preset is being restored one control at a time
        mode, container = self.compress.currentData(), self.container.currentData()
        copying = mode == "copy"
        webm = {self.video_codec: ("libvpx", "libvpx-vp9", "libaom-av1"),
                self.audio_codec: ("libopus", "libvorbis")}
        for group in (self.video_codec, self.audio_codec):
            allowed = []
            for i in range(group.count()):
                data = group.itemData(i)
                fits = (data in webm[group] if container == "webm"
                        else data not in UNSUPPORTED.get(container, ()))
                group.setItemVisible(i, fits)
                if fits:
                    allowed.append(i)
            if group.currentIndex() not in allowed:
                vp9 = group.findData("libvpx-vp9")
                group.setCurrentIndex(vp9 if vp9 in allowed else allowed[0])
        self.keep_subs.setVisible(copying and container == "mkv")
        if self.fps.label is not None:
            self.fps.label.setVisible(not copying)
        self.fps.setVisible(not copying)
        codec = self.video_codec.currentData()
        fixed = codec in ("prores_ks", "dnxhd")  # these have no quality or size control
        for data in ("size", "crf"):
            self.compress.setItemVisible(self.compress.findData(data), not fixed)
        self.compress.setItemText(self.compress.findData("quality"),
                                  "Re-encode" if fixed else "Quality % (higher is better)")
        if fixed and mode in ("size", "crf"):
            self.compress.setCurrentIndex(self.compress.findData("quality"))
            mode = "quality"
        for widget in (self.video_codec, self.resolution):
            if widget.label is not None:
                widget.label.setVisible(not copying)
            widget.setVisible(not copying)
        for widget in (self.value_label, self.value):
            widget.setVisible(not copying and not fixed)
        self.value_label.setText({"quality": "Quality %", "size": "Target size (MB)",
                                  "crf": "CRF (lower is better)"}.get(mode, ""))
        self.tabs.setTabVisible(self.audio_tab_index, not copying)  # music can be added to any video
        lossless = self.audio_codec.currentData() == "flac"
        if self.audio_kbps.label is not None:
            self.audio_kbps.label.setVisible(not lossless)
        self.audio_kbps.setVisible(not lossless)
        self.split.setVisible(self.job_mode.currentData() == "single" and len(self.clips) == 1
                              and len(self.clips[0].segments()) > 1)

    def reordered(self) -> None:
        self.clips = [self.list.item(i).data(Qt.ItemDataRole.UserRole)
                      for i in range(self.list.count())]

    def widgets(self):
        return (self.video_codec, self.container, self.audio_codec, self.audio_kbps,
                self.compress, self.resolution)

    def store_preset(self) -> None:
        clip = self.clip
        if clip is not None:
            clip.preset = ([w.currentIndex() for w in self.widgets()], self.value.value())

    def select(self, row: int) -> None:
        clip = self.clips[row] if 0 <= row < len(self.clips) else None
        if clip is not None and clip is self.clip:
            return
        self.store_preset()
        self.preview.setChecked(False)
        if clip and clip.preset and self.preset.currentData() == "custom":
            self._applying = True
            for widget, index in zip(self.widgets(), clip.preset[0]):
                widget.setCurrentIndex(index)
            self.value.setValue(clip.preset[1])
            self._applying = False
            self.sync_options()
        self.clip = clip
        if clip is None:
            self.timeline.set_media(0, [], [False], "cut")
            self.info_label.setText("No file chosen")
            self.details.setText("No video selected")
            self.result_label.setText("00:00:00 / 00:00:00")
            self.time_label.clear()
            self.seek_bar.setValue(0)
            self.result.setValue(0)
            if self.controller is not None:
                self.controller.stop()
            return
        self.timeline.set_media(clip.info.duration, clip.markers, clip.selected, clip.mode,
                                clip.fitted_speeds(), clip.fitted_muted())
        self.mode.setCurrentIndex(self.mode.findData(clip.mode))
        self.refresh()
        QTimer.singleShot(0, self.open_preview)
