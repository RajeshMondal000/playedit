"""Home hub: recent projects and exports, batch conversion, file details, crash recovery."""
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QLockFile, Qt, QUrl
from PySide6.QtGui import QCursor, QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMenu, QMessageBox

from desktop_app.editor.models import Clip
from desktop_app.playlist.service import VIDEO_EXT
from desktop_app.runtime import data_dir
from desktop_app.services.export import Settings, probe
from desktop_app.services.projects import EXTENSION, load_slots
from desktop_app.services.recent import recent_exports, recent_projects

PROFILES = {  # name -> (extension, settings); None means the editor's current settings
    "Compatible MP4 (H.264 / AAC)": ("mp4", Settings()),
    "Smaller MP4 (H.265)": ("mp4", Settings(video_codec="libx265", crf=28)),
    "Web (WebM VP9 / Opus)": ("webm", Settings("libvpx-vp9", "libopus", 32)),
    "Audio only (MP3)": ("mp3", Settings(audio_kbps=192)),
    "Current editor settings": ("", None),
}


class HubMixin:
    """Part of MainWindow."""

    _session = None

    def show_recent_menu(self) -> None:
        menu = QMenu(self)
        editor = self.editor_page

        def add(target, text, slot):
            target.addAction(text.replace("&", "&&")).triggered.connect(lambda *_: slot())

        menu.addSection("Recent projects")
        saved = sorted(((p, n) for n, p in enumerate(load_slots(editor.project_file)) if p),
                       key=lambda item: item[0].get("stamp", 0), reverse=True)
        for project, slot in saved[:5]:
            note = " · autosaved" if project.get("auto") else ""
            add(menu, f"{project.get('name', 'Project')}  ({project.get('saved', '')}{note})",
                lambda n=slot: (self.show_editor(), editor.load_project(n)))
        files = [p for p in recent_projects() if p.is_file()][:5]
        for path in files:
            add(menu, path.name, lambda p=path: self.open_project_file(p))
        if not saved and not files:
            menu.addAction("None yet").setEnabled(False)
        exports = [p for p in recent_exports() if p.is_file()][:6]
        if exports:
            menu.addSection("Recent exports")
            for path in exports:
                sub = menu.addMenu(path.name.replace("&", "&&"))
                add(sub, "Play", lambda p=path: self.play_from_home([str(p)]))
                add(sub, "Open folder", lambda p=path: QDesktopServices.openUrl(
                    QUrl.fromLocalFile(str(p.parent))))
        menu.addSeparator()
        add(menu, "Open project file…", lambda: (self.show_editor(), editor.open_file()))
        add(menu, "Batch convert files…", lambda: self.batch_convert(False))
        add(menu, "Batch convert a folder…", lambda: self.batch_convert(True))
        add(menu, "File information…", self.show_file_info)
        menu.exec(QCursor.pos())
        menu.deleteLater()

    def open_project_file(self, path) -> None:
        self.show_editor()
        self.editor_page.open_project_path(Path(path))

    def show_file_info(self) -> None:
        chosen = QFileDialog.getOpenFileName(self, "File information")[0]
        if not chosen:
            return
        try:
            info = probe(chosen)
        except Exception as exc:  # unreadable file or missing ffprobe
            QMessageBox.warning(self, "File information", str(exc))
            return
        lines = [Path(chosen).name, f"Duration: {time.strftime('%H:%M:%S', time.gmtime(info.duration))}",
                 f"Size: {Path(chosen).stat().st_size / 1048576:.1f} MB"]
        for section, rows in info.details:
            lines += [f"\n{section}", *(f"    {k}: {v}" for k, v in rows)]
        QMessageBox.information(self, "File information", "\n".join(lines))

    def batch_convert(self, whole_folder: bool) -> None:
        if whole_folder:
            folder = QFileDialog.getExistingDirectory(self, "Convert every video in folder")
            files = sorted(p for p in Path(folder).iterdir()
                           if p.is_file() and p.suffix.lower() in VIDEO_EXT) if folder else []
        else:
            files = [Path(p) for p in QFileDialog.getOpenFileNames(self, "Videos to convert")[0]]
        if not files:
            return
        name, ok = QInputDialog.getItem(self, "Batch convert", "Preset:", list(PROFILES), 0, False)
        if not ok:
            return
        output = QFileDialog.getExistingDirectory(self, "Save converted files into")
        if not output:
            return
        editor = self.editor_page
        extension, settings = PROFILES[name]
        extension = extension or editor.container.currentData()
        jobs, failed, taken = [], [], set()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for path in files:
                try:
                    clip = Clip(probe(path))
                except Exception:
                    failed.append(path.name)
                    continue
                target, number = Path(output) / f"{path.stem}_converted.{extension}", 1
                while target.exists() or target in taken:
                    number += 1
                    target = Path(output) / f"{path.stem}_converted_{number}.{extension}"
                taken.add(target)
                jobs.append(([clip], target))
        finally:
            QApplication.restoreOverrideCursor()
        if failed:
            QMessageBox.warning(self, "Skipped", "\n".join(failed[:20]))
        if jobs:
            self.show_editor()
            editor.start(jobs, settings)
            editor.show_queue()

    # --- crash recovery ---
    def start_session(self) -> None:
        """Offer the last autosave if the previous run did not close properly."""
        data_dir().mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(data_dir() / "session.lock"))
        lock.setStaleLockTime(0)  # stale only when its process is gone
        if not lock.tryLock(0):
            return  # another window is running
        self._session, marker = lock, data_dir() / "session"
        try:
            previous = float(marker.read_text())
        except (OSError, ValueError):
            previous = None
        try:
            marker.write_text(str(time.time()))
        except OSError:
            return
        if previous is None:
            return
        newer = [(p.get("stamp", 0), n, p) for n, p in
                 enumerate(load_slots(self.editor_page.project_file))
                 if p and p.get("stamp", 0) >= previous]
        if not newer:
            return
        _, slot, project = max(newer, key=lambda item: item[0])
        if QMessageBox.question(
                self, "Restore your work",
                f"PlayEdit did not close properly.\nRestore \"{project.get('name')}\""
                f" (saved {project.get('saved')})?") == QMessageBox.StandardButton.Yes:
            self.show_editor()
            self.editor_page.load_project(slot)

    def end_session(self) -> None:
        if self._session is not None:
            (data_dir() / "session").unlink(missing_ok=True)
            self._session.unlock()
            self._session = None
