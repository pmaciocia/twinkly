"""Designs: named, ready-made layers that make up the design library.

A design is an effect with its parameters and length, saved under a name so
it can be dropped into any scene. The library is the built-in designs below
plus the ones saved from the web UI's designer (see Studio). Built-ins can't
be overwritten or deleted.

A scene layer picked from the library is a copy: editing or deleting the
design later doesn't change scenes that already use it.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from scene import Layer


class Design(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    layer: Layer
    builtin: bool = False


def _builtin(name, effect, frames=600, **params) -> Design:
    return Design(name=name, layer=Layer(effect=effect, frames=frames, params=params, design=name), builtin=True)


# Most use 600 frames (12 s at 50 fps). Every effect loops seamlessly over its
# frames, rounding its speed to fit.
BUILTIN_DESIGNS: tuple[Design, ...] = (
    _builtin("Warm white", "colours", colors=["#ff9030"], white=120),
    _builtin("Cool white", "colours", colors=["#000000"], white=255),
    _builtin("Red", "colours", colors=["#ff0000"]),
    _builtin("Green", "colours", colors=["#00c000"]),
    _builtin("Blue", "colours", colors=["#0030ff"]),
    _builtin("Gold", "colours", colors=["#ffa000"], white=30),
    _builtin("Purple", "colours", colors=["#8000ff"]),
    _builtin("Red & green", "colours", colors=["#ff0000", "#00a000"], pattern="alternate", direction="index"),
    _builtin("Christmas blocks", "colours", colors=["#ff0000", "#00a000", "#ffffff"], pattern="blocks", repeats=3),
    _builtin("Christmas checks", "colours", colors=["#ff0000", "#00a000"], pattern="checks", repeats=2),
    _builtin("Gold zigzag", "colours", colors=["#ffa000", "#ffffff"], white=20, pattern="zigzag", repeats=2),
    _builtin("Multicolour", "colours", colors=["#ff0000", "#00c000", "#0030ff", "#ffa000", "#8000ff"],
             pattern="random"),
    _builtin("Colour cycle", "colours", colors=["#ff0000", "#00c000", "#0030ff", "#ffa000", "#8000ff"],
             cycle="fade", period=120),
    _builtin("Candy cane", "spiral", color="#ff0000", color2="#ffffff", stripes=2, twists=2, speed=0.005),
    _builtin("Christmas spiral", "spiral", color="#ff0000", color2="#00b000", white=0, stripes=3, twists=1.5,
             speed=-0.005, edge=0.6),
    _builtin("Warm twinkle", "twinkle", color="#ffa040", color2="#ffc070", white=60),
    _builtin("Christmas twinkle", "twinkle", color="#ff0000", color2="#00c000", white=0, density=0.5),
    _builtin("Ice sparkle", "sparkle", color="#0030a0", sparkle="#c0e0ff", white=150),
    _builtin("Gold sparkle", "sparkle", color="#402000", sparkle="#ffc040", white=80, rate=3),
    _builtin("Fire", "fire"),
    _builtin("Snowfall", "snow"),
    _builtin("Rainbow chase", "rainbow", order="y"),
    _builtin("Rainbow plane", "rainbow_plane", axis="y", width=80, speed=1.5),
    _builtin("Rainbow drift", "perlin"),
    _builtin("Red & green wipe", "wipe", order="y", color="#ff0000", color2="#00a000"),
    _builtin("Ocean waves", "waves", order="y", color="#0020ff", color2="#00d0ff", wavelength=80, speed=0.8),
    _builtin("Christmas stripes", "waves", order="diagonal", color="#ff0000", color2="#00a000",
             wavelength=50, speed=0.5, edge=0.1),
    _builtin("Breathe red", "breathe", color="#ff0000", period=150),
    _builtin("Gold glow", "breathe", color="#ffb000", color2="#402000", white=40, period=200),
    _builtin("Comets", "comets"),
    _builtin("Red sweep", "sweep", order="y", color="#ff0000", width=40, speed=1.5),
)

BUILTIN_NAMES = frozenset(d.name.casefold() for d in BUILTIN_DESIGNS)
