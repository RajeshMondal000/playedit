"""Editor settings: pages with an icon column on the right that can also show the names."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import (
    QAbstractSlider, QAbstractSpinBox, QButtonGroup, QComboBox, QHBoxLayout, QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from desktop_app.widgets.icons import icon

ICON_WIDTH, NAMED_WIDTH = 44, 166
TAB_HEIGHTS = (26, 40)  # tabs shrink in short windows instead of scrolling out of sight


class SettingsTabs(QWidget):
    """The parts of the QTabWidget API the editor uses."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        column = self._holder = QWidget()
        column.setObjectName("tabColumn")
        column.setFixedWidth(ICON_WIDTH)
        self._column = QVBoxLayout(column)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(3)
        self._column.addStretch(0)  # takes what is left once the tabs are at full height
        self._stack = QStackedWidget()
        layout.addWidget(self._stack, 1)
        layout.addWidget(column)
        self._group = QButtonGroup(self)
        self._group.idClicked.connect(self.setCurrentIndex)
        self._tabs: list[tuple[str, str]] = []  # (title, icon name)
        self._ink = "#1d2938"
        # Placed by the owner beside the panel heading.
        self.menu_button = QPushButton()
        self.menu_button.setObjectName("menuToggle")
        self.menu_button.setCheckable(True)
        self.menu_button.setFixedSize(ICON_WIDTH, 32)
        self.menu_button.setIconSize(QSize(20, 20))
        self.menu_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.menu_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.menu_button.setToolTip("Show tab names")
        self.menu_button.toggled.connect(self.show_names)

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

    def show_names(self, shown: bool) -> None:
        self._holder.setFixedWidth(NAMED_WIDTH if shown else ICON_WIDTH)
        self._holder.setStyleSheet("QPushButton#tab { text-align:left; padding-left:10px; }"
                                   if shown else "")
        for index, (title, _) in enumerate(self._tabs):
            button = self._group.button(index)
            button.setText(f" {title}".replace("&", "&&") if shown else "")
            button.setToolTip("" if shown else title)
        self.menu_button.setToolTip("Hide tab names" if shown else "Show tab names")

    def set_ink(self, ink: str) -> None:
        """Recolour the icons for the theme; the selected tab's icon stays white."""
        self._ink = ink
        for index, (_, name) in enumerate(self._tabs):
            self._group.button(index).setIcon(icon(name, ink, on="#ffffff"))
        self.menu_button.setIcon(icon("menu", ink))

    def addTab(self, widget: QWidget, title: str, image: str) -> int:  # noqa: N802
        index = self._stack.addWidget(widget)
        button = QPushButton()
        button.setToolTip(title)
        button.setIconSize(QSize(20, 20))
        button.setIcon(icon(image, self._ink, on="#ffffff"))
        self._tabs.append((title, image))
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
        return self._tabs[index][0]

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
