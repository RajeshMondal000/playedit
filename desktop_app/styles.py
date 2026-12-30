"""Shared themes for the desktop application."""
import colorsys
import re

from desktop_app.runtime import bundle_root

APP_STYLESHEET = r"""
QWidget {
    background: transparent;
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
QMenu::item:selected { background: #13805f; color: #ffffff; }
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
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0f8f6c, stop:1 #1fb58a);
    border-color: #1fb58a;
    color: #ffffff;
    font-weight: 650;
}
QPushButton#primaryButton:hover { background: #17a87e; }
QPushButton#secondaryButton { background: #1d2b27; }
QLabel#brandTitle { color: #f6faf9; font-size: 25pt; font-weight: 750; letter-spacing: 1px; }
QLabel#pageTitle { color: #f3f9f7; font-size: 19pt; font-weight: 700; }
QLabel#sectionTitle { color: #eaf3f0; font-size: 12pt; font-weight: 650; }
QLabel#muted { color: #95afa7; }
QLabel#eyebrow { color: #1fb58a; font-size: 9pt; font-weight: 700; letter-spacing: 1.5px; }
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
QSlider::sub-page:horizontal { background: #1fb58a; border-radius: 2px; }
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
    selection-background-color: #13805f;
    selection-color: #ffffff;
    border: 1px solid #3a554d;
}
QPushButton#transport { padding: 8px 9px; }
QPushButton:checked { background: #13805f; color: #ffffff; border-color: #1fb58a; }
QListWidget { background: #16211e; border: 1px solid #2f4740; border-radius: 10px; padding: 4px; }
QListWidget::item { padding: 6px; border-radius: 6px; }
QListWidget::item:selected { background: #2b473f; }
QFrame#videoSurface[fullscreen="true"] { border: none; border-radius: 0; background: #000000; }
QStatusBar { background: #16211e; color: #97ada6; border-top: 1px solid #2a403a; }
"""

GRADIENTS = {"dark": ("#122635", "#0f1626", "#30201c"), "light": ("#dcf4eb", "#f6f2e8", "#fde2cf")}
_THEMES = {'dark': {'#111a17': '#121c2a', '#eaf3f0': '#eef5f4', '#deede8': '#eef5f4', '#f6faf9': '#eef5f4', '#f3f9f7': '#eef5f4', '#e8f4f0': '#eef5f4', '#e6e6e6': '#eef5f4', '#f1f1f1': '#eef5f4', '#f5fbf9': '#eef5f4', '#95afa7': '#a5b6bb', '#cadcd7': '#a5b6bb', '#97ada6': '#a5b6bb', '#aaaaaa': '#a5b6bb', '#acc2bc': '#a5b6bb', '#a4cabe': '#a5b6bb', '#6d837c': '#66767d', '#717171': '#66767d', '#16211e': 'rgba(255,255,255,12)', '#1a2924': 'rgba(255,255,255,12)', '#17201d': 'rgba(255,255,255,12)', '#0f0f0f': 'rgba(255,255,255,12)', '#233530': 'rgba(255,255,255,22)', '#22312c': 'rgba(255,255,255,22)', '#1d2b27': 'rgba(255,255,255,22)', '#1c2824': 'rgba(255,255,255,22)', '#204036': 'rgba(255,255,255,22)', '#20352f': 'rgba(255,255,255,22)', '#233731': 'rgba(255,255,255,22)', '#2e4941': 'rgba(70,200,160,55)', '#1a2e28': 'rgba(70,200,160,55)', '#2b463e': 'rgba(70,200,160,55)', '#3f3f3f': 'rgba(70,200,160,55)', '#2b473f': 'rgba(70,200,160,55)', '#2a403a': 'rgba(255,255,255,38)', '#2f4740': 'rgba(255,255,255,38)', '#3a554d': 'rgba(255,255,255,38)', '#38524a': 'rgba(255,255,255,38)', '#3d4f4a': 'rgba(255,255,255,38)', '#39554d': 'rgba(255,255,255,38)', '#3a574e': 'rgba(255,255,255,38)', '#2c3834': '#34454f', '#3c4945': '#34454f', '#344b44': '#34454f', '#1d2d28': '#172433', '#1e2e29': '#172433', '#1de3b5': '#4fdcb0', '#b0f4e0': '#4fdcb0', '#2d2d2d': '#22323f', '#1f1f1f': '#22323f', '#272727': '#22323f', '#101413': 'transparent'}, 'light': {'#111a17': '#f4f3ea', '#eaf3f0': '#17241f', '#deede8': '#17241f', '#f6faf9': '#17241f', '#f3f9f7': '#17241f', '#e8f4f0': '#17241f', '#e6e6e6': '#17241f', '#f1f1f1': '#17241f', '#f5fbf9': '#17241f', '#95afa7': '#4f665f', '#cadcd7': '#4f665f', '#97ada6': '#4f665f', '#aaaaaa': '#4f665f', '#acc2bc': '#4f665f', '#a4cabe': '#4f665f', '#6d837c': '#93a59f', '#717171': '#93a59f', '#16211e': 'rgba(255,255,255,140)', '#1a2924': 'rgba(255,255,255,140)', '#17201d': 'rgba(255,255,255,140)', '#0f0f0f': 'rgba(255,255,255,140)', '#233530': 'rgba(255,255,255,195)', '#22312c': 'rgba(255,255,255,195)', '#1d2b27': 'rgba(255,255,255,195)', '#1c2824': 'rgba(255,255,255,195)', '#204036': 'rgba(255,255,255,195)', '#20352f': 'rgba(255,255,255,195)', '#233731': 'rgba(255,255,255,195)', '#2e4941': 'rgba(23,168,122,50)', '#1a2e28': 'rgba(23,168,122,50)', '#2b463e': 'rgba(23,168,122,50)', '#3f3f3f': 'rgba(23,168,122,50)', '#2b473f': 'rgba(23,168,122,50)', '#2a403a': 'rgba(30,80,65,55)', '#2f4740': 'rgba(30,80,65,55)', '#3a554d': 'rgba(30,80,65,55)', '#38524a': 'rgba(30,80,65,55)', '#3d4f4a': 'rgba(30,80,65,55)', '#39554d': 'rgba(30,80,65,55)', '#3a574e': 'rgba(30,80,65,55)', '#2c3834': '#cbdcd4', '#3c4945': '#cbdcd4', '#344b44': '#cbdcd4', '#1d2d28': '#fffaf4', '#1e2e29': '#fffaf4', '#1de3b5': '#0f7a59', '#b0f4e0': '#0f7a59', '#2d2d2d': '#e8eee7', '#1f1f1f': '#e8eee7', '#272727': '#e8eee7', '#101413': 'transparent'}}
_current = "dark"

