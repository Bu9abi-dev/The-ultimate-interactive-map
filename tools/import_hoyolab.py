"""Download the Teyvat map art and pins from the HoYoLAB interactive map into data/.

Usage: python tools/import_hoyolab.py [--labels 13,4] [--lang en-us]

Writes data/map.png, data/markers.json, data/tiles/. Your data/claimed.json is left alone.
The data belongs to HoYoverse: it stays on your PC (data/ is gitignored), don't redistribute it.

Endpoints and tile layout were read from the HoYoLAB map page on 2026-12-21:
- map info:  {API}/v3/map/info        detail_v2 = {total_size, padding, origin, map_version, original_map_size}
- labels:    {API}/v2/map/label/tree  top-level categories (13 Chests, 4 Special Items/oculi, 1 Waypoints, ...)
- pins:      {API}/v3/map/point/list  only accepts top-level label ids; x_pos/y_pos are relative to `origin`
- tiles:     {TILES}/{map_id}/{map_version}/{x}_{y}_N{level}.webp, 256 px, N1 = half of total_size (finest level)
"""
import argparse
import json
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.make_tiles import make_tiles  # noqa: E402

API = "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc"
TILES = "https://act-webstatic.hoyoverse.com/map_manage/map"
TILE, LEVEL = 256, 1  # N1 tiles: finest level served
SCALE = 0.5 ** LEVEL
EMPTY = (35, 15, 15)


def get(url: str) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):  # tiles outside the land mass don't exist
            return None
        raise


def api(path: str, **params) -> dict:
    q = "&".join(f"{k}={v}" for k, v in params.items())
    body = json.loads(get(f"{API}{path}?{q}"))
    if body.get("retcode") != 0:
        sys.exit(f"HoYoLAB API error on {path}: {body.get('message')}")
    return body["data"]


def content_box(info: dict) -> tuple[int, int, int, int]:
    """Map content rectangle in level-N1 pixels: (x0, y0, w, h)."""
    (px, py), (w, h) = info["padding"], info["original_map_size"]
    return int(px * SCALE), int(py * SCALE), int(np.ceil(w * SCALE)), int(np.ceil(h * SCALE))


def to_map_px(info: dict, x_pos: float, y_pos: float) -> tuple[float, float]:
    """HoYoLAB pin coords -> pixel on our cropped map.png."""
    x0, y0, _, _ = content_box(info)
    return (x_pos + info["origin"][0]) * SCALE - x0, (y_pos + info["origin"][1]) * SCALE - y0


def stitch(info: dict, fetch) -> np.ndarray:
    x0, y0, w, h = content_box(info)
    out = np.full((h, w, 3), EMPTY, np.uint8)
    coords = [(tx, ty) for ty in range(y0 // TILE, (y0 + h - 1) // TILE + 1)
              for tx in range(x0 // TILE, (x0 + w - 1) // TILE + 1)]

    def one(c):
        data = fetch(*c)
        return c, None if data is None else cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)

    with ThreadPoolExecutor(16) as pool:
        for i, ((tx, ty), img) in enumerate(pool.map(one, coords), 1):
            if img is not None:
                ax, ay = tx * TILE - x0, ty * TILE - y0  # tile position on the cropped canvas
                sx, sy = max(0, -ax), max(0, -ay)
                ex, ey = min(img.shape[1], w - ax), min(img.shape[0], h - ay)
                out[ay + sy:ay + ey, ax + sx:ax + ex] = img[sy:ey, sx:ex]
            if i % 200 == 0 or i == len(coords):
                print(f"  tiles {i}/{len(coords)}", flush=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--map-id", type=int, default=2, help="2 = Teyvat surface")
    ap.add_argument("--labels", default="13,4", help="top-level label ids: 13 Chests, 4 Special Items (oculi...), 1 Waypoints")
    ap.add_argument("--lang", default="en-us")
    ap.add_argument("--out", default="data")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    info = api("/v3/map/info", map_id=a.map_id, app_sn="ys_obc", lang=a.lang)["info"]["detail_v2"]
    print(f"map version {info['map_version']}, content {content_box(info)[2:]} px at N{LEVEL}")

    names, icons = {}, {}
    def walk(nodes):
        for n in nodes:
            names[n["id"]] = n["name"]
            icons[n["id"]] = n.get("icon")
            walk(n.get("children") or [])
    walk(api("/v2/map/label/tree", map_id=a.map_id, app_sn="ys_obc", lang=a.lang)["tree"])

    markers = []
    for lid in a.labels.split(","):
        pts = api("/v3/map/point/list", map_id=a.map_id, app_sn="ys_obc", lang=a.lang, label_ids=lid.strip())["point_list"]
        print(f"label {lid} ({names.get(int(lid), '?')}): {len(pts)} pins")
        for p in pts:
            x, y = to_map_px(info, p["x_pos"], p["y_pos"])
            m = {"id": f"hoyolab-{p['id']}", "type": names.get(p["label_id"], str(p["label_id"])),
                 "icon": f"icons/{p['label_id']}.png", "x": round(x, 1), "y": round(y, 1)}
            if p.get("point_group"):
                m["note"] = "underground / other floor"
            markers.append(m)
    with open(os.path.join(a.out, "markers.json"), "w", encoding="utf-8") as f:
        json.dump(markers, f, ensure_ascii=False)

    os.makedirs(os.path.join(a.out, "icons"), exist_ok=True)
    for lid in {int(m["icon"][6:-4]) for m in markers}:
        try:
            data = icons.get(lid) and get(icons[lid])
        except OSError as e:  # an icon is nice-to-have: fall back to a letter badge
            print(f"  icon {lid} skipped: {e}")
            continue
        if data:
            with open(os.path.join(a.out, "icons", f"{lid}.png"), "wb") as f:
                f.write(data)

    print("downloading map tiles…")
    base = f"{TILES}/{a.map_id}/{info['map_version']}"
    img = stitch(info, lambda tx, ty: get(f"{base}/{tx}_{ty}_N{LEVEL}.webp"))
    cv2.imwrite(os.path.join(a.out, "map.png"), img)
    cache = os.path.join(a.out, "map_features.npz")
    if os.path.exists(cache):
        os.remove(cache)  # map changed: tracker rebuilds its feature index on next start
    make_tiles(os.path.join(a.out, "map.png"), os.path.join(a.out, "tiles"))
    print(f"done: {len(markers)} markers, map {img.shape[1]}x{img.shape[0]}")


if __name__ == "__main__":
    main()
