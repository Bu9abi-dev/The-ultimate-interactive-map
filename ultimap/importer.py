"""Download a map's art (Teyvat by default, see MAPS) and pins from the HoYoLAB interactive map into a data folder.

The app runs this itself on first launch; tools/import_hoyolab.py is the command-line way.
Writes map.png, markers.json, icons/, tiles/, floors.json + floors/ (underground layers); ensure_hd adds hd.json + hd-*/ after. Your claims live elsewhere and are never touched.
The data belongs to HoYoverse: it stays on your PC (data/ is gitignored), don't redistribute it.

Endpoints and tile layout were read from the HoYoLAB map page on 2026-12-21:
- map info:  {API}/v3/map/info        detail_v2 = {total_size, padding, origin, map_version, original_map_size}
- labels:    {API}/v2/map/label/tree  top-level categories (13 Chests, 4 Special Items/oculi, 1 Waypoints, ...)
- pins:      {API}/v3/map/point/list  only accepts top-level label ids; x_pos/y_pos are relative to `origin`
- floors:    {API}/v2/map/point_group   list of groups, each with floors [{id, floor_name, overlay{url,l_x,l_y,r_x,r_y}, point_ids}]
- tiles:     {TILES}/{map_id}/{map_version}/{x}_{y}_{level}.webp, 256 px, level P0 = total_size, N1 = half of it, N2 = a quarter...
             down to -min_zoom. map.png is stitched from N1 (closest to the minimap's scale); ensure_hd gets them all for display.
"""
import http.client
import json
import time
import os
import re
import shutil
import ssl
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from .log import get as _logger
from .markers import category
from .tiles import make_tiles, read_image, top_zoom, write_image

log = _logger("importer")

API = "https://sg-public-api-static.hoyolab.com/common/map_user/ys_obc"
TILES = "https://act-webstatic.hoyoverse.com/map_manage/map"
# HoYoLAB map ids (from /v1/map/list) -> our names. Each has its own art, labels and pins under the same endpoints.
MAPS = {2: "Teyvat", 7: "Enkanomiya", 9: "The Chasm: Underground Mines", 34: "Sea of Bygone Eras",
        36: "Ancient Sacred Mountain", 37: "Temple of Space", 40: "Frost Moon"}
TILE, LEVEL = 256, 1  # N1 tiles: what map.png, pins and tracking use
SCALE = 0.5 ** LEVEL
EMPTY = (35, 15, 15)
# Under its own name, not a browser's. The API and the image hosts answer it the same (tried 2026-12-29; not tried:
# upload-static.hoyoverse.com, 31 item icons). A refused picture is only skipped (get() below), and the page then
# loads it itself.
HEADERS = {"User-Agent": "Catlas"}


# The points you marked as found, one list per map. Only a browser signed in to HoYoLAB gets it; the app never asks for it itself.
FOUND_URL = API + "/v1/map/point/mark_map_point_list?app_sn=ys_obc&lang=en-us&map_id={}"


def found_points(text: str) -> tuple[list[str], str]:
    """(claims, "") from the page at FOUND_URL, copied or saved as text, or ([], message key) saying what's wrong.
    Also takes ultimap-hoyolab.json, which the bookmark of earlier versions made."""
    m = re.search(r"[\[{].*[\]}]", text, re.S)  # a browser may copy a label of its own along
    try:
        got = json.loads(m[0]) if m else None
        if isinstance(got, dict):
            if got["retcode"] in (-2004, -100):
                return [], "hoyo.signIn"
            got = [f"hoyolab-{int(p['point_id'])}" for p in got["data"]["list"]]
        if isinstance(got, list) and all(isinstance(i, str) and re.fullmatch(r"hoyolab-\d+", i) for i in got):
            return got, "" if got else "hoyo.empty"
    except (ValueError, KeyError, TypeError):
        pass
    return [], "hoyo.useCopy" if "retcode" in text else "hoyo.notList"  # Firefox's Ctrl+A copies only an outline


KINDS = json.loads((Path(__file__).resolve().parent / "web" / "kinds.json").read_text(encoding="utf-8"))  # English name of a pin's kind -> label ids


