import numpy as np
import pytest
from pydantic import ValidationError

from layout import Layout
from movie import Movie
from scene import Layer, SavedScene, Scene

LAYOUT = Layout.tree(25, seed=1)


def sweep(frames, **params):
    return Layer(effect="sweep", frames=frames, params=params)


def test_render_gives_a_movie_at_the_scene_fps():
    movie = Scene(layers=[sweep(30)], fps=120).render(LAYOUT)
    assert isinstance(movie, Movie)
    assert (movie.frames, movie.leds, movie.fps) == (30, 25, 120)


def test_max_combine_loops_the_shorter_layer():
    short = Scene(layers=[sweep(10, color="#ff0000")]).render(LAYOUT)
    both = Scene(layers=[sweep(10, color="#ff0000"), sweep(25, color="#00ff00")]).render(LAYOUT)
    assert both.frames == 25
    assert np.array_equal(both.rgbw[10:20, :, 0], short.rgbw[:, :, 0])


def test_sequence_combine_plays_layers_back_to_back():
    movie = Scene(layers=[sweep(10), sweep(15)], combine="sequence").render(LAYOUT)
    assert movie.frames == 25


def test_brightness_scales_every_channel():
    full = Scene(layers=[sweep(20, white=200)]).render(LAYOUT)
    half = Scene(layers=[sweep(20, white=200)], brightness=0.5).render(LAYOUT)
    assert half.rgbw.max() == full.rgbw.max() // 2


def test_seed_makes_random_effects_repeatable():
    scene = Scene(layers=[Layer(effect="comets", frames=20)])
    assert np.array_equal(scene.render(LAYOUT, seed=3).rgbw, scene.render(LAYOUT, seed=3).rgbw)


@pytest.mark.parametrize("bad", [
    {"layers": []},
    {"layers": [{"effect": "sweep"}], "combine": "blend"},
    {"layers": [{"effect": "sweep"}], "brightness": 2},
    {"layers": [{"effect": "sweep"}], "fps": 0},
    {"layers": [{"effect": "sweep", "frames": 0}]},
    {"layers": [{"effect": "fireworks"}]},
    {"layers": [{"effect": "sweep", "params": {"color": "red"}}]},
])
def test_invalid_scenes_are_rejected_when_parsed(bad):
    with pytest.raises(ValidationError):
        Scene.model_validate(bad)


def test_layer_params_are_filled_in():
    assert Layer(effect="sweep").params["width"] == 30


def test_saved_scene_round_trips_through_json():
    saved = SavedScene(name="twin sweeps", scene=Scene(layers=[sweep(5)], fps=80))
    assert SavedScene.model_validate_json(saved.model_dump_json()) == saved
