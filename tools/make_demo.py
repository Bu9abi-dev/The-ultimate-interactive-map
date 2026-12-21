"""Generate a fake map, markers and a fake gameplay video so the app runs without the game.

Usage: python tools/make_demo.py   (writes data/map.png, data/markers.json, data/demo.mp4, data/tiles/)
"""
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.make_tiles import make_tiles  # noqa: E402

MINIMAP_RECT = (59, 15, 218, 218)  # same as ultimap.tracker.crop_minimap default


def fake_map(w=3000, h=2400, seed=1):
    rng = np.random.default_rng(seed)
    img = np.full((h, w, 3), 90, np.uint8)
    for _ in range(4000):  # random "terrain" blobs, roads and rocks
        c = tuple(int(v) for v in rng.integers(0, 255, 3))
        p = (int(rng.integers(0, w)), int(rng.integers(0, h)))
        if rng.random() < 0.5:
            cv2.circle(img, p, int(rng.integers(3, 40)), c, -1)
        else:
            q = (p[0] + int(rng.integers(-80, 80)), p[1] + int(rng.integers(-80, 80)))
            cv2.line(img, p, q, c, int(rng.integers(1, 6)))
    return cv2.GaussianBlur(img, (3, 3), 0)


def fake_minimap(m, x, y, scale, size=218):
    """What the game would show: map around (x,y), shrunk by `scale`, plus the player arrow."""
    r = int(size * scale / 2)
    crop = m[y - r:y + r, x - r:x + r]
    mm = cv2.resize(crop, (size, size), interpolation=cv2.INTER_AREA)
    c = size // 2
    cv2.fillPoly(mm, [np.array([(c, c - 12), (c - 8, c + 8), (c + 8, c + 8)])], (255, 255, 255))
    return mm



def main(out="data"):
    os.makedirs(out, exist_ok=True)
    m = fake_map()
    cv2.imwrite(f"{out}/map.png", m)
    rng = np.random.default_rng(7)
    types = ["Common Chest", "Exquisite Chest", "Precious Chest", "Anemoculus", "Shrine"]
    markers = [{"id": f"demo-{i}", "type": types[i % len(types)], "x": float(x), "y": float(y)}
               for i, (x, y) in enumerate(rng.integers(300, 2100, (120, 2)))]
    # a few chests right on the demo walking path so exploration mode fires
    markers += [{"id": f"path-{i}", "type": "Common Chest", "x": 600.0 + i * 200, "y": 900.0} for i in range(5)]
    with open(f"{out}/markers.json", "w") as f:
        json.dump(markers, f, indent=1)
    make_tiles(f"{out}/map.png", f"{out}/tiles")

    vw = cv2.VideoWriter(f"{out}/demo.mp4", cv2.VideoWriter_fourcc(*"mp4v"), 10, (1920, 1080))
    x0, y0, w, h = MINIMAP_RECT
    for x in range(500, 1500, 6):  # walk east along y=900
        frame = np.full((1080, 1920, 3), 40, np.uint8)
        cv2.putText(frame, "DEMO GAMEPLAY", (700, 540), cv2.FONT_HERSHEY_SIMPLEX, 2, (200, 200, 200), 3)
        frame[y0:y0 + h, x0:x0 + w] = fake_minimap(m, x, 900, 1.3, w)
        vw.write(frame)
    vw.release()
    print(f"demo data written to {out}/")


if __name__ == "__main__":
    main()
