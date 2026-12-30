"""Editor settings: a column of tabs beside the pages, all visible at once."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

TAB_WIDTH = 104
TAB_HEIGHTS = (26, 40)  # tabs shrink in short windows instead of scrolling out of sight


class SettingsTabs(QWidget):
    """The parts of the QTabWidget API the editor uses."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        column = QWidget()
        column.setObjectName("tabColumn")
        column.setFixedWidth(TAB_WIDTH)
        self._column = QVBoxLayout(column)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(3)
        self._column.addStretch(0)  # takes what is left once the tabs are at full height
        layout.addWidget(column)
        self._stack = QStackedWidget()
        layout.addWidget(self._stack, 1)
        self._group = QButtonGroup(self)
        self._group.idClicked.connect(self.setCurrentIndex)

    def addTab(self, widget: QWidget, title: str) -> int:  # noqa: N802
        index = self._stack.addWidget(widget)
        button = QPushButton(title)
        button.setObjectName("tab")
        button.setCheckable(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        button.setMinimumHeight(TAB_HEIGHTS[0])
        button.setMaximumHeight(TAB_HEIGHTS[1])
        self._group.addButton(button, index)
        self._column.insertWidget(index, button, 1)
        if index == 0:
            button.setChecked(True)
        return index

    def count(self) -> int:
        return self._stack.count()

    def tabText(self, index: int) -> str:  # noqa: N802
        return self._group.button(index).text()

    def currentIndex(self) -> int:  # noqa: N802
        return self._stack.currentIndex()

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        button = self._group.button(index)
        if button is None:
            return
        button.setChecked(True)
        self._stack.setCurrentIndex(index)

    def setTabVisible(self, index: int, shown: bool) -> None:  # noqa: N802
        self._group.button(index).setVisible(shown)
        if not shown and self.currentIndex() == index:
            self.setCurrentIndex(0)
