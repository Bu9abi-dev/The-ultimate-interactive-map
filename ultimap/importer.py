"""Download a map's art (Teyvat by default, see MAPS) and pins from the HoYoLAB interactive map into a data folder.

The app runs this itself on first launch; tools/import_hoyolab.py is the command-line way.
Writes map.png, markers.json, icons/, tiles/. Your claims live elsewhere and are never touched.
The data belongs to HoYoverse: it stays on your PC (data/ is gitignored), don't redistribute it.

Endpoints and tile layout were read from the HoYoLAB map page on 2026-12-21:
- map info:  {API}/v3/map/info        detail_v2 = {total_size, padding, origin, map_version, original_map_size}
- labels:    {API}/v2/map/label/tree  top-level categories (13 Chests, 4 Special Items/oculi, 1 Waypoints, ...)
- pins:      {API}/v3/map/point/list  only accepts top-level label ids; x_pos/y_pos are relative to `origin`
- tiles:     {TILES}/{map_id}/{map_version}/{x}_{y}_N{level}.webp, 256 px, N1 = half of total_size (finest level)
"""
import json
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from .tiles import make_tiles

API = "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc"
TILES = "https://act-webstatic.hoyoverse.com/map_manage/map"
# HoYoLAB map ids (from /v1/map/list) -> our names. Each has its own art, labels and pins under the same endpoints.
MAPS = {2: "Teyvat", 7: "Enkanomiya", 9: "The Chasm: Underground Mines", 34: "Sea of Bygone Eras",
        36: "Ancient Sacred Mountain", 37: "Temple of Space", 40: "Frost Moon"}
TILE, LEVEL = 256, 1  # N1 tiles: finest level served
SCALE = 0.5 ** LEVEL
EMPTY = (35, 15, 15)
# act.hoyoverse.com (some icons) refuses bare clients: look like the map page in a browser
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/131.0.0.0 Safari/537.36",
           "Referer": "https://act.hoyolab.com/", "Origin": "https://act.hoyolab.com"}


def get(url: str) -> bytes | None:
    req = urllib.request.Request(url, headers=HEADERS)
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
        raise RuntimeError(f"HoYoLAB API error on {path}: {body.get('message')}")
    return body["data"]


def content_box(info: dict) -> tuple[int, int, int, int]:
    """Map content rectangle in level-N1 pixels: (x0, y0, w, h)."""
    (px, py), (w, h) = info["padding"], info["original_map_size"]
    return int(px * SCALE), int(py * SCALE), int(np.ceil(w * SCALE)), int(np.ceil(h * SCALE))


def to_map_px(info: dict, x_pos: float, y_pos: float) -> tuple[float, float]:
    """HoYoLAB pin coords -> pixel on our cropped map.png."""
    x0, y0, _, _ = content_box(info)
    return (x_pos + info["origin"][0]) * SCALE - x0, (y_pos + info["origin"][1]) * SCALE - y0


def stitch(info: dict, fetch, progress=lambda done, total: None) -> np.ndarray:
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
            progress(i, len(coords))
    return out


def label_tree(q: dict) -> tuple[dict, dict]:
    """{label_id: name}, {label_id: icon url} for every label, nested ones included."""
    names, icons = {}, {}
    def walk(nodes):
        for n in nodes:
            names[n["id"]] = n["name"]
            icons[n["id"]] = n.get("icon")
            walk(n.get("children") or [])
    walk(api("/v2/map/label/tree", **q)["tree"])
    return names, icons


def download_icons(out: str, icons: dict, label_ids) -> int:
    """Saves icons/<id>.png for each label id; returns how many were written."""
    os.makedirs(os.path.join(out, "icons"), exist_ok=True)
    n = 0
    for lid in label_ids:
        try:
            data = icons.get(lid) and get(icons[lid])
        except OSError as e:  # an icon is nice-to-have: fall back to a letter badge
            print(f"  icon {lid} skipped: {e}")
            continue
        if data:
            with open(os.path.join(out, "icons", f"{lid}.png"), "wb") as f:
                f.write(data)
            n += 1
    return n


def ensure_icons(out: str, lang: str = "en-us", map_id: int = 2) -> int:
    """Fetch icons an earlier import couldn't get (e.g. act.hoyoverse.com refused it). Returns count fetched."""
    with open(os.path.join(out, "markers.json"), encoding="utf-8") as f:
        wanted = {m["icon"] for m in json.load(f) if m.get("icon")}
    missing = {int(p[6:-4]) for p in wanted if not os.path.exists(os.path.join(out, p))}
    if not missing:
        return 0
    _, icons = label_tree(dict(map_id=map_id, app_sn="ys_obc", lang=lang))
    return download_icons(out, icons, missing)


def point_info(point_id: int, lang: str = "en-us", map_id: int = 2) -> dict:
    """Where-exactly hint and photo for one pin: {"content": str, "img": url or ""}."""
    info = api("/v1/map/point/info", map_id=map_id, app_sn="ys_obc", lang=lang, point_id=int(point_id)).get("info") or {}
    return {"content": (info.get("content") or "").strip(), "img": info.get("img") or ""}


def run_import(out: str, labels: str = "13,4", lang: str = "en-us", map_id: int = 2, progress=None):
    """progress(stage: str, fraction: float) for a UI; defaults to printing."""
    say = progress or (lambda stage, frac: print(f"[{frac:4.0%}] {stage}", flush=True))
    os.makedirs(out, exist_ok=True)
    q = dict(map_id=map_id, app_sn="ys_obc", lang=lang)

    say("Fetching map info from HoYoLAB", 0.01)
    info = api("/v3/map/info", **q)["info"]["detail_v2"]

    names, icons = label_tree(q)

    markers = []
    for lid in labels.split(","):
        say(f"Downloading pins: {names.get(int(lid), lid)}", 0.03)
        for p in api("/v3/map/point/list", **q, label_ids=lid.strip())["point_list"]:
            x, y = to_map_px(info, p["x_pos"], p["y_pos"])
            m = {"id": f"hoyolab-{p['id']}", "type": names.get(p["label_id"], str(p["label_id"])),
                 "icon": f"icons/{p['label_id']}.png", "x": round(x, 1), "y": round(y, 1)}
            if p.get("point_group"):
                m["note"] = "underground / other floor"
            markers.append(m)

    say("Downloading icons", 0.05)
    download_icons(out, icons, {int(m["icon"][6:-4]) for m in markers})

    base = f"{TILES}/{map_id}/{info['map_version']}"
    img = stitch(info, lambda tx, ty: get(f"{base}/{tx}_{ty}_N{LEVEL}.webp"),
                 lambda i, n: say(f"Downloading map art · tile {i} of {n}", 0.06 + 0.8 * i / n) if i % 20 == 0 or i == n else None)
    say("Saving map", 0.87)
    cv2.imwrite(os.path.join(out, "map.png"), img)
    cache = os.path.join(out, "map_features.npz")
    if os.path.exists(cache):
        os.remove(cache)  # map changed: tracker rebuilds its feature index on next start
    say("Cutting map tiles", 0.9)
    make_tiles(os.path.join(out, "map.png"), os.path.join(out, "tiles"))
    # markers.json last: its presence (with tiles/meta.json) means the import finished
    with open(os.path.join(out, "markers.json"), "w", encoding="utf-8") as f:
        json.dump(markers, f, ensure_ascii=False)
    say(f"Map ready: {len(markers):,} markers", 1.0)
    return len(markers)
