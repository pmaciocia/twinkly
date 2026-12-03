"""Movie: a rendered animation, its playback rate, and how it is played.

A Movie holds frames as RGBW values per LED and carries its own fps, so every
sink plays it at the same speed. The device byte order ([w, r, g, b]) and the
on-screen colour mix are known only here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Protocol

import numpy as np

DEVICE_FORMAT = "rgbw_raw"
_DEVICE_CHANNELS = [3, 0, 1, 2]  # RGBW -> [w, r, g, b]


@dataclass(frozen=True, eq=False)
class Movie:
    rgbw: np.ndarray  # (frames, leds, 4) uint8, channels r, g, b, w
    fps: int

    def __post_init__(self):
        rgbw = np.asarray(self.rgbw)
        if rgbw.ndim != 3 or rgbw.shape[2] != 4 or rgbw.dtype != np.uint8 or len(rgbw) == 0:
            raise ValueError(f"A movie is a non-empty (frames, leds, 4) uint8 array, got {rgbw.shape} {rgbw.dtype}")
        if self.fps < 1:
            raise ValueError("fps must be at least 1")
        rgbw = rgbw.view()
        rgbw.setflags(write=False)
        object.__setattr__(self, "rgbw", rgbw)

    @property
    def frames(self) -> int:
        return self.rgbw.shape[0]

    @property
    def leds(self) -> int:
        return self.rgbw.shape[1]

    @property
    def seconds(self) -> float:
        return self.frames / self.fps

    def with_fps(self, fps: int) -> Movie:
        return Movie(self.rgbw, fps)

    def with_brightness(self, brightness: float) -> Movie:
        if brightness >= 1.0:
            return self
        lut = (np.arange(256) * max(0.0, brightness)).astype(np.uint8)
        return Movie(lut[self.rgbw], self.fps)

    def device_bytes(self) -> bytes:
        """The whole movie in the device's raw byte order."""
        return self.rgbw[..., _DEVICE_CHANNELS].tobytes()

    def device_frames(self) -> Iterator[bytes]:
        """One frame at a time in the device's raw byte order, for realtime streaming."""
        for frame in self.rgbw:
            yield frame[:, _DEVICE_CHANNELS].tobytes()

    def display_rgb(self) -> np.ndarray:
        """(frames, leds, 3) uint8 colours for drawing on a screen: white is added to r, g and b."""
        rgb = self.rgbw[..., :3].astype(np.uint16) + self.rgbw[..., 3:]
        return np.minimum(rgb, 255).astype(np.uint8)


class Sink(Protocol):
    """Somewhere a movie can be played: a preview window, the device, …"""

    def play(self, movie: Movie) -> None: ...
