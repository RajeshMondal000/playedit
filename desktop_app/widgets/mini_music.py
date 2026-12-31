"""Small always-on-top music controls that stay on screen while the app is minimised."""
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

STYLE = """
QWidget#miniMusic { background: #171d29; border: 1px solid #7c4fe0; }
QLabel { color: #f4f7f8; }
QPushButton { background: #273044; color: white; border: none; border-radius: 6px; padding: 6px 10px; }
QPushButton:hover { background: #7c4fe0; }
"""


class MiniMusic(QWidget):
    def __init__(self, window) -> None:
        # No parent: it has to stay visible when the main window is minimised.
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.main, self.player = window, window.player_page
        self.setObjectName("miniMusic")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(STYLE)
        self.setFixedSize(340, 96)
        layout = QVBoxLayout(self)
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.title)
        row = QHBoxLayout()
        layout.addLayout(row)
        made = []
        for text, tip, action in (("⏮", "Previous", self.player.play_previous),
                                  ("▶", "Play / pause", self.player.toggle_play),
                                  ("⏭", "Next", self.player.play_next),
                                  ("Open app", "Back to PlayEdit", self.restore),
                                  ("✕", "Pause and close", self.dismiss)):
            made.append(QPushButton(text))
            made[-1].setToolTip(tip)
            made[-1].setFocusPolicy(Qt.FocusPolicy.NoFocus)
            made[-1].clicked.connect(lambda *_, a=action: a())
            row.addWidget(made[-1])
        self.play = made[1]
        self.timer = QTimer(self, interval=300)
        self.timer.timeout.connect(self.refresh)

    def open(self) -> None:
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
        self.play.setText("⏸" if playing else "▶")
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
