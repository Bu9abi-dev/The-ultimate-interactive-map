import cv2
import numpy as np

from ultimap.importer import content_box, stitch, to_map_px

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


def test_point_info_parses_hint_and_photo(monkeypatch):
    import json
    from ultimap import importer
    seen = []

    def fake_get(url):
        seen.append(url)
        img = "" if "point_id=2" in url else "https://act-upload.hoyoverse.com/x.png"
        return json.dumps({"retcode": 0, "data": {"info": {"content": " above the door\n", "img": img, "id": 1}}}).encode()

    monkeypatch.setattr(importer, "get", fake_get)
    assert importer.point_info(1) == {"content": "above the door", "img": "https://act-upload.hoyoverse.com/x.png"}
    assert importer.point_info("2") == {"content": "above the door", "img": ""}
    assert "/v1/map/point/info?" in seen[0] and "point_id=1" in seen[0] and "lang=en-us" in seen[0]


def test_point_info_takes_the_photo_from_any_language_but_the_hint_only_from_ones_you_read(monkeypatch):
    from ultimap import importer
    pages = {"de-de": {"content": "", "img": ""}, "en-us": {"content": "behind the door", "img": ""},
             "zh-tw": {"content": "\u9580\u5f8c", "img": ""}, "ja-jp": {"content": "", "img": "ja.png"}}
    asked = []

    def fake_api(path, lang, **_):
        asked.append(lang)
        return {"info": pages[lang]}

    monkeypatch.setattr(importer, "api", fake_api)
    assert importer.point_info(1, lang="de-de") == {"content": "behind the door", "img": "ja.png"}
    assert asked == ["de-de", "en-us", "zh-tw", "ja-jp"]  # stops at the first photo
    pages["en-us"] = {"content": "", "img": "en.png"}
    asked.clear()
    assert importer.point_info(1) == {"content": "", "img": "en.png"}
    assert asked == ["en-us"]  # the usual pin still costs one request


def test_ensure_icons_fetches_only_missing(monkeypatch, tmp_path):
    import json
    from ultimap import importer
    (tmp_path / "icons").mkdir()
    (tmp_path / "icons" / "17.png").write_bytes(b"have")
    (tmp_path / "markers.json").write_text(json.dumps([{"icon": "icons/17.png"}, {"icon": "icons/4.png"}, {"icon": "icons/9.png"}]))
    tree = {"tree": [{"id": 17, "name": "Chest", "icon": "u17", "children": [{"id": 4, "name": "Oculus", "icon": "u4"}]},
                     {"id": 9, "name": "Seal", "icon": "u9"}]}

    def fake_get(url):
        if "label/tree" in url:
            return json.dumps({"retcode": 0, "data": tree}).encode()
        if url.startswith("u9"):
            raise OSError("refused")  # one host down: skipped, the rest still land
        return b"png:" + url.encode()

    monkeypatch.setattr(importer, "get", fake_get)
    assert importer.ensure_icons(str(tmp_path)) == 1
    assert (tmp_path / "icons" / "4.png").read_bytes() == b"png:u4" + importer.SMALL.encode()  # the small version
    assert (tmp_path / "icons" / "17.png").read_bytes() == b"have"
    assert not (tmp_path / "icons" / "9.png").exists()


def test_item_list_from_a_version_with_fewer_groups_is_fetched_again(monkeypatch, tmp_path):
    from ultimap import importer
    tree = {"tree": [{"id": 50, "children": [{"id": 59, "name": "Slime", "icon": "u", "point_count": 3}]},
                     {"id": 273, "children": [{"id": 274, "name": "Pigeon", "icon": "u", "point_count": 1}, {"id": 275, "name": "Gone", "point_count": 0}]},
                     {"id": 13, "children": [{"id": 17, "name": "Chest", "icon": "u", "point_count": 9}]}]}  # a pin, not an item
    monkeypatch.setattr(importer, "api", lambda path, **q: tree)
    (tmp_path / "routes").mkdir()
    importer._write_json(str(tmp_path / "routes" / "items.json"), {"time": importer.time.time(), "items": []})
    assert [(i["id"], i["group"]) for i in importer.route_items(str(tmp_path))] == [(59, "Enemies"), (274, "Animals")]
    tree["tree"] = []
    assert len(importer.route_items(str(tmp_path))) == 2  # now from the cache


