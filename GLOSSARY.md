# Glossary

Domain terms used in this codebase. Code, docs and reviews use these names.

**LED**: one light on the string. LED *i* is the *i*-th light along the physical string; frames, movies and layouts are all indexed this way.

**Layout** (`layout.py`): where each LED sits in 3D. Comes from a random **tree** or from the **device** (mapped with the Twinkly app). Immutable. Owns normalisation (centred, longest side spanning -0.5..0.5) and **orders**. _Avoid_: using "layout" for a list of LED indices; that's an order.

**Order**: a permutation of LED indices that a strip effect walks along: `y`, `x`, `z`, `diagonal`, `radial` (all measured from the layout's centre), `index` (string order) or `random`.

**Effect** (`effects.py`): an animation, declared once with its parameter spec. A **strip effect** animates positions 0..n-1 along an order; a **spatial effect** works from the layout's 3D positions. Effects yield RGBW values; the effects module clamps them and maps them to LEDs.

**Frame**: the colour of every LED at one instant: `(leds, 4)` RGBW.

**Layer**: one effect with its parameters and a maximum frame count.

**Scene** (`scene.py`): layers plus how they **combine** (`max`: brightest channel wins and shorter layers loop; `sequence`: played back to back), brightness and fps. A **saved scene** adds a name and is stored in `scenes/`.

**Movie** (`movie.py`): a rendered scene: `(frames, leds, 4)` RGBW plus its fps. Knows the device byte order (`[w, r, g, b]`, `rgbw_raw`) and the on-screen colour (white mixed into r, g, b).

**Sink**: somewhere a movie is played: the pygame **preview** window, a device **upload** (stored on the lights and played there) or a device **stream** (realtime, frame by frame).

**Device** (`device.py`): one Twinkly controller: its saved address (`device_config.json`), its client session and its errors. **Mode** is the device's playback mode (`off`, `movie`, `color`, `effect`, `playlist`, and `rt` while streaming).

**Studio** (`studio.py`): the web UI's working state: current layout, recent **previews** (rendered movies kept so upload sends exactly what was previewed) and saved scenes.
