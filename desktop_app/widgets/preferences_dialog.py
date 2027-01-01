"""The one Settings window: every application setting, grouped by category."""
from __future__ import annotations

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QKeySequenceEdit, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from desktop_app.styles import ACCENTS
from desktop_app.preferences import SHORTCUTS
from desktop_app.widgets.image_controls import NoWheel
from desktop_app.widgets.settings_dialog import SettingsDialog
from desktop_app.widgets.side_tabs import SideTabs
from desktop_app.widgets.tool_settings import add_tool_tabs


class PreferencesDialog(QDialog):
    def __init__(self, page) -> None:
        super().__init__(page.window())
        self.page, prefs = page, page.preferences
        self.setWindowTitle("Settings")
        self.resize(900, 620)  # all tabs visible
        layout = QVBoxLayout(self)
        tabs = self.tabs = SideTabs()
        layout.addWidget(tabs)
        if not page._engine_start_attempted:
            page._initialize_controller()  # needed to list audio devices

        def section(title):
            widget = QWidget()
            tabs.addTab(widget, title)
            return QFormLayout(widget)

        def combo(form, label, options, current):
            box = QComboBox()
            for value, text in options:
                box.addItem(text, value)
            box.setCurrentIndex(max(0, box.findData(current)))
            form.addRow(label, box)
            return box

        def spin(form, label, key, low, high, suffix=""):
            box = QSpinBox()
            box.setRange(low, high)
            box.setSuffix(suffix)
            box.setValue(prefs.get(key))
            form.addRow(label, box)
            return box

        def language(form, label, key):
            edit = QLineEdit(prefs.get(key))
            edit.setPlaceholderText("e.g. eng,en (blank = file default)")
            form.addRow(label, edit)
            return edit

        def button(form, text, slot):
            widget = QPushButton(text)
            widget.setAutoDefault(False)
            widget.clicked.connect(lambda _=False: slot())
            form.addRow(widget)

        def live(title, key):
            tabs.addTab(SettingsDialog(page, key, embedded=True), title)

        general = section("General")
        self.theme = combo(general, "Theme", (("dark", "Dark"), ("light", "Light")), prefs.get("theme"))
        self.accent = combo(general, "Accent color", tuple((n, n.title()) for n in ACCENTS),
                            prefs.get("accent"))
        self.volume = spin(general, "Default volume", "volume", 0, 100)
        self.startup = combo(general, "Open on start", (("home", "Home"), ("player", "Video Player"),
                             ("music", "Music Player"), ("image", "Image Editor"),
                             ("editor", "Video Editor")), prefs.get("startup_page"))
        self.mini_opacity = spin(general, "Click-through opacity", "mini_opacity", 20, 100, " %")

        playback = section("Playback")
        speeds = [page.speed_combo.itemText(i).rstrip("×") for i in range(page.speed_combo.count())]
        self.speed = combo(playback, "Default speed", [(s, f"{s}×") for s in speeds], prefs.get("speed"))
        self.hold_speed = combo(playback, "Press-and-hold speed", [(s, f"{float(s):g}×") for s in
                                ("1.25", "1.5", "2.0", "2.5", "3.0", "4.0")], prefs.get("hold_speed"))
        self.resume = combo(playback, "Previously watched files", (("ask", "Ask to resume"),
                            ("always", "Always resume"), ("never", "Start from beginning")),
                            prefs.get("resume"))
        self.repeat = combo(playback, "Default repeat", (("off", "Off"), ("all", "All"),
                            ("one", "One")), prefs.get("repeat"))
        self.audio_language = language(playback, "Audio language", "audio_language")
        self.subtitle_language = language(playback, "Subtitle language", "subtitle_language")
        self.subtitles_on = QCheckBox("Show subtitles by default")
        self.subtitles_on.setChecked(prefs.get("subtitles_on"))
        playback.addRow(self.subtitles_on)

        live("Audio", "audio")
        live("Video", "video")
        live("Subtitles", "subtitles")

        keys = QWidget()
        key_form = QFormLayout(keys)
        self.keys = {}
        for action, (label, _) in SHORTCUTS.items():
            edit = self.keys[action] = QKeySequenceEdit(QKeySequence(prefs.shortcut(action)))
            edit.setMaximumSequenceLength(1)
            key_form.addRow(label, edit)
        button(key_form, "Restore default keys", lambda: [
            self.keys[a].setKeySequence(QKeySequence(k)) for a, (_, k) in SHORTCUTS.items()])
        key_form.addRow(QLabel("Keyboard media keys (play, next, previous) work without setup."))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(keys)
        tabs.addTab(scroll, "Shortcuts")

        library = section("Library")
        button(library, "Open library (history, favourites, bookmarks)…", page.show_library)

        def clear_history():
            if QMessageBox.question(self, "Settings", "Clear all watch history? Favourites and "
                                    "bookmarks stay.") == QMessageBox.StandardButton.Yes:
                page.library.remove_history()

        button(library, "Clear watch history…", clear_history)

        self.apply_tools, self.check_tools = add_tool_tabs(self, page.window())

        note = QLabel("Audio, Video and Subtitles changes apply immediately.")
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        NoWheel(self).guard(self)  # scrolling never changes a value

    def accept(self) -> None:
        prefs = self.page.preferences
        if problem := self.check_tools():
            QMessageBox.warning(self, "Shortcuts", problem)
            return
        try:
            prefs.set_shortcuts({a: e.keySequence().toString() for a, e in self.keys.items()})
        except ValueError as exc:
            QMessageBox.warning(self, "Shortcuts", str(exc))
            return
        repeat_changed = self.repeat.currentData() != prefs.get("repeat")
        current = self.page.playlist.repeat
        for key, value in (("volume", self.volume.value()), ("mini_opacity", self.mini_opacity.value()),
                           ("speed", self.speed.currentData()),
                           ("hold_speed", self.hold_speed.currentData()),
                           ("resume", self.resume.currentData()),
                           ("repeat", self.repeat.currentData()),
                           ("theme", self.theme.currentData()),
                           ("startup_page", self.startup.currentData()),
                           ("accent", self.accent.currentData()),
                           ("subtitle_language", self.subtitle_language.text().strip()),
                           ("audio_language", self.audio_language.text().strip()),
                           ("subtitles_on", self.subtitles_on.isChecked())):
            prefs.set(key, value)
        self.apply_tools()
        self.page.apply_preferences()
        # OK must not undo a repeat mode picked on the player unless the default changed.
        self.page.set_default_repeat(self.repeat.currentData()) if repeat_changed \
            else setattr(self.page.playlist, "repeat", current)
        super().accept()
