"""Pygame preview: a Sink that plays a movie in a window, looping until closed.

Shows the layout from the front (x across, y up) with proportions kept.
Controls: + / - zoom, arrow keys pan, Esc or closing the window quits.
"""

import pygame as pg

from layout import Layout
from movie import Movie

BACKGROUND = (30, 30, 50)
UNLIT = (20, 20, 20)


class PygamePreview:
    def __init__(self, layout: Layout, size=512, led_radius=6):
        self.layout = layout
        self.size = size
        self.led_radius = led_radius

    def play(self, movie: Movie):
        if movie.leds != len(self.layout):
            raise ValueError(f"Movie has {movie.leds} LEDs but the layout has {len(self.layout)}")
        pg.init()
        try:
            self._loop(movie)
        finally:
            pg.quit()

    def _loop(self, movie):
        window = pg.display.set_mode((self.size, self.size))
        pg.display.set_caption("Twinkly Visualiser")
        font = pg.font.SysFont("Arial", 16)
        clock = pg.time.Clock()

        pad = self.led_radius * 3  # so LEDs near the edges aren't clipped
        surface = pg.Surface((self.size + pad * 2, self.size + pad * 2))
        rect = surface.get_rect(center=window.get_rect().center)
        zoom = 1.0

        pos = self.layout.normalised()  # -0.5..0.5 on the longest side
        centres = [(int(pad + (x + 0.5) * self.size), int(pad + (0.5 - y) * self.size)) for x, y, _ in pos]
        colours = movie.display_rgb()

        frame = 0
        running = True
        while running:
            surface.fill(BACKGROUND)
            for centre, rgb in zip(centres, colours[frame % movie.frames]):
                colour = tuple(int(c) for c in rgb)
                pg.draw.circle(surface, colour if any(colour) else UNLIT, centre, self.led_radius)

            scaled = pg.transform.scale(surface, (max(1, int(surface.get_width() * zoom)),
                                                  max(1, int(surface.get_height() * zoom))))
            rect = scaled.get_rect(center=rect.center)
            window.fill(BACKGROUND)
            window.blit(scaled, rect)
            window.blit(font.render(f"Frame: {frame % movie.frames + 1} / {movie.frames}", True, (200, 200, 200)), (0, 0))
            pg.display.flip()

            running, zoom = _handle_events(rect, zoom)
            clock.tick(movie.fps)
            frame += 1


def _handle_events(rect, zoom):
    running = True
    for e in pg.event.get():
        if e.type == pg.QUIT or (e.type == pg.KEYUP and e.key == pg.K_ESCAPE):
            running = False
        elif e.type == pg.KEYUP:
            if e.key in (pg.K_EQUALS, pg.K_PLUS):
                zoom *= 1.1
            elif e.key in (pg.K_MINUS, pg.K_UNDERSCORE):
                zoom *= 0.9
            elif e.key == pg.K_LEFT:
                rect.x += 20
            elif e.key == pg.K_RIGHT:
                rect.x -= 20
            elif e.key == pg.K_UP:
                rect.y += 20
            elif e.key == pg.K_DOWN:
                rect.y -= 20
    return running, zoom
