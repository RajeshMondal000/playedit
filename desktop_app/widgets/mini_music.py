"""Small always-on-top music controls that stay on screen while the app is minimised."""
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from desktop_app.styles import stylesheet
from desktop_app.widgets.icons import icon

STYLE = """
QLabel {{ color: {ink}; background: transparent; font-weight: 600; }}
QPushButton {{ background: {chip}; color: {ink}; border: 1px solid {line}; border-radius: 10px;
    padding: 6px 10px; }}
QPushButton:hover {{ border-color: #f97316; }}
QPushButton#main {{ background: #f97316; border: none; }}
"""
THEMES = {  # background alpha 200 of 255: about 78% opaque
    "light": dict(ink="#17211e", chip="rgba(255,255,255,190)", line="rgba(30,50,45,50)",
                  ends=("#d5f0e4", "#fde5d0")),
    "dark": dict(ink="#f4f7f8", chip="rgba(255,255,255,22)", line="rgba(255,255,255,45)",
                 ends=("#14302f", "#2b2030")),
}


class MiniMusic(QWidget):
    def __init__(self, window) -> None:
        # No parent: it has to stay visible when the main window is minimised.
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.main, self.player = window, window.player_page
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # rounded, see-through corners
        self.colors = THEMES["dark"]
        self.setFixedSize(340, 96)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.title)
        row = QHBoxLayout()
        layout.addLayout(row)
        made = []
        for text, tip, action in (("previous", "Previous", self.player.play_previous),
                                  ("play", "Play / pause", self.player.toggle_play),
                                  ("next", "Next", self.player.play_next),
                                  ("Open app", "Back to PlayEdit", self.restore),
                                  ("Close", "Pause and close", self.dismiss)):
            made.append(QPushButton("" if text.islower() else text))
            made[-1].setProperty("glyph", text if text.islower() else "")
            made[-1].setIconSize(QSize(16, 16))
            made[-1].setToolTip(tip)
            made[-1].setFocusPolicy(Qt.FocusPolicy.NoFocus)
            made[-1].clicked.connect(lambda *_, a=action: a())
            row.addWidget(made[-1])
        self.buttons, self.play = made, made[1]
        self.play.setObjectName("main")
        self.timer = QTimer(self, interval=300)
        self.timer.timeout.connect(self.refresh)

    def apply_theme(self) -> None:
        name = "light" if self.player.preferences.get("theme") == "light" else "dark"
        self.colors = THEMES[name]
        self.setStyleSheet(stylesheet(name) + STYLE.format(**self.colors))
        for widget in self.buttons:
            if glyph := widget.property("glyph"):
                ink = "#ffffff" if widget is self.play else self.colors["ink"]
                widget.setIcon(icon(glyph, ink))

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QLinearGradient(0, 0, self.width(), self.height())
        for stop, name in enumerate(self.colors["ends"]):
            colour = QColor(name)
            colour.setAlpha(200)
            fill.setColorAt(stop, colour)
        p.setBrush(fill)
        p.setPen(QPen(QColor(249, 115, 22, 170), 1.2))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 18, 18)

    def open(self) -> None:
        self.apply_theme()
        area = self.main.screen().availableGeometry()
        self.move(area.right() - self.width() - 20, area.bottom() - self.height() - 20)
        self.refresh()
        self.timer.start()
        self.show()
        self.main.showMinimized()

    def refresh(self) -> None:
        current, controller = self.player.current_file, self.player.controller
        name = Path(str(current)).stem if current else "Nothing playing"
        self.title.setText(self.title.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 310))
        playing = bool(controller and controller.is_loaded and not controller.is_paused)
        self.play.setIcon(icon("pause" if playing else "play", "#ffffff"))
        if not self.main.isMinimized():  # the app was brought back from the taskbar
            self.stop_widget()

    def stop_widget(self) -> None:
        self.timer.stop()
        self.hide()

    def restore(self) -> None:
        self.stop_widget()
        self.main.showNormal()
        self.main.activateWindow()

    def dismiss(self) -> None:
        controller = self.player.controller
        if controller and controller.is_loaded:
            controller.pause()
        self.stop_widget()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.windowHandle():
            self.windowHandle().startSystemMove()