def test_route_lists_older_than_a_week_still_work_offline(monkeypatch, tmp_path):
    import pytest
    from ultimap import importer

    def offline(path, **q):
        raise OSError("no internet")
    monkeypatch.setattr(importer, "api", offline)
    (tmp_path / "routes").mkdir()
    old = importer.time.time() - importer.ROUTE_MAX_AGE - 60
    item = {"id": 3, "name": "Teleport Waypoint", "group": "Waypoints", "parent": 1, "count": 1}
    importer._write_json(str(tmp_path / "routes" / "items.json"), {"time": old, "groups": len(importer.ROUTE_GROUPS), "items": [item]})
    importer._write_json(str(tmp_path / "routes" / "1.json"), {"time": old, "spots": [[3, 10.0, 20.0]]})
    assert importer.route_items(str(tmp_path)) == [item]
    assert importer.waypoints(str(tmp_path)) == [{"x": 10.0, "y": 20.0, "ug": False, "floor": 0, "group": 0}]
    (tmp_path / "routes" / "1.json").unlink()
    with pytest.raises(OSError):  # nothing saved: still an error
        importer.waypoints(str(tmp_path))


def test_ensure_floors_tags_markers_and_writes_floors(monkeypatch, tmp_path):
    import json
    from ultimap import importer
    note = importer.UNDERGROUND_NOTE
    (tmp_path / "markers.json").write_text(json.dumps([
        {"id": "hoyolab-10", "type": "Chest", "x": 1, "y": 1, "note": note},
        {"id": "hoyolab-11", "type": "Chest", "x": 2, "y": 2},
        {"id": "custom-1", "type": "Chest", "x": 3, "y": 3}]))
    groups = {"list": [
        {"id": 1, "floors": [
            {"id": 372, "floor_name": "Abandoned Station_B1", "floor_name_short": "", "point_ids": [10],
             "overlay": {"url": "https://x/372.png", "l_x": 0, "l_y": 0, "r_x": 200, "r_y": 100}},
            {"id": 373, "floor_name": "Abandoned Station_B2", "floor_name_short": "B2", "point_ids": [],
             "overlay": {"url": "https://x/373.png", "l_x": 0, "l_y": 0, "r_x": 2, "r_y": 2}}]},
        {"id": 2, "floors": [{"id": 372, "floor_name": "dup", "point_ids": [], "overlay": {}}]}]}
    seen = []

    def fake_get(url):
        seen.append(url)
        if "point_group" in url:
            return json.dumps({"retcode": 0, "data": groups}).encode()
        if "map/info" in url:
            return json.dumps({"retcode": 0, "data": {"info": {"detail_v2": INFO}}}).encode()
        if url.endswith("373.png"):
            raise OSError("proxy refused")  # image host down: floor still listed, retried next time
        return b"png"

    monkeypatch.setattr(importer, "get", fake_get)
    assert importer.ensure_floors(str(tmp_path)) == 2  # 1 marker tagged + 1 image
    ms = json.loads((tmp_path / "markers.json").read_text(encoding="utf-8"))
    assert ms[0] == {"id": "hoyolab-10", "type": "Chest", "x": 1, "y": 1,
                     "floor": "Abandoned Station · B1", "floorId": 372, "floorShort": "B1"}
    assert "floor" not in ms[1] and "floor" not in ms[2]
    floors = json.loads((tmp_path / "floors.json").read_text(encoding="utf-8"))
    assert [f["id"] for f in floors] == [372, 373]
    x0, y0 = to_map_px(INFO, 0, 0)
    assert (floors[0]["x0"], floors[0]["y0"], floors[0]["x1"], floors[0]["y1"]) == (x0, y0, x0 + 100, y0 + 50)
    assert floors[0]["img"] == "floors/372.png" and floors[1]["short"] == "B2"
    assert (tmp_path / "floors" / "372.png").read_bytes() == b"png"
    assert not (tmp_path / "floors" / "373.png").exists()

    # next launch: floors.json exists, so only the missing image is tried again
    seen.clear()
    assert importer.ensure_floors(str(tmp_path)) == 0
    assert seen == ["https://x/373.png"]


