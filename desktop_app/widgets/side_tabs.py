"""Categories as buttons down the left side; the buttons and each page scroll."""
from __future__ import annotations

from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QPushButton,
                               QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

# Flat buttons: no border; a plain grey shade on hover and on the open category.
STYLE = """
QPushButton { background: transparent; border: 0; outline: 0; border-radius: 8px;
              padding: 10px 12px; text-align: left; }
QPushButton:hover { background: rgba(128, 128, 128, 35); }
QPushButton:checked { background: rgba(128, 128, 128, 60); font-weight: bold; }
"""


def _scrolling(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(widget)
    return area


class SideTabs(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        column = QWidget()
        self.buttons = QVBoxLayout(column)
        self.buttons.setContentsMargins(0, 0, 0, 0)
        self.buttons.setSpacing(4)
        self.buttons.addStretch(1)
        side = _scrolling(column)
        side.setFixedWidth(190)
        self.group, self.stack = QButtonGroup(self), QStackedWidget()
        self.group.idClicked.connect(self.stack.setCurrentIndex)
        row.addWidget(side)
        row.addWidget(self.stack, 1)

    def addTab(self, widget: QWidget, title: str) -> None:  # noqa: N802
        if not isinstance(widget, (QScrollArea, QDialog)):  # those scroll by themselves
            widget = _scrolling(widget)
        index = self.stack.addWidget(widget)
        button = QPushButton(title)
        button.setCheckable(True)
        button.setAutoDefault(False)
        button.setStyleSheet(STYLE)
        button.setChecked(index == 0)
        self.group.addButton(button, index)
        self.buttons.insertWidget(index, button)

    def count(self) -> int:
        return self.stack.count()

    def tabText(self, index: int) -> str:  # noqa: N802
        return self.group.button(index).text()

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        self.group.button(index).setChecked(True)
        self.stack.setCurrentIndex(index)