def finished_kinds(text: str, markers: list[dict]) -> tuple[list[str], list[str], set[str]] | None:
    """The marker list of genshin-impact-map.appsample.com, copied as text: each kind with "found / all of them". It doesn't
    say which ones, so only a finished kind can be taken over. (finished, "begun 3/9", ids of the finished ones' pins on this
    map), or None when the text isn't that list. A kind with a clearly different number of pins here is another map's."""
    by = {}
    for m in markers:
        by.setdefault(int(m["icon"][6:-4]) if m.get("icon") else 0, []).append(m["id"])
    done, begun, ids, known = [], [], set(), False
    for name, got, all_ in re.findall(r"^[ \t]*([^\n/]*[^\W\d][^\n/]*?)\s+(\d+)\s*/\s*(\d+)", text.replace(",", ""), re.M):
        pins = {i for label in KINDS.get(name.casefold(), ()) for i in by.get(label, ())}
        if not pins or abs(len(pins) - int(all_)) > max(2, len(pins) // 20):
            continue
        known = True
        if int(got) >= int(all_):
            done.append(name)
            ids |= pins
        elif int(got):
            begun.append(f"{name} {got}/{all_}")
    return (done, begun, ids) if known else None


def get(url: str) -> bytes | None:
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        if e.code in (403, 404) and not url.startswith(API):  # tiles outside the land mass don't exist
            return None
        raise
    if data.lstrip()[:1] == b"<":  # HoYoLAB never sends a web page here: a provider's or a hotel's network answered in its place
        raise ConnectionError("a web page came back instead of the map: this network blocks or filters HoYoLAB")
    return data


def get_retry(url: str) -> bytes | None:
    """get() for what the map can't do without. It takes over 1,600 connections, and one that some network cuts mustn't end it all."""
    for wait in (1, 2, 4, None):
        try:
            return get(url)
        except (OSError, http.client.HTTPException) as e:
            if wait is None or error_kind(e) != "offline":
                raise
            log.info("trying again in %s s: %s: %s", wait, url.split("?")[0], e)
            time.sleep(wait)


def save_tile(url: str, path: str):
    """Download an art tile, unless an earlier try did. Empty file: no such tile (open sea), don't ask again."""
    if os.path.exists(path):
        return
    data = get_retry(url)
    with open(path + ".tmp", "wb") as f:
        f.write(data or b"")
    os.replace(path + ".tmp", path)


def error_kind(e: BaseException) -> str:
    """Why a download failed, for the error screen. "offline": HoYoLAB unreachable or down, try later.
    "disk": couldn't save on this PC. "changed": HoYoLAB's data isn't what this version reads."""
    if isinstance(e, urllib.error.HTTPError):
        return "offline" if e.code >= 500 or e.code in (403, 429, 451) else "changed"  # 403, 451: refused, as by a network that filters
    if isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError, ssl.SSLError, http.client.HTTPException)):
        return "offline"
    if isinstance(e, OSError):
        return "disk"
    return "changed"  # KeyError, TypeError, a non-zero retcode...: the API moved


def api(path: str, **params) -> dict:
    q = "&".join(f"{k}={v}" for k, v in params.items())
    body = json.loads(get_retry(f"{API}{path}?{q}"))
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


def decode(data: bytes) -> np.ndarray | None:
    """A downloaded picture as OpenCV has it, or None. The Android app has its own (droid.picture): its OpenCV reads no WebP."""
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


