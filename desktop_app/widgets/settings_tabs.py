"""Editor settings: a horizontally scrollable row of tabs above the pages."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

BAR_HEIGHT = 8


class SettingsTabs(QWidget):
    """The parts of the QTabWidget API the editor uses."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        row = QWidget()
        row.setObjectName("tabColumn")
        self._row = QHBoxLayout(row)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(4)
        self._row.addStretch(1)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(row)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.horizontalScrollBar().setStyleSheet(
            f"QScrollBar:horizontal {{ height:{BAR_HEIGHT}px; background:transparent; border:0; }}"
            "QScrollBar::handle:horizontal { background:rgba(128,140,160,140); border-radius:4px;"
            " min-width:32px; }"
            "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width:0; }"
            "QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background:transparent; }")
        self._scroll.viewport().installEventFilter(self)
        layout.addWidget(self._scroll)
        self._stack = QStackedWidget()
        layout.addWidget(self._stack, 1)
        self._group = QButtonGroup(self)
        self._group.idClicked.connect(self.setCurrentIndex)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        """A normal mouse wheel over the tab row scrolls it sideways."""
        if event.type() == QEvent.Type.Wheel:
            delta = event.angleDelta().x() or event.angleDelta().y()
            bar = self._scroll.horizontalScrollBar()
            bar.setValue(bar.value() - delta // 2)
            return True
        return super().eventFilter(watched, event)

    def addTab(self, widget: QWidget, title: str) -> int:  # noqa: N802
        index = self._stack.addWidget(widget)
        button = QPushButton(title)
        button.setObjectName("tab")
        button.setCheckable(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._group.addButton(button, index)
        self._row.insertWidget(index, button)
        if index == 0:
            button.setChecked(True)
        button.ensurePolished()
        self._scroll.setFixedHeight(max(36, button.sizeHint().height()) + BAR_HEIGHT + 2)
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
        self._scroll.ensureWidgetVisible(button, 4, 0)

    def setTabVisible(self, index: int, shown: bool) -> None:  # noqa: N802
        self._group.button(index).setVisible(shown)
        if not shown and self.currentIndex() == index:
            self.setCurrentIndex(0)
