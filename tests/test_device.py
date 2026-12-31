import json
import time
from types import SimpleNamespace

import numpy as np
import pytest
import requests

from device import Device, DeviceError, DeviceNotConfigured, DeviceUnreachable, MovieExists
from movie import DEVICE_FORMAT, Movie

from fakes import FakeNetwork

MOVIE = Movie(np.zeros((3, 5, 4), dtype=np.uint8), fps=200)


def device(net=None, **kwargs) -> Device:
    """A device with an address set, talking to `net` (a FakeNetwork)."""
    d = Device(None, connect=net or FakeNetwork(), **kwargs)
    d.configure("10.0.0.1", "aa:bb")
    return d


def test_upload_stores_the_movie_and_plays_it():
    net = FakeNetwork()
    stored = device(net).upload(MOVIE, "twin")

    calls = [c[0] for c in net.clients[0].calls]
    assert calls == ["get_movies", "set_mode", "set_movies_new", "set_movies_full", "get_movies",
                     "set_movies_current", "set_mode"]
    assert net.clients[0].calls[2] == ("set_movies_new", "twin", DEVICE_FORMAT, 5, 3, 200)
    assert net.clients[0].calls[-1] == ("set_mode", "movie")
    assert stored["name"] == "twin"


def with_movies(*names):
    """A device holding a movie for each of `names`, the last one playing."""
    net = FakeNetwork()
    dev = device(net)
    ids = [dev.upload(MOVIE, n)["unique_id"] for n in names]
    return dev, net.clients[0], ids


def test_movies_lists_what_is_stored_and_what_is_playing():
    dev, _, ids = with_movies("a", "b")
    listed = dev.movies()
    assert [m["name"] for m in listed["movies"]] == ["a", "b"]
    assert listed["movies"][0] == {"unique_id": ids[0], "name": "a", "frames": 3, "fps": 200, "leds": 5,
                                   "deletable": False}
    assert listed["movies"][1]["deletable"]  # only the newest
    assert listed["current"] == ids[1] and listed["mode"] == "movie"
    assert (listed["available_frames"], listed["max_capacity"]) == (900, 1000)


def test_play_movie_makes_it_current():
    dev, client, ids = with_movies("a", "b")
    listed = dev.play_movie(ids[0])
    assert client.current == ids[0] and client.mode == "movie"
    assert listed == dev.movies()


def test_deleting_the_newest_movie_keeps_the_current_one_playing():
    dev, client, ids = with_movies("a", "b", "c")
    dev.play_movie(ids[0])
    listed = dev.delete_movie(ids[2])
    assert [m["name"] for m in client.movies] == ["a", "b"]
    assert client.current == ids[0] and client.mode == "movie"
    assert listed == dev.movies()


def test_deleting_the_playing_movie_turns_the_lights_off():
    dev, client, ids = with_movies("a", "b")
    listed = dev.delete_movie(ids[1])
    assert [m["name"] for m in client.movies] == ["a"] and client.mode == "off"
    assert listed == dev.movies()


def test_only_the_newest_movie_can_be_deleted():
    dev, client, ids = with_movies("a", "b")
    with pytest.raises(DeviceError, match='Only the newest movie can be deleted, and "a"'):
        dev.delete_movie(ids[0])
    assert [m["name"] for m in client.movies] == ["a", "b"] and client.mode == "movie"


def test_deleting_a_movie_that_is_gone_is_an_error():
    dev, _, _ = with_movies("a")
    with pytest.raises(DeviceError, match="no longer on the device"):
        dev.delete_movie("nope")


def test_delete_all_movies_empties_the_device():
    dev, client, _ = with_movies("a", "b")
    dev.delete_all_movies()
    assert client.movies == [] and client.mode == "off"


def test_uploading_a_name_already_on_the_device_needs_replace():
    dev, client, ids = with_movies("other", "Snow")
    with pytest.raises(MovieExists, match='"Snow"') as e:
        dev.upload(MOVIE, "snow")
    assert e.value.can_replace
    assert [m["name"] for m in client.movies] == ["other", "Snow"]

    stored = dev.upload(MOVIE, "snow", replace=True)
    assert [m["name"] for m in client.movies] == ["other", "snow"]
    assert client.current == stored["unique_id"] and client.mode == "movie"


def test_only_the_newest_movie_can_be_replaced():
    dev, client, _ = with_movies("Snow", "other")
    with pytest.raises(MovieExists, match="Only the newest") as e:
        dev.upload(MOVIE, "snow", replace=True)
    assert not e.value.can_replace
    assert [m["name"] for m in client.movies] == ["Snow", "other"]


