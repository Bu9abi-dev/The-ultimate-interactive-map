"""Slice map.png into Leaflet tiles: tiles/{z}/{x}_{y}.jpg and tiles/meta.json; and find the ones a view needs."""
import json
import math
import os

import cv2
import numpy as np

TILE = 256


def read_image(path: str, flags: int = cv2.IMREAD_COLOR) -> np.ndarray | None:
    """cv2.imread, which on Windows can't open a path with letters like Arabic in it (the user's name, usually)."""
    data = np.fromfile(path, np.uint8)
    return cv2.imdecode(data, flags) if data.size else None


def write_image(path: str, img: np.ndarray, params=()):
    """cv2.imwrite for any path, see read_image. Unlike it, raises when the file can't be written."""
    data = cv2.imencode(os.path.splitext(path)[1], img, params)[1]
    with open(path, "wb") as f:
        f.write(data)


def top_zoom(w: int, h: int) -> int:
    """Level where 1 tile px = 1 map px; level 0 is the whole map in one tile."""
    return max(0, math.ceil(math.log2(max(w, h) / TILE)))


def make_tiles(map_path: str, out_dir: str):
    img = read_image(map_path)
    if img is None:
        raise FileNotFoundError(f"cannot read {map_path}")
    h, w = img.shape[:2]
    max_zoom = top_zoom(w, h)
    for z in range(max_zoom, -1, -1):
        s = 2 ** (z - max_zoom)
        level = img if s == 1 else cv2.resize(img, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
        os.makedirs(f"{out_dir}/{z}", exist_ok=True)
        for ty in range(0, level.shape[0], TILE):
            for tx in range(0, level.shape[1], TILE):
                tile = level[ty:ty + TILE, tx:tx + TILE]
                tile = cv2.copyMakeBorder(tile, 0, TILE - tile.shape[0], 0, TILE - tile.shape[1], cv2.BORDER_CONSTANT, value=(35, 15, 15))
                write_image(f"{out_dir}/{z}/{tx // TILE}_{ty // TILE}.jpg", tile, [cv2.IMWRITE_JPEG_QUALITY, 88])
    with open(f"{out_dir}/meta.json", "w") as f:
        json.dump({"width": w, "height": h, "maxZoom": max_zoom}, f)
    print(f"{w}x{h}, zoom 0..{max_zoom} -> {out_dir}")



def tile_level(scale: float, max_zoom: int) -> int:
    """Coarsest tile level still as sharp as the screen. scale: map px per screen px (level max_zoom: 1 tile px = 1 map px)."""
    return max(0, max_zoom - max(0, math.floor(math.log2(scale))))


def view_tiles(cx, cy, w, h, scale, z, max_zoom, width, height) -> list[tuple[int, int]]:
    """(x, y) of the level-z tiles that cover a w x h screen view centred on map px (cx, cy), inside the map."""
    k = TILE * 2 ** (max_zoom - z)  # map px per tile
    xs = range(max(0, math.floor((cx - w * scale / 2) / k)), min(math.ceil(width / k), math.ceil((cx + w * scale / 2) / k)))
    ys = range(max(0, math.floor((cy - h * scale / 2) / k)), min(math.ceil(height / k), math.ceil((cy + h * scale / 2) / k)))
    return [(x, y) for y in ys for x in xs]


def to_view(x, y, cx, cy, scale, w, h) -> tuple[float, float]:
    """Map px -> px of a north-up w x h view centred on map px (cx, cy)."""
    return w / 2 + (x - cx) / scale, h / 2 + (y - cy) / scale
