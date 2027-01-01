"""Editor settings: named tabs across the top, as in the Image Editor."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QAbstractSlider, QAbstractSpinBox, QButtonGroup, QComboBox, QFrame, QGridLayout, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget)

COLUMNS = 3  # full names stay readable at the narrowest panel width
# Set on each button so the page's sheet cannot squash it; the colours still come from the theme.
TAB_STYLE = ("QPushButton#tab { min-height:38px; max-height:38px; padding:0 6px; font-size:10pt;"
             " border:1px solid rgba(110,130,160,110); border-radius:9px; }"
             "QPushButton#tab:checked { border-color:#d9660a; }")


class SettingsTabs(QWidget):
    """The parts of the QTabWidget API the editor uses."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._bar = QGridLayout()
        self._bar.setSpacing(8)
        layout.addLayout(self._bar)
        line = QFrame()  # divides the tabs from their settings
        line.setFixedHeight(2)
        line.setStyleSheet("background:rgba(110,130,160,120); border:0;")
        layout.addSpacing(4)
        layout.addWidget(line)
        self._stack = QStackedWidget()
        layout.addWidget(self._stack, 1)
        self._group = QButtonGroup(self)
        self._group.idClicked.connect(self.setCurrentIndex)
        self._titles: list[str] = []
        self._hidden: set[int] = set()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.guard(self)

    def guard(self, root: QWidget) -> None:
        """Scrolling over a control must scroll the panel, never change the value."""
        for widget in root.findChildren(QWidget):
            if (isinstance(widget, (QAbstractSpinBox, QComboBox))
                    or (isinstance(widget, QAbstractSlider) and widget.metaObject().className() != "QScrollBar")):
                widget.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Wheel:
            event.ignore()  # lets the event carry on to the scroll area
            return True
        return super().eventFilter(watched, event)

    def addTab(self, widget: QWidget, title: str) -> int:  # noqa: N802
        index = self._stack.addWidget(widget)
        button = QPushButton(title.replace("&", "&&"))
        button.setObjectName("tab")
        button.setCheckable(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setStyleSheet(TAB_STYLE)
        self._titles.append(title)
        self._group.addButton(button, index)
        self._place()
        if index == 0:
            button.setChecked(True)
        return index

    def _place(self) -> None:
        """Lay out the visible tabs in rows, leaving no gap where one is hidden."""
        shown = [i for i in range(len(self._titles)) if i not in self._hidden]
        for position, index in enumerate(shown):
            self._bar.addWidget(self._group.button(index), *divmod(position, COLUMNS))

    def count(self) -> int:
        return self._stack.count()

    def tabText(self, index: int) -> str:  # noqa: N802
        return self._titles[index]

    def currentIndex(self) -> int:  # noqa: N802
        return self._stack.currentIndex()

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        button = self._group.button(index)
        if button is None:
            return
        button.setChecked(True)
        self._stack.setCurrentIndex(index)

    def setTabVisible(self, index: int, shown: bool) -> None:  # noqa: N802
        button = self._group.button(index)
        self._hidden.discard(index) if shown else self._hidden.add(index)
        self._bar.removeWidget(button)
        button.setVisible(shown)
        self._place()
        if not shown and self.currentIndex() == index:
            self.setCurrentIndex(0)
