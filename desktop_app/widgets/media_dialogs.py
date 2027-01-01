"""Scan, duplicate, metadata and subtitle search windows for the Library."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QFile, Qt
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFormLayout,
                               QInputDialog, QLineEdit, QMessageBox, QProgressDialog,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from desktop_app.services import media_tools


def busy(parent, text: str, job, abandon: bool = False, status=None,
         title: str = "Media library"):
    """Run job(cancel_event) off the UI thread; None when cancelled.

    `abandon` is for read-only jobs: Cancel returns at once and the result is dropped.
    """
    cancel, result = threading.Event(), []

    def work():
        try:
            result.append((job(cancel), None))
        except Exception as exc:
            result.append((None, exc))

    box = QProgressDialog(text, "Cancel", 0, 0, parent)
    box.setWindowModality(Qt.WindowModality.WindowModal)
    box.show()
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    while thread.is_alive():
        QApplication.processEvents()
        if status is not None and not cancel.is_set():
            label, done, total = status()
            box.setLabelText(label)
            box.setMaximum(total)
            box.setValue(min(done, total - 1))
        if box.wasCanceled():
            cancel.set()
            if abandon:
                box.close()
                return None
        time.sleep(0.03)
    box.close()
    value, error = result[0]
    if error is not None:
        QMessageBox.warning(parent, title, str(error))
    return None if cancel.is_set() else value


def show_duplicates(parent, library, paths) -> None:
    groups = busy(parent, "Comparing files…", lambda c: media_tools.find_duplicates(paths, c))
    if not groups:
        if groups is not None:
            QMessageBox.information(parent, "Duplicates", "No identical files were found.")
        return
    dialog = QDialog(parent)
    dialog.setWindowTitle("Duplicates: tick the copies to move to the recycle bin")
    dialog.resize(640, 420)
    tree = QTreeWidget()
    tree.setHeaderHidden(True)
    for n, group in enumerate(groups, 1):
        head = QTreeWidgetItem(tree, [f"Group {n}: {len(group)} identical files"])
        for path in group:
            item = QTreeWidgetItem(head, [str(path)])
            item.setCheckState(0, Qt.CheckState.Unchecked)
    tree.expandAll()
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                               | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout = QVBoxLayout(dialog)
    layout.addWidget(tree)
    layout.addWidget(buttons)
    if not dialog.exec():
        return
    failed = []
    for n, group in enumerate(groups):
        head = tree.topLevelItem(n)
        chosen = [p for i, p in enumerate(group)
                  if head.child(i).checkState(0) == Qt.CheckState.Checked]
        if len(chosen) == len(group):  # one copy always stays
            chosen = chosen[1:]
        for path in chosen:
            moved = QFile.moveToTrash(str(path))
            if moved[0] if isinstance(moved, tuple) else moved:
                library.forget(path)
            else:
                failed.append(str(path))
    if failed:
        QMessageBox.warning(parent, "Duplicates", "Could not move:\n" + "\n".join(failed))


def edit_tags(parent, path) -> None:
    tags = busy(parent, "Reading details…", lambda _: media_tools.read_tags(path))
    if tags is None:
        return
    dialog = QDialog(parent)
    dialog.setWindowTitle(f"Details: {path.name}")
    form = QFormLayout(dialog)
    fields = {name: QLineEdit(value) for name, value in tags.items()}
    for name, field in fields.items():
        form.addRow(name.title(), field)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                               | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec():
        new = {name: field.text() for name, field in fields.items()}
        busy(parent, "Saving…", lambda _: media_tools.write_tags(path, new))


def find_subtitles(parent, path) -> None:
    stored = media_tools.key_file()
    key = stored.read_text(encoding="utf-8").strip() if stored.is_file() else ""
    if not key:
        key, ok = QInputDialog.getText(parent, "OpenSubtitles",
                                       "API key (free at opensubtitles.com):")
        key = key.strip()
        if not ok or not key:
            return
    query, ok = QInputDialog.getText(parent, "Find subtitles", "Title:", text=path.stem)
    if not ok or not query.strip():
        return
    language, ok = QInputDialog.getText(parent, "Find subtitles", "Language code:", text="en")
    if not ok or not language.strip():
        return
    found = busy(parent, "Searching…",
                 lambda _: media_tools.search_subtitles(query.strip(), language.strip(), key))
    if not found:
        if found is not None:
            QMessageBox.information(parent, "Find subtitles", "Nothing was found.")
        return
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_text(key, encoding="utf-8")  # saved only once it has worked
    names = [f"{n}. {text}" for n, (text, _) in enumerate(found, 1)]
    choice, ok = QInputDialog.getItem(parent, "Find subtitles", "Download:", names, 0, False)
    if ok:
        file_id = found[names.index(choice)][1]
        saved = busy(parent, "Downloading…", lambda _: media_tools.download_subtitle(
            file_id, key, path, language.strip()))
        if saved:
            QMessageBox.information(parent, "Find subtitles",
                                    f"Saved {saved.name}. Reopen the video to load it.")
