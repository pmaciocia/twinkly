"""A stand-in for xled.ControlInterface that records calls instead of talking to lights."""

from types import SimpleNamespace

import requests


class FakeClient:
    def __init__(self, ip="10.0.0.1", hw="aa:bb", *, layout=None, unreachable=False, keeps_movies=True):
        self.ip, self.hw = ip, hw
        self.calls = []
        self.layout = layout if layout is not None else [{"x": 0, "y": i, "z": 0} for i in range(5)]
        self.unreachable = unreachable
        self.keeps_movies = keeps_movies
        self.mode = "movie"
        self.movies = []
        self.current = None  # unique_id of the current movie
        self.rt_frames = []

    def _call(self, name, *args):
        if self.unreachable:
            raise requests.ConnectionError("no route to host")
        self.calls.append((name, *args))

    def set_mode(self, mode):
        self._call("set_mode", mode)
        self.mode = mode

    def get_mode(self):
        self._call("get_mode")
        return SimpleNamespace(data={"mode": self.mode})

    def get_device_info(self):
        self._call("get_device_info")
        return SimpleNamespace(data={"device_name": "Fake", "number_of_led": len(self.layout)})

    def get_led_layout(self):
        self._call("get_led_layout")
        return SimpleNamespace(data={"coordinates": self.layout})

    def set_movies_new(self, name, uid, fmt, leds, frames, fps):
        self._call("set_movies_new", name, fmt, leds, frames, fps)
        if self.keeps_movies:
            self.movies.append({"id": len(self.movies), "unique_id": uid, "name": name,
                                "frames_number": frames, "fps": fps, "leds_per_frame": leds})

    def set_movies_full(self, data):
        self._call("set_movies_full", data)

    def get_movies(self):
        self._call("get_movies")
        return SimpleNamespace(data={"movies": [dict(m) for m in self.movies],
                                     "available_frames": 900, "max_capacity": 1000})

    def get_movies_current(self):
        self._call("get_movies_current")
        return SimpleNamespace(data={"unique_id": self.current or ""})

    def set_movies_current(self, movie_id):
        self._call("set_movies_current", movie_id)
        self.current = self.movies[movie_id]["unique_id"]

    def delete_movie(self, movie_id):
        """Like firmware 2.11: only the newest movie can be deleted."""
        self._call("delete_movie", movie_id)
        self._assert_not_playing()
        if not self.movies or self.movies[-1]["id"] != movie_id:
            raise requests.HTTPError("412 Client Error: Precondition Failed")
        self.movies.pop()

    def _assert_not_playing(self):
        assert self.mode not in ("movie", "playlist"), "the device only deletes movies while none is playing"

    def delete_movies(self):
        self._call("delete_movies")
        self._assert_not_playing()
        self.movies = []

    def set_rt_frame_socket(self, version, frame):
        self._call("set_rt_frame_socket")
        self.rt_frames.append(frame.read())


class FakeNetwork:
    """`connect` for Device: hands out FakeClients and remembers them."""

    def __init__(self, **client_options):
        self.client_options = client_options
        self.clients = []

    def __call__(self, ip, hw):
        client = FakeClient(ip, hw, **self.client_options)
        self.clients.append(client)
        return client
