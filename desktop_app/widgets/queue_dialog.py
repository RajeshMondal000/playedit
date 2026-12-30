"""Export jobs with their status; any one of them can be cancelled."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout


class QueueDialog(QDialog):
    def __init__(self, page) -> None:
        super().__init__(page)
        self.page = page
        self.setWindowTitle("Export queue")
        self.resize(460, 320)
        layout = QVBoxLayout(self)
        self.list = QListWidget()
        layout.addWidget(self.list)
        cancel = QPushButton("Cancel selected")
        cancel.clicked.connect(lambda *_: self._cancel())
        layout.addWidget(cancel)
        timer = QTimer(self)
        timer.timeout.connect(self.refresh)
        timer.start(500)
        self.refresh()

    def refresh(self) -> None:
        jobs = list(self.page.queue_status.items())
        while self.list.count() > len(jobs):
            self.list.takeItem(0)
        while self.list.count() < len(jobs):
            self.list.addItem(QListWidgetItem())
        for row, (target, status) in enumerate(jobs):
            if status == "Exporting":
                status = f"Exporting {self.page.progress.value()}%"
            item = self.list.item(row)
            item.setText(f"{target.name} — {status}")
            item.setData(Qt.ItemDataRole.UserRole, target)

    def _cancel(self) -> None:
        if item := self.list.currentItem():
            self.page.cancel_job(item.data(Qt.ItemDataRole.UserRole))
            self.refresh()
