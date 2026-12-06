"""Layout: where each LED sits in 3D, and the orders effects walk them in.

A Layout is immutable. LED i is the i-th LED on the physical string, so a
Layout's index is the same index frames and movies use.

y is up. The **front** of the tree is the side people look at: `facing(deg)`
turns the layout so its front faces +z. After that, x runs left to right as
seen from the front and z runs back to front.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import numpy as np

AXES = {"x": 0, "y": 1, "z": 2}
ORDERS = ("y", "x", "z", "diagonal", "radial", "index", "random")


@dataclass(frozen=True, eq=False)
class Layout:
    coords: np.ndarray  # (n, 3) float, read-only

    def __post_init__(self):
        coords = np.array(self.coords, dtype=float).reshape(-1, 3)
        if len(coords) == 0:
            raise ValueError("A layout needs at least one LED")
        coords.setflags(write=False)
        object.__setattr__(self, "coords", coords)

    @classmethod
    def from_points(cls, points) -> Layout:
        """Build from [{'x':…, 'y':…, 'z':…}, …], the shape the device returns. Missing axes are 0."""
        return cls([[p.get("x", 0), p.get("y", 0), p.get("z", 0)] for p in points])

    @classmethod
    def tree(cls, n_leds=250, *, height=1.0, base_radius=1.0, jitter=0.02, seed=None) -> Layout:
        """A random cone of LEDs shaped like a Christmas tree, y up.

        Uses its own random generator, so a seed never affects anything else.
        """
        rng = random.Random(seed)
        bias = 0.8 * height / 10.0  # leave some space at the bottom
        leds = []
        for _ in range(n_leds):
            # bias density towards the lower part of the foliage
            y = bias + (rng.random() ** 0.8) * (height - bias)
            r_at_y = base_radius * (1 - (y / height))
            theta = rng.random() * 2 * math.pi
            rad = r_at_y * (rng.random() ** 0.5)
            x = rad * math.cos(theta) + rng.uniform(-jitter, jitter)
            z = rad * math.sin(theta) + rng.uniform(-jitter, jitter)
            leds.append([x, y, z])
        rng.shuffle(leds)
        return cls(leds)

    def __len__(self):
        return len(self.coords)

    def to_points(self, normalised=False) -> list[dict]:
        coords = self.normalised() if normalised else self.coords
        return [{"x": float(x), "y": float(y), "z": float(z)} for x, y, z in coords]

    def normalised(self) -> np.ndarray:
        """Coordinates centred on the bounding box and scaled uniformly so the
        longest side spans 1 (-0.5..0.5). Proportions are kept."""
        lo, hi = self.coords.min(axis=0), self.coords.max(axis=0)
        span = (hi - lo).max() or 1.0
        return (self.coords - (lo + hi) / 2) / span

    def facing(self, front_degrees: float) -> Layout:
        """This layout turned about the vertical axis so the side at `front_degrees`
        faces +z. The angle is measured from +z towards +x, as seen from above,
        so the front direction is (sin a, 0, cos a)."""
        if front_degrees % 360 == 0:
            return self
        a = math.radians(front_degrees)
        c, s = math.cos(a), math.sin(a)
        x, y, z = self.coords.T
        return Layout(np.column_stack([x * c - z * s, y, x * s + z * c]))

    def axis_position(self, axis: str) -> np.ndarray:
        """Each LED's position along `axis`, 0 at the lowest LED and 1 at the highest."""
        v = self.coords[:, AXES[axis]]
        lo, hi = v.min(), v.max()
        return np.zeros_like(v) if hi == lo else (v - lo) / (hi - lo)

    def order(self, kind: str, rng: np.random.Generator | None = None) -> np.ndarray:
        """LED indices in the order an effect walks them (see ORDERS).

        Axis, diagonal and radial orders are measured from the layout's centre,
        so they don't depend on where the device puts its origin.
        """
        n = len(self)
        if kind == "index":
            return np.arange(n)
        if kind == "random":
            return (rng or np.random.default_rng()).permutation(n)
        c = self.normalised()
        if kind in AXES:
            key = c[:, AXES[kind]]
        elif kind == "diagonal":
            key = c[:, 0] + c[:, 1]
        elif kind == "radial":
            key = np.hypot(c[:, 0], c[:, 2])
        else:
            raise ValueError(f"order must be one of {', '.join(ORDERS)}")
        return np.argsort(key, kind="stable")
