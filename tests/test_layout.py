import random

import numpy as np
import pytest

from layout import ORDERS, Layout


def test_seeded_tree_is_repeatable_and_leaves_global_random_alone():
    random.seed(123)
    expected_next = random.random()
    random.seed(123)

    a = Layout.tree(50, seed=7)
    b = Layout.tree(50, seed=7)

    assert np.array_equal(a.coords, b.coords)
    assert random.random() == expected_next


def test_tree_has_requested_leds_inside_the_cone():
    tree = Layout.tree(200, seed=1)
    assert len(tree) == 200
    assert tree.coords[:, 1].min() >= 0 and tree.coords[:, 1].max() <= 1


@pytest.mark.parametrize("n", [1, 2, 250])
def test_cone_winds_the_string_from_the_bottom_to_the_top_on_the_surface(n):
    cone = Layout.cone(n)
    assert len(cone) == n
    x, y, z = cone.coords.T
    assert y[0] == 0 and np.all(np.diff(y) >= 0)
    assert np.allclose(np.hypot(x, z), 0.45 * (1 - y))  # on the cone's surface


def test_cone_leds_are_evenly_spaced_along_the_string():
    gaps = np.linalg.norm(np.diff(Layout.cone(300).coords, axis=0), axis=1)
    assert gaps.max() < 1.5 * gaps.min()


def test_square_is_a_flat_grid_wired_back_and_forth():
    square = Layout.square(9)
    assert square.coords.tolist() == [[0, 0, 0], [1, 0, 0], [2, 0, 0],
                                      [2, 1, 0], [1, 1, 0], [0, 1, 0],
                                      [0, 2, 0], [1, 2, 0], [2, 2, 0]]
    assert len(Layout.square(10)) == 10


def test_generated_layouts_and_flatness():
    assert not Layout.generate("tree", 30, seed=1).is_flat and not Layout.generate("cone", 30).is_flat
    square = Layout.generate("square", 30)
    assert square.is_flat and square.facing(40).is_flat
    with pytest.raises(ValueError, match="layout must be one of"):
        Layout.generate("sphere", 30)


def test_around_turns_from_the_front_and_runs_across_a_flat_layout():
    ring = Layout([[0, 0, 1], [1, 0, 0], [0, 0, -1], [-1, 0, 0]])
    assert np.allclose(ring.around(), [0, 0.25, 0.5, 0.75])
    assert np.allclose(Layout.square(9).around()[:3], [0, 0.5, 1])
    assert np.allclose(Layout.square(9).facing(40).around()[:3], [0, 0.5, 1])


def test_normalised_is_centred_and_keeps_proportions():
    layout = Layout([[10, 0, 0], [14, 2, 0], [12, 1, 1]])  # x spans 4, y spans 2
    n = layout.normalised()
    assert n[:, 0].min() == -0.5 and n[:, 0].max() == 0.5
    assert n[:, 1].min() == -0.25 and n[:, 1].max() == 0.25


def test_layout_is_immutable():
    layout = Layout([[0, 0, 0]])
    with pytest.raises(ValueError):
        layout.coords[0, 0] = 1


def test_empty_layout_is_rejected():
    with pytest.raises(ValueError):
        Layout([])


def test_axis_order_runs_bottom_to_top():
    layout = Layout.from_points([{"x": 0, "y": 3, "z": 0}, {"x": 0, "y": 1, "z": 0}, {"x": 0, "y": 2, "z": 0}])
    assert layout.order("y").tolist() == [1, 2, 0]


def test_radial_order_does_not_depend_on_the_origin():
    centred = Layout.tree(60, seed=3)
    shifted = Layout(centred.coords + [5.0, 0, -2.0])
    assert np.array_equal(centred.order("radial"), shifted.order("radial"))


@pytest.mark.parametrize("kind", ORDERS)
def test_every_order_is_a_permutation(kind):
    layout = Layout.tree(40, seed=2)
    order = layout.order(kind, np.random.default_rng(0))
    assert sorted(order.tolist()) == list(range(40))


def test_unknown_order_is_rejected():
    with pytest.raises(ValueError):
        Layout.tree(5, seed=1).order("sideways")


def test_facing_turns_the_front_towards_plus_z():
    front_at_90 = Layout.from_points([{"x": 1, "y": 0, "z": 0}, {"x": 0, "y": 1, "z": 0}])
    turned = front_at_90.facing(90)
    assert np.allclose(turned.coords, [[0, 0, 1], [0, 1, 0]])


def test_facing_changes_which_way_is_left_to_right():
    layout = Layout.from_points([{"x": 0, "y": 0, "z": -1}, {"x": 0, "y": 0, "z": 1}])
    # seen from +x, the LED at z=+1 is on the left
    assert layout.facing(90).order("x").tolist() == [1, 0]
    assert layout.facing(0).order("x").tolist() == [0, 1]


def test_facing_zero_is_the_same_layout():
    layout = Layout.tree(10, seed=1)
    assert layout.facing(0) is layout and layout.facing(360) is layout