# Popup menus: the window's green-to-orange backdrop, solid so text stays readable.
MENU_LOOK = {
    "dark": (("rgba(18,60,64,232)", "rgba(16,24,40,232)", "rgba(74,42,28,232)"),
             "#eef5f4", "rgba(255,255,255,55)", "rgba(255,255,255,38)", "#8ba09f"),
    "light": (("rgba(201,239,224,238)", "rgba(247,241,228,238)", "rgba(255,213,181,238)"),
              "#17241f", "rgba(255,255,255,210)", "rgba(23,168,122,60)", "#788a84"),
}


def menu_colors(theme: str, tint=None):
    """Popup colours; `tint` (three colours) is the ambient backdrop, if it is on."""
    name = "light" if theme == "light" else "dark"
    fills, text, edge, hover, dim = MENU_LOOK[name]
    if tint:
        alpha = 238 if name == "light" else 232
        fills = tuple(f"rgba({c.red()},{c.green()},{c.blue()},{alpha})" for c in tint)
    return fills, text, edge, hover, dim


def menu_style(theme: str, tint=None) -> str:
    (start, middle, end), text, edge, hover, dim = menu_colors(theme, tint)
    fill = f"qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {start}, stop:0.5 {middle}, stop:1 {end})"
    return (f"QMenu {{ background: {fill}; color: {text}; border: 1px solid {edge};"
            " border-radius: 14px; padding: 7px; }"
            f"QMenu::item {{ background: transparent; color: {text};"
            " padding: 7px 26px; border-radius: 8px; }"
            f"QMenu::item:selected {{ background: {hover}; color: {text}; }}"
            f"QMenu::item:disabled {{ color: {dim}; }}"
            f"QMenu::separator {{ height: 1px; background: {edge}; margin: 5px 10px; }}")


def color(value: str) -> str:
    """A source colour as it should look in the active theme."""
    return _THEMES[_current].get(value, value)


ACCENTS = {"green": None, "blue": 215, "purple": 265, "rose": 340}  # hue
GREENS = ("#1fb58a", "#0f8f6c", "#17a87e", "#14997a", "#13805f", "#17ad7c", "#0caf86")
_accent = None


def set_accent(name: str) -> None:
    global _accent
    _accent = ACCENTS.get(name)


