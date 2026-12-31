"""Editor stylesheets."""
from __future__ import annotations

from desktop_app.runtime import bundle_root





STYLE = """
QWidget { background:transparent; color:#e7edf5; font-family:"Segoe UI"; font-size:10pt; }
QToolTip { background:rgba(25,38,58,235); color:#e7edf5; border:1px solid #39485e; padding:4px 6px; }
QLabel { background:transparent; }
QFrame#card { background:rgba(18,29,46,220); border:0; border-radius:14px; }
QFrame#card QLabel { background:transparent; border:0; }
QFrame#section { background:transparent; border:0; }
QPushButton#blue { background:qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #f07816, stop:1 #ff8a24); color:#ffffff; border:1px solid #ff8a24; border-radius:9px; padding:9px 14px; font-weight:700; }
QPushButton#blue:hover { background:#ff922f; }
QPushButton#blue:disabled, QPushButton#plain:disabled { background:#1a2333; color:#66758a; border:1px solid #2b374a; }
QPushButton#plain { background:#202c3e; color:#e7edf5; border:1px solid #39485e; border-radius:9px; padding:7px 12px; }
QPushButton#plain:hover { background:#2b3a50; border-color:#53647d; }
QSpinBox, QDoubleSpinBox, QLineEdit, QListWidget, QComboBox { background:#19263a; color:#e7edf5; border:1px solid #35445b; border-radius:8px; padding:6px 9px; }
QSlider::groove:horizontal { height:6px; background:#2b394e; border-radius:3px; }
QSlider::handle:horizontal { width:14px; margin:-4px 0; border-radius:7px; background:#11b88c; border:1px solid #52d7b3; }
QSlider::sub-page:horizontal { background:#0eb88a; border-radius:3px; }
QScrollArea { border:0; background:transparent; }
QTabWidget::pane { background:transparent; border:0; }
QTabBar::tab { background:#2a3a52; color:#f2f6fc; border:0; border-radius:9px; margin:0 2px 6px 2px; font-weight:600; }
QWidget#tabColumn { background:transparent; }
QPushButton#menuToggle { background:transparent; border:0; border-radius:9px; }
QPushButton#menuToggle:hover { background:#2a3a52; }
QPushButton#tab { background:#2a3a52; color:#f2f6fc; border:0; border-radius:9px; padding:0 4px; font-weight:600; }
QTabBar::tab:selected { background:#f07816; color:#ffffff; }
QPushButton#tab:checked { background:#f07816; color:#ffffff; }
QTabBar::tab:hover:!selected { background:#384c6a; }
QPushButton#tab:hover:!checked { background:#384c6a; }
QListWidget { outline:0; }
QListWidget::item { color:#e7edf5; background:transparent; border:1px solid transparent; }
QListWidget::item:selected { color:#e7edf5; background:#19263a; border:1px solid #f47716; }
QFrame#switch { background:#182438; border:1px solid #34445b; border-radius:22px; }
QFrame#switch QPushButton { border:0; border-radius:17px; padding:8px 18px; font-weight:700; }
QPushButton#green { background:#0caf86; color:#ffffff; }
QPushButton#ghost { background:transparent; color:#aeb9c9; }
QPushButton::menu-indicator { width:0; }
QSplitter::handle:horizontal { background:#26344a; margin:0 3px; }
QPushButton::menu-indicator { image:none; }
QDialog { background:#0f1726; }
QComboBox QAbstractItemView { background:#19263a; color:#e7edf5; selection-background-color:#f07816; }
QPushButton#option { background:#202c3e; color:#dce5ef; border:1px solid #39485e; border-radius:8px; padding:8px 10px; }
QPushButton#option:checked { background:qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #f07816, stop:1 #ff8a24); border:1px solid #ff8a24; color:#ffffff; }
QScrollBar:vertical, QScrollBar:horizontal { background:#111b2b; border:0; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal { background:#34445b; border-radius:4px; min-height:24px; min-width:24px; }
"""


