"""Device: one Twinkly device, its saved address, its session and its errors.

Every call that talks to the lights raises DeviceError (DeviceUnreachable
when the device can't be reached) with a message fit to show the user, and a
lost connection is re-made on the next call.

A movie plays on the device by **upload** (stored on the lights, which keep
playing it on their own) or **stream** (sent frame by frame in realtime).
`start_stream` streams in a background thread, looping until `stop_stream`;
anything else that changes what the lights show stops it first.

The xled client is injected (`connect`, `discover`), so tests can run against
a fake client.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from typing import Literal, get_args

import requests
import xled

from layout import Layout
from movie import DEVICE_FORMAT, Movie

CONFIG_FILE = Path(__file__).parent / "device_config.json"
EMPTY_CONFIG = {"ip": "", "hw": ""}  # no device until one is configured or discovered

Mode = Literal["off", "movie", "color", "effect", "playlist"]
MODES = get_args(Mode)


class DeviceError(Exception):
    pass


class DeviceUnreachable(DeviceError):
    pass


class DeviceNotConfigured(DeviceError):
    pass


def _xled_discover(timeout):
    found = xled.discover.discover(timeout=timeout)
    return found.ip_address, found.hw_address


class Device:
    def __init__(self, config_file: Path | None = CONFIG_FILE, *,
                 connect=xled.ControlInterface, discover=_xled_discover):
        """`config_file` stores the address between runs; None keeps it in memory only."""
        self._config_file = config_file
        self._connect = connect
        self._discover = discover
        self._config = dict(EMPTY_CONFIG)
        if config_file is not None and config_file.exists():
            self._config.update(json.loads(config_file.read_text()))
        self._client = None
        self._stream: tuple[threading.Event, threading.Thread] | None = None
        self._stream_error: str | None = None

    @property
    def config(self) -> dict:
        return dict(self._config)

    @property
    def configured(self) -> bool:
        return bool(self._config["ip"])

    def configure(self, ip: str, hw: str) -> dict:
        self.stop_stream()
        self._config.update(ip=ip, hw=hw)
        self._client = None
        if self._config_file is not None:
            self._config_file.write_text(json.dumps(self._config, indent=2))
        return self.config

    def discover(self, timeout=5) -> dict:
        """Find a device on the network and remember it."""
        with self._errors():
            ip, hw = self._discover(timeout)
        return self.configure(ip, hw)

    def info(self) -> dict:
        with self._errors():
            client = self._session()
            return {"info": client.get_device_info().data, "mode": client.get_mode().data.get("mode")}

    def set_mode(self, mode: Mode):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        self.stop_stream()
        with self._errors():
            self._session().set_mode(mode)

    def layout(self) -> Layout:
        """The LED positions the device has stored (from mapping it with the Twinkly app)."""
        with self._errors():
            points = self._session().get_led_layout().data["coordinates"]
        if not points:
            raise DeviceError("The device has no LED layout. Map the lights in the Twinkly app first.")
        return Layout.from_points(points)

    def upload(self, movie: Movie, name: str = "scene") -> dict:
        """Store `movie` on the device and start playing it."""
        uid = str(uuid.uuid4()).upper()
        self.stop_stream()
        with self._errors():
            client = self._session()
            client.set_mode("off")
            client.set_movies_new(name, uid, DEVICE_FORMAT, movie.leds, movie.frames, movie.fps)
            client.set_movies_full(movie.device_bytes())
            stored = next((m for m in client.get_movies().data["movies"] if m["unique_id"] == uid), None)
            if stored is None:
                raise DeviceError("The device didn't keep the uploaded movie (it may be out of memory)")
            client.set_movies_current(stored["id"])
            client.set_mode("movie")
        return stored

    def stream(self, movie: Movie):
        """Play `movie` once in realtime at its fps, then turn the lights off (also on Ctrl-C)."""
        self.stop_stream()
        with self._errors():
            client = self._session()
            client.set_mode("rt")
            try:
                _send(client, list(movie.device_frames()), movie.fps, threading.Event(), loop=False)
            finally:
                client.set_mode("off")

    def start_stream(self, movie: Movie):
        """Stream `movie` in the background, looping, until `stop_stream` (replacing any
        stream already playing). Errors starting it are raised here; later ones are
        reported by `stream_status`."""
        self.stop_stream()
        frames = list(movie.device_frames())
        with self._errors():
            client = self._session()
            client.set_mode("rt")
        stop = threading.Event()
        thread = threading.Thread(target=self._stream_in_background, args=(client, frames, movie.fps, stop),
                                  name="device-stream", daemon=True)
        self._stream, self._stream_error = (stop, thread), None
        thread.start()

    def stop_stream(self):
        """Stop a background stream, if one is playing, and turn the lights off."""
        if self._stream is None:
            return
        stop, thread = self._stream
        self._stream = None
        stop.set()
        thread.join(timeout=5)

    def stream_status(self) -> dict:
        playing = self._stream is not None and self._stream[1].is_alive()
        return {"streaming": playing, "error": self._stream_error}

    def _stream_in_background(self, client, frames, fps, stop):
        try:
            with self._errors():
                try:
                    _send(client, frames, fps, stop, loop=True)
                finally:
                    client.set_mode("off")
        except DeviceError as e:
            self._stream_error = f"Streaming stopped: {e}"

    def _session(self):
        # reuse one client so its login session is kept between calls
        if self._client is None:
            if not self.configured:
                raise DeviceNotConfigured("No device set up yet: enter its IP address, or use Discover.")
            self._client = self._connect(self._config["ip"], self._config["hw"] or None)
        return self._client

    @contextmanager
    def _errors(self):
        try:
            yield
        except requests.ConnectionError as e:
            self._client = None
            raise DeviceUnreachable(
                f"Can't reach the device at {self._config['ip']}. Check it is on and the IP is right "
                "(try Discover). On macOS, also make sure your terminal app is allowed under "
                "System Settings > Privacy & Security > Local Network."
            ) from e
        except OSError as e:  # other requests and xled errors
            raise DeviceError(f"Device error: {e}") from e


def _send(client, frames: list[bytes], fps: int, stop: threading.Event, loop: bool):
    """Send frames in realtime at `fps`, once or round and round, until `stop` is set."""
    start = time.monotonic()
    i = 0
    while not stop.is_set() and (loop or i < len(frames)):
        client.set_rt_frame_socket(version=3, frame=BytesIO(frames[i % len(frames)]))
        i += 1
        stop.wait(max(0.0, start + i / fps - time.monotonic()))  # sleeps, but wakes at once on stop