def test_ensure_hd_downloads_every_level_once(monkeypatch, tmp_path):
    import json
    from ultimap import importer
    x0, y0, w, h = content_box(INFO)
    (tmp_path / "tiles").mkdir()
    (tmp_path / "tiles" / "meta.json").write_text(json.dumps({"width": w, "height": h, "maxZoom": 2}))
    (tmp_path / "hd-old").mkdir()
    seen, down = [], [True]

    def fake_get(url):
        seen.append(url)
        if "map/info" in url:
            return json.dumps({"retcode": 0, "data": {"info": {"detail_v2": {**INFO, "map_version": "v1", "min_zoom": -2}}}}).encode()
        if url.endswith("/5_3_P0.webp") and down[0]:
            raise OSError("connection lost")
        return None if url.endswith("/3_2_P0.webp") else b"tile"  # one tile of open sea doesn't exist

    monkeypatch.setattr(importer, "get", fake_get)
    monkeypatch.setattr(importer.time, "sleep", lambda s: None)
    try:
        importer.ensure_hd(str(tmp_path))
        raise AssertionError("should have failed")
    except OSError:
        assert not (tmp_path / "hd.json").exists()  # not finished: the app keeps the normal tiles

    down[0] = False
    seen.clear()
    hd = importer.ensure_hd(str(tmp_path))
    assert hd == {"dir": "hd-v1", "x0": x0, "y0": y0, "minZoom": 1, "maxZoom": 3}
    d = tmp_path / "hd-v1"
    # full size covers px 700..2700 x 300..1900 -> tiles 2..10 x 1..7; half size 1..5 x 0..3; quarter 0..2 x 0..1
    assert [len(list((d / z).glob("*.webp"))) for z in ("3", "2", "1")] == [9 * 7, 5 * 4, 3 * 2]
    assert not list(d.rglob("*.tmp")) and (d / "3" / "5_3.webp").read_bytes() == b"tile"
    assert not any("/2_1_P0" in u for u in seen)  # resumed, not started over
    assert not (tmp_path / "hd-old").exists()

    seen.clear()
    assert importer.ensure_hd(str(tmp_path)) == hd and not seen  # next launch: nothing to fetch

    (tmp_path / "hd.json").unlink()
    (tmp_path / "tiles" / "meta.json").write_text(json.dumps({"width": w - 1, "height": h, "maxZoom": 2}))
    assert importer.ensure_hd(str(tmp_path)) is None  # HoYoLAB's map grew since ours was made: pins would be off


def test_regions_and_difficulty_are_tagged_once(monkeypatch, tmp_path):
    import json
    from ultimap import importer
    calls = []

    def fake_api(path, **q):
        calls.append(path)
        if path == "/v3/map/info":
            return {"info": {"detail_v2": INFO}}
        if path == "/v3/map/point/list":
            return {"point_list": [{"id": 1, "area_id": 7, "ext_attrs_map": {"9": 70}}, {"id": 2, "area_id": 7}]}
        return {"list": [], "tree": [], "area_list": []}

    monkeypatch.setattr(importer, "api", fake_api)
    monkeypatch.setattr(importer, "MAPS", {2: "Teyvat"})
    f = tmp_path / "markers.json"
    f.write_text(json.dumps([{"id": f"hoyolab-{i}", "type": "Common Chest", "x": 1, "y": 1, "area": ""} for i in (1, 2)]))
    (tmp_path / "regions.json").write_text("[]")  # an install from before difficulty existed
    assert importer.ensure_regions(str(tmp_path)) == 2
    assert [m["diff"] for m in json.loads(f.read_text())] == [3, 0]
    assert importer.ensure_regions(str(tmp_path)) == 0


