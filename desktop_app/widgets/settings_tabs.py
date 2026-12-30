"""Editor settings: a vertically scrollable tab list beside the pages."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

TAB_WIDTH = 104


class SettingsTabs(QWidget):
    """The parts of the QTabWidget API the editor uses."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        column = QWidget()
        column.setObjectName("tabColumn")
        self._column = QVBoxLayout(column)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(4)
        self._column.addStretch(1)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(column)
        self._scroll.setFixedWidth(TAB_WIDTH)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        layout.addWidget(self._scroll)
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
        self._group.addButton(button, index)
        self._column.insertWidget(index, button)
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
        self._scroll.ensureWidgetVisible(button, 0, 4)

    def setTabVisible(self, index: int, shown: bool) -> None:  # noqa: N802
        self._group.button(index).setVisible(shown)
        if not shown and self.currentIndex() == index:
            self.setCurrentIndex(0)
