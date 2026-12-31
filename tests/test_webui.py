import pytest
from fastapi.testclient import TestClient

from device import Device
from layout import Layout
from studio import Studio
from webui import create_app

from fakes import FakeNetwork

SCENE = {"layers": [{"effect": "sweep", "frames": 12}], "fps": 30}


@pytest.fixture
def net():
    return FakeNetwork()


@pytest.fixture
def studio(tmp_path):
    return Studio(tmp_path, layout=Layout.tree(20, seed=1))


@pytest.fixture
def api(studio, net):
    device = Device(None, connect=net)
    device.configure("10.0.0.1", "aa:bb")
    return TestClient(create_app(studio, device))


def test_effects_lists_every_effect_and_the_limits(api):
    body = api.get("/api/effects").json()
    assert "sweep" in body["effects"] and body["frames"]["max"] == 5000 and body["fps"]["max"] == 250


def test_preview_returns_rgb_bytes_and_upload_sends_that_movie(api, net):
    res = api.post("/api/preview", json=SCENE)
    assert res.status_code == 200
    assert (res.headers["x-frames"], res.headers["x-leds"], res.headers["x-fps"]) == ("12", "20", "30")
    assert len(res.content) == 12 * 20 * 3

    up = api.post("/api/upload", json={"movie_id": res.headers["x-movie-id"], "name": "s", "fps": 60})
    assert up.status_code == 200
    new_movie = next(c for c in net.clients[0].calls if c[0] == "set_movies_new")
    assert new_movie[3:] == (20, 12, 60)


def test_movies_on_the_device_can_be_listed_replaced_played_and_deleted(api, net):
    def upload(name, **extra):
        movie_id = api.post("/api/preview", json=SCENE).headers["x-movie-id"]
        return api.post("/api/upload", json={"movie_id": movie_id, "name": name, **extra})

    upload("a"), upload("b")
    taken = upload("b")
    assert taken.status_code == 409 and taken.json()["can_replace"] is True
    assert upload("b", replace=True).status_code == 200
    assert upload("a").json()["can_replace"] is False

    listed = api.get("/api/device/movies").json()
    assert [m["name"] for m in listed["movies"]] == ["a", "b"]
    a, b = (m["unique_id"] for m in listed["movies"])
    assert listed["current"] == b

    assert api.post(f"/api/device/movies/{a}/play").json()["current"] == a
    assert api.delete(f"/api/device/movies/{a}").status_code == 502  # not the newest
    after = api.delete(f"/api/device/movies/{b}").json()
    assert [m["name"] for m in after["movies"]] == ["a"] and after["mode"] == "movie"
    assert api.delete("/api/device/movies").json()["movies"] == []


def test_upload_of_an_expired_preview_is_404(api):
    assert api.post("/api/upload", json={"movie_id": "gone"}).status_code == 404


def test_invalid_scene_is_a_readable_400(api):
    res = api.post("/api/preview", json={"layers": [{"effect": "sweep", "params": {"color": "red"}}]})
    assert res.status_code == 400
    assert "Colour must be a colour" in res.json()["detail"]


def test_unreachable_device_is_502(studio):
    device = Device(None, connect=FakeNetwork(unreachable=True))
    device.configure("10.0.0.1", "aa:bb")
    api = TestClient(create_app(studio, device))
    res = api.get("/api/device/info")
    assert res.status_code == 502 and "Can't reach the device" in res.json()["detail"]


def test_unsupported_mode_is_400(api):
    assert api.post("/api/device/mode/disco").status_code == 400


def test_layout_is_served_normalised_and_can_be_switched(api):
    coords = api.get("/api/layout").json()["coordinates"]
    assert len(coords) == 20 and max(abs(c["y"]) for c in coords) <= 0.5

    from_device = api.post("/api/layout", json={"source": "device"}).json()
    assert from_device["source"] == "device" and len(from_device["coordinates"]) == 5


@pytest.mark.parametrize("source", ["cone", "square"])
def test_plain_layouts_have_the_leds_asked_for(api, source):
    r = api.post("/api/layout", json={"source": source, "leds": 40}).json()
    assert r["source"] == source and len(r["coordinates"]) == 40
    assert r["flat"] == (source == "square")