def test_regions_get_their_patch_order(monkeypatch, tmp_path):
    import json
    from ultimap import importer
    box = {"l_x": -10, "l_y": -10, "r_x": 10, "r_y": 10}
    replies = {"/v3/map/info": {"info": {"detail_v2": INFO}},
               "/v1/map/get_area_pageLabel": {"list": [{"id": 8, "name": "Fontaine"}, {"id": 1, "name": "Mondstadt"}]},
               "/v1/map/map_anchor/list": {"list": [{"id": "217", "name": "Court", "area_id": 8, **box},
                                                    {"id": "69", "name": "Dragonspine", "area_id": 1, **box}]},
               "/v3/map/point/list": {"point_list": [{"id": 1, "area_id": 8}, {"id": 2, "area_id": 8}, {"id": 3, "area_id": 1}]}}
    monkeypatch.setattr(importer, "api", lambda path, **q: replies[path])
    x, y = importer.to_map_px(INFO, 0, 0)
    f = tmp_path / "markers.json"  # tagged by a version before "ord"; pin 1 is outside every region
    f.write_text(json.dumps([{"id": f"hoyolab-{i}", "x": x + (9999 if i == 1 else 0), "y": y, "area": "", "diff": 0} for i in (1, 2, 3)]))
    (tmp_path / "regions.json").write_text("[]")
    assert importer.ensure_regions(str(tmp_path)) == 3
    ms = sorted(json.loads(f.read_text()), key=lambda m: m["ord"])
    assert [(m["area"], m["region"]) for m in ms] == [("Mondstadt", "Dragonspine"), ("Fontaine", "Court"), ("Fontaine", "")]


def test_another_language_renames_the_map_without_downloading_it_again(monkeypatch, tmp_path):
    import json
    from ultimap import importer
    data = {"/v2/map/label/tree": {"tree": [{"id": 13, "name": "Сокровища", "children": [{"id": 17, "name": "Обычный сундук"}, {"id": 9, "name": ""}]}]},
            "/v3/map/info": {"info": {"detail_v2": {}}},
            "/v2/map/point_group": {"list": [{"floors": [{"id": 5, "floor_name": "Пещера_B1", "point_ids": [1]}]}]},
            "/v1/map/get_area_pageLabel": {"list": [{"id": 1, "name": "Мондштадт"}]},
            "/v1/map/map_anchor/list": {"list": [{"id": "70", "name": "Долина\xa0Звездопадов"}]}}
    monkeypatch.setattr(importer, "api", lambda path, **q: q["lang"] == "ru-ru" and data[path])
    pin = {"id": "hoyolab-1", "type": "Common Chest", "icon": "icons/17.png", "x": 1, "y": 2, "cat": "chests"}
    where = {"area": "Mondstadt", "region": "Starfell Valley", "ord": 100070, "diff": 1}
    (tmp_path / "markers.json").write_text(json.dumps([{**pin, **where, "floor": "Cave · B1", "floorId": 5, "floorShort": "B1"},
                                                       {**pin, **where, "icon": "icons/9.png", "ord": 199999, "region": ""},
                                                       {k: v for k, v in pin.items() if k != "cat"}]))
    (tmp_path / "floors.json").write_text("[]")
    importer.rename(str(tmp_path), "ru-ru")
    a, b, c = json.loads((tmp_path / "markers.json").read_text(encoding="utf-8"))
    assert a == {**pin, **where, "type": "Обычный сундук", "area": "Мондштадт", "region": "Долина Звездопадов", "floor": "Пещера · B1", "floorId": 5, "floorShort": "B1"}
    assert (b["type"], b["area"], b["region"]) == ("Common Chest", "Мондштадт", "")  # a kind HoYoLAB left without a name keeps the old one
    assert c == {**pin, "type": "Обычный сундук"}  # from an old version: still a chest, and ensure_regions adds its region
    assert json.loads((tmp_path / "floors.json").read_text(encoding="utf-8"))[0]["name"] == "Пещера · B1"


