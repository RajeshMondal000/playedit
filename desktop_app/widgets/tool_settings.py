"""Settings tabs for the music player, the editors and storage."""
from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QLabel, QListWidget,
                               QMessageBox, QPushButton, QSpinBox, QWidget)

from desktop_app.runtime import data_dir


def add_tool_tabs(dialog, window):
    """Add the tabs; returns what OK should run."""
    prefs, appliers = dialog.page.preferences, []

    def section(title):
        widget = QWidget()
        dialog.tabs.addTab(widget, title)
        return QFormLayout(widget)

    def button(form, text, slot):
        widget = QPushButton(text)
        widget.setAutoDefault(False)
        widget.clicked.connect(lambda _=False: slot())
        form.addRow(widget)

    def check(form, text, on):
        box = QCheckBox(text)
        box.setChecked(bool(on))
        form.addRow(box)
        return box

    if music := getattr(window, "music_page", None):
        form = section("Music Library")
        folders = QListWidget()

        def fill():
            folders.clear()
            folders.addItems(music.settings.get("folders", []))

        def add():
            music.add_folder()
            fill()

        def forget():
            if item := folders.currentItem():
                music._store("folders", [f for f in music.settings.get("folders", [])
                                         if f != item.text()])
                fill()

        fill()
        form.addRow(QLabel("Library folders (changes apply immediately)"))
        form.addRow(folders)
        button(form, "Add folder…", add)
        button(form, "Stop rescanning the selected folder", forget)
        button(form, "Rescan library", music.rescan)
        change = QComboBox()
        for mode, text in ((0, "Gapless"), (3, "Crossfade 3 s"), (6, "Crossfade 6 s"),
                           (10, "Crossfade 10 s"), (-1, "Normal")):
            change.addItem(text, mode)
        change.setCurrentIndex(max(0, change.findData(music.transitions.mode)))
        form.addRow("Between songs", change)
        bars = check(form, "Show visualiser", not music.visualizer.isHidden())

        def apply_music():
            if change.currentData() != music.transitions.mode:
                music._set_transition(change.currentData())
            if bars.isChecked() == music.visualizer.isHidden():
                music._show_visualizer(bars.isChecked())

        appliers.append(apply_music)

    if editor := getattr(window, "editor_page", None):
        form = section("Image Editor")
        quality = QSpinBox()
        quality.setRange(1, 100)
        quality.setValue(prefs.get("image_quality"))
        form.addRow("Default export quality", quality)
        recent = check(form, "Show recent pictures on Home", prefs.get("recent_image"))
        appliers.append(lambda: (prefs.set("image_quality", quality.value()),
                                 prefs.set("recent_image", recent.isChecked())))

        form = section("Video Editor")
        proxies = check(form, "Edit with proxy copies by default", prefs.get("editor_proxies"))
        shown = check(form, "Show recent videos on Home", prefs.get("recent_editor"))

        def apply_editor():
            prefs.set("editor_proxies", proxies.isChecked())
            prefs.set("recent_editor", shown.isChecked())
            editor.proxies.setChecked(proxies.isChecked())

        appliers.append(apply_editor)

    form = section("Storage")
    folder = data_dir()
    where = QLabel(str(folder))
    where.setWordWrap(True)
    form.addRow("App data", where)
    button(form, "Open data folder",
           lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))))
    caches = (folder / "proxies", dialog.page._state_file.with_name("folder-thumbnails"))

    def files():
        return [f for cache in caches if cache.is_dir() for f in cache.iterdir() if f.is_file()]

    def size():
        return f"{sum(f.stat().st_size for f in files()) / 1048576:,.1f} MB"

    used = QLabel(size())
    form.addRow("Proxies and thumbnails", used)

    def clear():
        if QMessageBox.question(dialog, "Storage", "Delete proxy copies and thumbnails? They are "
                                "made again when needed.") != QMessageBox.StandardButton.Yes:
            return
        for file in files():
            try:
                file.unlink()
            except OSError:
                pass  # in use: stays until next time
        used.setText(size())

    button(form, "Clear cache…", clear)

    def apply():
        for run in appliers:
            run()
        if home := getattr(window, "home_page", None):
            home.refresh()

    return apply
