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
GENERATED = ("tree", "cone", "square")  # layouts made here rather than fetched from a device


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

    @classmethod
    def generate(cls, kind: str, n_leds: int, seed: int | None = None) -> Layout:
        """One of the GENERATED layouts. Only the tree uses the seed."""
        if kind == "tree":
            return cls.tree(n_leds, seed=seed)
        if kind == "cone":
            return cls.cone(n_leds)
        if kind == "square":
            return cls.square(n_leds)
        raise ValueError(f"layout must be one of {', '.join(GENERATED)}")

    @classmethod
    def cone(cls, n_leds=250, *, height=1.0, base_radius=0.45) -> Layout:
        """A plain cone: one string wound evenly round it from the bottom to the top, y up.

        LEDs are spaced evenly along the string, and the turns are about as far
        apart as the LEDs, so patterns show up clearly.
        """
        s = np.arange(n_leds) / max(n_leds - 1, 1)  # how far along the string, 0..1
        # the radius shrinks as it climbs, so even spacing along the string needs u = 1 - sqrt(1 - s)
        u = 1 - np.sqrt(1 - s)
        turns = max(1.0, math.sqrt(n_leds * height / (math.pi * base_radius)))
        theta = 2 * math.pi * turns * u
        r = base_radius * (1 - u)
        return cls(np.column_stack([r * np.cos(theta), height * u, r * np.sin(theta)]))

    @classmethod
    def square(cls, n_leds=256) -> Layout:
        """A flat square grid facing the front (z = 0), y up, wired like an LED matrix:
        rows from the bottom, each row running the opposite way to the one before."""
        side = max(1, math.ceil(math.sqrt(n_leds)))
        row, col = np.divmod(np.arange(n_leds), side)
        col = np.where(row % 2 == 0, col, side - 1 - col)
        return cls(np.column_stack([col, row, np.zeros(n_leds)]).astype(float))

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
        return _unit(self.coords[:, AXES[axis]])

    def _across(self) -> np.ndarray | None:
        """For a flat layout (all its LEDs in one vertical plane, like a curtain), the
        direction across it seen from above, pointing towards +x; otherwise None."""
        h = self.coords[:, [0, 2]] - self.coords[:, [0, 2]].mean(axis=0)
        _, spread, axes = np.linalg.svd(h, full_matrices=False)
        if len(spread) > 1 and spread[1] > 0.01 * spread[0]:
            return None
        d = axes[0]
        return -d if d[0] < 0 or (d[0] == 0 and d[1] < 0) else d

    @property
    def is_flat(self) -> bool:
        return self._across() is not None

    def around(self) -> np.ndarray:
        """Each LED's place around the vertical axis, 0..1, 0 at the front and turning
        towards +x. A flat layout has no "around", so there it is the place across
        it, 0 at the left edge (as seen from +z) and 1 at the right."""
        across = self._across()
        if across is not None:
            return _unit(self.coords[:, [0, 2]] @ across)
        c = self.normalised()
        return (np.arctan2(c[:, 0], c[:, 2]) / (2 * np.pi)) % 1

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


def _unit(v: np.ndarray) -> np.ndarray:
    """v rescaled to 0 at its lowest and 1 at its highest (all 0 if it doesn't vary)."""
    lo, hi = v.min(), v.max()
    return np.zeros_like(v) if hi == lo else (v - lo) / (hi - lo)