def test_waypoints_are_what_you_can_teleport_to(monkeypatch, tmp_path):
    from ultimap import importer
    pts = [{"label_id": lid, "x_pos": 0, "y_pos": 0} for lid in (2, 3, 154, 99)]
    monkeypatch.setattr(importer, "api", lambda path, **q: {"info": {"detail_v2": INFO}} if "info" in path else {"point_list": pts})
    assert importer.waypoints(str(tmp_path)) == [{"x": 650, "y": 600, "ug": False, "floor": 0, "group": 0}] * 3


def test_doors_are_the_ways_underground(monkeypatch, tmp_path):
    from ultimap import importer
    pts = [{"label_id": lid, "x_pos": 0, "y_pos": 0, "point_group": g} for lid, g in
           ((410, {"group_id": 9, "floor_id": 1}), (490, {"group_id": 9, "floor_id": 2}), (158, None), (410, None))]
    monkeypatch.setattr(importer, "api", lambda path, **q: {"info": {"detail_v2": INFO}} if "info" in path else {"point_list": pts})
    (tmp_path / "routes").mkdir()
    (tmp_path / "routes" / "426.json").write_text('{"time": 9e9, "points": [[410, 1, 1, 1]]}')  # from before floors were kept: fetched again
    assert [(d["floor"], d["group"], d["out"]) for d in importer.doors(str(tmp_path))] == [(1, 9, True), (2, 9, False)]


def test_a_cave_without_a_mouth_is_entered_where_its_passage_stands(monkeypatch, tmp_path):
    import json
    import cv2
    from ultimap import importer
    x, y = importer.to_map_px(INFO, 0, 0)
    pts = [{"id": i, "label_id": lid, "x_pos": 0, "y_pos": 0, "point_group": {"group_id": g, "floor_id": f}} for i, lid, g, f in ((11, 410, 9, 1), (12, 490, 9, 2), (13, 490, 8, 3))]
    asked = []
    monkeypatch.setattr(importer, "api", lambda path, **q: asked.append(path) or {"info": {"detail_v2": INFO}} if "info" in path else {"point_list": pts})
    floor = lambda i, dy=0: {"id": i, "img": f"{i}.png", "x0": x - 50, "y0": y - 50 + dy, "x1": x + 50, "y1": y + 50 + dy}
    (tmp_path / "floors.json").write_text(json.dumps([floor(3, -400), floor(6), floor(7), {"id": 1, "x0": None}]))
    art = np.zeros((100, 100, 4), np.uint8)
    cv2.imwrite(str(tmp_path / "6.png"), art)  # nothing drawn here
    art[..., 3] = 255
    cv2.imwrite(str(tmp_path / "7.png"), art)
    (tmp_path / "routes").mkdir()
    old = {"time": 9e9, "spots": [[410, x, y, 1, 9]]}  # from before the point ids: fetched again
    (tmp_path / "routes" / "426.json").write_text(json.dumps(old))
    mouth, down, mirror = importer.doors(str(tmp_path))
    assert (mirror["on"], mirror["apart"], mirror["point"]) == (7, True, 13) and "on" not in mouth and "on" not in down
    n = len(asked)
    assert len(importer.doors(str(tmp_path))) == 3 and len(asked) == n  # saved
    (tmp_path / "routes" / "426.json").write_text(json.dumps(old))
    monkeypatch.setattr(importer, "api", lambda path, **q: 1 / 0)
    assert [d["floor"] for d in importer.doors(str(tmp_path))] == [1]  # offline: the old ones still do


