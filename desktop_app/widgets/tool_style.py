"""The Video Editor's look, shared by the Music Player and Image Editor."""
from __future__ import annotations

from PySide6.QtWidgets import QFrame, QPushButton, QWidget

from desktop_app.editor.theme import LIGHT_STYLE, STYLE, field_arrows
from desktop_app.styles import accented


def style_tool(page: QWidget, theme: str, extra: str = "") -> str:
    """Apply the editor's sheet to ``page`` and return the icon colour."""
    light = theme == "light"
    card, line = (("rgba(255,255,255,125)", "rgba(30,80,65,45)") if light else
                  ("rgba(10,18,30,110)", "rgba(255,255,255,30)"))
    ink = "#1c2430" if light else "#eaf0f7"
    page.setStyleSheet(accented((LIGHT_STYLE if light else STYLE) + field_arrows() + (
        f"QFrame#card {{ background:{card}; border:1px solid {line}; }}"
        "QFrame#stage { background:#000000; border-radius:14px; }"
        f"QTreeWidget, QListWidget {{ background:transparent; border:0; color:{ink}; }}"
        "QTreeWidget::item { padding:6px 2px; }"
        "QTreeWidget::item:selected, QListWidget::item:selected"
        f" {{ background:rgba(23,168,122,60); color:{ink}; }}"
        "QHeaderView, QHeaderView::section { background:transparent; border:0;"
        f" color:{ink}; font-weight:600; padding:2px; }}")) + extra)
    return ink


def card(name: str = "card") -> QFrame:
    frame = QFrame()
    frame.setObjectName(name)
    return frame


def button(layout, text: str, action=None, name: str = "plain") -> QPushButton:
    widget = QPushButton(text)
    widget.setObjectName(name)
    if action:
        widget.clicked.connect(lambda *_: action())
    if layout is not None:
        layout.addWidget(widget)
    return widget
