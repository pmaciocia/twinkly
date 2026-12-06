# CLAUDE.md

LED effects for a Twinkly Christmas tree: a web UI to design scenes, preview them in 3D and upload them to the lights. See `README.md` for features and `GLOSSARY.md` for the domain terms. Use the glossary's names (layout, order, effect, layer, design, scene, movie, device, front) in code, docs and messages.

## Commands

```bash
uv sync                      # install
uv run pytest -q             # all tests (fast, no device needed)
uv run webui.py              # web UI on http://localhost:8000
```

Run Python through `uv run python`, not the system `python3`.

## Architecture

The code is built from deep modules: each one has a small interface and keeps its rules to itself. Keep it that way: put a rule in the module that owns it rather than in its callers.

- `layout.py`: immutable LED positions. Owns normalisation, orders and `facing(front)`. y is up. After `facing`, x runs left → right and z back → front, as seen from the front.
- `effects.py`: every effect, declared with `@effect(...)` next to its parameter spec. Owns the frame contract: clamping, mapping strip effects through an order, and the frame count.
- `scene.py`: the pydantic schema (`Layer`, `Scene`, `SavedScene`) and rendering. Validates everything when a scene is parsed. Owns the blend modes and the sequence crossfade.
- `designs.py`: `Design` and the built-in library.
- `movie.py`: rendered frames, the device byte order and the on-screen colour.
- `device.py`: the Twinkly client, behind an injectable `connect` so tests use `tests/fakes.py`. Every failure becomes a `DeviceError` with a message fit to show the user. `start_stream` streams in a background thread; anything else that changes what the lights show stops it first.
- `studio.py`: the web UI's state. Holds previews and the front, and stores scenes in `scenes/`, designs in `library/` and settings in `studio.json`.
- `webui.py`: thin FastAPI routes that parse the request, call the Studio or Device, and return the result.
- `web/index.html`: the whole frontend in one file: plain JS, no build step. Effect forms are generated from the parameter specs at `/api/effects`.

## Rules worth knowing

- **Effects must loop seamlessly.** An effect gets `frames` (the loop length) and yields exactly that many frames. It takes its timing only from `_loop(frames)` (t in 0..1) and rounds speeds with `cycles_per_loop`. Per-frame random data is indexed with `_frame_index`, so each loop repeats it. `test_every_effect_loops_without_a_jump` checks that frame t=1 equals frame t=0, so a new effect is covered automatically.
- **All randomness comes from the `rng` argument**, so renders are repeatable with a seed.
- **Adding an effect** needs only an `@effect` function. It shows up in the UI and in the tests that run over every effect. Strip effects get the direction (`order`) parameter for free. Use `direction_param` for anything else the UI should draw as direction icons.
- **Adding a blend mode** needs only one entry in `BLEND_MODES` in `scene.py`. The UI reads the list from the API.
- **Stay backwards compatible with saved JSON.** Scenes on disk must keep loading. Unknown effect parameters are dropped, and old values are mapped to new ones (e.g. `combine: "max"` → `"blend"`).
- Built-in designs are read-only, matched by name ignoring case.
- `device_config.json`, `studio.json`, `scenes/` and `library/` hold the user's data. Don't commit them or overwrite them.

## Testing

Tests describe behaviour through public interfaces (see `tests/`). API tests use FastAPI's `TestClient` with a temporary data folder and `FakeNetwork`.

To check the UI for real:
1. Serve the app on a spare port, with `Studio(<scratch dir>)` and `Device(None)` so it can't touch the user's data or lights.
2. Drive it with `uv run --with playwright python <script>`, using `chromium.launch(channel="chrome")` (the installed Chrome; no browser download).
3. Take screenshots and look at them, and check `pageerror` for script errors.
