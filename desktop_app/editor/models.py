"""Editor data types and shared constants."""
from __future__ import annotations



from desktop_app.services.export import (MediaInfo, kept_segments)


VIDEO_FILTER = "Video files (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.wmv *.flv *.ts);;All files (*.*)"


RIGHT_PANEL_MIN_WIDTH = 480
RIGHT_PANEL_SMALL_WIDTH = 456  # small windows: the video controls need the room
SECTION_SOUNDS = (("Normal", False), ("Mute", True), ("Volume 25%", 25), ("Volume 50%", 50),
                  ("Volume 150%", 150), ("Volume 200%", 200), ("Fade in and out", "fade"))
SECTION_SPEEDS = (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 4.0)


def clock(seconds: float) -> str:
    minutes, rest = divmod(seconds, 60)
    hours, minutes = divmod(int(minutes), 60)
    return f"{hours:02}:{minutes:02}:{rest:06.3f}"


class Clip:
    def __init__(self, info: MediaInfo) -> None:
        self.info, self.mode = info, "keep"
        self.seq = 0  # position in the order the files were added
        self.markers, self.selected = [], [False]  # one flag per section
        self.speeds = [1.0]  # one per section, on top of the overall speed
        self.muted = [False]  # one per section
        self.undo: list[tuple[list[float], list[bool]]] = []
        self.redo: list[tuple[list[float], list[bool]]] = []
        self.preset: tuple[list[int], int] | None = None

    @property
    def ranges(self):
        bounds = [0.0, *self.markers, self.info.duration]
        return [(bounds[i], bounds[i + 1]) for i, chosen in enumerate(self.selected) if chosen]

    def state(self):
        return (list(self.markers), list(self.selected), list(self.fitted_speeds()),
                list(self.fitted_muted()))

    def restore(self, state) -> None:
        self.markers[:], self.selected[:] = state[:2]
        self.speeds[:] = state[2] if len(state) > 2 else [1.0] * len(self.selected)
        self.muted[:] = state[3] if len(state) > 3 else [False] * len(self.selected)

    def segments(self):
        return kept_segments(self.info.duration, self.ranges, self.mode)

    def fitted_speeds(self) -> list[float]:
        """Speeds padded or trimmed to one per section (the list is edited in place)."""
        count = len(self.markers) + 1
        self.speeds[:] = (self.speeds + [1.0] * count)[:count]
        return self.speeds

    def fitted_muted(self) -> list[bool]:
        count = len(self.markers) + 1
        self.muted[:] = (self.muted + [False] * count)[:count]
        return self.muted

    def pieces(self) -> list[tuple]:
        """The kept parts as (start, end, speed), split where speed or mute changes.

        A part with changed audio has a fourth item: True (muted), a volume % or "fade".
        """
        bounds = [0.0, *self.markers, self.info.duration]
        speeds = self.fitted_speeds()
        muted = self.fitted_muted()
        result: list[tuple] = []
        for start, end in self.segments():
            first = True  # never join across a removed part
            for index, speed in enumerate(speeds):
                a, b = max(start, bounds[index]), min(end, bounds[index + 1])
                if b - a <= 0.001:
                    continue
                extra = (muted[index],) if muted[index] else ()
                if not first and result[-1][2:] == (speed, *extra) and extra != ("fade",):
                    result[-1] = (result[-1][0], b, speed, *extra)
                else:
                    result.append((a, b, speed, *extra))
                first = False
        return result
