import numpy as np
import pytest

from movie import Movie


def one_led(r, g, b, w, frames=1):
    return Movie(np.array([[[r, g, b, w]]] * frames, dtype=np.uint8), fps=10)


def test_device_bytes_are_white_first():
    assert one_led(1, 2, 3, 4).device_bytes() == bytes([4, 1, 2, 3])


def test_device_frames_match_device_bytes():
    movie = Movie(np.arange(24, dtype=np.uint8).reshape(3, 2, 4), fps=5)
    assert b"".join(movie.device_frames()) == movie.device_bytes()


def test_display_mixes_white_in_and_saturates():
    assert one_led(10, 250, 0, 20).display_rgb().tolist() == [[[30, 255, 20]]]


def test_brightness_and_fps_make_new_movies():
    movie = one_led(200, 100, 0, 50)
    dim = movie.with_brightness(0.5)
    assert dim.rgbw.tolist() == [[[100, 50, 0, 25]]]
    assert movie.with_fps(25).fps == 25 and movie.fps == 10


def test_seconds():
    assert one_led(0, 0, 0, 0, frames=30).seconds == 3.0


@pytest.mark.parametrize("rgbw", [np.zeros((0, 3, 4), np.uint8), np.zeros((2, 3, 3), np.uint8), np.zeros((2, 3, 4))])
def test_malformed_movies_are_rejected(rgbw):
    with pytest.raises(ValueError):
        Movie(rgbw, fps=10)
