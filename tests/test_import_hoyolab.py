import cv2
import numpy as np

from tools.import_hoyolab import content_box, stitch, to_map_px

# Shaped like the real detail_v2 (smaller numbers): full-res sizes, tiles served at half scale.
INFO = {"total_size": [4096, 4096], "padding": [700, 300], "origin": [2000, 1500], "original_map_size": [2000, 1600]}


def test_stitch_places_tiles_and_pins_line_up():
    # fake world at N1 scale: every pixel encodes its own coords, so we can check placement exactly
    world = np.zeros((2048, 2048, 3), np.uint8)
    world[..., 0] = np.arange(2048)[None, :] % 251
    world[..., 1] = np.arange(2048)[:, None] % 241

    def fetch(tx, ty):
        if tx == 3:  # pretend an ocean tile is missing
            return None
        return cv2.imencode(".png", world[ty * 256:(ty + 1) * 256, tx * 256:(tx + 1) * 256])[1].tobytes()

    img = stitch(INFO, fetch)
    x0, y0, w, h = content_box(INFO)
    assert img.shape == (h, w, 3) == (800, 1000, 3)
    assert (img[100, 100] == world[y0 + 100, x0 + 100]).all()
    assert (img[10, 3 * 256 - x0 + 5] == (35, 15, 15)).all()  # missing tile -> filler

    # a pin at api (0,0) is the origin -> N1 pixel (1000, 750) -> cropped (650, 600)
    assert to_map_px(INFO, 0, 0) == (1000 - x0, 750 - y0) == (650, 600)
