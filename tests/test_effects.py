import numpy as np
import pytest

import effects
from effects import EFFECTS, describe_effects, effect, int_param, render_effect, validate_params
from layout import Layout

LAYOUT = Layout.tree(30, seed=1)


def rng(seed=0):
    return np.random.default_rng(seed)


@pytest.fixture
def scratch_effect():
    """Register temporary effects for a test and remove them afterwards."""
    added = []

    def register(*args, **kwargs):
        def wrap(fn):
            effect(*args, **kwargs)(fn)
            added.append(args[0])
            return fn
        return wrap

    yield register
    for key in added:
        EFFECTS.pop(key)


@pytest.mark.parametrize("key", list(EFFECTS))
def test_every_effect_renders_rgbw_frames_for_every_led(key):
    movie = render_effect(LAYOUT, key, {}, 20, rng())
    assert movie.dtype == np.uint8
    assert movie.shape[1:] == (len(LAYOUT), 4)
    assert 1 <= len(movie) <= 20


@pytest.mark.parametrize("key", list(EFFECTS))
def test_same_seed_gives_the_same_movie(key):
    params = {"order": "random"} if EFFECTS[key].strip else {}
    a = render_effect(LAYOUT, key, params, 10, rng(5))
    b = render_effect(LAYOUT, key, params, 10, rng(5))
    assert np.array_equal(a, b)


def test_finite_effects_stop_before_the_frame_limit():
    movie = render_effect(LAYOUT, "sweep", {"loops": 1, "width": 1}, 5000, rng())
    assert len(movie) < 5000


def test_values_are_clamped_not_wrapped(scratch_effect):
    @scratch_effect("too_bright", "Too bright", "")
    def too_bright(n, rng):
        yield np.full((n, 4), 300.0)
        yield np.full((n, 4), -20.0)

    movie = render_effect(LAYOUT, "too_bright", {"order": "index"}, 10, rng())
    assert (movie[0] == 255).all() and (movie[1] == 0).all()


def test_strip_effects_are_mapped_through_the_order(scratch_effect):
    @scratch_effect("ramp", "Ramp", "")
    def ramp(n, rng):
        values = np.zeros((n, 4))
        values[:, 0] = np.arange(n)  # red rises along the walk
        yield values

    order = LAYOUT.order("y")
    movie = render_effect(LAYOUT, "ramp", {"order": "y"}, 1, rng())
    assert movie[0, order, 0].tolist() == list(range(len(LAYOUT)))


def test_wrong_frame_shape_is_an_error(scratch_effect):
    @scratch_effect("broken", "Broken", "")
    def broken(n, rng):
        yield np.zeros((n + 1, 4))

    with pytest.raises(RuntimeError):
        render_effect(LAYOUT, "broken", {"order": "index"}, 1, rng())


def test_comets_overlap_saturates_instead_of_wrapping(monkeypatch):
    monkeypatch.setattr(effects, "COMETS", 40)  # crowd the strip so comets overlap
    movie = render_effect(Layout.tree(20, seed=1), "comets", {}, 50, rng(1))
    assert (movie == 255).any()


def test_params_get_defaults_types_and_limits():
    params = validate_params("sweep", {"width": "999", "white": -4})
    assert params == {"order": "y", "width": 200, "color": "#ff0000", "white": 0, "loops": 2}


@pytest.mark.parametrize("raw", [{"color": "red"}, {"order": "sideways"}, {"width": "wide"}])
def test_bad_params_are_rejected(raw):
    with pytest.raises(ValueError):
        validate_params("sweep", raw)


def test_unknown_effect_is_rejected():
    with pytest.raises(ValueError, match="Unknown effect"):
        validate_params("fireworks", {})


def test_description_is_json_safe_and_complete():
    import json
    desc = describe_effects()
    json.dumps(desc)
    assert set(desc) == set(EFFECTS)
    assert desc["sweep"]["params"][0]["name"] == "order"
    assert "order" not in [p["name"] for p in desc["rainbow_plane"]["params"]]


def test_int_param_spec_shape():
    assert int_param("n", "N", 1, 0, 9) == {"name": "n", "label": "N", "type": "int", "default": 1, "min": 0, "max": 9}
