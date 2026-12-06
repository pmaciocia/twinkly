"""Scene: layers of effects combined into one movie.

The schema is declared once here and validates everything up front (effect
names and parameters included), so the web UI, saved scenes and main.py all
share it and rendering never sees a bad scene.

Layers combine in one of two ways:

- **blend**: the layers play at once, stacked like layers in an image editor.
  The first layer is the base (drawn on black); each later layer is blended
  onto everything below it with its own blend mode and opacity. Every layer
  loops over the longest layer's length.
- **sequence**: the layers play one after another, each for its own length,
  optionally crossfading into the next (and the last into the first, so the
  whole movie still loops seamlessly).
"""

from __future__ import annotations

from typing import Callable, Literal

import numpy as np
from pydantic import BaseModel, Field, field_validator, model_validator

from effects import render_effect, validate_params
from layout import Layout
from movie import Movie

MAX_FRAMES = 5000
DEFAULT_FRAMES = 600
MAX_FPS = 250
DEFAULT_FPS = 50


# --- blend modes ----------------------------------------------------------------
# Each takes the stack so far (below) and the layer (above), both (frames, leds, 4)
# floats in 0..1, and returns the result before opacity is applied.

def _cover(below, above):
    alpha = above.max(axis=2, keepdims=True)  # how lit the layer's LED is
    return below * (1 - alpha) + above


def _mask(below, above):
    return below * above.max(axis=2, keepdims=True)


BLEND_MODES: dict[str, tuple[str, str, Callable]] = {
    "max": ("Lighten", "The brighter of the two wins, channel by channel.", np.maximum),
    "add": ("Add", "Colours add up, saturating at full brightness.", lambda b, a: np.minimum(b + a, 1)),
    "screen": ("Screen", "Like add, but softer: brightens without blowing out.", lambda b, a: 1 - (1 - b) * (1 - a)),
    "over": ("Cover", "Lit LEDs of this layer cover what's below; dark ones let it show through.", _cover),
    "mix": ("Replace", "This layer replaces what's below. Lower the opacity to mix the two.", lambda b, a: a),
    "multiply": ("Multiply", "Tints what's below with this layer's colours.", lambda b, a: b * a),
    "mask": ("Mask", "Shows what's below only where this layer is lit, whatever its colour.", _mask),
    "min": ("Darken", "The dimmer of the two wins, channel by channel.", np.minimum),
    "subtract": ("Subtract", "Takes this layer's colours away from what's below.", lambda b, a: np.maximum(b - a, 0)),
    "difference": ("Difference", "The difference between the two: matching colours cancel out.", lambda b, a: np.abs(b - a)),
}
BlendMode = Literal[tuple(BLEND_MODES)]


def describe_blend_modes() -> list[dict]:
    """JSON-safe description of the blend modes, for the UI."""
    return [{"key": k, "label": label, "help": help} for k, (label, help, _) in BLEND_MODES.items()]


# --- the schema -----------------------------------------------------------------

class Layer(BaseModel):
    """One effect. `frames` is its loop length: the effect is timed to loop
    seamlessly over that many frames. `blend` and `opacity` say how it goes on
    top of the layers below it in a blended scene."""
    effect: str
    frames: int = Field(DEFAULT_FRAMES, ge=1, le=MAX_FRAMES)
    params: dict = {}
    blend: BlendMode = "max"
    opacity: float = Field(1.0, ge=0, le=1)
    design: str | None = Field(None, max_length=64)  # the library design it was copied from, for display

    @model_validator(mode="after")
    def _normalise_params(self):
        self.params = validate_params(self.effect, self.params)
        return self


class Scene(BaseModel):
    layers: list[Layer] = Field(min_length=1)
    combine: Literal["blend", "sequence"] = "blend"
    fade: int = Field(0, ge=0, le=MAX_FRAMES)  # sequence only: frames each layer crossfades into the next
    brightness: float = Field(1.0, ge=0, le=1)
    fps: int = Field(DEFAULT_FPS, ge=1, le=MAX_FPS)

    @field_validator("combine", mode="before")
    @classmethod
    def _old_names(cls, value):
        return "blend" if value == "max" else value  # scenes saved before blend modes

    @model_validator(mode="after")
    def _fits(self):
        if self.combine == "sequence" and sum(l.frames for l in self.layers) > MAX_FRAMES:
            raise ValueError(f"A sequence can be at most {MAX_FRAMES} frames in all")
        return self

    def render(self, layout: Layout, seed: int | None = None) -> Movie:
        """Render every layer against `layout` and combine them. Pass a seed for repeatable randomness."""
        rng = np.random.default_rng(seed)
        if self.combine == "sequence":
            movies = [render_effect(layout, l.effect, l.params, l.frames, rng) for l in self.layers]
            rgbw = _sequence(movies, self.fade)
        else:
            # every layer is rendered over the same loop, so the blend loops seamlessly too
            length = max(l.frames for l in self.layers)
            rgbw = _blend([(render_effect(layout, l.effect, l.params, length, rng), l) for l in self.layers])
        return Movie(rgbw, self.fps).with_brightness(self.brightness)


def _blend(stack: list[tuple[np.ndarray, Layer]]) -> np.ndarray:
    out = np.zeros(stack[0][0].shape)
    for movie, layer in stack:
        above = movie / 255
        out += (BLEND_MODES[layer.blend][2](out, above) - out) * layer.opacity
    return _to_bytes(out)


def _sequence(movies: list[np.ndarray], fade: int) -> np.ndarray:
    out = np.concatenate(movies)
    fade = min(fade, *(len(m) for m in movies)) if len(movies) > 1 else 0
    if not fade:
        return out
    out = out.astype(float)
    # Each layer fades in over the `fade` frames before its turn, playing its own
    # last frames (it loops seamlessly, so they lead into its first frame).
    # The first layer fades in over the end of the movie, closing the loop.
    x = np.arange(1, fade + 1) / (fade + 1)
    weight = (x * x * (3 - 2 * x))[:, None, None]  # smoothstep
    start = 0
    for movie in movies:
        frames = (start - fade + np.arange(fade)) % len(out)
        out[frames] = out[frames] * (1 - weight) + movie[-fade:] * weight
        start += len(movie)
    return _to_bytes(out / 255)


def _to_bytes(values: np.ndarray) -> np.ndarray:
    return np.round(np.clip(values, 0, 1) * 255).astype(np.uint8)


class SavedScene(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    scene: Scene
