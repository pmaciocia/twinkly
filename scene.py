"""Scene: layers of effects combined into one movie.

The schema is declared once here and validates everything up front (effect
names and parameters included), so the web UI, saved scenes and main.py all
share it and rendering never sees a bad scene.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
from pydantic import BaseModel, Field, model_validator

from effects import render_effect, validate_params
from layout import Layout
from movie import Movie

MAX_FRAMES = 5000
DEFAULT_FRAMES = 600
MAX_FPS = 250
DEFAULT_FPS = 50


class Layer(BaseModel):
    effect: str
    frames: int = Field(DEFAULT_FRAMES, ge=1, le=MAX_FRAMES)
    params: dict = {}

    @model_validator(mode="after")
    def _normalise_params(self):
        self.params = validate_params(self.effect, self.params)
        return self


class Scene(BaseModel):
    layers: list[Layer] = Field(min_length=1)
    combine: Literal["max", "sequence"] = "max"  # max: brightest channel wins, shorter layers loop
    brightness: float = Field(1.0, ge=0, le=1)
    fps: int = Field(DEFAULT_FPS, ge=1, le=MAX_FPS)

    def render(self, layout: Layout, seed: int | None = None) -> Movie:
        """Render every layer against `layout` and combine them. Pass a seed for repeatable randomness."""
        rng = np.random.default_rng(seed)
        layers = [render_effect(layout, l.effect, l.params, l.frames, rng) for l in self.layers]
        if self.combine == "sequence":
            rgbw = np.concatenate(layers)
        else:
            length = max(len(m) for m in layers)
            rgbw = np.maximum.reduce([np.resize(m, (length, *m.shape[1:])) for m in layers])
        return Movie(rgbw[:MAX_FRAMES], self.fps).with_brightness(self.brightness)


class SavedScene(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    scene: Scene
