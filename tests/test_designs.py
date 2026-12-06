import numpy as np
import pytest

from designs import BUILTIN_DESIGNS, Design
from layout import Layout
from scene import Layer, Scene
from studio import Studio

LAYOUT = Layout.tree(30, seed=1)


@pytest.fixture
def studio(tmp_path):
    return Studio(tmp_path, layout=LAYOUT)


@pytest.mark.parametrize("design", BUILTIN_DESIGNS, ids=lambda d: d.name)
def test_every_builtin_design_renders(design):
    movie = Scene(layers=[design.layer]).render(LAYOUT, seed=1)
    assert movie.frames >= 1 and movie.rgbw.any()


def test_builtin_names_are_unique():
    names = [d.name.casefold() for d in BUILTIN_DESIGNS]
    assert len(names) == len(set(names))


def test_library_lists_builtins_then_saved_designs(studio):
    studio.save_design(Design(name="Mine", layer=Layer(effect="waves", frames=50)))
    library = studio.designs()
    assert library[:len(BUILTIN_DESIGNS)] == list(BUILTIN_DESIGNS)
    mine = library[-1]
    assert (mine.name, mine.builtin, mine.layer.design, mine.layer.frames) == ("Mine", False, "Mine", 50)


def test_saved_designs_survive_a_restart_and_can_be_deleted(tmp_path):
    Studio(tmp_path).save_design(Design(name="Keep", layer=Layer(effect="fire")))
    again = Studio(tmp_path)
    assert again.designs()[-1].name == "Keep"
    again.delete_design("Keep")
    assert [d.name for d in again.designs()] == [d.name for d in BUILTIN_DESIGNS]


@pytest.mark.parametrize("name", ["Candy cane", "candy CANE"])
def test_builtins_cannot_be_replaced_or_deleted(studio, name):
    with pytest.raises(ValueError, match="built-in"):
        studio.save_design(Design(name=name, layer=Layer(effect="fire")))
    with pytest.raises(ValueError, match="built-in"):
        studio.delete_design(name)


def test_saving_cannot_mark_a_design_builtin(studio):
    studio.save_design(Design(name="Sneaky", layer=Layer(effect="fire"), builtin=True))
    assert studio.designs()[-1].builtin is False


def test_front_is_saved_and_used_when_previewing(tmp_path):
    scene = Scene(layers=[Layer(effect="sweep", frames=40, params={"order": "x"})])
    studio = Studio(tmp_path, layout=LAYOUT)
    _, at_zero = studio.preview(scene)
    studio.set_front(450)
    assert Studio(tmp_path).front == 90
    _, at_ninety = studio.preview(scene)
    assert np.array_equal(at_ninety.rgbw, scene.render(LAYOUT.facing(90)).rgbw)
    assert not np.array_equal(at_zero.rgbw, at_ninety.rgbw)
