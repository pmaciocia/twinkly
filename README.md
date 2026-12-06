# Twinkly effects and visualiser 🎄

**Short description**

Generate LED effects for Twinkly-style Christmas lights and preview them locally using a simple Pygame visualiser. The project can also assemble frames into "movies" that can be uploaded to a Twinkly device using the `xled` library.

---

## Requirements 🔧

- Python 3.12+
- See `pyproject.toml` for dependencies (numpy, pygame, colorist, noise, xled, ...)

## Quick start ▶️

using `uv`

This project is managed using `uv` for environment/task management. After installing `uv` you can install dependencies and run commands inside the `uv` environment.

```bash
# install uv (if not already installed)
pip install uv

# install dependencies into the uv-managed environment
uv sync

# preview two blended sweeps on a random tree
uv run main.py

# play a scene saved from the web UI on the lights
uv run main.py --scene scenes/my_scene.json --output upload    # store and play on the device
uv run main.py --layout device --output stream                 # realtime, using the device's LED positions
```

**Visualizer controls:**
- `+` / `-` to zoom in/out
- Arrow keys to pan
- `ESC` or window close to quit

---

## Web UI 🌐

A browser UI for building scenes, previewing them in 3D and uploading them to the lights:

```bash
uv run webui.py            # then open http://localhost:8000
uv run webui.py --host 0.0.0.0 --port 8080   # reachable from other devices on your LAN
```

- **Scene** tab: stack one or more layers. Each layer is either picked from the design library or designed in place (twinkle, sparkle, breathe, waves, colour wipe, spiral, fire, snowfall, colour sweep, rainbow plane, rainbow chase, Perlin rainbow, comets). Layers either **blend together** or **play in sequence**:
  - *Blend*: layers stack in list order like in an image editor. The first is the base, and each later layer goes on top with its own blend mode and opacity: Lighten, Add, Screen, Cover (lit LEDs cover what's below), Replace, Multiply (tint), Mask (show below only where lit), Darken, Subtract, Difference. Every layer loops over the longest layer's length. Use ↑ ↓ to reorder.
  - *Sequence*: layers play one after another with an optional crossfade, including from the last back to the first, so the movie still loops seamlessly.
  Brightness and FPS are part of the scene. ✎ opens a layer in the designer.
- **Designer** tab: build one effect with a live preview, then save it to the **library** or add it to the scene. The library starts with built-in designs (candy cane, Christmas twinkle, fire, snowfall, ocean waves, …); built-ins can be opened and saved under a new name. Saved designs go in `library/`.
- **Seamless loops**: the lights repeat a movie forever, so every effect is timed to loop perfectly over its *loop length*: speeds are rounded a little so a whole number of cycles fits, and random effects repeat the same pattern each loop. No jump when the movie starts over.
- **Directions**: effects that travel through the tree are pointed with icons (bottom → top, left → right, back → front, diagonal, centre → outside, along the string, random).
- **Front of the tree**: under *LED layout*, set which side is the front (turn the 3D view to face it and click *Use current view*, or use the slider). Directions are measured from the front, and the 3D view marks it with an arrow. It's saved in `studio.json` and `main.py` uses it too (or pass `--front DEGREES`).
- **Preview**: *Render preview* generates the movie on the server and plays it on a rotatable 3D view (drag to rotate, scroll to zoom, scrub through frames).
- **Upload**: sends exactly the movie you previewed to the device and switches it to movie mode.
- **Device**: there's no device until you set one up: enter its IP address (the MAC is optional) and *Save*, or use *Discover*. The server uses one device at a time, saved in `device_config.json` (shared with `main.py`). The browser keeps a list of devices you've used, so you can switch between them from the dropdown; ✕ removes one from the list. *Status* and *Lights off* talk to the device directly.
- **LED layout**: preview against a random tree (choose LED count and seed) or fetch the real 3D layout from the device, so effects that depend on position match your installation.
- **Session**: the page remembers your work in progress in the browser (scene, designer, open tab, 3D view, LED layout settings), so reloading the page, or restarting the server, picks up where you left off.
- **Saved scenes**: stored as JSON in `scenes/`. A layer picked from the library is a copy, so changing or deleting the design later doesn't change saved scenes.

New effects are added in `effects.py`: write a generator and decorate it with `@effect(...)`, declaring its parameters; the UI builds the form automatically. New built-in designs go in `designs.py`.

---

## Using it from Python 🐍

The device address comes from `device_config.json` (set it in the web UI, or use `Device().discover()`).

```py
from device import Device
from layout import Layout
from scene import Layer, Scene

device = Device()
movie = Scene(fps=100, layers=[Layer(effect="perlin", frames=600)]).render(device.layout())
device.upload(movie, "perlin")   # or device.stream(movie)
```

---

## Code map 💡

See `GLOSSARY.md` for the terms.

- `layout.py`: LED positions (random tree or from the device), normalisation and LED orders.
- `effects.py`: every effect, its parameters, and the frame rules effects rely on.
- `scene.py`: the scene schema (layers, combine, brightness, fps), blend modes and rendering it into a movie.
- `designs.py`: designs and the built-in design library.
- `movie.py`: rendered movies, their device byte format, and the `Sink` interface.
- `device.py`: the Twinkly device (address, session, errors) and the upload / stream sinks.
- `display.py`: the pygame preview sink.
- `studio.py`, `webui.py`, `web/`: the web UI.
- `tests/`: `uv run pytest`. Device tests use a fake client, so no lights are needed.

Contributions and improvements welcome.
