"""Project save, load and autosave."""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtWidgets import (
    QFileDialog, QMessageBox)

from desktop_app.services.recent import add_recent_project
from desktop_app.services.projects import (
    EXTENSION, load_slots, pick_slot, read_project, save_slot, write_project)
from desktop_app.widgets.project_dialog import ProjectDialog


class ProjectsMixin:
    """Part of EditorPage."""

    # --- projects ---
    def show_projects(self, saving: bool) -> None:
        self.autosave()
        dialog = ProjectDialog(self, saving)
        if dialog.exec() and dialog.chosen is not None:
            (self.save_project if saving else self.load_project)(dialog.chosen)
        dialog.deleteLater()

    def project_state(self, data: dict) -> str:
        return json.dumps({k: v for k, v in data.items() if k not in ("saved", "stamp", "auto", "thumb")}
                          | {"has_thumb": "thumb" in data})

    def autosave(self, keep: int | None = None) -> None:
        """Store unsaved changes; ``keep`` is a slot that must not be replaced."""
        if not (self.clips or self.ingest.pending_items()) or self._applying \
                or self._after_load:  # _after_load: restoring
            return  # nothing to save, or a project is only partly loaded
        data = self.project_data()
        state = self.project_state(data)
        if state == self._saved_state:
            return
        slots = load_slots(self.project_file)
        if self._file is not None:
            self.autosave_file(data, state, slots, keep)
            return
        slot = self._slot if self._slot is not None else pick_slot(slots, keep)
        saved = slots[slot]
        data["auto"] = self._slot is None or (saved is not None and bool(saved.get("auto")))
        try:
            save_slot(self.project_file, slot, data)
        except OSError:
            return  # try again on the next tick
        self._slot, self._saved_state = slot, state
        self.project_button.setText(f"Project {slot + 1} ▾")

    def autosave_file(self, data: dict, state: str, slots: list, keep: int | None) -> None:
        """Update the named project, plus one recovery copy of it in a spare slot."""
        try:
            write_project(self._file, data)
        except OSError:
            return  # try again on the next tick
        self._saved_state = state
        self.project_button.setText(f"{self._file.stem[:18]} ▾")
        # One copy per file, so an older one can never be restored over newer work.
        same = next((n for n, p in enumerate(slots)
                     if p and p.get("file") == str(self._file)), None)
        spare = next((n for n, p in enumerate(slots) if n != keep and p is None), None)
        if spare is None:
            spare = next((n for n, p in enumerate(slots) if n != keep and p.get("auto")), None)
        slot = next((n for n in (same, self._slot, spare) if n is not None and n != keep), None)
        if slot is None:
            return  # every slot holds a project the user saved
        try:
            save_slot(self.project_file, slot, {**data, "auto": True, "file": str(self._file)})
            self._slot = slot
        except OSError:
            pass

    def quick_save(self) -> None:
        """Ctrl+S: the open project, otherwise a free (or the oldest) slot."""
        if self.clips and not self._after_load:  # not while a project is being restored
            if self._file is not None:
                self._saved_state = None  # write even if nothing changed
                self.autosave()
                return
            self.save_project(self._slot if self._slot is not None
                              else pick_slot(load_slots(self.project_file)))

    def project_data(self) -> dict:
        self.store_preset()
        paths = [c.info.path for c in self.clips] or [p for _, p in self.ingest.pending_items()]
        first = Path(paths[0]).stem
        more = f" +{len(paths) - 1}" if len(paths) > 1 else ""
        entries = [(c.seq, {"path": str(c.info.path), "mode": c.mode, "markers": c.markers,
                            "selected": c.selected, "speeds": c.speeds,
                            "muted": c.muted,
                            "preset": c.preset}) for c in self.clips]
        current = self.clips.index(self.clip) if self.clip in self.clips else 0
        # Files still loading are part of the project: a save now must not drop them.
        for order, path in self.ingest.pending_items():
            row = next((i for i, (seq, _) in enumerate(entries) if seq > order), len(entries))
            entries.insert(row, (order, {"path": str(path), "mode": "keep", "markers": [],
                                         "selected": [False], "preset": None}))
            current += row <= current
        thumb = self.thumbnail()
        return {
            **({"thumb": thumb} if thumb else {}),
            "name": first[:40] + more, "saved": datetime.now().strftime("%d %b %H:%M"), "stamp": time.time(),
            "current": current, "fps": self.fps.currentData(),
            "all_audio": self.all_audio.isChecked(), "surround": self.surround.isChecked(),
            "subtitles": self.keep_subs.isChecked(), "ten_bit": self.ten_bit.isChecked(),
            "keep_hdr": self.keep_hdr.isChecked(),
            "job_mode": self.job_mode.currentData(), "preset_mode": self.preset.currentData(),
            "settings": [w.currentData() for w in self.widgets()], "value": self.value.value(),
            "split": self.split.isChecked(), "edits": self.edits,
            "layers": [dict(x) for x in self.layers],
            "clips": [entry for _, entry in entries]}

    def thumbnail(self) -> str:
        """A small picture of the first video, as base64 JPEG ("" until one is ready)."""
        if not self.clips:
            return ""
        path = str(self.clips[0].info.path)
        film = self.timeline._film
        if path not in self._thumbs and self.timeline._media == path and film is not None:
            data = QByteArray()
            buffer = QBuffer(data)
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            film.copy(4 * 80, 0, 80, 44).save(buffer, "JPG", 80)  # frame 5 of the strip
            self._thumbs[path] = bytes(data.toBase64().data()).decode()
        return self._thumbs.get(path, "")

    def save_project(self, slot: int) -> None:
        if not self.clips:
            return
        slots = load_slots(self.project_file)
        old, previous = slots[slot], self._slot
        if old and slot != self._slot and QMessageBox.question(
                self, "Replace project", f"Replace \"{old.get('name')}\"?") \
                != QMessageBox.StandardButton.Yes:
            return
        data = self.project_data()
        data["auto"] = False
        try:
            save_slot(self.project_file, slot, data)
            # Saving elsewhere: drop the automatic copy so it is not listed twice.
            previous_project = slots[previous] if previous is not None else None
            if previous is not None and previous != slot and previous_project is not None \
                    and previous_project.get("auto"):
                save_slot(self.project_file, previous, None)
        except OSError as exc:
            QMessageBox.warning(self, "Could not save project", str(exc))
            return
        self._slot, self._saved_state = slot, self.project_state(data)
        self._file = None  # the slot is the open project now
        self.project_button.setText(f"Project {slot + 1} ✓ ▾")

    def delete_project(self, slot: int) -> None:
        if QMessageBox.question(self, "Delete project", f"Delete project {slot + 1}?") \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            save_slot(self.project_file, slot, None)
        except OSError as exc:
            QMessageBox.warning(self, "Could not delete project", str(exc))
            return
        if slot == self._slot:
            self._slot = None
            self.project_button.setText("Projects ▾")
            if self.clips:  # do not bring it straight back; save again after the next change
                self._saved_state = self.project_state(self.project_data())

    def load_project(self, slot: int) -> None:
        self.open_project(load_slots(self.project_file)[slot], slot)

    def save_as(self) -> None:
        if not self.clips or self._after_load:
            return
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save project as", str(Path(self.clips[0].info.path).with_suffix(EXTENSION)),
            f"PlayEdit project (*{EXTENSION})")
        if not chosen:
            return
        target = Path(chosen)
        if target.suffix.lower() != EXTENSION:
            target = target.with_name(target.name + EXTENSION)
        try:
            data = self.project_data()
            write_project(target, data)
            add_recent_project(target)
        except OSError as exc:
            QMessageBox.warning(self, "Could not save project", str(exc))
            return
        # The new file is the open project from here on; a slot saved by hand stays as it was.
        if self._slot is not None:
            saved = load_slots(self.project_file)[self._slot]
            if saved is not None and not saved.get("auto"):
                self._slot = None
        self._file, self._saved_state = target, self.project_state(data)
        self.project_button.setText(f"{target.stem[:18]} ▾")

    def open_file(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Open project", "", f"PlayEdit project (*{EXTENSION})")
        if chosen:
            self.open_project_path(Path(chosen))

    def open_project_path(self, path: Path) -> None:
        if project := read_project(path):
            add_recent_project(path)
            self.open_project({**project, "file": str(path)}, None)
        else:
            QMessageBox.warning(self, "Open project", "That project file could not be read.")

    def relink(self, project: dict) -> None:
        """Ask where moved or renamed videos are now; one answer can find their neighbours."""
        folders: list[Path] = []
        for clip in [*project["clips"], *project.get("layers", [])]:
            old = Path(clip["path"])
            if old.is_file():
                continue
            found = next((f / old.name for f in folders if (f / old.name).is_file()), None)
            if found is None:
                if QMessageBox.question(self, "Missing video", f"{old}\n\nLocate it?") \
                        != QMessageBox.StandardButton.Yes:
                    continue
                chosen = QFileDialog.getOpenFileName(self, f"Locate {old.name}")[0]
                if not chosen:
                    continue
                found = Path(chosen)
                folders.append(found.parent)
            clip["path"] = str(found)

    def open_project(self, project: dict | None, slot: int | None) -> None:
        if not project or self._process is not None:
            return
        self.relink(project)
        self.autosave(keep=slot)  # the clips being replaced stay recoverable
        self.cancel_loading()
        self._slot = self._file = None
        self.clip = None
        self.clips.clear()
        self.list.clear()
        self.set_layers([])
        self.arrange()
        saved = {c["path"]: c for c in project["clips"]}
        missing = [p for p in saved if not Path(p).is_file()]
        self.add_files([p for p in saved if p not in missing],
                       lambda: self.apply_project(slot, project, saved, missing))

    def apply_project(self, slot, project, saved, missing) -> None:
        for clip in self.clips:
            data = saved.get(str(clip.info.path), {})
            markers = [t for t in data.get("markers", []) if 0 < t < clip.info.duration]
            flags = data.get("selected", [])[:len(markers) + 1]
            clip.markers[:] = markers
            clip.selected[:] = flags + [False] * (len(markers) + 1 - len(flags))
            clip.mode = data.get("mode", "cut")
            clip.speeds[:] = data.get("speeds", [])
            clip.fitted_speeds()
            clip.muted[:] = data.get("muted", [])
            clip.fitted_muted()
            preset = data.get("preset")  # every index must exist in its control
            clip.preset = preset if preset and all(
                i < w.count() for i, w in zip(preset[0], self.widgets())) else None
        self._applying = True
        for combo, value in ((self.job_mode, project.get("job_mode")),
                             (self.preset, project.get("preset_mode")),
                             *zip(self.widgets(), project.get("settings", []))):
            index = combo.findData(value)
            if index >= 0:
                combo.setCurrentIndex(index)
        self.value.setValue(project.get("value", self.value.value()))
        self.split.setChecked(bool(project.get("split")))
        self.fps.setCurrentIndex(max(0, self.fps.findData(project.get("fps", 0))))
        for box, key in ((self.all_audio, "all_audio"), (self.surround, "surround"),
                         (self.keep_subs, "subtitles"), (self.ten_bit, "ten_bit"),
                         (self.keep_hdr, "keep_hdr")):
            box.setChecked(bool(project.get(key)))
        self.set_edits(project.get("edits"))
        self.set_layers(project.get("layers"))
        if self.clips and project.get("thumb"):
            self._thumbs[str(self.clips[0].info.path)] = project["thumb"]
        self._applying = False
        self.sync_options()
        if self.clips:
            self.clip = None
            self.list.setCurrentRow(-1)
            self.list.setCurrentRow(min(project.get("current", 0), len(self.clips) - 1))
        self._slot = slot
        self.project_button.setText("Projects ▾" if slot is None else f"Project {slot + 1} ▾")
        linked = project.get("file")
        linked = Path(linked) if isinstance(linked, str) else None
        if linked is not None and slot is not None:  # a recovery copy of a named project
            current = read_project(linked)
            if not current or current.get("stamp", 0) > project.get("stamp", 0):
                linked = None  # the file is gone or newer: leave it alone
        self._file = linked
        loaded = {str(c.info.path) for c in self.clips}
        missing = [p for p in saved if p not in loaded]  # also files that failed to open
        if missing:
            self._slot = self._file = None  # do not overwrite the project with fewer clips
            self.project_button.setText("Projects ▾")
        if self._file is not None:
            self.project_button.setText(f"{self._file.stem[:18]} ▾")
        if self.clips:
            self._saved_state = self.project_state(self.project_data())
        if missing:
            QMessageBox.warning(self, "Files not restored", "\n".join(missing))