def test_an_expired_login_is_made_again_next_time():
    net = FakeNetwork()
    dev = device(net)
    dev.info()
    def expired():
        raise requests.HTTPError("401 Client Error", response=SimpleNamespace(status_code=401))
    net.clients[0].get_device_info = expired
    with pytest.raises(DeviceError, match="refused the login"):
        dev.info()
    dev.info()
    assert len(net.clients) == 2


def test_upload_reports_a_movie_the_device_dropped():
    with pytest.raises(DeviceError, match="didn't keep"):
        device(FakeNetwork(keeps_movies=False)).upload(MOVIE)


def test_stream_sends_every_frame_then_turns_off():
    net = FakeNetwork()
    device(net).stream(MOVIE)
    client = net.clients[0]
    assert client.rt_frames == list(MOVIE.device_frames())
    assert client.calls[0] == ("set_mode", "rt") and client.calls[-1] == ("set_mode", "off")


def test_unreachable_device_raises_and_reconnects_next_time():
    net = FakeNetwork(unreachable=True)
    dev = device(net)
    with pytest.raises(DeviceUnreachable, match="10.0.0.1"):
        dev.info()
    net.client_options["unreachable"] = False
    assert dev.info()["mode"] == "movie"
    assert len(net.clients) == 2


def test_session_is_reused_between_calls():
    net = FakeNetwork()
    dev = device(net)
    dev.info()
    dev.set_mode("off")
    assert len(net.clients) == 1


def test_configure_persists_and_reconnects(tmp_path):
    path = tmp_path / "device.json"
    net = FakeNetwork()
    device = Device(path, connect=net)
    device.configure("10.0.0.1", "aa:bb")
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
    layout = device().layout()
    assert len(layout) == 5 and layout.order("y").tolist() == [0, 1, 2, 3, 4]


def test_device_without_a_layout_says_so():
    with pytest.raises(DeviceError, match="no LED layout"):
        device(FakeNetwork(layout=[])).layout()


def test_unsupported_mode_is_rejected():
    with pytest.raises(ValueError):
        device().set_mode("disco")


def test_there_is_no_device_until_one_is_set_up():
    net = FakeNetwork()
    unset = Device(None, connect=net)
    assert unset.config == {"ip": "", "hw": ""} and not unset.configured
    with pytest.raises(DeviceNotConfigured, match="No device set up"):
        unset.info()
    assert net.clients == []  # never tried to connect


def test_mac_address_is_optional():
    net = FakeNetwork()
    d = Device(None, connect=net)
    d.configure("10.0.0.7", "")
    d.info()
    assert (net.clients[0].ip, net.clients[0].hw) == ("10.0.0.7", None)


def wait_until(condition, timeout=2.0):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


def test_background_stream_loops_until_stopped_then_turns_off():
    net = FakeNetwork()
    dev = device(net)
    dev.start_stream(MOVIE)
    client = net.clients[0]
    wait_until(lambda: len(client.rt_frames) >= 7)  # more than two times round
    assert dev.stream_status() == {"streaming": True, "error": None}
    dev.stop_stream()
    frames = list(MOVIE.device_frames())
    assert client.rt_frames[:7] == (frames * 3)[:7]
    assert client.calls[0] == ("set_mode", "rt") and client.calls[-1] == ("set_mode", "off")
    assert dev.stream_status()["streaming"] is False


def test_starting_a_stream_replaces_the_one_playing():
    net = FakeNetwork()
    dev = device(net)
    dev.start_stream(MOVIE)
    first = dev._stream[1]
    dev.start_stream(MOVIE)
    assert not first.is_alive() and dev.stream_status()["streaming"]
    dev.stop_stream()


@pytest.mark.parametrize("action", [
    lambda d: d.upload(MOVIE),
    lambda d: d.play_movie(d.movies()["movies"][0]["unique_id"]),
    lambda d: d.delete_movie(d.movies()["movies"][-1]["unique_id"]),
    lambda d: d.delete_all_movies(),
    lambda d: d.set_mode("off"),
    lambda d: d.configure("10.0.0.2", ""),
])
def test_changing_what_the_lights_show_stops_the_stream(action):
    dev = device()
    dev.upload(MOVIE, "kept")
    dev.start_stream(MOVIE)
    action(dev)
    assert dev.stream_status()["streaming"] is False


def test_a_stream_that_loses_the_device_reports_why():
    net = FakeNetwork()
    dev = device(net)
    dev.start_stream(MOVIE)
    net.clients[0].unreachable = True
    wait_until(lambda: not dev.stream_status()["streaming"])
    assert "Streaming stopped: Can't reach the device" in dev.stream_status()["error"]


def test_a_stream_needs_a_device():
    with pytest.raises(DeviceNotConfigured):
        Device(None, connect=FakeNetwork()).start_stream(MOVIE)
