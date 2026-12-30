"""Load / save window: one row per project slot, each with a delete button."""
from PySide6.QtCore import QByteArray, QSize
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from desktop_app.services.projects import load_slots


class ProjectDialog(QDialog):
    def __init__(self, page, saving: bool) -> None:
        super().__init__(page)
        self.page, self.saving, self.chosen = page, saving, None
        self.setWindowTitle("Save project" if saving else "Load project")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Pick a slot to save into." if saving else "Pick a project to open."))
        self.rows = []
        for number in range(len(load_slots(page.project_file))):
            row = QHBoxLayout()
            layout.addLayout(row)
            open_button, delete_button = QPushButton(), QPushButton("🗑")
            open_button.setObjectName("plain")
            delete_button.setObjectName("plain")
            delete_button.setToolTip("Delete this project")
            delete_button.setFixedWidth(44)
            open_button.setAutoDefault(False)
            delete_button.setAutoDefault(False)
            open_button.clicked.connect(lambda _=False, n=number: self.pick(n))
            delete_button.clicked.connect(lambda _=False, n=number: self.delete(n))
            row.addWidget(open_button, 1)
            row.addWidget(delete_button)
            self.rows.append((open_button, delete_button))
        self.refresh()

    def refresh(self) -> None:
        for number, (project, (open_button, delete_button)) in enumerate(
                zip(load_slots(self.page.project_file), self.rows)):
            text = "empty"
            if project:
                auto = " · auto" if project.get("auto") else ""
                text = f"{project.get('name', '?')}  ({project.get('saved', '')}{auto})"
            picture = QPixmap()
            if project and project.get("thumb"):
                picture.loadFromData(QByteArray.fromBase64(project["thumb"].encode()))
            open_button.setIcon(QIcon() if picture.isNull() else QIcon(picture))
            open_button.setIconSize(QSize(80, 44))
            open_button.setText(f"{number + 1}.  {text}".replace("&", "&&"))
            open_button.setEnabled(self.saving or bool(project))
            delete_button.setEnabled(bool(project))

    def pick(self, number: int) -> None:
        self.chosen = number
        self.accept()

    def delete(self, number: int) -> None:
        self.page.delete_project(number)
        self.refresh()
