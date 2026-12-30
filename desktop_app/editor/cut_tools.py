"""Markers, selections, undo and timeline navigation."""
from __future__ import annotations

from bisect import bisect
from datetime import datetime
from html import escape
from pathlib import Path


from desktop_app.services.export import (estimate_mb)
from desktop_app.widgets.timeline import GAP
from desktop_app.editor.models import SECTION_SOUNDS, SECTION_SPEEDS, clock


class CutsMixin:
    """Part of EditorPage."""

    # --- editing tools ---
    def nudge(self, seconds: float) -> None:
        self.seek(self.timeline.position + seconds)

    def step_frame(self, backward: bool) -> None:
        if not self.clip:
            return
        if self.controller is not None and self.controller.is_loaded:
            self.preview.setChecked(False)
            self.controller.command("frame-back-step" if backward else "frame-step")
        else:
            self.nudge((-1 if backward else 1) / (self.clip.info.fps or 30))

    def jump(self, forward: bool) -> None:
        if not self.clip:
            return
        points = [0.0, *self.clip.markers, self.clip.info.duration]
        here = self.timeline.position
        found = ([t for t in points if t > here + 0.05] if forward
                 else [t for t in reversed(points) if t < here - 0.05])
        if found:
            self.seek(found[0])

    def select_sections(self, rule) -> None:
        if self.clip:
            self.snapshot()
            self.clip.selected[:] = [rule(on) for on in self.clip.selected]
            self.refresh()

    def clear_markers(self) -> None:
        if self.clip and (self.clip.markers or any(self.clip.selected)
                          or any(s != 1 for s in self.clip.speeds) or any(self.clip.muted)):
            self.snapshot()
            self.clip.restore(([], [False]))
            self.refresh()

    def sync_scrollbar(self) -> None:
        t = self.timeline
        limit = int(max(0.0, t.duration - t.span) * 1000)
        self.scrollbar.blockSignals(True)
        self.scrollbar.setRange(0, limit)
        self.scrollbar.setPageStep(int(t.span * 1000))
        self.scrollbar.setSingleStep(max(1, int(t.span * 50)))
        self.scrollbar.setValue(int(t.start * 1000))
        self.scrollbar.blockSignals(False)
        self.scrollbar.setVisible(limit > 0)

    def add_range(self, at: float | None = None) -> None:
        """Place a marker (default: at the playhead), splitting that section in two."""
        if not self.clip:
            return
        at = self.timeline.position if at is None else at
        markers = self.clip.markers
        if any(abs(at - t) < GAP for t in (0.0, *markers, self.clip.info.duration)):
            return
        self.snapshot()
        speeds = self.clip.fitted_speeds()
        index = bisect(markers, at)
        markers.insert(index, at)
        speeds.insert(index, speeds[index])
        muted = self.clip.fitted_muted()
        muted.insert(index, muted[index])
        self.clip.selected.insert(index, self.clip.selected[index])
        self.refresh()

    def delete_range(self) -> None:
        """Remove the marker nearest the playhead, joining its two sections."""
        if not self.clip or not self.clip.markers:
            return
        markers, chosen = self.clip.markers, self.clip.selected
        index = min(range(len(markers)), key=lambda i: abs(markers[i] - self.timeline.position))
        self.snapshot()
        speeds = self.clip.fitted_speeds()
        del speeds[index + 1]  # the joined section keeps the left one's speed
        del self.clip.fitted_muted()[index + 1]
        del markers[index]
        chosen[index:index + 2] = [chosen[index] or chosen[index + 1]]
        self.refresh()

    def section_index(self, position: float) -> int:
        return bisect(self.clip.markers, position) if self.clip else 0

    def set_section_speed(self, speed: float) -> None:
        """Change the speed of the section under the playhead."""
        if not self.clip:
            return
        speeds = self.clip.fitted_speeds()
        index = self.section_index(self.timeline.position)
        if speeds[index] != speed:
            self.snapshot()
            speeds[index] = speed
            self.refresh()

    def fill_speed_menu(self, menu) -> None:
        menu.clear()
        if not self.clip:
            menu.addAction("Add a video first").setEnabled(False)
            return
        current = self.clip.fitted_speeds()[self.section_index(self.timeline.position)]
        for speed in SECTION_SPEEDS:
            action = menu.addAction(f"{speed:g}×")
            action.setCheckable(True)
            action.setChecked(speed == current)
            action.triggered.connect(lambda _=False, s=speed: self.set_section_speed(s))

    def set_section_sound(self, value) -> None:
        """Change the audio of the section under the playhead."""
        if not self.clip:
            return
        sounds = self.clip.fitted_muted()
        index = self.section_index(self.timeline.position)
        if sounds[index] != value:
            self.snapshot()
            sounds[index] = value
            self.refresh()

    def fill_sound_menu(self, menu) -> None:
        menu.clear()
        if not self.clip:
            menu.addAction("Add a video first").setEnabled(False)
            return
        current = self.clip.fitted_muted()[self.section_index(self.timeline.position)]
        for text, value in SECTION_SOUNDS:
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(value == current)
            action.triggered.connect(lambda _=False, v=value: self.set_section_sound(v))

    def step(self, redo: bool) -> None:
        if not self.clip:
            return
        source, target = (self.clip.redo, self.clip.undo) if redo else (self.clip.undo, self.clip.redo)
        if source:
            target.append(self.clip.state())
            self.clip.restore(source.pop())
            self.refresh()

    def change_mode(self) -> None:
        if self.clip:
            mode = self.mode.currentData()
            if isinstance(mode, str):
                self.clip.mode = self.timeline.mode = mode
            self.refresh()

    def refresh(self, final: str = "--") -> None:
        clip = self.clip
        if clip is None:
            return
        info = clip.info
        kept = sum((b - a) / s for a, b, s, *_ in clip.pieces()) / self.edits["speed"]
        source = Path(info.path)
        size = source.stat().st_size / 1048576 if source.is_file() else 0.0
        ratio = size * kept / info.duration
        estimate = estimate_mb(ratio, self.video_codec.currentData(), self.compress.currentData(),
                               self.value.value(), self.resolution.currentData(), info.height)
        modified = (datetime.fromtimestamp(source.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                    if source.is_file() else "--")
        sections = (
            ("Estimates", (("Original size", f"{size:.1f} MB"), ("Len-ratio est.", f"{ratio:.1f} MB"),
                           ("After compression", f"≈ {estimate:.1f} MB"),
                           ("Final duration", clock(kept)), ("Final size", final))),
            ("Source", (("Name", source.name), ("Folder", str(source.parent)),
                        ("Duration", clock(info.duration)), ("Modified", modified))),
            *info.details)

        def safe(text):  # let long names and paths wrap
            text = escape(text)
            for mark in ("\\", "_", "."):
                text = text.replace(mark, mark + "&#8203;")
            return text

        self.details.setText("".join(
            f"<p><b>{title}</b></p><table cellpadding='2'>" + "".join(
                f"<tr><td style='color:#9eb4ae'>{k}&nbsp;&nbsp;</td><td>{safe(v)}</td></tr>"
                for k, v in rows) + "</table>" for title, rows in sections))
        self.info_label.setText(f"{Path(info.path).name}\n{info.width}×{info.height}")
        self.show_position(self.timeline.position)
        self.timeline.update()
        self.sync_preview_speed(self.timeline.position)
        self.sync_options()
