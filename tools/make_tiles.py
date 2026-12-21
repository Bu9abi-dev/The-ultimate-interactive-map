"""Slice data/map.png into Leaflet tiles: data/tiles/{z}/{x}_{y}.jpg and data/tiles/meta.json.

Usage: python tools/make_tiles.py [data/map.png]
"""
import json
import math
import os
import sys

import cv2

TILE = 256


def make_tiles(map_path: str, out_dir: str):
    img = cv2.imread(map_path)
    if img is None:
        sys.exit(f"cannot read {map_path}")
    h, w = img.shape[:2]
    max_zoom = max(0, math.ceil(math.log2(max(w, h) / TILE)))
    for z in range(max_zoom, -1, -1):
        s = 2 ** (z - max_zoom)
        level = img if s == 1 else cv2.resize(img, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
        os.makedirs(f"{out_dir}/{z}", exist_ok=True)
        for ty in range(0, level.shape[0], TILE):
            for tx in range(0, level.shape[1], TILE):
                tile = level[ty:ty + TILE, tx:tx + TILE]
                tile = cv2.copyMakeBorder(tile, 0, TILE - tile.shape[0], 0, TILE - tile.shape[1], cv2.BORDER_CONSTANT, value=(35, 15, 15))
                cv2.imwrite(f"{out_dir}/{z}/{tx // TILE}_{ty // TILE}.jpg", tile, [cv2.IMWRITE_JPEG_QUALITY, 88])
    with open(f"{out_dir}/meta.json", "w") as f:
        json.dump({"width": w, "height": h, "maxZoom": max_zoom}, f)
    print(f"{w}x{h}, zoom 0..{max_zoom} -> {out_dir}")


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "data/map.png"
    make_tiles(src, os.path.join(os.path.dirname(src) or ".", "tiles"))