def tile_grid(info: dict) -> list[tuple[int, int]]:
    x0, y0, w, h = content_box(info)
    return [(tx, ty) for ty in range(y0 // TILE, (y0 + h - 1) // TILE + 1)
            for tx in range(x0 // TILE, (x0 + w - 1) // TILE + 1)]


GIVE_UP = 48  # tiles in a row that fail, each after get_retry's four tries: three for every thread


def fetch_all(todo: list, fetch, progress=lambda done, total: None):
    """fetch(item) for each. Those that a bad connection cuts off get another turn at the end, as long as some still
    arrive: a network that drops one in ten must not stop the download halfway."""
    total, bad, row = len(todo), [], [0]

    def one(item):
        if row[0] >= GIVE_UP:  # the connection is gone: no use waiting for the rest
            return item
        try:
            fetch(item)
        except (OSError, http.client.HTTPException) as e:
            if error_kind(e) != "offline":
                raise
            row[0] += 1
            bad.append(e)
            return item
        row[0] = 0

    while todo:
        left = []
        with ThreadPoolExecutor(16) as pool:
            for i, item in enumerate(pool.map(one, todo), 1):
                if item is not None:
                    left.append(item)
                progress(total - len(todo) + i - len(left), total)
        if row[0] >= GIVE_UP or len(left) == len(todo):
            raise bad[-1]
        if left:
            log.info("%d of %d tiles didn't arrive, trying those again", len(left), total)
        todo = left


def stitch(info: dict, fetch, progress=lambda done, total: None) -> np.ndarray:
    x0, y0, w, h = content_box(info)
    out = np.full((h, w, 3), EMPTY, np.uint8)
    coords = tile_grid(info)
    unread = []

    def one(c):
        data = fetch(*c)
        img = decode(data) if data else None
        if data and img is None:
            unread.append(c)
        return c, img

    with ThreadPoolExecutor(16) as pool:
        for i, ((tx, ty), img) in enumerate(pool.map(one, coords), 1):
            if img is not None:
                ax, ay = tx * TILE - x0, ty * TILE - y0  # tile position on the cropped canvas
                sx, sy = max(0, -ax), max(0, -ay)
                ex, ey = min(img.shape[1], w - ax), min(img.shape[0], h - ay)
                out[ay + sy:ay + ey, ax + sx:ax + ex] = img[sy:ey, sx:ex]
            progress(i, len(coords))
    if len(unread) > len(coords) // 20:  # else a map with nothing on it is saved, and tracking never finds you on that
        raise RuntimeError(f"{len(unread)} of {len(coords)} map art tiles could not be read")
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


SMALL = "?x-oss-process=image/resize,w_128"  # HoYoLAB's image host scales for us: a third of the download, still sharp on a pin


def download_icons(out: str, icons: dict, label_ids) -> int:
    """Saves icons/<id>.png for each label id; returns how many were written."""
    os.makedirs(os.path.join(out, "icons"), exist_ok=True)
    urls_path = os.path.join(out, "icons", "urls.json")
    try:
        with open(urls_path, encoding="utf-8") as f:
            urls = json.load(f)
    except (OSError, ValueError):
        urls = {}
    urls.update({str(lid): icons[lid] for lid in label_ids if icons.get(lid)})
    _write_json(urls_path, urls)  # the app's page loads these directly if a download below fails

    def one(lid):
        try:
            data = icons.get(lid) and (get(icons[lid] + SMALL) or get(icons[lid]))
        except OSError as e:  # an icon is nice-to-have: fall back to a letter badge
            log.warning("icon %s skipped: %s", lid, e)
            return 0
        if data:
            with open(os.path.join(out, "icons", f"{lid}.png"), "wb") as f:
                f.write(data)
        return bool(data)

    with ThreadPoolExecutor(8) as pool:
        return sum(pool.map(one, label_ids))


def ensure_icons(out: str, lang: str = "en-us", map_id: int = 2) -> int:
    """Fetch icons an earlier import couldn't get (e.g. act.hoyoverse.com refused it). Returns count fetched."""
    with open(os.path.join(out, "markers.json"), encoding="utf-8") as f:
        wanted = {m["icon"] for m in json.load(f) if m.get("icon")}
    missing = {int(p[6:-4]) for p in wanted if not os.path.exists(os.path.join(out, p))}
    if not missing:
        return 0
    _, icons = label_tree(dict(map_id=map_id, app_sn="ys_obc", lang=lang))
    return download_icons(out, icons, missing)


UNDERGROUND_NOTE = "underground / other floor"  # pins tagged before floor names were imported


def floor_index(q: dict, info: dict) -> tuple[list[dict], dict[int, int]]:
    """Underground / other-floor layers: [{id, name, short, x0, y0, x1, y1, img, url}], {point id: floor id}.
    x0..y1 is the overlay image's box in map px (None when HoYoLAB gives no overlay)."""
    floors, by_point = {}, {}
    for g in api("/v2/map/point_group", **q)["list"]:
        for f in g.get("floors") or []:
            for pid in f.get("point_ids") or []:
                by_point.setdefault(int(pid), f["id"])
            if f["id"] in floors:  # a few floors are listed under two groups
                continue
            raw = (f.get("floor_name") or "").strip()
            short = (f.get("floor_name_short") or "").strip()
            if not short:  # "Abandoned Station_B1" -> B1
                hit = re.search(r"[_:\s]([BL]\d+)$", raw)
                short = hit.group(1) if hit else ""
            o = f.get("overlay") or {}
            box = (*to_map_px(info, o["l_x"], o["l_y"]), *to_map_px(info, o["r_x"], o["r_y"])) \
                if all(o.get(k) is not None for k in ("l_x", "l_y", "r_x", "r_y")) else (None,) * 4
            floors[f["id"]] = {"id": f["id"], "name": raw.replace("_", " · ") or short or "Underground", "short": short,
                               **{k: v if v is None else round(v, 1) for k, v in zip(("x0", "y0", "x1", "y1"), box)},
                               "img": f"floors/{f['id']}.png", "url": o.get("url") or ""}
    return list(floors.values()), by_point


def tag_floors(markers: list[dict], floors: list[dict], by_point: dict[int, int]) -> int:
    """Adds floor, floorId, floorShort to markers on an underground / other floor. Returns how many changed."""
    by_id, n = {f["id"]: f for f in floors}, 0
    for m in markers:
        pid = m["id"].removeprefix("hoyolab-")
        f = pid.isdigit() and by_id.get(by_point.get(int(pid)))
        if f and m.get("floorId") != f["id"]:
            m.update(floor=f["name"], floorId=f["id"], floorShort=f["short"])
            if m.get("note") == UNDERGROUND_NOTE:  # the floor name says it better
                del m["note"]
            n += 1
    return n


def download_floors(out: str, floors: list[dict]) -> int:
    """Saves floors/<id>.png overlay images not on disk yet; returns how many were written."""
    os.makedirs(os.path.join(out, "floors"), exist_ok=True)
    todo = [f for f in floors if f.get("url") and not os.path.exists(os.path.join(out, f["img"]))]

    def one(f):
        try:
            data = get(f["url"])
        except OSError as e:  # nice-to-have: the floor's outline and name still show
            log.warning("floor %s image skipped: %s", f["id"], e)
            return 0
        if data:
            with open(os.path.join(out, f["img"]), "wb") as fh:
                fh.write(data)
        return bool(data)

    with ThreadPoolExecutor(8) as pool:
        return sum(pool.map(one, todo))


def ensure_hd(out: str, lang: str = "en-us", map_id: int = 2, started=lambda: None) -> dict | None:
    """The map art as HoYoLAB serves it, up to full size (twice map.png), for display only: pins and tracking keep
    map.png's pixels. Saved as hd-<map version>/<zoom>/<x>_<y>.webp, resuming where it stopped, then described in hd.json:
    {dir, x0, y0 (our map's corner on HoYoLAB's grid, in map px), minZoom, maxZoom}. started() is called if there is
    anything to download. None when the art changed size since map.png was made ("Update map" brings both in line)."""
    path = os.path.join(out, "hd.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    meta_path = os.path.join(out, "tiles", "meta.json")
    made = os.path.getmtime(meta_path)
    with open(meta_path, encoding="utf-8") as f:
        meta = json.load(f)
    info = api("/v3/map/info", map_id=map_id, app_sn="ys_obc", lang=lang)["info"]["detail_v2"]
    x0, y0, w, h = content_box(info)
    if (w, h) != (meta["width"], meta["height"]):
        log.info("full-size art skipped: map is %sx%s now, ours is %sx%s", w, h, meta["width"], meta["height"])
        return None
    top, name = meta["maxZoom"] + LEVEL, f"hd-{info['map_version']}"
    todo = []
    for lv in range(1 - info["min_zoom"]):
        d, s = os.path.join(out, name, str(top - lv)), 2 ** (LEVEL - lv)  # s: this level's px per map px
        os.makedirs(d, exist_ok=True)
        have = set(os.listdir(d))
        todo += [(f"{x}_{y}_{f'N{lv}' if lv else 'P0'}", os.path.join(d, f"{x}_{y}.webp"))
                 for y in range(int(y0 * s) // TILE, int((y0 + h) * s - 1) // TILE + 1)
                 for x in range(int(x0 * s) // TILE, int((x0 + w) * s - 1) // TILE + 1) if f"{x}_{y}.webp" not in have]

    def one(t):
        save_tile(f"{TILES}/{map_id}/{info['map_version']}/{t[0]}.webp", t[1])

    if todo:
        started()
        with ThreadPoolExecutor(16) as pool:
            for _ in pool.map(one, todo):
                pass
    if os.path.getmtime(meta_path) != made:  # "Update map" ran meanwhile: start over on the new art
        return ensure_hd(out, lang, map_id, started)
    hd = {"dir": name, "x0": x0, "y0": y0, "minZoom": top + info["min_zoom"], "maxZoom": top}
    _write_json(path, hd)
    for old in os.listdir(out):
        if old.startswith("hd-") and old != name:
            shutil.rmtree(os.path.join(out, old), ignore_errors=True)
    return hd


def _write_json(path: str, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def ensure_floors(out: str, lang: str = "en-us", map_id: int = 2) -> int:
    """Underground layers for an install imported before they existed: tags markers.json, writes floors.json,
    and fetches overlay images still missing (e.g. the host refused them last time). Returns count of changes."""
    path = os.path.join(out, "floors.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            floors = json.load(f)
        return download_floors(out, floors)
    q = dict(map_id=map_id, app_sn="ys_obc", lang=lang)
    floors, by_point = floor_index(q, api("/v3/map/info", **q)["info"]["detail_v2"])
    with open(os.path.join(out, "markers.json"), encoding="utf-8") as f:
        markers = json.load(f)
    tagged = tag_floors(markers, floors, by_point)
    if tagged:
        _write_json(os.path.join(out, "markers.json"), markers)
    _write_json(path, floors)
    return tagged + download_floors(out, floors)


PHOTO_LANGS = ("zh-tw", "ja-jp", "zh-cn", "fr-fr")  # these have the photo for the 4% of pins without one in English


def point_info(point_id: int, lang: str = "en-us", map_id: int = 2) -> dict:
    """Where-exactly hint and photo for one pin: {"content": str, "img": url or ""}. Players write them per language:
    the hint falls back to English, the photo to any language."""
    content = img = ""
    for lg in dict.fromkeys((lang, "en-us", *PHOTO_LANGS)):
        readable = lg in (lang, "en-us")
        if img and (content or not readable):
            break
        info = api("/v1/map/point/info", map_id=map_id, app_sn="ys_obc", lang=lg, point_id=int(point_id)).get("info") or {}
        img = img or info.get("img") or ""
        if readable:
            content = content or (info.get("content") or "").strip()
    return {"content": content, "img": img}


PUZZLES = "186"  # HoYoLAB's "Puzzle Chest" group: shrines, seelies, monuments, puzzles
CHESTS = "13"


def point_marker(info: dict, names: dict, p: dict, group: str) -> dict:
    x, y = to_map_px(info, p["x_pos"], p["y_pos"])
    m = {"id": f"hoyolab-{p['id']}", "type": names.get(p["label_id"], str(p["label_id"])),
         "icon": f"icons/{p['label_id']}.png", "x": round(x, 1), "y": round(y, 1)}
    if group == PUZZLES:
        m["cat"] = "puzzles"  # e.g. "Sealed Chest" is a puzzle here, not a plain chest
    elif group == CHESTS:
        m["cat"] = "chests"  # by group, not name: in other languages the name has no "chest" (de: "Truhe")
    return m


def ensure_puzzles(out: str, lang: str = "en-us", map_id: int = 2) -> int:
    """Older imports had no puzzles: add them to markers.json. Returns how many were added."""
    path = os.path.join(out, "markers.json")
    with open(path, encoding="utf-8") as f:
        markers = json.load(f)
    if any(m.get("cat") == "puzzles" for m in markers):
        return 0
    q = dict(map_id=map_id, app_sn="ys_obc", lang=lang)
    info = api("/v3/map/info", **q)["info"]["detail_v2"]
    names, _ = label_tree(q)
    have = {m["id"] for m in markers}
    new = [m for m in (point_marker(info, names, p, PUZZLES)
                       for p in api("/v3/map/point/list", **q, label_ids=PUZZLES)["point_list"]) if m["id"] not in have]
    if not new:
        return 0
    _write_json(path, markers + new)
    stale = os.path.join(out, "floors.json")
    if os.path.exists(stale):
        os.remove(stale)  # so ensure_floors re-tags, now including the puzzles (images already on disk stay)
    return len(new)


# HoYoLAB's "Difficulty of Obtaining", rated by players: value ids of chests, special items (oculi) and puzzles
DIFFICULTY = {65: 1, 66: 2, 67: 3, 68: 1, 69: 2, 70: 3, 71: 1, 72: 2, 73: 3}  # 1 low, 2 mid, 3 high


def difficulty(p: dict) -> int:
    """1 to 3, or 0 when nobody rated this pin (most from before game version 4.0)."""
    return next((DIFFICULTY[v] for v in (p.get("ext_attrs_map") or {}).values() if v in DIFFICULTY), 0)


def ensure_regions(out: str, lang: str = "en-us", map_id: int = 2) -> int:
    """Tag markers with their nation ("area"), in-game region (HoYoLAB map anchor), so a whole region can be marked
    100% explored, their patch order ("ord"), and difficulty ("diff"). Writes regions.json. Returns markers tagged (0 if done before)."""
    path = os.path.join(out, "markers.json")
    with open(path, encoding="utf-8") as f:
        markers = json.load(f)
    if os.path.exists(os.path.join(out, "regions.json")) and all("ord" in m and "diff" in m for m in markers):
        return 0
    q = dict(map_id=map_id, app_sn="ys_obc", lang=lang)
    info = api("/v3/map/info", **q)["info"]["detail_v2"]
    areas = {a["id"]: a["name"] for a in api("/v1/map/get_area_pageLabel", **q)["list"]}
    regions = []
    for a in api("/v1/map/map_anchor/list", **q)["list"]:
        (x0, y0), (x1, y1) = to_map_px(info, a["l_x"], a["l_y"]), to_map_px(info, a["r_x"], a["r_y"])
        regions.append({"name": a["name"].replace("\xa0", " "), "area": areas.get(a.get("area_id"), ""),
                        "id": int(a["id"]), "area_id": a.get("area_id"),
                        "x0": min(x0, x1), "y0": min(y0, y1), "x1": max(x0, x1), "y1": max(y0, y1)})
    points = {f"hoyolab-{p['id']}": p for p in api("/v3/map/point/list", **q, label_ids="13,4,186")["point_list"]}  # top-level groups only
    for m in markers:
        p = points.get(m["id"], {})
        m["area"], m["diff"] = areas.get(p.get("area_id"), ""), difficulty(p)
        r = next((r for r in regions if r["x0"] <= m["x"] <= r["x1"] and r["y0"] <= m["y"] <= r["y1"]
                  and (not m["area"] or not r["area"] or r["area"] == m["area"])), None)
        m["area"] = m["area"] or (r and r["area"]) or MAPS.get(map_id, "")
        m["region"] = r["name"] if r else ""
        # HoYoLAB numbers nations and regions as they are released, so its ids are the patch order; no region = last
        area_id = p.get("area_id") if p.get("area_id") in areas else r["area_id"] if r and r["area"] else 999
        m["ord"] = area_id * 100_000 + (r["id"] if r else 99_999)
    _write_json(os.path.join(out, "regions.json"), regions)
    _write_json(path, markers)
    return len(markers)


def run_import(out: str, labels: str = "13,4,186", lang: str = "en-us", map_id: int = 2, progress=None):
    """progress(stage: str, fraction: float) for a UI; defaults to printing."""
    say = progress or (lambda stage, frac: print(f"[{frac:4.0%}] {stage}", flush=True))
    os.makedirs(out, exist_ok=True)
    q = dict(map_id=map_id, app_sn="ys_obc", lang=lang)

    say("Fetching map info from HoYoLAB", 0.01)
    info = api("/v3/map/info", **q)["info"]["detail_v2"]

    names, icons = label_tree(q)

    markers, on_floor = [], {}
    for lid in labels.split(","):
        say(f"Downloading pins: {names.get(int(lid), lid)}", 0.03)
        for p in api("/v3/map/point/list", **q, label_ids=lid.strip())["point_list"]:
            x, y = to_map_px(info, p["x_pos"], p["y_pos"])
            m = point_marker(info, names, p, lid.strip())
            if p.get("point_group"):
                m["note"] = UNDERGROUND_NOTE  # replaced by the floor's name below when HoYoLAB has it
                on_floor[p["id"]] = p["point_group"].get("floor_id")
            markers.append(m)

    say("Downloading underground layers", 0.04)
    floors = None
    try:
        floors, by_point = floor_index(q, info)
        tag_floors(markers, floors, {**by_point, **{k: v for k, v in on_floor.items() if v}})
        download_floors(out, floors)
    except Exception as e:  # optional: ensure_floors retries on the next launch
        log.warning("underground layers skipped: %s", e)
        if os.path.exists(os.path.join(out, "floors.json")):
            os.remove(os.path.join(out, "floors.json"))  # stale: would stop ensure_floors re-tagging

    say("Downloading icons", 0.05)
    download_icons(out, icons, {int(m["icon"][6:-4]) for m in markers})

    base = f"{TILES}/{map_id}/{info['map_version']}"
    # kept where ensure_hd wants them: after a lost connection "Try again" goes on from here, and nothing downloads twice
    kept = os.path.join(out, f"hd-{info['map_version']}", str(top_zoom(*content_box(info)[2:])))
    os.makedirs(kept, exist_ok=True)

    path = lambda tx, ty: os.path.join(kept, f"{tx}_{ty}.webp")
    fetch_all(tile_grid(info), lambda t: save_tile(f"{base}/{t[0]}_{t[1]}_N{LEVEL}.webp", path(*t)),
              lambda i, n: say(f"Downloading map art · tile {i} of {n}", 0.06 + 0.8 * i / n) if i % 20 == 0 or i == n else None)

    def tile(tx, ty):
        with open(path(tx, ty), "rb") as f:
            return f.read()

    say("Saving map", 0.87)
    img = stitch(info, tile)
    write_image(os.path.join(out, "map.png"), img)
    cache = os.path.join(out, "map_features.npz")
    if os.path.exists(cache):
        os.remove(cache)  # map changed: tracker rebuilds its feature index on next start
    if os.path.exists(os.path.join(out, "hd.json")):
        os.remove(os.path.join(out, "hd.json"))  # the art may be a new version: ensure_hd checks and fetches it
    say("Cutting map tiles", 0.9)
    make_tiles(os.path.join(out, "map.png"), os.path.join(out, "tiles"))
    if floors is not None:
        _write_json(os.path.join(out, "floors.json"), floors)
    # markers.json last: its presence (with tiles/meta.json) means the import finished
    with open(os.path.join(out, "markers.json"), "w", encoding="utf-8") as f:
        json.dump(markers, f, ensure_ascii=False)
    try:
        say("Sorting pins into regions", 0.98)
        ensure_regions(out, lang, map_id)
    except Exception as e:  # optional: retried on next launch
        log.warning("regions skipped: %s", e)
    say(f"Map ready: {len(markers):,} markers", 1.0)
    return len(markers)


def rename(out: str, lang: str, map_id: int = 2):
    """Puts the names in a downloaded map (kinds of pins, nations, regions, floors) into another of HoYoLAB's languages,
    so you don't have to download the whole map again after you pick one."""
    q = dict(map_id=map_id, app_sn="ys_obc", lang=lang)
    names, _ = label_tree(q)
    floors, _ = floor_index(q, api("/v3/map/info", **q)["info"]["detail_v2"])
    areas = {a["id"]: a["name"] for a in api("/v1/map/get_area_pageLabel", **q)["list"]}
    regions = {int(a["id"]): a["name"].replace("\xa0", " ") for a in api("/v1/map/map_anchor/list", **q)["list"]}
    by_id, path = {f["id"]: f for f in floors}, os.path.join(out, "markers.json")
    with open(path, encoding="utf-8") as f:
        markers = json.load(f)
    for m in markers:
        m["cat"] = category(m)  # older maps have no group for chests: it was in the English name
        m["type"] = names.get(int(m["icon"][6:-4])) or m["type"]
        if m.get("floorId") in by_id:
            m.update(floor=by_id[m["floorId"]]["name"], floorShort=by_id[m["floorId"]]["short"])
        if "ord" in m:  # holds their ids, see ensure_regions
            area, region = divmod(m["ord"], 100_000)
            m["area"], m["region"] = areas.get(area) or m["area"], regions.get(region, m["region"])
    _write_json(path, markers)
    if os.path.exists(os.path.join(out, "floors.json")):  # else ensure_floors writes it
        _write_json(os.path.join(out, "floors.json"), floors)


# Everything that isn't a chest, oculus or puzzle: shown on the map only if you ask, farmed on routes, never in markers.json / claims.
ROUTE_GROUPS = {10: "Specialties", 60: "Materials", 11: "Ores", 50: "Enemies", 173: "Wood", 232: "Fishing", 273: "Animals",
                1: "Waypoints", 426: "Landmarks", 51: "Experience"}  # top-level label id -> panel group
ROUTE_MAX_AGE = 7 * 24 * 3600  # re-download a cached list after a week
UNNAMED = {878: "Wavebinder"}  # labels HoYoLAB left without a name


def _cached(path: str, max_age: float = ROUTE_MAX_AGE):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if time.time() - data.get("time", 0) < max_age else None
    except (OSError, ValueError, AttributeError):
        return None


def route_items(out: str, map_id: int = 2, lang: str = "en-us") -> list[dict]:
    """Items you can farm on a route: [{id, name, group, parent, count, icon, url}] (children of ROUTE_GROUPS
    that have pins on this map). Cached per language in routes/items[.<lang>].json; route_icons() fetches their icons."""
    path = os.path.join(out, "routes", "items.json" if lang == "en-us" else f"items.{lang}.json")
    hit = _cached(path)
    if hit and hit.get("groups") == len(ROUTE_GROUPS):  # else saved by a version that knew fewer groups
        return hit["items"]
    q = dict(map_id=map_id, app_sn="ys_obc", lang=lang)
    items = []
    try:
        tree = api("/v2/map/label/tree", **q)["tree"]
    except Exception:
        old = _cached(path, float("inf"))  # offline: the list from over a week ago still lets you farm
        if not old or "items" not in old:
            raise
        return old["items"]
    for top in tree:
        if top["id"] not in ROUTE_GROUPS:
            continue
        for c in top.get("children") or []:
            if c.get("point_count"):
                items.append({"id": c["id"], "name": c["name"].replace("\xa0", " ").strip() or UNNAMED.get(c["id"], "?"), "group": ROUTE_GROUPS[top["id"]],
                              "parent": top["id"], "count": c["point_count"], "icon": f"icons/{c['id']}.png",
                              "url": c.get("icon") or ""})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _write_json(path, {"time": time.time(), "groups": len(ROUTE_GROUPS), "items": items})
    return items


def route_icons(out: str, items: list[dict]) -> int:
    """icons/<id>.png for route items not on disk yet, like pin icons (failures are fine: urls.json keeps the link)."""
    return download_icons(out, {i["id"]: i.get("url") for i in items},
                          [i["id"] for i in items if not os.path.exists(os.path.join(out, i["icon"]))])


def route_points(out: str, label_id: int, map_id: int = 2, lang: str = "en-us") -> list[dict]:
    """Spots of one route item in map px: [{x, y, ug, floor, group}] (ug: on an underground / other floor, floor: which one).
    The pin list only answers top-level label ids, so the whole group is fetched and cached in
    routes/<group>.json, then filtered here."""
    item = next((i for i in route_items(out, map_id, lang) if i["id"] == int(label_id)), None)
    if not item:
        raise KeyError(f"no route item {label_id}")
    return _spots(out, item["parent"], {int(label_id)}, map_id, lang)


WAYPOINTS = {2, 3, 154}  # label ids in group 1 you can teleport to: Statue of The Seven, Teleport Waypoint, Domain


def waypoints(out: str, map_id: int = 2, lang: str = "en-us") -> list[dict]:
    """Where you can teleport, in map px: [{x, y, ug}]."""
    return _spots(out, 1, WAYPOINTS, map_id, lang)


STANDS_ON = {54591: 61}  # passage -> floor, where three caves are drawn on top of each other: players' note on HoYoLAB says which
MOUTHS, PASSAGES = {410, 521}, {488, 489, 490}  # label ids in group 426: cave and underwater cave; ways up, down or both between floors


def doors(out: str, map_id: int = 2, lang: str = "en-us") -> list[dict]:
    """Ways into the underground floors, in map px: [{x, y, floor (it leads to), group (of floors), out (to the surface), point (HoYoLAB's id)}].
    A cave with no mouth is entered from inside another one, which HoYoLAB doesn't say. Its passages also get on (the floor
    they stand on, 0: unknown) and apart (the floor behind is drawn somewhere else on the map, like those behind the mirrors)."""
    ways = [{**d, "out": out_} for out_, ids in ((True, MOUTHS), (False, PASSAGES)) for d in _spots(out, 426, ids, map_id, lang) if d["floor"]]
    try:
        with open(os.path.join(out, "floors.json"), encoding="utf-8") as f:
            floors = {f["id"]: f for f in json.load(f) if f.get("x0") is not None}
    except (OSError, ValueError):
        floors = {}
    open_ = {d["group"] for d in ways if d["out"]}
    for d in ways:
        if d["group"] not in open_:
            own, f = {w["floor"] for w in ways if w["group"] == d["group"]}, floors.get(d["floor"])
            d["on"] = STANDS_ON.get(d.get("point")) or _floor_at(out, [f for f in floors.values() if f["id"] not in own], d["x"], d["y"])
            d["apart"] = bool(d["on"] and f and max(f["x0"] - d["x"], d["x"] - f["x1"], f["y0"] - d["y"], d["y"] - f["y1"]) > 100)
    return ways


def _floor_at(out: str, floors: list[dict], x: float, y: float) -> int:
    """The first of these floors whose drawing covers this place, 0 if none."""
    for f in floors:
        if f["x0"] <= x < f["x1"] and f["y0"] <= y < f["y1"]:
            path = os.path.join(out, f["img"])
            art = read_image(path, cv2.IMREAD_UNCHANGED) if os.path.exists(path) else None
            if art is not None and art.ndim == 3 and art.shape[2] == 4:
                u, v = int((x - f["x0"]) / (f["x1"] - f["x0"]) * art.shape[1]), int((y - f["y0"]) / (f["y1"] - f["y0"]) * art.shape[0])
                if art[max(0, v - 3):v + 4, max(0, u - 3):u + 4, 3].mean() > 127:
                    return f["id"]
    return 0


def _spots(out: str, group: int, label_ids: set[int], map_id: int, lang: str) -> list[dict]:
    path = os.path.join(out, "routes", f"{group}.json")
    hit = _cached(path)
    if not hit or "spots" not in hit:  # "points" in files from before floors were kept
        hit = None
    if not hit or any(len(s) == 5 for s in hit["spots"]):  # 5: from before the underground ones kept their point id
        try:
            q = dict(map_id=map_id, app_sn="ys_obc", lang=lang)
            info = api("/v3/map/info", **q)["info"]["detail_v2"]
            pts = [[p["label_id"], *(round(v, 1) for v in to_map_px(info, p["x_pos"], p["y_pos"])),
                    *([g.get("floor_id") or 0, g.get("group_id") or 0, p.get("id") or 0] if (g := p.get("point_group")) else [])]
                   for p in api("/v3/map/point/list", **q, label_ids=group)["point_list"]]
            hit = {"time": time.time(), "spots": pts}
            os.makedirs(os.path.dirname(path), exist_ok=True)
            _write_json(path, hit)
        except Exception:
            hit = hit or _cached(path, float("inf"))  # offline: a list from over a week ago still leads you there
            if not hit or "spots" not in hit:  # an older file only lacks the photos
                raise
    return [{"x": x, "y": y, "ug": bool(g), "floor": g[0] if g else 0, "group": g[1] if g else 0, **({"point": g[2]} if len(g) > 2 else {})}
            for lid, x, y, *g in hit["spots"] if lid in label_ids]


def spots_of(out: str, label_ids: list[int], map_id: int = 2, lang: str = "en-us") -> list[dict]:
    """Spots of several route items together: [{x, y, ug, item}]."""
    return [{**p, "item": i} for i in label_ids for p in route_points(out, i, map_id, lang)]
