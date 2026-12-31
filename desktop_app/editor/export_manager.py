"""FFmpeg export jobs, progress and cancellation."""
from __future__ import annotations

import logging
from copy import copy
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QProcess, QTimer
from PySide6.QtWidgets import (
    QFileDialog, QMessageBox)

from desktop_app.services.recent import add_recent_export
from desktop_app.services import effects
from desktop_app.services.effects import DEFAULTS
from desktop_app.widgets.media_dialogs import busy
from desktop_app.services.export import (
    AUDIO_OUTPUTS, PROFILES, Settings, build_command, extract_audio_command,
    probe_audio)
from desktop_app.editor.models import Clip
from desktop_app.editor.track_manager import PREVIEW_PREFIX
from desktop_app.widgets.edit_dialog import render_text
from desktop_app.widgets.queue_dialog import QueueDialog


class ExportMixin:
    """Part of EditorPage."""

    @property
    def is_exporting(self) -> bool:
        return self._process is not None

    # --- export ---
    def settings(self, clip: Clip) -> Settings:
        custom = self.job_mode.currentData() == "batch" and self.preset.currentData() == "custom"
        indexes, value = clip.preset if custom and clip.preset else (
            [w.currentIndex() for w in self.widgets()], self.value.value())
        video, _, audio, kbps, mode, height = (
            w.itemData(i) for w, i in zip(self.widgets(), indexes))
        crf = round(35 - max(1, min(100, value)) / 100 * 17) if mode == "quality" else min(value, 51)
        return Settings(video, audio, crf, height, kbps or clip.info.audio_kbps, value,
                        "crf" if mode == "quality" else mode, self.fps.currentData(),
                        self.all_audio.isChecked(), self.surround.isChecked(),
                        self.keep_subs.isChecked(), dict(self.edits), self.ten_bit.isChecked(),
                        keep_hdr=self.keep_hdr.isChecked())

    def apply_profile(self, name: str) -> None:
        """Fill the export controls from a preset; audio only asks where to save at once."""
        extension, profile = PROFILES[name]
        if extension in AUDIO_OUTPUTS:
            self.extract_audio(profile.audio_kbps)
            return
        mode = "quality" if profile.video_codec == "prores_ks" else "crf"
        for widget, value in ((self.container, extension), (self.video_codec, profile.video_codec),
                              (self.audio_codec, profile.audio_codec), (self.compress, mode)):
            widget.setCurrentIndex(widget.findData(value))
        self.value.setValue(profile.crf)
        self.ten_bit.setChecked(profile.ten_bit)
        # Undo the framing of the previous profile unless it has been changed since.
        undo = {k: DEFAULTS[k] for k, v in self._profile_edits.items() if self.edits[k] == v}
        edits = {**self.edits, **undo, **profile.edits}
        if profile.ten_bit:
            edits["encoder"] = ""
        self._profile_edits = dict(profile.edits)
        if edits != self.edits:
            self.set_edits(edits)

    def set_edits(self, edits) -> None:
        self.edits = effects.clean_edits(edits)
        self.fields.fill(self.edits)
        self.sync_edit_count()
        self.edits_applied()

    def edits_changed(self) -> None:
        self.edits = {**self.fields.values(), "transitions": self.edits["transitions"]}
        self.sync_edit_count()
        self.edits_applied()

    def edits_applied(self) -> None:
        """Show the new edits in the preview and in the duration estimates."""
        self.apply_preview_effects()
        if self.clip:
            self.refresh()

    def sync_edit_count(self) -> None:
        count = len(effects.changed(self.edits))
        self.edit_count.setText(f"{count} edit(s) active, applied to every export" if count
                                else "No edits active")
        self.reset_button.setEnabled(bool(count))

    def sync_depth(self, *_) -> None:
        """Only offer codecs and encoders that fit 10-bit or HDR output."""
        hdr, deep = self.keep_hdr.isChecked(), self.ten_bit.isChecked()
        blocked = {"libx264", "libvpx", "prores_ks", "dnxhd"} if hdr else (
            {"libvpx", "dnxhd"} if deep else set())
        for index in range(self.video_codec.count()):
            self.video_codec.setItemEnabled(index, self.video_codec.itemData(index) not in blocked)
        if self.video_codec.currentData() in blocked:
            self.video_codec.setCurrentIndex(self.video_codec.findData("libx265"))
        self.fields.encoder.set_depth(hdr or deep)

    def show_queue(self) -> None:
        dialog = QueueDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def export_gif(self) -> None:
        if self.clip and (target := self.ask_output(self.clip, "clip", "gif")):
            self.start([([self.clip], target)])

    def extract_audio(self, kbps: int = 0) -> None:
        if not self.clip:
            return
        source = Path(self.clip.info.path)
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Extract audio", str(source.with_suffix(".mp3")),
            "Audio (*.mp3 *.m4a *.wav *.flac)")
        if chosen:
            target = Path(chosen)
            if target.suffix.lower().lstrip(".") not in AUDIO_OUTPUTS:
                target = target.with_name(f"{target.name}.mp3")
            fixed = replace(self.settings(self.clip), audio_kbps=kbps) if kbps else None
            self.start([([self.clip], target)], fixed)

    def merge_audio(self) -> None:
        """Join separate audio files, in name order, into one; the audio edits apply."""
        kinds = "Audio (*.mp3 *.m4a *.aac *.wav *.flac *.ogg *.opus *.wma)"
        files = sorted(QFileDialog.getOpenFileNames(self, "Audio files to merge", "", kinds)[0],
                       key=lambda p: Path(p).name.lower())
        if not files:
            return
        if len(files) < 2:
            QMessageBox.information(self, "Merge audio", "Choose at least two files.")
            return
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save merged audio", str(Path(files[0]).with_name("merged.mp3")),
            "Audio (*.mp3 *.m4a *.wav *.flac)")
        if not chosen:
            return
        target = Path(chosen)
        if target.suffix.lower().lstrip(".") not in AUDIO_OUTPUTS:
            target = target.with_name(f"{target.name}.mp3")
        clips = busy(self, "Reading files…",
                     lambda _: [Clip(probe_audio(path)) for path in files], abandon=True)
        if clips is None:
            return
        self.start([(clips, target)])

    def process(self) -> None:
        if not self.clip:
            return
        self.store_preset()
        if self.job_mode.currentData() == "batch":
            self.export_batch()
        elif len(self.clips) > 1:
            self.export_merge()
        else:
            self.export_one()

    def ask_output(self, clip: Clip, suffix: str, ext: str = "") -> Path | None:
        source, ext = Path(clip.info.path), ext or self.container.currentData()
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Export video", str(source.with_name(f"{source.stem}_{suffix}.{ext}")),
            f"Video (*.{ext})")
        if not chosen:
            return None
        target = Path(chosen)
        return target if target.suffix.lower() == f".{ext}" else target.with_name(f"{target.name}.{ext}")

    def export_one(self) -> None:
        if not self.clip:
            return
        segments = self.clip.segments()
        if self.split.isChecked() and len(segments) > 1:
            self.export_sections(segments)
        elif target := self.ask_output(self.clip, "edited"):
            self.start([([self.clip], target)])

    def export_sections(self, segments) -> None:
        clip = self.clip
        if clip is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "Save sections into folder")
        if not folder:
            return
        stem, ext = Path(clip.info.path).stem, self.container.currentData()
        jobs, number = [], 0
        pieces = clip.pieces()
        for segment in segments:
            number += 1
            while (target := Path(folder) / f"{stem}_part{number}.{ext}").exists():
                number += 1
            part = copy(clip)
            inside = [p for p in pieces if p[0] >= segment[0] - 0.001 and p[1] <= segment[1] + 0.001]
            part.pieces = lambda chosen=inside: chosen
            part.segments = lambda piece=segment: [piece]
            jobs.append(([part], target))
        self.start(jobs)

    def export_merge(self) -> None:
        if len(self.clips) < 2:
            QMessageBox.information(self, "Merge", "Add at least two videos.")
        elif target := self.ask_output(self.clips[0], "merged"):
            self.start([(list(self.clips), target)])

    def export_batch(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Export all into folder") if self.clips else ""
        if not folder:
            return
        jobs, taken = [], set()
        for clip in self.clips:
            stem, ext, number = f"{Path(clip.info.path).stem}_edited", self.container.currentData(), 1
            target = Path(folder) / f"{stem}.{ext}"
            while target.exists() or target in taken:
                number += 1
                target = Path(folder) / f"{stem}_{number}.{ext}"
            taken.add(target)
            jobs.append(([clip], target))
        self.start(jobs)

    def start(self, jobs, fixed: Settings | None = None) -> None:
        """Run the jobs, or add them to the queue when an export is already running."""
        for clips, _ in jobs:
            for c in clips:
                unselected = c.mode == "keep" and c.markers and not any(c.selected)
                if unselected or not c.segments():
                    QMessageBox.warning(
                        self, "Nothing to export",
                        f"{Path(c.info.path).name}: double-click the sections to keep or cut.")
                    return
        sources = {Path(c.info.path).resolve()
                   for c in [*self.clips, *(c for clips, _ in jobs for c in clips)]}
        sources |= {Path(x["path"]).resolve() for x in self.layers}
        if any(target.resolve() in sources for _, target in jobs):
            QMessageBox.warning(self, "Choose another name", "Source videos are never overwritten.")
            return
        busy = self._process is not None
        active = {t.resolve() for _, _, t in self._jobs} | ({self._target.resolve()} if busy else set())
        if any(target.resolve() in active for _, target in jobs):
            QMessageBox.warning(self, "Already queued", "That output file is already in the queue.")
            return
        if not busy:
            self._jobs, self._done, self.queue_status = [], [], {}
        for clips, target in jobs:
            settings = copy(fixed) if fixed else self.settings(clips[0])
            # Extra tracks are timed against the whole video, so not for batch or split files.
            whole = len(jobs) == 1 and [c.info.path for c in clips] == \
                [c.info.path for c in self.clips]
            settings.layers = [dict(x) for x in self.layers] if whole else []
            text = effects.clean_edits(settings.edits)
            if text["text"] and target.suffix.lower().lstrip(".") not in AUDIO_OUTPUTS:
                first = clips[0].info
                width, height = effects.geometry(text, first.width, first.height, settings.height)
                settings.edits["text_image"] = render_text(text["text"], width, height, text["text_size"])
            self._jobs.append(([(c.info, list(c.pieces())) for c in clips], settings, target))
            self.queue_status[target] = "Waiting"
        self._count = len(self.queue_status)
        self.set_busy(True)
        if not busy:
            self.next_job()

    def next_job(self) -> None:
        if not self._jobs:
            self.finish()
            return
        clips, settings, self._target = self._jobs.pop(0)
        self._part = self._target.with_name(f"{self._target.stem}.part{self._target.suffix}")
        build = extract_audio_command \
            if self._target.suffix.lower().lstrip(".") in AUDIO_OUTPUTS else build_command
        number = 1
        while self._part in self._stuck:  # an unkillable FFmpeg may still be writing it
            number += 1
            self._part = self._target.with_name(
                f"{self._target.stem}.{number}.part{self._target.suffix}")
        self.queue_status[self._target] = "Exporting"

        def prepare(_=None):
            try:
                return build(clips, settings, self._part)
            except Exception as exc:
                return exc

        # Copy mode looks up keyframes with FFprobe, which can take a while.
        made = (busy(self, "Reading keyframes…", prepare, abandon=True)
                if settings.mode == "copy" else prepare())
        if made is None:  # cancelled while preparing
            for target in [self._target, *(job[2] for job in self._jobs)]:
                self.queue_status[target] = "Cancelled"
            self._jobs = []
            self.set_busy(False)
            self.progress.setValue(0)
            return
        if isinstance(made, Exception):
            self.fail(str(made))
            return
        command, self._total = made
        process = self._process = QProcess(self)
        self._log = ""
        process.readyReadStandardOutput.connect(self.read_progress)
        process.readyReadStandardError.connect(self.read_errors)
        process.finished.connect(self.job_finished)
        process.errorOccurred.connect(self.job_error)
        self.progress.setValue(0)
        self.progress.setFormat(f"{self._count - len(self._jobs)}/{self._count}  %p%")
        process.start(command[0], command[1:])

    def read_progress(self) -> None:
        process = self._process
        if process is None:
            return
        text = bytes(process.readAllStandardOutput().data()).decode(errors="replace")
        for line in text.splitlines():
            key, _, value = line.partition("=")
            if key == "out_time_us" and value.isdigit():
                self.progress.setValue(min(99, int(int(value) / 1e4 / self._total)))

    def read_errors(self) -> None:
        process = self._process
        if process is None:
            return
        text = bytes(process.readAllStandardError().data()).decode(errors="replace")
        self._log = (self._log + text)[-1500:]

    def job_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._process = None
            self.fail("FFmpeg could not be started.")  # the other jobs still run

    def job_finished(self, code: int, status) -> None:
        self._process = None
        if code != 0 or status != QProcess.ExitStatus.NormalExit:
            self.fail(self._log or "FFmpeg failed.")
            return
        try:
            self._part.replace(self._target)
        except OSError as exc:
            self.fail(str(exc))
            return
        Path(f"{self._part}.txt").unlink(missing_ok=True)
        self._done.append(self._target)
        if not self._target.name.startswith(PREVIEW_PREFIX):
            add_recent_export(self._target)
        self.queue_status[self._target] = "Done"
        if self.clip:
            self.refresh(f"{self._target.stat().st_size / 1048576:.1f} MB")
        self.next_job()

    def remove_partial(self) -> None:
        self.discard([self._part, Path(f"{self._part}.txt")])

    def discard(self, paths, tries: int = 20) -> None:
        """Delete temporary files, retrying while Windows still holds them locked."""
        left = []
        for path in paths:
            if self._process is not None and str(path).startswith(str(self._part)):
                continue  # a newer export is writing this name
            try:
                path.unlink(missing_ok=True)
            except OSError:
                left.append(path)
        if left and tries:
            QTimer.singleShot(500, lambda: self.discard(left, tries - 1))
        elif left:
            logging.warning("Could not delete %s", left)

    def fail(self, message: str) -> None:
        self.remove_partial()
        self.queue_status[self._target] = "Failed"
        QMessageBox.warning(self, "Export failed", f"{self._target.name}\n\n{message}")
        self.next_job()  # one bad job does not stop the queue

    def finish(self) -> None:
        self.set_busy(False)
        self.progress.setValue(100)
        if not self._done:
            self.progress.setValue(0)
        elif self._count > 1:
            QMessageBox.information(self, "Export finished", f"{len(self._done)} files exported.")
        elif QMessageBox.question(self, "Export finished", "Open it in the Player?") \
                == QMessageBox.StandardButton.Yes:
            self.open_in_player.emit(str(self._done[0]))

    def cancel_job(self, target: Path) -> None:
        if self._process is not None and target == self._target:
            waiting, self._jobs = self._jobs, []
            stopped = self.cancel()
            self.queue_status[target] = "Cancelled"
            if not stopped:  # never start the next job beside a process that is still writing
                for job in waiting:
                    self.queue_status[job[2]] = "Cancelled"
                return
            self._jobs = waiting
            if waiting:
                self.set_busy(True)
                self.next_job()
        elif any(job[2] == target for job in self._jobs):
            self._jobs = [job for job in self._jobs if job[2] != target]
            self.queue_status[target] = "Cancelled"

    def cancel(self) -> bool:
        """Stop everything; False if FFmpeg has still not exited."""
        process, self._process = self._process, None
        if process is None:
            return True
        process.blockSignals(True)
        process.kill()
        stopped = process.waitForFinished(5000)
        if not stopped:
            process.kill()
            stopped = process.waitForFinished(10000)
        if not stopped:
            logging.warning("FFmpeg did not exit after being killed")
            self._clean_up_later(process)
        else:
            self.remove_partial()
        for target in [self._target, *(job[2] for job in self._jobs)]:
            self.queue_status[target] = "Cancelled"
        self._jobs = []
        self.set_busy(False)
        self.progress.setValue(0)
        return stopped

    _stuck: frozenset = frozenset()  # partial files of processes that would not exit

    def _clean_up_later(self, process) -> None:
        """Delete the partial files only once FFmpeg has really gone."""
        part = self._part
        self._stuck = self._stuck | {part}

        def gone(*_):
            self._stuck = self._stuck - {part}
            self.discard([part, Path(f"{part}.txt")])

        process.blockSignals(False)
        process.finished.disconnect()
        process.errorOccurred.disconnect()
        process.finished.connect(gone)

    def set_busy(self, busy: bool) -> None:
        self.cancel_button.setEnabled(busy)
