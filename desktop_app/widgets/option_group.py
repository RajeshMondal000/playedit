"""A row or grid of toggle buttons with the parts of the QComboBox API the editor uses."""
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QGridLayout, QLabel, QPushButton, QWidget


class OptionGroup(QWidget):
    currentIndexChanged = Signal(int)
    activated = Signal(int)  # the person clicked an option

    def __init__(self, columns: int = 2, parent=None) -> None:
        super().__init__(parent)
        self._columns: int = columns
        self._data: list[Any] = []
        self._index: int = -1
        self.label: QLabel | None = None
        self._hidden: set[int] = set()
        self._group = QButtonGroup(self)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(4)
        self._group.idClicked.connect(self._clicked)

    def addItem(self, text: str, data: Any = None) -> None:  # noqa: N802
        index = len(self._data)
        button = QPushButton(text)
        button.setObjectName("option")
        button.setCheckable(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._group.addButton(button, index)
        self._grid.addWidget(button, index // self._columns, index % self._columns)
        self._data.append(data)
        if self._index < 0:
            self.setCurrentIndex(0)

    def _clicked(self, index: int) -> None:
        self.setCurrentIndex(index)
        self.activated.emit(index)

    def setItemVisible(self, index: int, shown: bool) -> None:  # noqa: N802
        if shown == (index not in self._hidden):
            return
        self._hidden.symmetric_difference_update({index})
        self._group.button(index).setVisible(shown)
        buttons = [self._group.button(i) for i in range(len(self._data))]
        for button in buttons:
            self._grid.removeWidget(button)
        visible = [b for i, b in enumerate(buttons) if i not in self._hidden]
        for place, button in enumerate(visible):
            self._grid.addWidget(button, place // self._columns, place % self._columns)

    def setItemEnabled(self, index: int, enabled: bool) -> None:  # noqa: N802
        self._group.button(index).setEnabled(enabled)

    def setItemText(self, index: int, text: str) -> None:  # noqa: N802
        self._group.button(index).setText(text)

    def setItemIcon(self, index: int, image) -> None:  # noqa: N802
        self._group.button(index).setIcon(image)

    def count(self) -> int:
        return len(self._data)

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        if not 0 <= index < len(self._data):
            return
        self._group.button(index).setChecked(True)
        if index != self._index:
            self._index = index
            self.currentIndexChanged.emit(index)

    def currentIndex(self) -> int:  # noqa: N802
        return self._index

    def currentData(self) -> Any:  # noqa: N802
        return self.itemData(self._index)

    def itemData(self, index: int) -> Any:  # noqa: N802
        return self._data[index] if 0 <= index < len(self._data) else None

    def findData(self, data: Any) -> int:  # noqa: N802
        return self._data.index(data) if data in self._data else -1