def test_map_download_survives_lost_connections_and_resumes(monkeypatch, tmp_path):
    import json
    import urllib.error
    import pytest
    from ultimap import importer
    from ultimap.tiles import read_image
    tmp_path /= "المكتب"  # a Windows user name OpenCV can't open files under by itself
    x0, y0, w, h = content_box(INFO)
    cut = urllib.error.URLError(ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host"))
    art = cv2.imencode(".webp", np.full((256, 256, 3), 200, np.uint8))[1].tobytes()
    seen, dead = [], [True]

    def fake_get(url):
        seen.append(url)
        if ".webp" in url:
            if "/3_2_N1" in url and dead[0] or seen.count(url) == 1:  # every tile fails once, one of them always
                raise cut
            return None if "/1_1_N1" in url else art
        data = {"info": {"detail_v2": {**INFO, "map_version": "v1", "min_zoom": -2}}, "tree": [], "point_list": [], "list": []}
        return json.dumps({"retcode": 0, "data": data}).encode()

    monkeypatch.setattr(importer, "get", fake_get)
    monkeypatch.setattr(importer.time, "sleep", lambda s: None)
    with pytest.raises(urllib.error.URLError):
        importer.run_import(str(tmp_path), progress=lambda *a: None)
    assert not (tmp_path / "markers.json").exists()

    had = {f.stem for f in (tmp_path / "hd-v1" / "2").glob("*.webp")}
    assert had and "3_2" not in had
    dead[0] = False
    seen.clear()
    importer.run_import(str(tmp_path), progress=lambda *a: None)
    assert (tmp_path / "markers.json").exists() and not any(f"/{t}_N1" in u for t in had for u in seen)
    img = read_image(str(tmp_path / "map.png"))
    assert (tmp_path / "tiles" / "0" / "0_0.jpg").exists()
    assert img.shape == (h, w, 3) and (img[2 * 256 - y0 + 9, 3 * 256 - x0 + 9] > 190).all()
    assert (img[256 - y0 + 120, 5] == (35, 15, 15)).all()  # open sea

    seen.clear()
    importer.ensure_hd(str(tmp_path))  # wants every level, but not these again
    assert not any("_N1" in u for u in seen) and any("_P0" in u for u in seen)


def test_a_refusal_is_not_tried_again(monkeypatch):
    import urllib.error
    import pytest
    from ultimap import importer
    seen = []

    def fake_get(url):
        seen.append(url)
        raise urllib.error.HTTPError(url, 400, "Bad Request", {}, None)

    monkeypatch.setattr(importer, "get", fake_get)
    with pytest.raises(urllib.error.HTTPError):
        importer.get_retry("u")
    assert len(seen) == 1


def test_a_network_that_drops_some_tiles_still_gets_the_map(monkeypatch):
    import pytest
    from ultimap import importer
    left = {n: n % 7 for n in range(200)}  # how often each fails first

    def fetch(n):
        if left[n]:
            left[n] -= 1
            raise ConnectionResetError(10054, "cut")
    importer.fetch_all(list(range(200)), fetch)
    assert not any(left.values())

    asked = []
    with pytest.raises(ConnectionResetError):  # nothing gets through any more: it says so soon
        importer.fetch_all(list(range(2000)), lambda n: asked.append(n) or (_ for _ in ()).throw(ConnectionResetError()))
    assert len(asked) < 100


def test_a_page_in_place_of_the_map_means_the_network_is_in_the_way(monkeypatch):
    import io
    import urllib.error
    import pytest
    from ultimap import importer
    monkeypatch.setattr(importer.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"\n<html>This site is blocked</html>"))
    with pytest.raises(ConnectionError) as e:
        importer.get("https://x/1.webp")
    assert importer.error_kind(e.value) == "offline"  # not "HoYoLAB changed its map data"
    assert importer.error_kind(urllib.error.HTTPError("u", 403, "Forbidden", {}, None)) == "offline"


def test_finished_kinds_of_the_appsample_map():
    from ultimap.importer import finished_kinds
    pins = [{"id": f"{label}-{i}", "icon": f"icons/{label}.png"} for label, n in ((5, 66), (6, 131), (17, 40), (8, 10), (9, 10)) for i in range(n)]
    page = "Hide Found Markers\nFEATURED\n\nAnemoculus\n65\n/\n65\n\nGeoculus\n120\n/\n131\n\nDomain\n76\nCHEST\n\nCommon Chest\n1,485\n/\n1,485\n\nShrine of Depths\n20\n/\n20\n"
    done, begun, ids = finished_kinds(page, pins)
    assert done == ["Anemoculus", "Shrine of Depths"] and begun == ["Geoculus 120/131"]
    assert len(ids) == 86 and not any(i.startswith("17-") for i in ids)  # 1,485 chests: another map's list
    assert finished_kinds("Anemoculus is 65 / 65 percent", pins) is None and finished_kinds("", pins) is None
