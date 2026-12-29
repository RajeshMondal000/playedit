"""Shared themes for the desktop application."""
import re

from desktop_app.runtime import bundle_root

APP_STYLESHEET = r"""
QMainWindow, QWidget {
    background: #111a17;
    color: #eaf3f0;
    font-family: "Segoe UI";
    font-size: 10pt;
}
QMenuBar {
    background: #16211e;
    color: #deede8;
    border-bottom: 1px solid #2a403a;
    padding: 3px 8px;
}
QMenuBar::item { padding: 6px 10px; background: transparent; }
QMenuBar::item:selected { background: #2b463e; border-radius: 5px; }
QMenu {
    background: #1d2d28;
    color: #eaf3f0;
    border: 1px solid #38524a;
    padding: 5px;
}
QMenu::item { padding: 7px 26px 7px 12px; border-radius: 4px; }
QMenu::item:selected { background: #1d6756; }
QPushButton, QToolButton, QComboBox {
    background: #233530;
    color: #eaf3f0;
    border: 1px solid #3a554d;
    border-radius: 8px;
    padding: 9px 13px;
    min-height: 20px;
}
QPushButton:hover, QToolButton:hover, QComboBox:hover { background: #2e4941; }
QPushButton:pressed, QToolButton:pressed { background: #1a2e28; }
QPushButton:disabled, QToolButton:disabled { color: #6d837c; background: #1c2824; }
QPushButton#primaryButton {
    background: #19876e;
    border-color: #1aa585;
    color: #ffffff;
    font-weight: 650;
}
QPushButton#primaryButton:hover { background: #1b9e7f; }
QPushButton#secondaryButton { background: #1d2b27; }
QLabel#brandTitle { color: #f6faf9; font-size: 25pt; font-weight: 750; letter-spacing: 1px; }
QLabel#pageTitle { color: #f3f9f7; font-size: 19pt; font-weight: 700; }
QLabel#sectionTitle { color: #eaf3f0; font-size: 12pt; font-weight: 650; }
QLabel#muted { color: #95afa7; }
QLabel#eyebrow { color: #1bdcaf; font-size: 9pt; font-weight: 700; letter-spacing: 1.5px; }
QLabel#fileLabel { color: #e8f4f0; font-weight: 650; }
QLabel#timeLabel { color: #cadcd7; font-family: Consolas; font-size: 9pt; min-width: 76px; }
QFrame#surfaceCard {
    background: #1a2924;
    border: 1px solid #2f4740;
    border-radius: 16px;
}
QFrame#videoSurface {
    background: #060908;
    border: none;
    border-radius: 0;
}
QFrame#heroAccent {
    background: #204036;
    border: 1px solid #3b7564;
    border-radius: 16px;
}
QSlider::groove:horizontal { height: 5px; background: #344b44; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #18bf98; border-radius: 2px; }
QSlider::handle:horizontal {
    background: #f5fefb;
    border: 1px solid #1bdbae;
    width: 13px;
    margin: -5px 0;
    border-radius: 6px;
}
QComboBox QAbstractItemView {
    background: #1e2e29;
    color: #eaf3f0;
    selection-background-color: #1d6756;
    border: 1px solid #3a554d;
}
QPushButton#transport { padding: 8px 9px; }
QPushButton:checked { background: #1d6756; border-color: #18bf98; }
QListWidget { background: #16211e; border: 1px solid #2f4740; border-radius: 10px; padding: 4px; }
QListWidget::item { padding: 6px; border-radius: 6px; }
QListWidget::item:selected { background: #2b473f; }
QFrame#videoSurface[fullscreen="true"] { border: none; border-radius: 0; background: #000000; }
QStatusBar { background: #16211e; color: #97ada6; border-top: 1px solid #2a403a; }
"""

_LIGHT = {
    "#111a17": "#f5f9f8", "#eaf3f0": "#1e2d29", "#16211e": "#ffffff", "#deede8": "#1e2d29",
    "#2a403a": "#d5e4df", "#2b463e": "#dff4ee", "#1d2d28": "#ffffff", "#38524a": "#c6dad4",
    "#233530": "#ffffff", "#3a554d": "#c6dad4", "#2e4941": "#e9f8f4", "#1a2e28": "#d9f1ea",
    "#6d837c": "#9db2ac", "#1c2824": "#edf3f1", "#1d2b27": "#ffffff", "#f6faf9": "#12201c",
    "#f3f9f7": "#12201c", "#eaf3f0": "#1e2d29", "#95afa7": "#5e7870", "#e8f4f0": "#1e2d29",
    "#cadcd7": "#3f5750", "#1a2924": "#ffffff", "#2f4740": "#d5e4df", "#204036": "#e6f9f3",
    "#344b44": "#cfe0db", "#1e2e29": "#ffffff", "#2b473f": "#dff4ee", "#97ada6": "#5e7870",
}


_LIGHT.update({"#101413": "#f5f9f8", "#e6e6e6": "#1e2d29", "#17201d": "#ffffff", "#2c3834": "#d5e4df", "#22312c": "#ffffff", "#3d4f4a": "#c6dad4", "#0f0f0f": "#ffffff", "#f1f1f1": "#192924", "#272727": "#e9f2ef", "#3f3f3f": "#dae8e4", "#2d2d2d": "#dff4ee", "#1f1f1f": "#eff7f4", "#aaaaaa": "#5e7870", "#717171": "#8da39c", "#39554d": "#c6dad4", "#20352f": "#ecfbf6", "#233731": "#eff7f4", "#3a574e": "#c6dad4", "#a4cabe": "#50766b", "#1de3b5": "#157660", "#f5fbf9": "#12201c", "#acc2bc": "#516c64", "#b0f4e0": "#157660", "#3c4945": "#c6dad4"})
_current = "dark"


def color(value: str) -> str:
    """A dark-theme colour as it should look in the active theme."""
    return _LIGHT.get(value, value) if _current == "light" else value


def themed(css: str) -> str:
    return re.sub("#[0-9a-f]{6}", lambda m: color(m[0]), css)


def set_theme(theme: str) -> None:
    global _current
    _current = "light" if theme == "light" else "dark"


def checkbox_style() -> str:
    tick = (bundle_root() / "assets" / "check.png").as_posix()
    return ("QCheckBox { spacing: 8px; }"
            "QCheckBox::indicator { width: 16px; height: 16px; border: 2px solid #7d958e;"
            " border-radius: 4px; background: transparent; }"
            "QCheckBox::indicator:checked { background: #14997a; border-color: #14997a;"
            f' image: url("{tick}"); }}')


def stylesheet(theme: str) -> str:
    if theme != "light":
        return APP_STYLESHEET + checkbox_style()
    text = re.sub("#[0-9a-f]{6}", lambda m: _LIGHT.get(m[0], m[0]), APP_STYLESHEET)
    # Selected menu rows and checked buttons need white text on blue.
    return text + "QMenu::item:selected, QPushButton:checked { color: #ffffff; }" + checkbox_style()
