"""Gapless and crossfaded track changes for audio, on top of the Player's engine.

Gapless: the next song is appended to mpv's own playlist shortly before the end.
Crossfade: a second, audio-only mpv plays out the old song while the main one starts the next.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer

from desktop_app.player.mpv_controller import load_mpv_module
from desktop_app.playlist.service import AUDIO_EXT


def _audio(path) -> bool:
    return path is not None and Path(str(path)).suffix.lower() in AUDIO_EXT


class Transitions(QObject):
    """``mode``: -1 off, 0 gapless, otherwise crossfade seconds."""

    def __init__(self, player, mode: int = 0) -> None:
        super().__init__(player)
        self.player, self.mode = player, mode
        self._bound = self._queued = self._tail = self._ready = self._fade = None
        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _peek(self):
        playlist = self.player.playlist
        current, gap = playlist.current, playlist._gap
        item = playlist.next(auto=True)
        playlist.current, playlist._gap = current, gap
        return item

    def _tick(self) -> None:
        try:
            self._step()
        except Exception:  # a failed transition must never stop normal playback
            logging.warning("Track transition failed", exc_info=True)
            self.stop_fade()

    def _step(self) -> None:
        player, controller = self.player, self.player.controller
        if controller is None:
            return
        if controller is not self._bound:
            self._bound = controller
            controller.advanced.connect(self._advanced)
        if self._fade:
            self._ramp()
            return
        current = player.current_file
        if not controller.is_loaded or controller.is_paused or not _audio(current) \
                or controller.duration <= 0:
            return
        left = controller.duration - controller.position
        upcoming = self._peek()
        if upcoming is not None and not _audio(upcoming.path):
            upcoming = None
        if self.mode > 0:
            self._cross(current, upcoming, left)
        queued = upcoming if self.mode == 0 and left < 8 else None
        if queued is not self._queued:  # also re-queues after the order changes
            controller.queue_next(queued.path if queued else None)
            self._queued = queued

    def _cross(self, current, upcoming, left: float) -> None:
        if upcoming is None or self.player.controller.duration < self.mode * 2:
            return
        if self._ready != current and self.mode < left < self.mode + 3:
            if self._tail is None:
                self._tail = load_mpv_module().MPV(video="no", vo="null", terminal="no")
            device = self.player.controller.get_property("audio-device")
            if device:
                self._tail.audio_device = device
            self._tail.pause = True
            self._tail.loadfile(str(current), start=str(self.player.controller.duration - self.mode))
            self._ready = current
        elif self._ready == current and left <= self.mode:
            self._tail.volume = self.player.volume_slider.value()
            self._tail.mute = self.player._muted
            self._tail.pause = False
            self._ready = None
            self.player.tracker.position = 0.0  # it counts as finished
            self.player.controller.set_volume(0)
            self.player._play_item(self.player.playlist.next(auto=True), ask=False)
            self._fade = (time.monotonic(), self.player.current_file)

    def _ramp(self) -> None:
        started, song = self._fade
        part = (time.monotonic() - started) / max(1, self.mode)
        controller = self.player.controller
        if self.player._state in ("Stopped", "Error"):
            self.stop_fade()  # Stop must silence the outgoing song too
            return
        if part >= 1 or self.player.current_file != song or (controller.is_loaded
                                                            and controller.is_paused):
            self.stop_fade()
            return
        volume = self.player.volume_slider.value()
        controller.set_volume(round(volume * part ** .5))
        self._tail.volume = volume * (1 - part) ** .5
        self._tail.mute = self.player._muted

    def stop_fade(self) -> None:
        self._fade = self._ready = None
        if self._tail is not None:
            self._tail.command("stop")
        if self.player.controller is not None:
            self.player.controller.set_volume(self.player.volume_slider.value())

    def _advanced(self, path) -> None:
        """mpv moved to the queued song by itself: bring the app's state along."""
        player, item = self.player, self._queued
        self._queued = None
        if item is None:
            return
        player.tracker.position = 0.0
        player.tracker.end()
        player.playlist.current = item
        player.current_file = item.path
        player.file_label.setText(item.name)
        player._set_state("Loading")
        player._refresh_playlist()

    def shutdown(self) -> None:
        self.timer.stop()
        if self._tail is not None:
            self._tail.terminate()
            self._tail = None
