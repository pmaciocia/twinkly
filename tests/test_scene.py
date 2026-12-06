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


def test_max_combine_loops_every_layer_over_the_longest_layer():
    red_alone = Scene(layers=[sweep(25, color="#ff0000")]).render(LAYOUT)
    both = Scene(layers=[sweep(10, color="#ff0000"), sweep(25, color="#00ff00")]).render(LAYOUT)
    assert both.frames == 25
    assert np.array_equal(both.rgbw[:, :, 0], red_alone.rgbw[:, :, 0])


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
    {"layers": [{"effect": "sweep"}], "combine": "lighten"},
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


# --- combining layers ---

def flat(colour, frames=10, **layer):
    """A layer that is one steady colour (a breathe between the same colour twice)."""
    return Layer(effect="breathe", frames=frames, params={"color": colour, "color2": colour}, **layer)


def one_led(scene):
    return scene.render(Layout.tree(3, seed=1)).rgbw[0, 0].tolist()


@pytest.mark.parametrize("mode, expected", [
    ("max", [200, 100, 50, 0]),
    ("add", [255, 160, 50, 0]),
    ("screen", [222, 136, 50, 0]),
    ("over", [222, 121, 30, 0]),     # the top LED is 100/255 lit, so it covers 39% of what's below
    ("mix", [100, 60, 0, 0]),
    ("multiply", [78, 24, 0, 0]),
    ("mask", [78, 39, 20, 0]),       # below, scaled by how lit the top layer is (100/255)
    ("min", [100, 60, 0, 0]),
    ("subtract", [100, 40, 50, 0]),
    ("difference", [100, 40, 50, 0]),
])
def test_blend_modes(mode, expected):
    scene = Scene(layers=[flat("#c86432"), flat("#643c00", blend=mode)])
    assert one_led(scene) == expected


def test_cover_lets_dark_leds_show_through_and_fully_lit_ones_cover():
    assert one_led(Scene(layers=[flat("#c86432"), flat("#000000", blend="over")])) == [200, 100, 50, 0]
    assert one_led(Scene(layers=[flat("#c86432"), flat("#00ff00", blend="over")])) == [0, 255, 0, 0]


def test_opacity_mixes_a_layer_in_part_way():
    base = flat("#c86432")
    assert one_led(Scene(layers=[base, flat("#000000", blend="mix", opacity=0)])) == [200, 100, 50, 0]
    assert one_led(Scene(layers=[base, flat("#000000", blend="mix", opacity=0.5)])) == [100, 50, 25, 0]


def test_the_first_layer_is_drawn_on_black():
    assert one_led(Scene(layers=[flat("#c86432", blend="mask")])) == [0, 0, 0, 0]
    assert one_led(Scene(layers=[flat("#c86432", opacity=0.5)])) == [100, 50, 25, 0]


def test_scenes_saved_with_max_still_load_as_lighten():
    scene = Scene.model_validate({"layers": [{"effect": "sweep"}], "combine": "max"})
    assert scene.combine == "blend" and scene.layers[0].blend == "max"


def test_unknown_blend_mode_is_rejected():
    with pytest.raises(ValidationError):
        Layer(effect="sweep", blend="dodge")


def test_sequence_crossfades_each_layer_into_the_next_and_the_last_into_the_first():
    red, green = flat("#ff0000", frames=10), flat("#00ff00", frames=20)
    movie = Scene(layers=[red, green], combine="sequence", fade=4).render(Layout.tree(3, seed=1))
    reds, greens = movie.rgbw[:, 0, 0].tolist(), movie.rgbw[:, 0, 1].tolist()
    assert movie.frames == 30
    assert reds[:6] == [255] * 6 and greens[10:26] == [255] * 16    # each plays alone
    assert greens[6:10] == sorted(greens[6:10]) and 0 < greens[6] < greens[9] < 255  # red -> green
    assert reds[26:] == sorted(reds[26:]) and 0 < reds[26] < reds[29] < 255         # green -> red, closing the loop


def test_crossfade_is_limited_by_the_shortest_layer():
    movie = Scene(layers=[flat("#ff0000", frames=3), flat("#00ff00", frames=10)], combine="sequence",
                  fade=50).render(LAYOUT)
    assert movie.frames == 13


def test_a_sequence_must_fit_in_one_movie():
    with pytest.raises(ValidationError, match="at most"):
        Scene(layers=[sweep(3000), sweep(3000)], combine="sequence")
