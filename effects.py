"""Effects: the animations a scene layer can play.

Interface: `EFFECTS` and `describe_effects()` for the UI, `validate_params()`,
and `render_effect()`. Each effect is declared once, with its parameter spec
next to its algorithm. To add one, write a generator and decorate it with
`@effect(...)`; the web UI builds its form from the spec.

This module owns the frame contract, so effects don't have to:

- A *strip* effect (the default) gets `n`, the LED count, and yields (n, 4)
  RGBW values for the LEDs in walk order. The module adds the "order"
  parameter and maps each position back to its LED.
- A *spatial* effect (`strip=False`) gets the Layout and yields (n, 4) RGBW
  values indexed by LED.
- Values may be any numbers: they are clamped to 0..255 here. Effects may
  reuse one buffer between frames.
- Effects may be finite or infinite; rendering stops at the frame count.
- All randomness comes from the `rng` (a numpy Generator) passed in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import islice
from typing import Callable

import numpy as np
from noise import pnoise1

from layout import ORDERS, Layout


@dataclass(frozen=True)
class Effect:
    key: str
    label: str
    description: str
    params: tuple[dict, ...]
    run: Callable
    strip: bool


EFFECTS: dict[str, Effect] = {}


def effect(key, label, description, *params, strip=True, order_default="y"):
    """Register a generator function as an effect."""
    def register(fn):
        spec = ((order_param(order_default),) if strip else ()) + params
        EFFECTS[key] = Effect(key, label, description, spec, fn, strip)
        return fn
    return register


# --- parameter specs ----------------------------------------------------------

def order_param(default="y"):
    return select_param("order", "LED order", ORDERS, default,
                        help="How LEDs are ordered before the effect runs (y = bottom to top).")


def int_param(name, label, default, lo, hi):
    return {"name": name, "label": label, "type": "int", "default": default, "min": lo, "max": hi}


def float_param(name, label, default, lo, hi, step):
    return {"name": name, "label": label, "type": "float", "default": default, "min": lo, "max": hi, "step": step}


def select_param(name, label, options, default, help=None):
    spec = {"name": name, "label": label, "type": "select", "options": list(options), "default": default}
    return {**spec, "help": help} if help else spec


def color_param(name, label, default):
    return {"name": name, "label": label, "type": "color", "default": default}


_HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")


def validate_params(effect_key: str, raw: dict) -> dict:
    """Fill defaults, convert types and clamp to range. Unknown names are dropped.

    Raises ValueError with a message fit to show the user.
    """
    if effect_key not in EFFECTS:
        raise ValueError(f"Unknown effect: {effect_key}")
    params = {}
    for spec in EFFECTS[effect_key].params:
        name, kind = spec["name"], spec["type"]
        value = raw.get(name, spec["default"])
        if kind in ("int", "float"):
            try:
                value = int(value) if kind == "int" else float(value)
            except (TypeError, ValueError):
                raise ValueError(f"{spec['label']} must be a number") from None
            value = min(spec["max"], max(spec["min"], value))
        elif kind == "select" and value not in spec["options"]:
            raise ValueError(f"{spec['label']} must be one of {', '.join(spec['options'])}")
        elif kind == "color" and not (isinstance(value, str) and _HEX_COLOUR.fullmatch(value)):
            raise ValueError(f"{spec['label']} must be a colour like #ff0000")
        params[name] = value
    return params


def describe_effects() -> dict:
    """JSON-safe description of every effect, for the UI."""
    return {e.key: {"label": e.label, "description": e.description, "params": list(e.params)}
            for e in EFFECTS.values()}


# --- rendering ----------------------------------------------------------------

def render_effect(layout: Layout, effect_key: str, params: dict, frames: int,
                  rng: np.random.Generator) -> np.ndarray:
    """Render up to `frames` frames as a (frames, leds, 4) uint8 RGBW array."""
    params = validate_params(effect_key, params)
    eff = EFFECTS[effect_key]
    n = len(layout)
    if eff.strip:
        order = layout.order(params.pop("order"), rng)
        source = eff.run(n, rng, **params)
    else:
        order = None
        source = eff.run(layout, rng, **params)
    rendered = [_pack(values, n, order, eff.key) for values in islice(source, frames)]
    if not rendered:
        raise ValueError(f"{eff.label} produced no frames")
    return np.stack(rendered)


def _pack(values, n, order, key):
    values = np.asarray(values)
    if values.shape != (n, 4):
        raise RuntimeError(f"Effect {key} yielded shape {values.shape}, expected ({n}, 4)")
    packed = np.clip(values, 0, 255).astype(np.uint8)  # always a fresh array
    if order is None:
        return packed
    frame = np.empty_like(packed)
    frame[order] = packed
    return frame


# --- the effects --------------------------------------------------------------

RAINBOW = np.array([
    (255, 0, 0),     # red
    (255, 127, 0),   # orange
    (255, 255, 0),   # yellow
    (0, 255, 0),     # green
    (0, 0, 255),     # blue
    (75, 0, 130),    # indigo
    (148, 0, 211),   # violet
], dtype=float)


def _rainbow_at(t):
    """Smoothly blended rainbow colours for positions t (wrapping at 1)."""
    idx = np.mod(t, 1.0) * (len(RAINBOW) - 1)
    lo = idx.astype(int)
    hi = np.minimum(lo + 1, len(RAINBOW) - 1)
    blend = (idx - lo)[:, None]
    return RAINBOW[lo] * (1 - blend) + RAINBOW[hi] * blend


def _hex_to_rgb(value):
    return [int(value[i:i + 2], 16) for i in (1, 3, 5)]


def _bounce(n, width, loops):
    """Centre positions of a band of `width` bouncing between both ends of the
    strip (and just past them), `loops` times."""
    pos, step, done = -width, 1, 0
    lower, upper = -(width + 5), n + width + 5
    while done < loops:
        yield pos
        pos += step
        if pos >= upper or pos <= lower:
            done += 1
            step = -step


@effect("sweep", "Colour sweep", "A single coloured band sweeps back and forth.",
        int_param("width", "Band width", 30, 1, 200),
        color_param("color", "Colour", "#ff0000"),
        int_param("white", "White", 0, 0, 255),
        int_param("loops", "Loops", 2, 1, 50))
def sweep(n, rng, *, width, color, white, loops):
    rgbw = np.array([*_hex_to_rgb(color), white], dtype=float)
    leds = np.arange(n)
    for pos in _bounce(n, width, loops):
        intensity = np.clip(1 - np.abs(pos - leds) / width, 0, None)
        yield intensity[:, None] * rgbw


@effect("rainbow_plane", "Rainbow plane", "A rainbow-striped plane moves through the 3D layout.",
        select_param("axis", "Axis", ("y", "x", "z"), "y"),
        int_param("width", "Width", 50, 1, 250),
        int_param("loops", "Loops", 2, 1, 50),
        strip=False)
def rainbow_plane(layout, rng, *, axis, width, loops):
    n = len(layout)
    coord = layout.axis_position(axis) * (n - 1)  # width is measured in LEDs
    frame = np.zeros((n, 4))
    for pos in _bounce(n, width, loops):
        dist = np.abs(pos - coord)
        stripe = (dist / width * 2 * len(RAINBOW)).astype(int) % len(RAINBOW)
        frame[:, :3] = np.where((dist < width)[:, None], RAINBOW[stripe], 0)
        yield frame


@effect("rainbow", "Rainbow chase", "Rainbow colours chase along the LEDs with random white sparkle.")
def rainbow(n, rng):
    leds = np.arange(n)
    frame = np.zeros((n, 4))
    offset = 0
    while True:
        frame[:, :3] = RAINBOW[(leds + offset) % len(RAINBOW)]
        frame[:, 3] = rng.integers(0, 126, n)
        yield frame
        offset = (offset + 1) % n


@effect("perlin", "Perlin rainbow", "Smoothly drifting rainbow driven by Perlin noise.",
        float_param("scale", "Noise scale", 0.05, 0.001, 1, 0.005),
        float_param("speed", "Speed", 0.01, 0.001, 0.5, 0.001))
def perlin(n, rng, *, scale, speed):
    frame = np.zeros((n, 4))
    offset = 0.0
    while True:
        noise = np.array([pnoise1(i * scale + offset, repeat=n) for i in range(n)])
        frame[:, :3] = _rainbow_at((noise + 1) / 2)
        yield frame
        offset += speed


COMETS = 10


@effect("comets", "Comets", "Random coloured points zip around the string.", order_default="index")
def comets(n, rng):
    pos = rng.uniform(0, n, COMETS)
    speed = rng.uniform(-5, 5, COMETS)
    size = rng.uniform(2, 20, COMETS)
    colour = rng.integers(0, 2, (COMETS, 4)).astype(float)  # each channel fully on or off
    leds = np.arange(n)
    while True:
        pos = (pos + speed) % n
        gap = np.abs(pos.astype(int)[:, None] - leds)
        gap = np.minimum(gap, n - gap)  # distance around the ring
        intensity = 255 * np.clip(1 - gap / size[:, None], 0, None)  # (comets, leds)
        yield intensity.T @ colour  # overlapping comets add up; clamped on packing
