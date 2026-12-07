"""Effects: the animations a scene layer can play.

Interface: `EFFECTS` and `describe_effects()` for the UI, `validate_params()`,
and `render_effect()`. Each effect is declared once, with its parameter spec
next to its algorithm. To add one, write a generator and decorate it with
`@effect(...)`; the web UI builds its form from the spec.

This module owns the frame contract, so effects don't have to:

- A *strip* effect (the default) gets `n`, the LED count, and yields (n, 4)
  RGBW values for the LEDs in walk order. The module adds the "order" and
  "reverse" parameters and maps each position back to its LED.
- A *spatial* effect (`strip=False`) gets the Layout and yields (n, 4) RGBW
  values indexed by LED.
- Values may be any numbers: they are clamped to 0..255 here. Effects may
  reuse one buffer between frames.
- Effects loop: they are also given `frames`, the loop length, and yield
  exactly that many frames, timed so the last flows into the first without a
  jump (see "loop timing"). The movie repeats on the lights, so this is what
  makes it seamless.
- All randomness comes from the `rng` (a numpy Generator) passed in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import islice
from typing import Callable

import numpy as np
from noise import pnoise3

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
        spec = ((order_param(order_default), reverse_param()) if strip else ()) + params
        EFFECTS[key] = Effect(key, label, description, spec, fn, strip)
        return fn
    return register


# --- parameter specs ----------------------------------------------------------

def order_param(default="y"):
    return direction_param("order", "Direction", ORDERS, default,
                           help="Which way the effect travels through the tree, as seen from its front.")


def reverse_param():
    """Walk the order backwards. The UI draws it as a toggle on the direction it `reverses`."""
    return {**bool_param("reverse", "Reverse", False, "Run the other way: top → bottom, right → left, …"),
            "reverses": "order"}


def direction_param(name, label, options, default, help=None):
    """A select the UI draws as direction icons (one per order or axis)."""
    return {**select_param(name, label, options, default, help), "widget": "direction"}


def bool_param(name, label, default, help=None):
    spec = {"name": name, "label": label, "type": "bool", "default": default}
    return {**spec, "help": help} if help else spec


def int_param(name, label, default, lo, hi, help=None):
    spec = {"name": name, "label": label, "type": "int", "default": default, "min": lo, "max": hi}
    return {**spec, "help": help} if help else spec


def float_param(name, label, default, lo, hi, step, help=None):
    spec = {"name": name, "label": label, "type": "float", "default": default, "min": lo, "max": hi, "step": step}
    return {**spec, "help": help} if help else spec


def select_param(name, label, options, default, help=None):
    spec = {"name": name, "label": label, "type": "select", "options": list(options), "default": default}
    return {**spec, "help": help} if help else spec


def color_param(name, label, default):
    return {"name": name, "label": label, "type": "color", "default": default}


def only_when(spec, **conditions):
    """Show `spec` in the UI only while each named parameter has one of the given values.
    The effect still receives it either way."""
    return {**spec, "when": {name: list(values) for name, values in conditions.items()}}


def colors_param(name, label, default, most=8):
    """A list of 1..`most` colours; the UI lets you add and remove them."""
    return {"name": name, "label": label, "type": "colors", "default": list(default), "max": most}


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
        elif kind == "bool" and not isinstance(value, bool):
            raise ValueError(f"{spec['label']} must be on or off")
        elif kind == "select" and value not in spec["options"]:
            raise ValueError(f"{spec['label']} must be one of {', '.join(spec['options'])}")
        elif kind == "color" and not (isinstance(value, str) and _HEX_COLOUR.fullmatch(value)):
            raise ValueError(f"{spec['label']} must be a colour like #ff0000")
        elif kind == "colors":
            if not (isinstance(value, list) and 1 <= len(value) <= spec["max"]
                    and all(isinstance(c, str) and _HEX_COLOUR.fullmatch(c) for c in value)):
                raise ValueError(f"{spec['label']} must be 1 to {spec['max']} colours like #ff0000")
            value = list(value)  # a copy, so nothing can change the spec's default
        params[name] = value
    return params


def describe_effects() -> dict:
    """JSON-safe description of every effect, for the UI."""
    return {e.key: {"label": e.label, "description": e.description, "params": list(e.params)}
            for e in EFFECTS.values()}


# --- rendering ----------------------------------------------------------------

def render_effect(layout: Layout, effect_key: str, params: dict, frames: int,
                  rng: np.random.Generator) -> np.ndarray:
    """Render one seamless loop of `frames` frames as a (frames, leds, 4) uint8 RGBW array."""
    params = validate_params(effect_key, params)
    eff = EFFECTS[effect_key]
    n = len(layout)
    if eff.strip:
        order = layout.order(params.pop("order"), rng)
        if params.pop("reverse"):
            order = order[::-1]
        source = eff.run(n, rng, frames, **params)
    else:
        order = None
        source = eff.run(layout, rng, frames, **params)
    rendered = [_pack(values, n, order, eff.key) for values in islice(source, frames)]
    if len(rendered) != frames:
        raise RuntimeError(f"Effect {eff.key} yielded {len(rendered)} frames, expected {frames}")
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


# --- loop timing --------------------------------------------------------------
# Effects are periodic over the loop: they work from the frame's place in the
# loop, and round their speeds to a whole number of cycles per loop.

def cycles_per_loop(per_frame, period, frames, minimum=1):
    """The whole number of `period`s per loop closest to moving `per_frame` each
    frame. Keeps the sign; at least `minimum` unless `per_frame` is 0."""
    if per_frame == 0:
        return 0
    count = max(minimum, round(abs(per_frame) * frames / period))
    return count if per_frame > 0 else -count


def _loop(frames):
    """Each frame's place in the loop, 0 <= t < 1. Effects take their timing
    from this alone, so frame t=1 would be frame t=0 again."""
    return np.arange(frames) / frames


def _frame_index(t, frames):
    """Which frame of the loop t is, for effects that keep per-frame data."""
    return int(round(t * frames)) % frames


def _triangle(x):
    """0 -> 1 -> 0 once per unit of x."""
    return 1 - np.abs(1 - 2 * np.mod(x, 1.0))


def _bounce(n, width, speed, frames):
    """Centre positions, one per frame, of a band of `width` going from just
    below the strip to just above it and back, a whole number of times per loop
    at about `speed` LEDs per frame."""
    lower, upper = -(width + 5), n + width + 5
    trips = cycles_per_loop(speed, 2 * (upper - lower), frames)
    return lower + (upper - lower) * _triangle(trips * _loop(frames))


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


def _rgbw(color, white=0):
    return np.array([*_hex_to_rgb(color), white], dtype=float)


def _smooth_bands(t, edge):
    """0..1 for each phase t (1 per cycle): half of each cycle near 0, half near 1.
    `edge` 1 gives a sine-smooth blend, 0 hard-edged stripes."""
    s = (1 - np.cos(2 * np.pi * t)) / 2
    return np.clip((s - 0.5) / max(edge, 0.01) + 0.5, 0, 1)


def _squared_distances(points, others):
    """(len(points), len(others)) squared distances, by |p|² + |o|² - 2 p·o."""
    d2 = (points ** 2).sum(axis=1)[:, None] + (others ** 2).sum(axis=1)[None, :] - 2 * points @ others.T
    return np.maximum(d2, 0, out=d2)  # rounding can dip just below 0


SPEED_HELP = "Rounded a little so the effect loops without a jump."


@effect("sweep", "Colour sweep", "A single coloured band sweeps back and forth.",
        int_param("width", "Band width", 30, 1, 200),
        color_param("color", "Colour", "#ff0000"),
        int_param("white", "White", 0, 0, 255),
        float_param("speed", "Speed (LEDs per frame)", 1, 0.05, 20, 0.05, help=SPEED_HELP))
def sweep(n, rng, frames, *, width, color, white, speed):
    rgbw = _rgbw(color, white)
    leds = np.arange(n)
    for pos in _bounce(n, width, speed, frames):
        intensity = np.clip(1 - np.abs(pos - leds) / width, 0, None)
        yield intensity[:, None] * rgbw


@effect("rainbow_plane", "Rainbow plane", "A rainbow-striped plane moves through the 3D layout.",
        direction_param("axis", "Direction", ("y", "x", "z"), "y"),
        int_param("width", "Width", 50, 1, 250),
        float_param("speed", "Speed (LEDs per frame)", 1, 0.05, 20, 0.05, help=SPEED_HELP),
        strip=False)
def rainbow_plane(layout, rng, frames, *, axis, width, speed):
    n = len(layout)
    coord = layout.axis_position(axis) * (n - 1)  # width is measured in LEDs
    frame = np.zeros((n, 4))
    for pos in _bounce(n, width, speed, frames):
        dist = np.abs(pos - coord)
        stripe = (dist / width * 2 * len(RAINBOW)).astype(int) % len(RAINBOW)
        frame[:, :3] = np.where((dist < width)[:, None], RAINBOW[stripe], 0)
        yield frame


@effect("rainbow", "Rainbow chase", "Rainbow colours chase along the LEDs with random white sparkle.")
def rainbow(n, rng, frames):
    leds = np.arange(n)
    frame = np.zeros((n, 4))
    steps = len(RAINBOW) * cycles_per_loop(1, len(RAINBOW), frames)  # about one LED per frame
    white = rng.integers(0, 126, (frames, n))  # the same sparkle every loop
    for t in _loop(frames):
        frame[:, :3] = RAINBOW[(leds + round(t * steps)) % len(RAINBOW)]
        frame[:, 3] = white[_frame_index(t, frames)]
        yield frame


@effect("perlin", "Perlin rainbow", "Smoothly drifting rainbow driven by Perlin noise.",
        float_param("scale", "Noise scale", 0.05, 0.001, 1, 0.005),
        float_param("speed", "Speed", 0.01, 0.001, 0.5, 0.001))
def perlin(n, rng, frames, *, scale, speed):
    frame = np.zeros((n, 4))
    # walk a circle through the noise, so the loop comes back to where it started
    radius = speed * frames / (2 * np.pi)
    base = rng.uniform(0, 100)
    x = np.arange(n) * scale + base
    for t in _loop(frames):
        cy, cz = radius * np.cos(2 * np.pi * t), radius * np.sin(2 * np.pi * t)
        noise = np.array([pnoise3(xi, cy, cz) for xi in x])
        frame[:, :3] = _rainbow_at((noise + 1) / 2)
        yield frame


COMETS = 10


@effect("comets", "Comets", "Random coloured points zip around the string.", order_default="index")
def comets(n, rng, frames):
    start = rng.uniform(0, n, COMETS)
    laps = np.array([cycles_per_loop(s, n, frames) for s in rng.uniform(-5, 5, COMETS)])
    size = rng.uniform(2, 20, COMETS)
    colour = rng.integers(0, 2, (COMETS, 4)).astype(float)  # each channel fully on or off
    leds = np.arange(n)
    for t in _loop(frames):
        pos = (start + laps * n * t) % n
        gap = np.abs(pos.astype(int)[:, None] - leds)
        gap = np.minimum(gap, n - gap)  # distance around the ring
        intensity = 255 * np.clip(1 - gap / size[:, None], 0, None)  # (comets, leds)
        yield intensity.T @ colour  # overlapping comets add up; clamped on packing


# --- Twinkly-style effects -------------------------------------------------------

@effect("twinkle", "Twinkle", "LEDs fade in and out at random, like stars.",
        color_param("color", "Colour", "#ffa040"),
        color_param("color2", "Second colour", "#ffa040"),
        int_param("white", "White", 40, 0, 255),
        float_param("density", "Density", 0.4, 0.05, 1, 0.05),
        float_param("speed", "Speed", 0.02, 0.002, 0.2, 0.002),
        strip=False)
def twinkle(layout, rng, frames, *, color, color2, white, density, speed):
    n = len(layout)
    palette = np.stack([_rgbw(color, white), _rgbw(color2, white)])
    start = rng.uniform(0, 1, n)
    twinkles = np.array([cycles_per_loop(s, 1, frames) for s in speed * rng.uniform(0.5, 1.5, n)])
    # a colour for each twinkle in the loop, used again on the next loop
    picks = rng.integers(0, 2, (n, twinkles.max()))
    leds = np.arange(n)
    for t in _loop(frames):
        phase = start + twinkles * t
        cycle = phase.astype(int) % twinkles
        # each LED is lit for roughly `density` of its cycle, peaking mid-cycle
        level = np.clip((np.sin(2 * np.pi * phase) - 1 + 2 * density) / (2 * density), 0, 1) ** 2
        yield level[:, None] * palette[picks[leds, cycle]]


@effect("sparkle", "Sparkle", "Quick flashes glitter over a steady background colour.",
        color_param("color", "Background", "#0030a0"),
        color_param("sparkle", "Sparkle colour", "#ffffff"),
        int_param("white", "Sparkle white", 120, 0, 255),
        float_param("rate", "Sparkles per frame (% of LEDs)", 2, 0.1, 20, 0.1),
        float_param("fade", "Fade", 0.85, 0.5, 0.98, 0.01),
        strip=False)
def sparkle(layout, rng, frames, *, color, sparkle, white, rate, fade):
    n = len(layout)
    base, flash = _rgbw(color), _rgbw(sparkle, white)
    flashes = rng.random((frames, n)) < rate / 100
    level = np.zeros(n)
    # play the loop once unseen, so sparkles from the end of the loop are still
    # fading at its start
    for flashing in flashes:
        level *= fade
        level[flashing] = 1
    for t in _loop(frames):
        level *= fade
        level[flashes[_frame_index(t, frames)]] = 1
        yield base * (1 - level[:, None]) + flash * level[:, None]


PATTERNS = ("solid", "alternate", "blocks", "checks", "zigzag", "random")


@effect("colours", "Colours", "Steady colours in a pattern. Turn on cycling to step or fade "
        "every LED through the colours in turn.",
        colors_param("colors", "Colours", ["#ff0000"]),
        int_param("white", "White", 0, 0, 255),
        select_param("pattern", "Pattern", PATTERNS, "solid",
                     help="solid: the whole tree in one colour (the first, or each in turn when cycling). "
                          "alternate: LED by LED along the direction. blocks: bands along the direction. "
                          "checks: a chequerboard around the tree. zigzag: chevron bands up the tree. "
                          "random: each LED picks a colour."),
        only_when(direction_param("direction", "Direction", ORDERS, "y", help="Which way the pattern runs."),
                  pattern=("alternate", "blocks")),
        only_when(int_param("repeats", "Repeats", 1, 1, 50, help="How many times the pattern repeats the colours."),
                  pattern=("blocks", "checks", "zigzag")),
        select_param("cycle", "Cycle colours", ("off", "step", "fade"), "off"),
        only_when(int_param("period", "Frames per colour", 100, 2, 2000, help=SPEED_HELP), cycle=("step", "fade")),
        strip=False)
def colours(layout, rng, frames, *, colors, white, pattern, direction, repeats, cycle, period):
    palette = np.array([_rgbw(c, white) for c in colors])
    k = len(palette)
    index = _pattern_index(layout, rng, pattern, k, direction, repeats)
    shifted = palette[(index + np.arange(k)[:, None]) % k]  # shifted[j]: every LED moved on j colours
    if cycle == "off":
        for _ in _loop(frames):
            yield shifted[0]
        return
    steps = k * cycles_per_loop(1, period * k, frames)  # whole trips through the colours
    frame = np.empty_like(shifted[0])
    for t in _loop(frames):
        phase = steps * t
        shift = int(phase)
        if cycle == "step":
            yield shifted[shift % k]
            continue
        mix = phase - shift
        np.multiply(shifted[shift % k], 1 - mix, out=frame)
        frame += shifted[(shift + 1) % k] * mix
        yield frame


def _pattern_index(layout, rng, pattern, k, direction, repeats):
    """Which of the k colours each LED starts on."""
    n = len(layout)
    if pattern == "solid":
        return np.zeros(n, dtype=int)
    if pattern == "random":
        return rng.integers(0, k, n)
    if pattern in ("alternate", "blocks"):
        rank = np.argsort(layout.order(direction, rng))  # each LED's place along the direction
        return rank % k if pattern == "alternate" else (rank * k * repeats // n) % k
    around, height = layout.around(), layout.axis_position("y")
    if pattern == "checks":
        # a whole number of colour sets around the tree, so the back joins up; two colours
        # get at least two sets, or one repeat would only split the tree into front and back
        cells = k * max(repeats, 2 if k == 2 else 1)
        return (_cell(around, cells) + _cell(height, cells)) % k
    # zigzag: bands up the tree, pushed up and down by a triangle wave that goes round the tree a whole number of times
    band = 1 / (k * repeats + 1)
    return np.floor((height + band * (1 - _triangle(4 * around))) / band).astype(int) % k


def _cell(v, cells):
    """Which of `cells` equal cells each v in 0..1 falls in; 1 itself is in the last."""
    return np.minimum((v * cells).astype(int), cells - 1)


@effect("breathe", "Breathe", "The whole tree fades smoothly between two colours.",
        color_param("color", "Colour", "#ff0000"),
        color_param("color2", "Second colour", "#000000"),
        int_param("white", "White", 0, 0, 255),
        int_param("period", "Frames per breath", 150, 10, 2000, help=SPEED_HELP),
        strip=False)
def breathe(layout, rng, frames, *, color, color2, white, period):
    a, b = _rgbw(color, white), _rgbw(color2)
    breaths = cycles_per_loop(1, period, frames)
    frame = np.zeros((len(layout), 4))
    for t in _loop(frames):
        mix = (1 - np.cos(2 * np.pi * breaths * t)) / 2  # starts on the second colour
        frame[:] = b * (1 - mix) + a * mix
        yield frame


@effect("waves", "Waves", "Bands of two colours roll through the tree. Edge 0 gives crisp stripes.",
        color_param("color", "Colour", "#0040ff"),
        color_param("color2", "Second colour", "#00e0ff"),
        int_param("wavelength", "Wavelength (LEDs)", 60, 4, 1000),
        float_param("speed", "Speed (LEDs per frame)", 1, -20, 20, 0.1, help=SPEED_HELP),
        float_param("edge", "Edge softness", 1, 0, 1, 0.05))
def waves(n, rng, frames, *, color, color2, wavelength, speed, edge):
    a, b = _rgbw(color), _rgbw(color2)
    leds = np.arange(n) / wavelength
    passes = cycles_per_loop(speed, wavelength, frames)
    for t in _loop(frames):
        mix = _smooth_bands(leds - passes * t, edge)[:, None]
        yield a * (1 - mix) + b * mix


@effect("wipe", "Colour wipe", "Fills the tree with one colour, then the other, over and over.",
        color_param("color", "Colour", "#ff0000"),
        color_param("color2", "Second colour", "#00a000"),
        float_param("speed", "Speed (LEDs per frame)", 3, 0.2, 50, 0.1, help=SPEED_HELP),
        int_param("edge", "Soft edge (LEDs)", 10, 1, 200))
def wipe(n, rng, frames, *, color, color2, speed, edge):
    colours = [_rgbw(color), _rgbw(color2)]
    leds = np.arange(n)
    # an even number of wipes, so the loop ends on the colour it starts with
    wipes = 2 * cycles_per_loop(speed, 2 * (n + edge), frames)
    for t in _loop(frames):
        i, part = divmod(wipes * t, 1)
        old, new = colours[(int(i) + 1) % 2], colours[int(i) % 2]
        mix = np.clip((part * (n + edge) - leds) / edge, 0, 1)[:, None]
        yield old * (1 - mix) + new * mix


@effect("spiral", "Spiral", "Stripes wind around the tree and turn, like a candy cane.",
        color_param("color", "Colour", "#ff0000"),
        color_param("color2", "Second colour", "#ffffff"),
        int_param("white", "Second colour white", 60, 0, 255),
        int_param("stripes", "Stripes", 2, 1, 12),
        float_param("twists", "Turns top to bottom", 2, -8, 8, 0.25),
        float_param("speed", "Speed (turns per frame)", 0.01, -0.1, 0.1, 0.001, help=SPEED_HELP),
        float_param("edge", "Edge softness", 0.3, 0, 1, 0.05),
        strip=False)
def spiral(layout, rng, frames, *, color, color2, white, stripes, twists, speed, edge):
    turn = layout.around()
    phase = stripes * (turn + twists * layout.axis_position("y"))
    a, b = _rgbw(color), _rgbw(color2, white)
    passes = cycles_per_loop(speed * stripes, 1, frames)  # stripes passing a point per loop
    for t in _loop(frames):
        mix = _smooth_bands(phase - passes * t, edge)[:, None]
        yield a * (1 - mix) + b * mix


FIRE = np.array([(0, 0, 0, 0), (110, 0, 0, 0), (255, 30, 0, 0), (255, 110, 0, 0),
                 (255, 190, 20, 0), (255, 230, 90, 60)], dtype=float)


SPARK = np.array((255, 170, 40, 30), dtype=float)


def _whole_cycles(rates, frames):
    """`cycles_per_loop` for each of `rates` (cycles a frame), as an array."""
    return np.array([cycles_per_loop(r, 1, frames) for r in rates])


def _rising_waves(rng, coords, count, scale, speed, frames):
    """`count` waves of spatial frequency ~`scale`, all travelling upwards at about
    `speed` cycles a frame. Returns wave(t): their sum at each LED, about -1..1."""
    k = rng.normal(0, 1, (count, 3)) * scale
    k[:, 1] = -np.abs(k[:, 1]) - scale / 2  # always travelling upwards
    shape = coords @ k.T + rng.uniform(0, 2 * np.pi, count)
    turns = 2 * np.pi * _whole_cycles(speed * rng.uniform(0.6, 1.4, count), frames)
    # sin(a + b) = sin a cos b + cos a sin b: the per-LED trig is done once, here
    sin_shape, cos_shape = np.sin(shape) / np.sqrt(count), np.cos(shape) / np.sqrt(count)
    return lambda t: sin_shape @ np.cos(turns * t) + cos_shape @ np.sin(turns * t)


@effect("fire", "Fire", "Flickering flames rise from the bottom of the tree, higher on some sides "
        "than others, with sparks drifting up from them.",
        float_param("height", "Flame height", 0.8, 0.2, 2, 0.05),
        float_param("speed", "Speed", 0.06, 0.01, 0.6, 0.01, SPEED_HELP),
        int_param("sparks", "Sparks", 10, 0, 40, "How many sparks are in the air at once, roughly."),
        strip=False)
def fire(layout, rng, frames, *, height, speed, sparks):
    c = layout.normalised()
    h = layout.axis_position("y")
    # big slow tongues of flame, with finer, faster flicker over them
    tongues = _rising_waves(rng, c, 4, 4, speed * 0.5, frames)
    flicker = _rising_waves(rng, c, 7, 10, speed, frames)
    # the flames swell and die back slowly, unevenly around the tree
    swell = _rising_waves(rng, c * [1, 0, 1], 3, 3, speed * 0.08, frames)

    # sparks: each rises from the flames and fades, a whole number of times per loop
    span = np.ptp(c[:, 1]) or 1.0  # turns h (0..1) into the same units as x and z
    leds = np.column_stack([c[:, 0], c[:, 2], h * span])
    starts = leds[rng.integers(0, len(c), sparks), :2]
    drift = rng.normal(0, 0.05, (sparks, 2))
    spark_offset = rng.uniform(0, 1, sparks)
    spark_cycles = _whole_cycles(speed * rng.uniform(0.04, 0.08, sparks), frames)
    lit_for = 0.5  # of each cycle; dark for the rest, so they come and go
    radius = 0.06  # about one LED apart on a 250-LED tree, so a spark lights one or two

    for t in _loop(frames):
        local_height = height * (1 + 0.3 * swell(t))
        noise = 0.6 * tongues(t) + 0.3 * flicker(t)
        heat = np.clip(1 - h / local_height + 0.4 * noise, 0, 1) * (len(FIRE) - 1)
        lo = heat.astype(int)
        hi = np.minimum(lo + 1, len(FIRE) - 1)
        blend = (heat - lo)[:, None]
        frame = FIRE[lo] * (1 - blend) + FIRE[hi] * blend

        if sparks:
            life = np.mod(spark_offset + spark_cycles * t, 1) / lit_for  # 0..1 while lit
            lit = life < 1
            y = height * 0.6 + life[lit] * 0.6  # from the flames' upper part, upwards (0..1 of the tree)
            points = np.column_stack([starts[lit] + drift[lit] * life[lit, None], y * span])
            d2 = _squared_distances(leds, points)
            glow = (np.exp(-d2 / radius ** 2) * (1 - life[lit]) ** 1.5).max(axis=1, initial=0)
            frame = np.maximum(frame, SPARK * glow[:, None])
        yield frame


@effect("snow", "Snowfall", "Snowflakes drift down through the tree.",
        color_param("color", "Snow", "#ffffff"),
        int_param("white", "Snow white", 120, 0, 255),
        color_param("background", "Background", "#000818"),
        int_param("flakes", "Flakes", 25, 1, 200),
        float_param("size", "Flake size", 0.08, 0.02, 0.3, 0.01),
        float_param("speed", "Fall speed", 0.008, 0.001, 0.05, 0.001, help=SPEED_HELP),
        strip=False)
def snow(layout, rng, frames, *, color, white, background, flakes, size, speed):
    c = layout.normalised()
    lo, hi = c.min(axis=0) - size, c.max(axis=0) + size  # flakes start and land out of sight
    drop = hi[1] - lo[1]
    falls = np.array([cycles_per_loop(s, drop, frames) for s in speed * rng.uniform(0.6, 1.4, flakes)])
    start = rng.uniform(0, 1, flakes)
    # where each flake falls, for each of its falls in the loop: the same again next loop
    lanes = rng.uniform(lo[[0, 2]], hi[[0, 2]], (flakes, falls.max(), 2))
    sway = rng.integers(1, 4, (flakes, 2))
    sway_phase = rng.uniform(0, 2 * np.pi, (flakes, 2))
    snow_colour, bg = _rgbw(color, white), _rgbw(background)
    flake = np.zeros((flakes, 3))
    every = np.arange(flakes)
    for t in _loop(frames):
        fall = start + falls * t
        flake[:, 1] = hi[1] - drop * np.mod(fall, 1)
        flake[:, [0, 2]] = (lanes[every, fall.astype(int) % falls]
                            + size / 2 * np.sin(2 * np.pi * sway * t + sway_phase))
        nearest = np.sqrt(_squared_distances(c, flake).min(axis=1))  # only the nearest flake shows
        level = np.clip(1 - nearest / size, 0, 1)[:, None]
        yield bg * (1 - level) + snow_colour * level