def accented(css: str) -> str:
    """Move the green highlight colours to the chosen hue."""
    if _accent is None:
        return css

    def shift(match):
        if match[0].lower() not in GREENS:
            return match[0]
        red, green, blue = (int(match[0][i:i + 2], 16) / 255 for i in (1, 3, 5))
        _, light, saturation = colorsys.rgb_to_hls(red, green, blue)
        rgb = colorsys.hls_to_rgb(_accent / 360, min(0.62, light * 1.15), saturation)
        return "#" + "".join(f"{round(v * 255):02x}" for v in rgb)

    return re.sub("#[0-9a-fA-F]{6}", shift, css)


def themed(css: str) -> str:
    return accented(re.sub("#[0-9a-f]{6}", lambda m: color(m[0]), css))


def set_theme(theme: str) -> None:
    global _current
    _current = "light" if theme == "light" else "dark"


def gradient() -> str:
    start, middle, end = GRADIENTS[_current]
    return f"qlineargradient(x1:0, y1:0, x2:1, y2:0.7, stop:0 {start}, stop:0.5 {middle}, stop:1 {end})"


def checkbox_style() -> str:
    tick = (bundle_root() / "assets" / "check.png").as_posix()
    return ("QCheckBox { spacing: 8px; }"
            "QCheckBox::indicator { width: 16px; height: 16px; border: 2px solid #7d958e;"
            " border-radius: 4px; background: transparent; }"
            "QCheckBox::indicator:checked { background: #14997a; border-color: #14997a;"
            f' image: url("{tick}"); }}')


def dialog_style(theme: str) -> str:
    arrows = (bundle_root() / "assets").as_posix()
    light = theme == "light"
    fill = "rgba(255,255,255,170)" if light else "rgba(255,255,255,16)"
    over = "rgba(255,255,255,230)" if light else "rgba(255,255,255,34)"
    tab = "rgba(20,90,65,28)" if light else "rgba(255,255,255,24)"
    ink = "#17241f" if light else "#eef5f4"
    return (
        "QDialog QTabWidget::pane, QDialog QScrollArea, QDialog QGroupBox { border: none; }"
        "QDialog QTabBar { qproperty-drawBase: 0; }"
        "QDialog QScrollBar:vertical { background: transparent; border: none; width: 10px; }"
        f"QDialog QScrollBar::handle:vertical {{ background: {tab}; border-radius: 4px;"
        " min-height: 30px; margin: 0 1px; }"
        "QDialog QScrollBar::add-line:vertical, QDialog QScrollBar::sub-line:vertical"
        " { height: 0; border: none; }"
        "QDialog QScrollBar::add-page:vertical, QDialog QScrollBar::sub-page:vertical"
        " { background: transparent; }"
        f"QDialog QTabBar::tab {{ background: {tab}; color: {ink}; border: none;"
        " border-radius: 9px; padding: 8px 22px; margin: 2px 8px 8px 0; font-weight: 600; }"
        "QDialog QTabBar::tab:selected { background: #14997a; color: #ffffff; }"
        "QDialog QPushButton, QDialog QComboBox, QDialog QSpinBox, QDialog QDoubleSpinBox,"
        f" QDialog QLineEdit {{ background: {fill}; border: none; border-radius: 8px;"
        " padding: 7px 10px; min-height: 20px; }"
        f"QDialog QPushButton:hover, QDialog QComboBox:hover {{ background: {over}; }}"
        "QDialog QComboBox::drop-down { border: none; background: transparent; width: 24px; }"
        f'QDialog QComboBox::down-arrow {{ image: url("{arrows}/chevron_down.png"); width: 12px; height: 12px; }}'
        "QDialog QSpinBox::up-button, QDialog QDoubleSpinBox::up-button, QDialog QSpinBox::down-button, QDialog QDoubleSpinBox::down-button"
        " { border: none; background: transparent; width: 22px; }"
        f'QDialog QSpinBox::up-arrow, QDialog QDoubleSpinBox::up-arrow {{ image: url("{arrows}/chevron_up.png"); width: 10px; height: 10px; }}'
        f'QDialog QSpinBox::down-arrow, QDialog QDoubleSpinBox::down-arrow {{ image: url("{arrows}/chevron_down.png"); width: 10px; height: 10px; }}'
        "QDialog QPushButton#primaryButton, QDialog QPushButton:checked"
        " { background: #14997a; color: #ffffff; }")


def stylesheet(theme: str) -> str:
    set_theme(theme)
    # Only windows paint the gradient; the widgets on top are clear or frosted.
    return accented((themed(APP_STYLESHEET) + f"QMainWindow, QDialog {{ background: {gradient()}; }}"
            + themed("QToolTip { background: #1d2d28; color: #eaf3f0; border: 1px solid #2c3834; }")
            + checkbox_style() + menu_style(theme) + dialog_style(theme)))
