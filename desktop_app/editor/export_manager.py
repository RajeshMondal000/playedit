"""FFmpeg export jobs, progress and cancellation."""
from __future__ import annotations

import logging
from copy import copy
from pathlib import Path

from PySide6.QtCore import QProcess, QTimer
from PySide6.QtWidgets import (
    QFileDialog, QMessageBox)

from desktop_app.services.export import (Settings, build_command)
from desktop_app.editor.models import Clip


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
                        self.keep_subs.isChecked())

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

    def ask_output(self, clip: Clip, suffix: str) -> Path | None:
        source, ext = Path(clip.info.path), self.container.currentData()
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
        for segment in segments:
            number += 1
            while (target := Path(folder) / f"{stem}_part{number}.{ext}").exists():
                number += 1
            part = copy(clip)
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

    def start(self, jobs) -> None:
        if self._process is not None:
            return
        for clips, _ in jobs:
            for c in clips:
                unselected = c.mode == "keep" and c.markers and not any(c.selected)
                if unselected or not c.segments():
                    QMessageBox.warning(
                        self, "Nothing to export",
                        f"{Path(c.info.path).name}: double-click the sections to keep or cut.")
                    return
        sources = {Path(c.info.path).resolve() for c in self.clips}
        if any(target.resolve() in sources for _, target in jobs):
            QMessageBox.warning(self, "Choose another name", "Source videos are never overwritten.")
            return
        self._jobs = [([(c.info, c.segments()) for c in clips], self.settings(clips[0]), target)
                      for clips, target in jobs]
        self._count, self._done = len(self._jobs), []
        self.set_busy(True)
        self.next_job()

    def next_job(self) -> None:
        if not self._jobs:
            self.finish()
            return
        clips, settings, self._target = self._jobs.pop(0)
        self._part = self._target.with_name(f"{self._target.stem}.part{self._target.suffix}")
        try:
            command, self._total = build_command(clips, settings, self._part)
        except Exception as exc:
            self.fail(str(exc))
            return
        process = self._process = QProcess(self)
        self._log = ""
        process.readyReadStandardOutput.connect(self.read_progress)
        process.readyReadStandardError.connect(self.read_errors)
        process.finished.connect(self.job_finished)
        process.errorOccurred.connect(self.job_error)
        self.progress.setValue(0)
        self.progress.setFormat(f"{len(self._done) + 1}/{self._count}  %p%")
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
            self.fail("FFmpeg could not be started.")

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
        self._jobs = []
        self.set_busy(False)
        QMessageBox.warning(self, "Export failed", message)

    def finish(self) -> None:
        self.set_busy(False)
        self.progress.setValue(100)
        if self._count > 1:
            QMessageBox.information(self, "Export finished", f"{len(self._done)} files exported.")
        elif QMessageBox.question(self, "Export finished", "Open it in the Player?") \
                == QMessageBox.StandardButton.Yes:
            self.open_in_player.emit(str(self._done[0]))

    def cancel(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        process.blockSignals(True)
        process.kill()
        if not process.waitForFinished(5000):
            logging.warning("FFmpeg did not exit after being killed")
        self.remove_partial()
        self._jobs = []
        self.set_busy(False)
        self.progress.setValue(0)

    def set_busy(self, busy: bool) -> None:
        for widget in self.export_buttons:
            widget.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)
