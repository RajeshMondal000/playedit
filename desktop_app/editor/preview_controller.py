"""libmpv preview and result playback."""
from __future__ import annotations

import logging
import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QProcess, QSize, Qt
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QSlider,
    QLabel, QMessageBox, QPushButton, QVBoxLayout)

from desktop_app.player.mpv_controller import LibMPVController, PlaybackError
from desktop_app.pages.player_page import SeekSlider
from desktop_app.widgets.overlay import ControlsOverlay, icon
from desktop_app.editor.models import clock

from desktop_app.services import effects, proxy
from desktop_app.services.export import build_command
from desktop_app.widgets.edit_dialog import render_text
from desktop_app.widgets.live_preview import LivePreview, preview_folder
from desktop_app.widgets.scopes import ScopesDialog
from desktop_app.services.video import grab_frame
from desktop_app.widgets.overlay import Toast

class PreviewMixin:
    """Part of EditorPage."""

    def save_frame(self) -> None:
        if not (self.clip and self.controller and self.controller.is_loaded):
            return
        source = Path(self.clip.info.path)
        name = f"{source.stem}_{int(self.timeline.position)}s.png"
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save frame", str(source.with_name(name)), "PNG image (*.png)")
        if chosen:
            try:
                target = Path(chosen).with_suffix(".png")
                self.controller.command("screenshot-to-file", str(target), "video")
                if not target.is_file():
                    grab_frame(source, self.timeline.position, target)
                if not hasattr(self, "toast"):
                    self.toast = Toast(self, self.surface)
                self.toast.announce(f"Frame saved: {target.name}")
            except Exception as exc:
                QMessageBox.warning(self, "Could not save frame", str(exc))

    # --- preview ---
    def open_preview(self) -> None:
        if not self.clip or self._engine_failed:
            return
        try:
            if self.controller is None:
                self.controller = LibMPVController(int(self.surface.winId()), self)
                self.controller.position_changed.connect(self.on_position)
                self.controller.file_loaded.connect(self.on_preview_loaded)
                self.controller.paused_changed.connect(self.on_paused)
                self.controller.mouse_action.connect(
                    lambda action: self.video_clicked() if action == "click" else
                    action in ("back", "forward") and self.window().travel(action == "forward"))
                self.controller.set_volume(self.volume.value())
                self.controller.playback_error.connect(
                    lambda text: QMessageBox.warning(self, "Preview failed", text))
            self.timeline.load_strips(str(self.clip.info.path))
            self.controller.open(self.preview_source(self.clip.info))
        except Exception as exc:
            self._engine_failed = True
            QMessageBox.warning(self, "Preview unavailable", f"{exc}\n\nExport still works.")

    def preview_source(self, info):
        """The proxy when asked for and ready; otherwise the original, while one is made."""
        if not self.proxies.isChecked():
            return info.path
        try:
            target = proxy.proxy_path(info.path)
            if target.is_file():
                return target
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            logging.warning("No proxy can be made", exc_info=True)
            return info.path
        if getattr(self, "_proxy_job", None) is None:  # one at a time
            part = target.with_name(f"{target.stem}.part.mkv")
            command = proxy.proxy_command(info, part)
            job = self._proxy_job = QProcess(self)
            job.setStandardOutputFile(QProcess.nullDevice())
            job.setStandardErrorFile(QProcess.nullDevice())
            job.finished.connect(lambda code, _=None: self.proxy_done(code, part, target))
            job.start(command[0], command[1:])
            self.proxy_toast = Toast(self, self.surface)
            self.proxy_toast.announce("Making a proxy copy…")
        return info.path

    def proxy_done(self, code: int, part: Path, target: Path) -> None:
        self._proxy_job = None
        if code != 0:
            part.unlink(missing_ok=True)
            QMessageBox.warning(self, "Proxy", "The proxy copy could not be made.")
            self.proxies.setChecked(False)
            return
        part.replace(target)
        self.open_preview()  # switches to it, or starts the next one

    def stop_proxy(self) -> None:
        job, self._proxy_job = getattr(self, "_proxy_job", None), None
        if job is not None:
            job.finished.disconnect()
            job.kill()
            job.waitForFinished(2000)

    def show_scopes(self) -> None:
        if self.clip:
            ScopesDialog(self).show()

    def live_preview(self) -> None:
        if not self.clips:
            return
        base = self.settings(self.clips[0])
        quick = replace(base, video_codec="libx264", audio_codec="aac", crf=30, height=360,
                        mode="crf", ten_bit=False, keep_hdr=False, edits={
                            **base.edits, "encoder": "", "out_w": 0, "out_h": 0, "size": "",
                            "subs": "" if base.edits["subs"] == "copy" else base.edits["subs"]})
        folder = preview_folder()
        try:
            e = effects.clean_edits(quick.edits)
            if e["text"]:
                first = self.clips[0].info
                width, height = effects.geometry(e, first.width, first.height, quick.height)
                quick.edits["text_image"] = render_text(e["text"], width, height, e["text_size"])
            command, total = build_command(
                [(c.info, list(c.pieces())) for c in self.clips], quick,
                Path(folder.name) / "live.mkv")
        except Exception as exc:
            folder.cleanup()
            QMessageBox.warning(self, "Live preview", str(exc))
            return
        command[-1:-1] = ["-preset", "ultrafast", "-tune", "zerolatency", "-flush_packets", "1"]
        if self.controller is not None and self.controller.is_loaded:
            self.controller.pause()
        LivePreview(self, command, total, folder).exec()

    def apply_preview_effects(self) -> None:
        """Run the picture edits of the export on the preview, through mpv's filters."""
        if self.controller is None or not self.controller.is_loaded or not self.clip:
            return
        chain = effects.preview_filters(self.edits, self.clip.info.width, self.clip.info.height,
                                        self.clip.info.fps)
        try:
            # Software filters need frames copied back from the hardware decoder.
            self.controller.set_property("hwdec", "auto-copy" if chain else "auto")
            self.controller.set_property("vf", f"lavfi=[{chain}]" if chain else "")
            self.controller.set_property("audio-delay", self.edits["audio_delay"])
        except PlaybackError:
            logging.warning("The preview cannot show these edits: %s", chain, exc_info=True)
        self.sync_preview_speed(self.timeline.position)

    def sync_preview_speed(self, position: float) -> None:
        if self.controller is None or not self.controller.is_loaded or not self.clip:
            return
        index = self.section_index(position)
        own = self.clip.fitted_muted()[index]  # fades are heard only in the export
        muted = own is True
        level = 1.0 if isinstance(own, (bool, str)) else own / 100
        if (muted, level) != self._section_muted:
            try:
                self.controller.set_muted(self._muted or muted)
                self.controller.set_volume(round(self.volume.value() * level))
                self._section_muted = muted, level
            except PlaybackError:
                logging.warning("The preview could not be muted", exc_info=True)
        speed = self.edits["speed"] * self.clip.fitted_speeds()[index]
        if speed != self._preview_speed:
            try:
                self.controller.set_property("speed", speed)
                self._preview_speed = speed
            except PlaybackError:
                logging.warning("The preview speed could not be set", exc_info=True)

    def build_overlay(self) -> None:
        self.overlay = ControlsOverlay(self, self.surface, lambda: bool(
            self.controller and self.controller.is_loaded and not self.controller.is_paused))
        self.overlay.always_visible = True
        bar = QVBoxLayout(self.overlay)
        bar.setContentsMargins(12, 24, 12, 6)
        self.seek_bar = SeekSlider(Qt.Orientation.Horizontal)
        self.seek_bar.setRange(0, 10000)
        for signal in (self.seek_bar.sliderMoved, self.seek_bar.sliderReleased):
            signal.connect(lambda *_: self.clip and self.seek(
                self.clip.info.duration * self.seek_bar.value() / 10000))
        bar.addWidget(self.seek_bar)
        row = QHBoxLayout()
        bar.addLayout(row)

        def button(slot, image="", text=""):
            widget = QPushButton(text)
            if image:
                widget.setIcon(icon(image))
                widget.setIconSize(QSize(22, 22))
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            widget.clicked.connect(lambda *_: slot())
            row.addWidget(widget)
            return widget

        self.play_button = button(self.toggle_play, "play")
        button(lambda: self.seek(self.timeline.position - 10), text="−10s")
        button(lambda: self.seek(self.timeline.position + 10), text="+10s")
        self.mute_button = button(self.toggle_mute, "volume")
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(70)
        self.volume.setFixedWidth(90)
        self.volume.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume.valueChanged.connect(
            lambda value: self.controller and self.controller.set_volume(value))
        row.addWidget(self.volume)
        self.time_label = QLabel()
        row.addWidget(self.time_label)
        row.addStretch(1)
        self._muted = False
        self._section_muted = (False, 1.0)

    def toggle_mute(self) -> None:
        if self.controller is not None:
            self._muted = not self._muted
            self.controller.set_muted(self._muted or bool(self._section_muted and self._section_muted[0]))
            self.mute_button.setIcon(icon("muted" if self._muted else "volume"))

    def on_paused(self, paused: bool) -> None:
        self.play_button.setIcon(icon("play" if paused else "pause"))
        self.sync_result_button()
        self.overlay.poke()

    def sync_result_button(self) -> None:
        playing = (self.preview.isChecked() and self.controller is not None
                   and self.controller.is_loaded and not self.controller.is_paused)
        text = "Pause Preview" if playing else "Preview Result"
        self.result_button.setText("" if self._narrow else text)
        self.result_button.setToolTip(text)
        self.result_button.setIcon(icon("pause" if playing else "play", getattr(self, "_ink", "#eaf0f7")))

    def video_clicked(self) -> None:
        # Qt and libmpv may both report one click; act once.
        if time.monotonic() - self._clicked_at > 0.15:
            self._clicked_at = time.monotonic()
            self.toggle_play()

    def on_preview_loaded(self) -> None:
        if self.controller is None:
            return
        self.controller.pause()
        self._preview_speed = None  # set again for the new file
        self._section_muted = None
        self.apply_preview_effects()
        if self.clip:  # the very first frame is often blank (fade-in)
            try:
                self.seek(min(1.0, self.clip.info.duration / 2))
            except PlaybackError:
                pass  # the load failure is already reported

    def toggle_play(self) -> None:
        if self.controller is not None and self.clip:
            if self.controller.is_paused:  # pausing keeps the preview mode
                self.preview.setChecked(False)
            self.controller.toggle_pause()

    def seek(self, seconds: float) -> None:
        if self.clip:
            seconds = max(0.0, min(self.clip.info.duration, seconds))
            self.show_position(seconds)
            if self.controller is not None:
                self.controller.seek(seconds, exact=True)

    def on_position(self, position: float) -> None:
        clip = self.clip
        controller = self.controller
        if clip is None:
            return
        self.show_position(position)
        self.sync_preview_speed(position)
        if self.preview.isChecked() and controller is not None and not controller.is_paused:
            segments = clip.segments()
            if not any(a - 0.05 <= position < b for a, b in segments):
                ahead = [a for a, _ in segments if a > position]
                if ahead:
                    controller.seek(ahead[0], exact=True)
                else:
                    controller.pause()

    def show_position(self, position: float) -> None:
        clip = self.clip
        if clip is None:
            return
        pieces, overall = clip.pieces(), self.edits["speed"]
        done = sum(max(0.0, min(position, b) - a) / s for a, b, s, *_ in pieces) / overall
        total = sum((b - a) / s for a, b, s, *_ in pieces) / overall
        if not self.result.isSliderDown():
            self.result.setValue(int(done / total * 1000) if total else 0)
            self.result_label.setText(f"{clock(done)[:8]} / {clock(total)[:8]}")
        self.timeline.position = position
        self.timeline.follow()
        self.timeline.update()
        if not self.seek_bar.isSliderDown():
            self.seek_bar.setValue(int(position / clip.info.duration * 10000))
        self.time_label.setText(f"{clock(position)} / {clock(clip.info.duration)}")

    # --- cutting ---
    def snapshot(self) -> None:
        if self.clip:
            self.clip.undo.append(self.clip.state())
            self.clip.redo.clear()

    def play_result(self) -> None:
        """Play or pause the edited result; restart it once it has finished."""
        if not (self.clip and self.controller is not None and self.controller.is_loaded):
            return
        segments = self.clip.segments()
        if not segments:
            return
        if self.preview.isChecked() and not self.controller.is_paused:
            self.controller.pause()
        else:
            if not self.preview.isChecked() or self.timeline.position >= segments[-1][1] - 0.1:
                self.seek(segments[0][0])
            self.preview.setChecked(True)
            self.controller.play()
        self.sync_result_button()

    def seek_result(self, value: int) -> None:
        if not self.clip:
            return
        self.preview.setChecked(True)
        pieces = self.clip.pieces()
        lengths = [(b - a) / s / self.edits["speed"] for a, b, s, *_ in pieces]
        left = sum(lengths) * value / 1000
        self.result_label.setText(f"{clock(left)[:8]} / {clock(sum(lengths))[:8]}")
        for (a, _, speed, *_), length in zip(pieces, lengths):
            if left <= length:
                self.seek(a + left * speed * self.edits["speed"])
                return
            left -= length
