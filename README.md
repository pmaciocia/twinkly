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

- **Scene**: stack one or more effect layers (colour sweep, rainbow plane, rainbow chase, Perlin rainbow, comets), each with its own parameters. Layers are either blended (brightest channel wins; shorter layers loop) or played in sequence. Brightness and FPS are part of the scene.
- **Preview**: *Render preview* generates the movie on the server and plays it on a rotatable 3D view (drag to rotate, scroll to zoom, scrub through frames).
- **Upload**: sends exactly the movie you previewed to the device and switches it to movie mode.
- **Device**: set the IP/MAC or use *Discover*; settings are saved to `device_config.json` (shared with `main.py`). *Status* and *Lights off* talk to the device directly.
- **LED layout**: preview against a random tree (choose LED count and seed) or fetch the real 3D layout from the device, so effects that depend on position match your installation.
- **Saved scenes**: stored as JSON in `scenes/`.

New effects are added in `effects.py`: write a generator and decorate it with `@effect(...)`, declaring its parameters; the UI builds the form automatically.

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
- `scene.py`: the scene schema (layers, combine, brightness, fps) and rendering it into a movie.
- `movie.py`: rendered movies, their device byte format, and the `Sink` interface.
- `device.py`: the Twinkly device (address, session, errors) and the upload / stream sinks.
- `display.py`: the pygame preview sink.
- `studio.py`, `webui.py`, `web/`: the web UI.
- `tests/`: `uv run pytest`. Device tests use a fake client, so no lights are needed.

Contributions and improvements welcome.
