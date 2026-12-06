"""Device: one Twinkly device, its saved address, its session and its errors.

Every call that talks to the lights raises DeviceError (DeviceUnreachable
when the device can't be reached) with a message fit to show the user, and a
lost connection is re-made on the next call.

The xled client is injected (`connect`, `discover`), so tests can run against
a fake client.
"""

from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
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

    @property
    def config(self) -> dict:
        return dict(self._config)

    @property
    def configured(self) -> bool:
        return bool(self._config["ip"])

    def configure(self, ip: str, hw: str) -> dict:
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
        with self._errors():
            client = self._session()
            client.set_mode("rt")
            try:
                start = time.monotonic()
                for i, frame in enumerate(movie.device_frames()):
                    client.set_rt_frame_socket(version=3, frame=BytesIO(frame))
                    time.sleep(max(0.0, start + (i + 1) / movie.fps - time.monotonic()))
            finally:
                client.set_mode("off")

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


@dataclass
class DeviceUpload:
    """Sink: store the movie on the device and play it there."""
    device: Device
    name: str = "scene"

    def play(self, movie: Movie):
        self.device.upload(movie, self.name)


@dataclass
class DeviceStream:
    """Sink: stream the movie to the device frame by frame."""
    device: Device

    def play(self, movie: Movie):
        self.device.stream(movie)
