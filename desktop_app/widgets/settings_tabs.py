"""Full-width tab widget for the editor settings panel."""
from __future__ import annotations


from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QTabBar, QTabWidget, QWidget)



class FullWidthTabBar(QTabBar):
    """Keep readable tab widths, then spread any remaining width evenly."""

    def tabSizeHint(self, index: int) -> QSize:  # noqa: N802
        hint = super().tabSizeHint(index)
        parent = self.parentWidget()
        count = self.count()
        if parent is None or count == 0:
            return hint
        natural_width = sum(QTabBar.tabSizeHint(self, i).width() for i in range(count))
        extra = max(0, parent.width() - natural_width)
        width, remainder = divmod(extra, count)
        return QSize(hint.width() + width + (1 if index < remainder else 0), hint.height())


class SettingsTabs(QTabWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setTabBar(FullWidthTabBar(self))
