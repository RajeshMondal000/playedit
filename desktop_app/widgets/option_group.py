"""A row or grid of toggle buttons with the parts of the QComboBox API the editor uses."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QGridLayout, QPushButton, QWidget


class OptionGroup(QWidget):
    currentIndexChanged = Signal(int)
    activated = Signal(int)  # the person clicked an option

    def __init__(self, columns: int = 2, parent=None) -> None:
        super().__init__(parent)
        self._columns, self._data, self._index = columns, [], -1
        self._group = QButtonGroup(self)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(4)
        self._group.idClicked.connect(self._clicked)

    def addItem(self, text: str, data=None) -> None:  # noqa: N802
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
        self._group.button(index).setVisible(shown)

    def setItemText(self, index: int, text: str) -> None:  # noqa: N802
        self._group.button(index).setText(text)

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

    def currentData(self):  # noqa: N802
        return self.itemData(self._index)

    def itemData(self, index: int):  # noqa: N802
        return self._data[index] if 0 <= index < len(self._data) else None

    def findData(self, data) -> int:  # noqa: N802
        return self._data.index(data) if data in self._data else -1
