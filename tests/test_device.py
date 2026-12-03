import json

import numpy as np
import pytest

from device import DEFAULT_CONFIG, Device, DeviceError, DeviceUnreachable
from movie import DEVICE_FORMAT, Movie

from fakes import FakeNetwork

MOVIE = Movie(np.zeros((3, 5, 4), dtype=np.uint8), fps=200)


def test_upload_stores_the_movie_and_plays_it():
    net = FakeNetwork()
    stored = Device(None, connect=net).upload(MOVIE, "twin")

    calls = [c[0] for c in net.clients[0].calls]
    assert calls == ["set_mode", "set_movies_new", "set_movies_full", "get_movies", "set_movies_current", "set_mode"]
    assert net.clients[0].calls[1] == ("set_movies_new", "twin", DEVICE_FORMAT, 5, 3, 200)
    assert net.clients[0].calls[-1] == ("set_mode", "movie")
    assert stored["name"] == "twin"


def test_upload_reports_a_movie_the_device_dropped():
    with pytest.raises(DeviceError, match="didn't keep"):
        Device(None, connect=FakeNetwork(keeps_movies=False)).upload(MOVIE)


def test_stream_sends_every_frame_then_turns_off():
    net = FakeNetwork()
    Device(None, connect=net).stream(MOVIE)
    client = net.clients[0]
    assert client.rt_frames == list(MOVIE.device_frames())
    assert client.calls[0] == ("set_mode", "rt") and client.calls[-1] == ("set_mode", "off")


def test_unreachable_device_raises_and_reconnects_next_time():
    net = FakeNetwork(unreachable=True)
    device = Device(None, connect=net)
    with pytest.raises(DeviceUnreachable, match=DEFAULT_CONFIG["ip"]):
        device.info()
    net.client_options["unreachable"] = False
    assert device.info()["mode"] == "movie"
    assert len(net.clients) == 2


def test_session_is_reused_between_calls():
    net = FakeNetwork()
    device = Device(None, connect=net)
    device.info()
    device.set_mode("off")
    assert len(net.clients) == 1


def test_configure_persists_and_reconnects(tmp_path):
    path = tmp_path / "device.json"
    net = FakeNetwork()
    device = Device(path, connect=net)
    device.info()
    device.configure("10.1.1.1", "cc:dd")
    device.info()

    assert json.loads(path.read_text()) == {"ip": "10.1.1.1", "hw": "cc:dd"}
    assert (net.clients[-1].ip, net.clients[-1].hw) == ("10.1.1.1", "cc:dd")
    assert Device(path).config == {"ip": "10.1.1.1", "hw": "cc:dd"}


def test_discover_remembers_what_it_found():
    device = Device(None, connect=FakeNetwork(), discover=lambda timeout: ("10.9.9.9", "ee:ff"))
    assert device.discover() == {"ip": "10.9.9.9", "hw": "ee:ff"}


def test_layout_comes_from_the_device():
    layout = Device(None, connect=FakeNetwork()).layout()
    assert len(layout) == 5 and layout.order("y").tolist() == [0, 1, 2, 3, 4]


def test_device_without_a_layout_says_so():
    with pytest.raises(DeviceError, match="no LED layout"):
        Device(None, connect=FakeNetwork(layout=[])).layout()


def test_unsupported_mode_is_rejected():
    with pytest.raises(ValueError):
        Device(None, connect=FakeNetwork()).set_mode("disco")
