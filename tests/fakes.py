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
        self.movies = []
        self.rt_frames = []

    def _call(self, name, *args):
        if self.unreachable:
            raise requests.ConnectionError("no route to host")
        self.calls.append((name, *args))

    def set_mode(self, mode):
        self._call("set_mode", mode)

    def get_mode(self):
        self._call("get_mode")
        return SimpleNamespace(data={"mode": "movie"})

    def get_device_info(self):
        self._call("get_device_info")
        return SimpleNamespace(data={"device_name": "Fake", "number_of_led": len(self.layout)})

    def get_led_layout(self):
        self._call("get_led_layout")
        return SimpleNamespace(data={"coordinates": self.layout})

    def set_movies_new(self, name, uid, fmt, leds, frames, fps):
        self._call("set_movies_new", name, fmt, leds, frames, fps)
        if self.keeps_movies:
            self.movies.append({"id": len(self.movies), "unique_id": uid, "name": name})

    def set_movies_full(self, data):
        self._call("set_movies_full", data)

    def get_movies(self):
        self._call("get_movies")
        return SimpleNamespace(data={"movies": self.movies})

    def set_movies_current(self, movie_id):
        self._call("set_movies_current", movie_id)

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
