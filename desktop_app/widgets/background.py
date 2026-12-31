"""Run slow work off the UI thread while a cancellable progress window is shown."""
from __future__ import annotations

import threading

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QProgressDialog


def run_in_background(parent, title: str, items: list, work) -> list:
    """[(item, result or exception)] of work(item, cancel); [] if the user cancelled."""
    cancel, results = threading.Event(), []

    def run() -> None:
        for item in items:
            if cancel.is_set():
                return
            try:
                results.append((item, work(item, cancel)))
            except Exception as exc:  # reported by the caller, per item
                results.append((item, exc))

    dialog = QProgressDialog(title, "Cancel", 0, len(items), parent)
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    dialog.setMinimumDuration(400)  # nothing flashes up for quick jobs
    dialog.canceled.connect(cancel.set)
    loop, timer = QEventLoop(), QTimer()
    thread = threading.Thread(target=run, daemon=True)

    def check() -> None:
        if not thread.is_alive():
            loop.quit()
        elif not cancel.is_set():
            dialog.setValue(min(len(results), len(items) - 1))

    timer.timeout.connect(check)
    thread.start()
    timer.start(50)
    loop.exec()
    timer.stop()
    stopped = cancel.is_set()
    dialog.reset()
    dialog.deleteLater()
    return [] if stopped else results
