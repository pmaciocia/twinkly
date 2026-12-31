# Glossary

Domain terms used in this codebase. Code, docs and reviews use these names.

**LED**: one light on the string. LED *i* is the *i*-th light along the physical string; frames, movies and layouts are all indexed this way.

**Layout** (`layout.py`): where each LED sits in 3D. Comes from a random **tree**, an even **cone** (a string wound round it, for clear previews), a flat **square** grid or from the **device** (mapped with the Twinkly app). Immutable. Owns normalisation (centred, longest side spanning -0.5..0.5) and **orders**. _Avoid_: using "layout" for a list of LED indices; that's an order.

**Front**: the side of the tree people look at, as an angle about the vertical axis. `Layout.facing(front)` turns the layout so the front faces +z; then x runs left to right and z back to front as seen from the front. Set in the web UI and saved in `studio.json`.

**Order**: a permutation of LED indices that a strip effect walks along: `y`, `x`, `z`, `diagonal`, `radial` (all measured from the layout's centre), `index` (string order) or `random`.

**Effect** (`effects.py`): an animation, declared once with its parameter spec. A **strip effect** animates positions 0..n-1 along an order; a **spatial effect** works from the layout's 3D positions. Effects yield RGBW values; the effects module clamps them and maps them to LEDs.

**Direction**: what the UI calls an order (or a plane effect's axis); drawn as icons. A strip effect can also be **reversed**, walking its order backwards (top to bottom, right to left, …).

**Frame**: the colour of every LED at one instant: `(leds, 4)` RGBW.

**Layer**: one effect with its parameters and its **loop length** in frames. Effects are timed to loop seamlessly over it (speeds rounded to whole cycles per loop), so a movie can repeat without a jump.

**Design** (`designs.py`): a named layer kept in the **library** so it can be reused in any scene. The library is the **built-in** designs (read-only) plus designs saved from the **designer** (`library/`). A layer picked from the library is a copy; its `design` field only records where it came from.

**Scene** (`scene.py`): layers plus how they **combine**, brightness and fps. `blend`: layers play at once, stacked in order: the first is the **base** (drawn on black) and each later layer goes on top with its **blend mode** (lighten, add, screen, cover, replace, multiply, mask, darken, subtract, difference) and **opacity**; all loop over the longest layer's length. `sequence`: layers play back to back, with an optional **crossfade** (`fade` frames) between each and from the last back to the first. Scenes saved with the old `max` load as `blend`. A **saved scene** adds a name and is stored in `scenes/`.

**Movie** (`movie.py`): a rendered scene: `(frames, leds, 4)` RGBW plus its fps. Knows the device byte order (`[w, r, g, b]`, `rgbw_raw`) and the on-screen colour (white mixed into r, g, b).

**Device** (`device.py`): one Twinkly controller: its saved address (`device_config.json`), its client session and its errors. A movie is played on it by **upload** (stored on the lights and played there) or **stream** (realtime, frame by frame). **Mode** is the device's playback mode (`off`, `movie`, `color`, `effect`, `playlist`, and `rt` while streaming).

**Studio** (`studio.py`): the web UI's working state: current layout and its front, recent **previews** (rendered movies kept so upload sends exactly what was previewed), saved scenes and the design library.
