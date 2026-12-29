"""The "resume or start over" prompt, drawn like the popup menus."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from desktop_app.styles import MENU_LOOK


class ResumeDialog(QDialog):
    """exec() is truthy for Resume; Escape or the other button starts over."""

    def __init__(self, parent: QWidget, time_text: str, theme: str) -> None:
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Resume playback?")
        self.setStyleSheet("QDialog { background: transparent; }")
        (start, middle, end), text, edge, _hover, _dim = MENU_LOOK[
            "light" if theme == "light" else "dark"]

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("resumeCard")
        card.setMinimumWidth(360)
        card.setStyleSheet(
            f"QFrame#resumeCard {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1,"
            f" stop:0 {start}, stop:0.5 {middle}, stop:1 {end});"
            f" border: 1px solid {edge}; border-radius: 16px; }}"
            f"QLabel {{ color: {text}; background: transparent; }}")
        outer.addWidget(card)

        column = QVBoxLayout(card)
        column.setContentsMargins(22, 20, 22, 18)
        column.setSpacing(8)
        title = QLabel("Resume playback?")
        title.setStyleSheet("font-size: 13pt; font-weight: 700;")
        column.addWidget(title)
        column.addWidget(QLabel(f"Continue from {time_text}"))
        column.addSpacing(8)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        restart = QPushButton("Start from beginning")
        restart.setAutoDefault(False)
        restart.clicked.connect(self.reject)
        resume = QPushButton("Resume")
        resume.setObjectName("primaryButton")
        resume.setDefault(True)
        resume.clicked.connect(self.accept)
        buttons.addWidget(restart)
        buttons.addWidget(resume)
        column.addLayout(buttons)
