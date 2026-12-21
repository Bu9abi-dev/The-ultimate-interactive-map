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
        if url == "u9":
            raise OSError("refused")  # one host down: skipped, the rest still land
        return b"png:" + url.encode()

    monkeypatch.setattr(importer, "get", fake_get)
    assert importer.ensure_icons(str(tmp_path)) == 1
    assert (tmp_path / "icons" / "4.png").read_bytes() == b"png:u4"
    assert (tmp_path / "icons" / "17.png").read_bytes() == b"have"
    assert not (tmp_path / "icons" / "9.png").exists()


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
