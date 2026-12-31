"""Web UI for previewing scenes and uploading them to a Twinkly device.

Run with:  uv run webui.py   (then open http://localhost:8000)

The routes only parse, call the Studio or Device, and serialise; build the
app with `create_app(studio, device)`.
"""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from designs import Design
from device import Device, DeviceError, Mode
from effects import describe_effects
from layout import GENERATED, Layout
from scene import DEFAULT_FPS, DEFAULT_FRAMES, MAX_FPS, MAX_FRAMES, SavedScene, Scene, describe_blend_modes
from studio import Studio

ROOT = Path(__file__).parent
WEB_DIR = ROOT / "web"


class DeviceConfig(BaseModel):
    ip: str = Field(min_length=1, max_length=64)
    hw: str = Field("", max_length=32)  # MAC address; optional


class LayoutRequest(BaseModel):
    source: Literal[GENERATED + ("device",)] = "tree"
    leds: int = Field(250, ge=1, le=2000)
    seed: int | None = None


class FrontRequest(BaseModel):
    degrees: float = Field(ge=-360, le=720)


class StreamRequest(BaseModel):
    movie_id: str
    fps: int | None = Field(None, ge=1, le=MAX_FPS)


class UploadRequest(BaseModel):
    movie_id: str
    name: str = Field("scene", min_length=1, max_length=32)
    fps: int | None = Field(None, ge=1, le=MAX_FPS)  # play at a different rate than it was rendered for
    replace: bool = False  # replace a movie of the same name on the device


def create_app(studio: Studio, device: Device) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        yield
        device.stop_stream()  # don't leave the lights in realtime mode

    app = FastAPI(title="Twinkly Scenes", lifespan=lifespan)
    app.add_middleware(GZipMiddleware)

    @app.exception_handler(DeviceError)
    def device_error(request: Request, e: DeviceError):
        return JSONResponse({"detail": str(e), **e.details()}, status_code=e.status)

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Request, e: RequestValidationError):
        problems = "; ".join(_describe(err) for err in e.errors())
        return JSONResponse({"detail": problems}, status_code=400)

    @app.get("/")
    def index():
        return FileResponse(WEB_DIR / "index.html")

    @app.get("/api/effects")
    def effects():
        return {
            "frames": {"default": DEFAULT_FRAMES, "max": MAX_FRAMES},
            "fps": {"default": DEFAULT_FPS, "max": MAX_FPS},
            "effects": describe_effects(),
            "blend_modes": describe_blend_modes(),
        }

    @app.get("/api/device")
    def get_device():
        return device.config

    @app.post("/api/device")
    def set_device(cfg: DeviceConfig):
        return device.configure(cfg.ip.strip(), cfg.hw.strip())

    @app.post("/api/device/discover")
    def discover():
        return device.discover()

    @app.get("/api/device/info")
    def device_info():
        return device.info()

    @app.post("/api/device/mode/{mode}")
    def set_mode(mode: Mode):
        device.set_mode(mode)
        return {"mode": mode}

    @app.get("/api/device/movies")
    def device_movies():
        return device.movies()

    @app.delete("/api/device/movies")
    def delete_all_movies():
        return device.delete_all_movies()

    @app.post("/api/device/movies/{unique_id}/play")
    def play_movie(unique_id: str):
        return device.play_movie(unique_id)

    @app.delete("/api/device/movies/{unique_id}")
    def delete_movie(unique_id: str):
        """Only the newest movie can be deleted (the firmware keeps them as a stack)."""
        return device.delete_movie(unique_id)

    @app.get("/api/layout")
    def get_layout():
        """Coordinates come normalised: centred, longest side spanning -0.5..0.5."""
        return {"source": studio.layout_source, "front": studio.front, "flat": studio.layout.is_flat,
                "coordinates": studio.layout.to_points(normalised=True)}

    @app.post("/api/layout")
    def set_layout(req: LayoutRequest):
        if req.source == "device":
            layout = device.layout()
        else:
            layout = Layout.generate(req.source, req.leds, req.seed)
        studio.use_layout(layout, req.source)
        return get_layout()

    @app.post("/api/layout/front")
    def set_front(req: FrontRequest):
        """Where the front of the tree is, in degrees (see Layout.facing). Applies to the next preview."""
        studio.set_front(req.degrees)
        return {"front": studio.front}

    @app.post("/api/preview")
    def preview(scene: Scene):
        """Render a scene. Returns frames x leds x [r, g, b] bytes, white mixed in, for drawing."""
        try:
            movie_id, movie = studio.preview(scene)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return Response(
            content=movie.display_rgb().tobytes(),
            media_type="application/octet-stream",
            headers={"X-Movie-Id": movie_id, "X-Frames": str(movie.frames),
                     "X-Leds": str(movie.leds), "X-Fps": str(movie.fps)},
        )

    @app.post("/api/upload")
    def upload(req: UploadRequest):
        movie = studio.previewed(req.movie_id)
        if movie is None:
            raise HTTPException(404, "Preview expired, render it again before uploading")
        if req.fps:
            movie = movie.with_fps(req.fps)
        stored = device.upload(movie, req.name, replace=req.replace)
        return {"ok": True, "movie": stored, "frames": movie.frames, "leds": movie.leds}

    @app.get("/api/stream")
    def stream_status():
        return device.stream_status()

    @app.post("/api/stream")
    def start_stream(req: StreamRequest):
        """Stream a preview to the lights, looping until stopped. Replaces any stream already playing."""
        movie = studio.previewed(req.movie_id)
        if movie is None:
            raise HTTPException(404, "Preview expired, render it again before streaming")
        device.start_stream(movie.with_fps(req.fps) if req.fps else movie)
        return device.stream_status()

    @app.delete("/api/stream")
    def stop_stream():
        device.stop_stream()
        return device.stream_status()

    @app.get("/api/scenes")
    def list_scenes():
        return [s.model_dump() for s in studio.saved_scenes()]

    @app.post("/api/scenes")
    def save_scene(saved: SavedScene):
        try:
            studio.save_scene(saved)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True}

    @app.delete("/api/scenes/{name}")
    def delete_scene(name: str):
        try:
            studio.delete_scene(name)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True}

    @app.get("/api/designs")
    def list_designs():
        return [d.model_dump() for d in studio.designs()]

    @app.post("/api/designs")
    def save_design(design: Design):
        try:
            studio.save_design(design)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True}

    @app.delete("/api/designs/{name}")
    def delete_design(name: str):
        try:
            studio.delete_design(name)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"ok": True}

    return app


def _describe(err: dict) -> str:
    where = ".".join(str(p) for p in err["loc"] if p != "body")
    message = err["msg"].removeprefix("Value error, ")
    return f"{where}: {message}" if where else message


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(create_app(Studio(ROOT), Device()), host=args.host, port=args.port)