def test_switching_layout_expires_previews(api):
    movie_id = api.post("/api/preview", json=SCENE).headers["x-movie-id"]
    api.post("/api/layout", json={"source": "tree", "leds": 30, "seed": 2})
    assert api.post("/api/upload", json={"movie_id": movie_id}).status_code == 404


def test_scenes_can_be_saved_listed_and_deleted(api):
    assert api.post("/api/scenes", json={"name": "My scene!", "scene": SCENE}).status_code == 200
    scenes = api.get("/api/scenes").json()
    assert [s["name"] for s in scenes] == ["My scene!"]
    assert scenes[0]["scene"]["fps"] == 30

    api.delete("/api/scenes/My scene!")
    assert api.get("/api/scenes").json() == []


def test_scene_name_without_letters_is_400(api):
    assert api.post("/api/scenes", json={"name": "!!!", "scene": SCENE}).status_code == 400


def test_design_library_can_be_listed_saved_and_deleted(api):
    builtins = api.get("/api/designs").json()
    assert builtins and all(d["builtin"] for d in builtins)

    design = {"name": "Frosty", "layer": {"effect": "snow", "frames": 30, "params": {"flakes": 5}}}
    assert api.post("/api/designs", json=design).status_code == 200
    saved = api.get("/api/designs").json()[-1]
    assert saved["name"] == "Frosty" and saved["layer"]["params"]["flakes"] == 5

    assert api.delete("/api/designs/Frosty").status_code == 200
    assert len(api.get("/api/designs").json()) == len(builtins)


def test_builtin_designs_are_read_only(api):
    name = api.get("/api/designs").json()[0]["name"]
    assert api.delete(f"/api/designs/{name}").status_code == 400
    res = api.post("/api/designs", json={"name": name, "layer": {"effect": "fire"}})
    assert res.status_code == 400 and "built-in" in res.json()["detail"]


def test_front_can_be_set_and_is_reported_with_the_layout(api):
    assert api.get("/api/layout").json()["front"] == 0
    assert api.post("/api/layout/front", json={"degrees": -90}).json() == {"front": 270}
    assert api.get("/api/layout").json()["front"] == 270


def test_without_a_device_set_up_device_calls_explain_what_to_do(studio):
    api = TestClient(create_app(studio, Device(None, connect=FakeNetwork())))
    assert api.get("/api/device").json() == {"ip": "", "hw": ""}
    res = api.get("/api/device/info")
    assert res.status_code == 409 and "No device set up" in res.json()["detail"]


def test_device_address_needs_an_ip_but_not_a_mac(api):
    assert api.post("/api/device", json={"ip": ""}).status_code == 400
    assert api.post("/api/device", json={"ip": " 10.0.0.9 "}).json() == {"ip": "10.0.0.9", "hw": ""}


def test_a_preview_can_be_streamed_and_stopped(api, net):
    movie_id = api.post("/api/preview", json=SCENE).headers["x-movie-id"]
    assert api.post("/api/stream", json={"movie_id": movie_id, "fps": 60}).json() == {"streaming": True, "error": None}
    assert api.get("/api/stream").json()["streaming"] is True
    assert api.delete("/api/stream").json()["streaming"] is False
    calls = [c[0] for c in net.clients[0].calls]
    assert calls[0] == "set_mode" and "set_rt_frame_socket" in calls and net.clients[0].calls[-1] == ("set_mode", "off")


def test_streaming_an_expired_preview_is_404(api):
    assert api.post("/api/stream", json={"movie_id": "gone"}).status_code == 404


def test_shutting_down_stops_the_stream(studio, net):
    device = Device(None, connect=net)
    device.configure("10.0.0.1", "aa:bb")
    with TestClient(create_app(studio, device)) as client:
        movie_id = client.post("/api/preview", json=SCENE).headers["x-movie-id"]
        client.post("/api/stream", json={"movie_id": movie_id})
    assert device.stream_status()["streaming"] is False