LIGHT_STYLE = """
QWidget { background:transparent; color:#1d2938; font-family:"Segoe UI"; font-size:10pt; }
QToolTip { background:rgba(255,255,255,238); color:#1d2938; border:1px solid #c5d0dd; padding:4px 6px; }
QLabel { background:transparent; }
QFrame#card { background:rgba(255,255,255,175); border:0; border-radius:14px; }
QFrame#card QLabel, QFrame#section QLabel { background:transparent; border:0; }
QFrame#section { background:transparent; border:0; }
QPushButton#blue { background:#f47716; color:#ffffff; border:0; border-radius:9px; padding:9px 14px; font-weight:700; }
QPushButton#blue:hover { background:#ff8924; }
QPushButton#blue:disabled, QPushButton#plain:disabled { background:#e8edf3; color:#98a4b3; border:1px solid #d7dfe8; }
QPushButton#plain { background:#ffffff; color:#263548; border:1px solid #d7dfe8; border-radius:9px; padding:7px 12px; }
QPushButton#plain:hover { background:#edf2f7; border-color:#bcc8d6; }
QSpinBox, QDoubleSpinBox, QLineEdit, QListWidget, QComboBox { background:#ffffff; color:#1d2938; border:1px solid #d7dfe8; border-radius:8px; padding:6px 9px; }
QSlider::groove:horizontal { height:6px; background:#d5dde7; border-radius:3px; }
QSlider::handle:horizontal { width:14px; margin:-4px 0; border-radius:7px; background:#0caf86; border:1px solid #079b77; }
QSlider::sub-page:horizontal { background:#0caf86; border-radius:3px; }
QScrollArea { border:0; background:transparent; }
QTabWidget::pane { background:transparent; border:0; }
QTabBar::tab { background:#e3e9f0; color:#1d2938; border:0; border-radius:9px; margin:0 2px 6px 2px; font-weight:600; }
QWidget#tabColumn { background:transparent; }
QPushButton#menuToggle { background:transparent; border:0; border-radius:9px; }
QPushButton#menuToggle:hover { background:#e3e9f0; }
QPushButton#tab { background:#e3e9f0; color:#1d2938; border:0; border-radius:9px; padding:0 4px; font-weight:600; }
QTabBar::tab:selected { background:#f07816; color:#ffffff; }
QPushButton#tab:checked { background:#f07816; color:#ffffff; }
QTabBar::tab:hover:!selected { background:#d3dce7; }
QPushButton#tab:hover:!checked { background:#d3dce7; }
QListWidget { outline:0; }
QListWidget::item { color:#1d2938; background:transparent; border:1px solid transparent; }
QListWidget::item:selected { color:#1d2938; background:#e8edf3; border:1px solid #f47716; }
QFrame#switch { background:#e5ebf2; border:1px solid #d2dbe6; border-radius:22px; }
QFrame#switch QPushButton { border:0; border-radius:17px; padding:8px 18px; font-weight:700; }
QPushButton#green { background:#0caf86; color:#ffffff; }
QPushButton#ghost { background:transparent; color:#59687b; }
QPushButton::menu-indicator { width:0; image:none; }
QSplitter::handle:horizontal { background:#dce3eb; margin:0 4px; }
QDialog { background:#f2f5f8; }
QComboBox QAbstractItemView { background:#ffffff; color:#1d2938; selection-background-color:#f47716; selection-color:#ffffff; }
QPushButton#option { background:#ffffff; color:#263548; border:1px solid #d7dfe8; border-radius:8px; padding:8px 10px; }
QPushButton#option:checked { background:#f47716; border:1px solid #f47716; color:#ffffff; }
QScrollBar:vertical, QScrollBar:horizontal { background:#f2f5f8; border:0; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal { background:#c5d0dd; border-radius:4px; min-height:24px; min-width:24px; }
"""


def field_arrows() -> str:
    """Chevrons for the number boxes and lists in the settings tabs."""
    assets = (bundle_root() / "assets").as_posix()
    spin = "QSpinBox::{0}-button, QDoubleSpinBox::{0}-button"
    return ("QComboBox::drop-down { border:none; background:transparent; width:24px; }"
            f'QComboBox::down-arrow {{ image:url("{assets}/chevron_down.png"); width:12px; height:12px; }}'
            + "".join(f"{spin.format(d)} {{ border:none; background:transparent; width:22px; }}"
                      f'QSpinBox::{d}-arrow, QDoubleSpinBox::{d}-arrow {{ image:url("{assets}/chevron_{d}.png");'
                      " width:10px; height:10px; }" for d in ("up", "down")))
