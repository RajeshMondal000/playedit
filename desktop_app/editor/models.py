"""Editor data types and shared constants."""
from __future__ import annotations



from desktop_app.services.export import (MediaInfo, kept_segments)


VIDEO_FILTER = "Video files (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.wmv *.flv *.ts);;All files (*.*)"


RIGHT_PANEL_MIN_WIDTH = 480


def clock(seconds: float) -> str:
    minutes, rest = divmod(seconds, 60)
    hours, minutes = divmod(int(minutes), 60)
    return f"{hours:02}:{minutes:02}:{rest:06.3f}"


class Clip:
    def __init__(self, info: MediaInfo) -> None:
        self.info, self.mode = info, "keep"
        self.seq = 0  # position in the order the files were added
        self.markers, self.selected = [], [False]  # one flag per section
        self.undo: list[tuple[list[float], list[bool]]] = []
        self.redo: list[tuple[list[float], list[bool]]] = []
        self.preset: tuple[list[int], int] | None = None

    @property
    def ranges(self):
        bounds = [0.0, *self.markers, self.info.duration]
        return [(bounds[i], bounds[i + 1]) for i, chosen in enumerate(self.selected) if chosen]

    def state(self):
        return list(self.markers), list(self.selected)

    def restore(self, state) -> None:
        self.markers[:], self.selected[:] = state

    def segments(self):
        return kept_segments(self.info.duration, self.ranges, self.mode)
