"""Settings tabs for the music player, the editors and storage."""
from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QKeySequenceEdit, QLabel, QListWidget,
                               QMessageBox, QPushButton, QSpinBox, QWidget)

from desktop_app.preferences import TOOL_SHORTCUTS
from desktop_app.runtime import data_dir
from desktop_app.services import background
from desktop_app.services.export import PROFILES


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

        art = check(form, "Read cover art when scanning", prefs.get("music_artwork"))

        def apply_music():
            prefs.set("music_artwork", art.isChecked())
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
        preview = QComboBox()
        for side, text in ((1000, "Faster (1000 px)"), (1400, "Standard (1400 px)"),
                           (2200, "Sharper (2200 px)")):
            preview.addItem(text, side)
        preview.setCurrentIndex(max(0, preview.findData(prefs.get("image_preview"))))
        form.addRow("Preview quality (next opened picture)", preview)
        model = QLabel()
        form.addRow("Background removal model", model)

        def state():
            model.setText("Downloaded" if background.model_path().is_file() else
                          "Not downloaded (Remove BG offers the download)")

        def remove_model():
            if background.model_path().is_file() and QMessageBox.question(
                    dialog, "Background removal", "Delete the downloaded model?") \
                    == QMessageBox.StandardButton.Yes:
                try:
                    background.model_path().unlink()
                except OSError as exc:
                    QMessageBox.warning(dialog, "Background removal", str(exc))
                state()

        state()
        button(form, "Delete model…", remove_model)
        appliers.append(lambda: prefs.set("image_preview", preview.currentData()))
        appliers.append(lambda: (prefs.set("image_quality", quality.value()),
                                 prefs.set("recent_image", recent.isChecked())))

        form = section("Video Editor")
        proxies = check(form, "Edit with proxy copies by default", prefs.get("editor_proxies"))
        shown = check(form, "Show recent videos on Home", prefs.get("recent_editor"))

        profile = QComboBox()
        profile.addItem("Keep the editor's own", "")
        for name, (extension, _) in PROFILES.items():
            if extension not in ("mp3", "m4a", "wav", "flac", "ogg", "opus", "aac"):
                profile.addItem(name, name)
        profile.setCurrentIndex(max(0, profile.findData(prefs.get("export_profile"))))
        form.addRow("Default export profile", profile)

        def apply_editor():
            if profile.currentData() != prefs.get("export_profile"):
                prefs.set("export_profile", profile.currentData())
                if profile.currentData():
                    editor.apply_profile(profile.currentData())
            prefs.set("editor_proxies", proxies.isChecked())
            prefs.set("recent_editor", shown.isChecked())
            editor.proxies.setChecked(proxies.isChecked())

        appliers.append(apply_editor)

    edits = {}
    for tool, title in (("image", "Image Editor Keys"), ("editor", "Video Editor Keys")):
        form = section(title)
        for action, (label, default) in TOOL_SHORTCUTS[tool].items():
            saved = prefs.tool_key(tool, action)
            edit = QKeySequenceEdit(QKeySequence(saved.split("|")[0]))
            edit.setMaximumSequenceLength(1)
            form.addRow(label, edit)
            edits[tool, action] = (edit, saved)

        def restore(tool=tool):
            for (owner, action), (edit, _) in edits.items():
                if owner == tool:
                    edit.setKeySequence(
                        QKeySequence(TOOL_SHORTCUTS[tool][action][1].split("|")[0]))

        button(form, "Restore default keys", restore)

    def chosen(tool, action):
        edit, saved = edits[tool, action]
        text = edit.keySequence().toString()
        for keys in (saved, TOOL_SHORTCUTS[tool][action][1]):  # keep the alternative keys
            if QKeySequence(keys.split("|")[0]).toString() == text:
                return keys
        return text

    def check_keys():
        used = set()
        for tool, action in edits:
            for key in filter(None, chosen(tool, action).lower().split("|")):
                if (tool, key) in used:
                    return f"Two {tool} editor actions use {key.upper()}."
                used.add((tool, key))
        return ""

    def apply_keys():
        for tool, action in edits:
            prefs.set_tool_key(tool, action, chosen(tool, action))

    appliers.append(apply_keys)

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

    return apply, check_keys
