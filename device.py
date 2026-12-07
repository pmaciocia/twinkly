"""Device: one Twinkly device, its saved address, its session and its errors.

Every call that talks to the lights raises DeviceError (DeviceUnreachable
when the device can't be reached) with a message fit to show the user, and a
lost connection is re-made on the next call.

A movie plays on the device by **upload** (stored on the lights, which keep
playing it on their own) or **stream** (sent frame by frame in realtime).
`start_stream` streams in a background thread, looping until `stop_stream`;
anything else that changes what the lights show stops it first.

Uploaded movies are kept on the device in upload order and can be listed and
played. The firmware deletes them like a stack: only the newest one, or all of
them at once. They are named by their `unique_id`, since the device's numeric
ids can change when movies are deleted.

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
from urllib.parse import urljoin

import requests
import xled
from xled.response import ApplicationResponse

from layout import Layout
from movie import DEVICE_FORMAT, Movie

CONFIG_FILE = Path(__file__).parent / "device_config.json"
EMPTY_CONFIG = {"ip": "", "hw": ""}  # no device until one is configured or discovered

Mode = Literal["off", "movie", "color", "effect", "playlist"]
MODES = get_args(Mode)


class DeviceError(Exception):
    """`status` is the HTTP status the web UI answers with; `details()` adds fields to its reply."""
    status = 502

    def details(self) -> dict:
        return {}


class DeviceUnreachable(DeviceError):
    pass


class DeviceNotConfigured(DeviceError):
    status = 409


class MovieExists(DeviceError):
    """Uploading under a name a movie on the device already has, without asking to replace it.
    `can_replace` says whether it could be: only the newest movie can."""
    status = 409

    def __init__(self, message: str, can_replace: bool):
        super().__init__(message)
        self.can_replace = can_replace

    def details(self) -> dict:
        return {"can_replace": self.can_replace}


class _Client(xled.ControlInterface):
    def delete_movie(self, movie_id: int):
        """Delete one movie. Not in xled; firmware 2.11 deletes only the newest (412 otherwise).
        Note DELETE /movies with an id in the body deletes them ALL."""
        return ApplicationResponse(self.session.delete(urljoin(self.base_url, f"movies/{movie_id}")))


def _xled_discover(timeout):
    found = xled.discover.discover(timeout=timeout)
    return found.ip_address, found.hw_address


class Device:
    def __init__(self, config_file: Path | None = CONFIG_FILE, *,
                 connect=_Client, discover=_xled_discover):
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

    def movies(self) -> dict:
        """The movies stored on the device (oldest first, each marked `deletable` if it can
        be deleted), which one is playing, and how much room is left."""
        with self._errors():
            client = self._session()
            mode = client.get_mode().data.get("mode")
            return _listing(client.get_movies().data, mode, _current(client, mode))

    def play_movie(self, unique_id: str) -> dict:
        """Play a movie stored on the device. Returns the new `movies()`."""
        self.stop_stream()
        with self._errors():
            client = self._session()
            data = client.get_movies().data
            client.set_movies_current(_find(data["movies"], unique_id)["id"])
            client.set_mode("movie")
        return _listing(data, "movie", unique_id)

    def delete_movie(self, unique_id: str) -> dict:
        """Delete the newest movie on the device (the firmware can't delete older ones).
        If it was playing, the lights go off; otherwise they go back to what they were
        showing. Returns the new `movies()`."""
        self.stop_stream()
        with self._errors():
            client = self._session()
            movies = client.get_movies().data["movies"]
            movie = _find(movies, unique_id)
            _require_newest(movies, movie)  # before the lights go off
            mode = client.get_mode().data.get("mode")
            current = _current(client, mode)
            client.set_mode("off")  # the device only deletes movies while none is playing
            data = _delete_newest(client, movies, movie)
            remaining = {m["unique_id"]: m["id"] for m in data["movies"]}
            if mode == "movie" and current in remaining:
                client.set_movies_current(remaining[current])
                client.set_mode("movie")
            elif mode == "playlist" and remaining:
                client.set_mode("playlist")
            else:
                mode = "off"
        return _listing(data, mode, current if mode == "movie" else None)

    def delete_all_movies(self) -> dict:
        """Delete every movie on the device (and its playlist), leaving the lights off.
        Returns the new `movies()`."""
        self.stop_stream()
        with self._errors():
            client = self._session()
            client.set_mode("off")
            client.delete_movies()
            return _listing(client.get_movies().data, "off", None)

    def upload(self, movie: Movie, name: str = "scene", replace: bool = False) -> dict:
        """Store `movie` on the device and start playing it. If a movie with this name
        (ignoring case) is already there, raise MovieExists; with `replace`, delete it
        first, which works only if it's the newest."""
        uid = str(uuid.uuid4()).upper()
        self.stop_stream()
        with self._errors():
            client = self._session()
            movies = client.get_movies().data["movies"]
            same_name = next((m for m in reversed(movies) if _same_name(m["name"], name)), None)
            if same_name is not None:
                newest = same_name is movies[-1]
                if not (replace and newest):
                    message = f'A movie called "{same_name["name"]}" is already on the device'
                    if not newest:
                        message += (". Only the newest movie can be replaced, so upload under another "
                                    "name, or delete the movies after it first.")
                    raise MovieExists(message, can_replace=newest)
            client.set_mode("off")
            if same_name is not None:
                _delete_newest(client, movies, same_name)
            client.set_movies_new(name, uid, DEVICE_FORMAT, movie.leds, movie.frames, movie.fps)
            client.set_movies_full(movie.device_bytes())
            try:
                stored = _find(client.get_movies().data["movies"], uid)
            except DeviceError:
                raise DeviceError("The device didn't keep the uploaded movie (it may be out of memory)") from None
            client.set_movies_current(stored["id"])
            client.set_mode("movie")
        return _describe_movie(stored)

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
            if getattr(getattr(e, "response", None), "status_code", None) == 401:
                # xled has already tried logging in again; start a fresh session next time
                self._client = None
                raise DeviceError("The device refused the login (the Twinkly app may have taken over). "
                                  "Try again.") from e
            raise DeviceError(f"Device error: {e}") from e


def _describe_movie(m: dict) -> dict:
    return {"unique_id": m["unique_id"], "name": m["name"],
            "frames": m.get("frames_number"), "fps": m.get("fps"), "leds": m.get("leds_per_frame")}


def _listing(data: dict, mode: str | None, current: str | None) -> dict:
    """`Device.movies()` from a get_movies reply. Only the newest movie is `deletable`."""
    movies = [_describe_movie(m) for m in data["movies"]]
    for i, m in enumerate(movies):
        m["deletable"] = i == len(movies) - 1
    return {"movies": movies, "current": current, "mode": mode,
            "available_frames": data.get("available_frames"), "max_capacity": data.get("max_capacity")}


def _current(client, mode: str | None) -> str | None:
    """The unique_id of the movie playing, if one is."""
    return client.get_movies_current().data.get("unique_id") if mode == "movie" else None


def _same_name(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


def _find(movies: list[dict], unique_id: str) -> dict:
    movie = next((m for m in movies if m["unique_id"] == unique_id), None)
    if movie is None:
        raise DeviceError("That movie is no longer on the device")
    return movie


def _require_newest(movies: list[dict], movie: dict):
    if movie is not movies[-1]:
        raise DeviceError(f'Only the newest movie can be deleted, and "{movie["name"]}" isn\'t it. '
                          "Delete the ones after it first, or delete them all.")


def _delete_newest(client, movies: list[dict], movie: dict) -> dict:
    """Delete `movie` from `movies` (the device's list), which must be the newest: the
    firmware deletes movies like a stack. Checks that only it went, since the wrong
    request wipes them all. Returns the get_movies reply after."""
    _require_newest(movies, movie)
    client.delete_movie(movie["id"])
    data = client.get_movies().data
    left = {m["unique_id"] for m in data["movies"]}
    if movie["unique_id"] in left:
        raise DeviceError(f'The device didn\'t delete "{movie["name"]}"')
    if lost := {m["unique_id"] for m in movies[:-1]} - left:
        raise DeviceError(f'The device deleted {len(lost)} other movie(s) as well as "{movie["name"]}"')
    return data


def _send(client, frames: list[bytes], fps: int, stop: threading.Event, loop: bool):
    """Send frames in realtime at `fps`, once or round and round, until `stop` is set."""
    start = time.monotonic()
    i = 0
    while not stop.is_set() and (loop or i < len(frames)):
        client.set_rt_frame_socket(version=3, frame=BytesIO(frames[i % len(frames)]))
        i += 1
        stop.wait(max(0.0, start + i / fps - time.monotonic()))  # sleeps, but wakes at once on stop
