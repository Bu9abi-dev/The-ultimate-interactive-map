import re
from pathlib import Path

import cv2
import numpy as np
import pytest

from tools.make_demo import fake_map, fake_minimap
from ultimap import tiles
from ultimap.tracker import MinimapTracker, crop_minimap


def test_global_then_local_tracking():
    m = fake_map()
    t = MinimapTracker(m)
    scale = 1.3
    path = [(800, 700), (815, 705), (830, 712), (845, 720)]
    for i, (x, y) in enumerate(path):
        fix = t.locate(fake_minimap(m, x, y, scale))
        assert fix is not None, f"lost at step {i}"
        assert fix.is_global == (i == 0)
        assert abs(fix.x - x) < 3 and abs(fix.y - y) < 3, (fix, x, y)
        assert abs(fix.scale - scale) < 0.05


def test_teleport_falls_back_to_global():
    m = fake_map()
    t = MinimapTracker(m)
    t.locate(fake_minimap(m, 800, 700, 1.3))
    fix = t.locate(fake_minimap(m, 2200, 1700, 1.3))
    assert fix and fix.is_global and abs(fix.x - 2200) < 3 and abs(fix.y - 1700) < 3


def test_feature_cache_roundtrip(tmp_path, monkeypatch):
    m = fake_map(1200, 1000)
    p = str(tmp_path / "f.npz")
    a = MinimapTracker(m, cache_path=p)
    b = MinimapTracker(lambda: pytest.fail("the map isn't needed any more"), cache_path=p, shape=m.shape[:2])
    assert np.array_equal(a._desc, b._desc) and np.array_equal(a._blocks, b._blocks)
    mm = fake_minimap(m, 500, 500, 1.3)
    assert a.locate(mm) == b.locate(mm)

    big = lambda: [f for f in tmp_path.iterdir() if f.name != "f.npz"]
    want = a._desc[a._at].copy()
    del a, b  # Windows doesn't let go of the file before
    big()[0].write_bytes(b"cut short")
    c = MinimapTracker(m, cache_path=p)
    assert np.array_equal(c._desc[c._at], want) and len(big()) == 1  # made again, nothing left behind
    del c

    # the index of an older version, one file: the same features saved the new way, without looking for them again
    np.savez_compressed(p, xy=MinimapTracker(m)._kp_xy, desc=want, shape=np.array(m.shape[:2]), seamless=1)
    monkeypatch.setattr(cv2, "SIFT_create", lambda: None)
    for _ in range(2):
        d = MinimapTracker(m, cache_path=p)
        assert np.array_equal(d._desc[d._at], want) and d.locate(mm)


def test_crop_minimap_scales_with_height():
    frame = np.zeros((1440, 2560, 3), np.uint8)
    assert crop_minimap(frame).shape[:2] == (291, 291)


def test_heading_reads_player_arrow():
    import cv2
    import numpy as np
    from ultimap.tracker import heading

    # the game's arrow pointing north: tip, right wing, tail plug, left wing
    plane = np.array([[0, -13], [11, 7], [4, 6], [2, 9], [-2, 9], [-4, 6], [-11, 7]], float)
    for size in (218, 291):  # 1080p, 1440p
        blank = np.full((size, size, 3), (170, 150, 60), np.uint8)  # teal water
        assert heading(blank) is None
        for deg in range(0, 360, 7):
            a = np.radians(deg)
            rot = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
            pts = (plane @ rot.T + (2, -1)) * size / 218 + size / 2  # not exactly centred, like in the game
            mm = blank.copy()
            cv2.circle(mm, (int(size * 0.44), int(size * 0.55)), size // 40, (230, 190, 40), -1)  # a cyan icon beside it
            cv2.fillPoly(mm, [(pts * 16).round().astype(np.int32)], (255, 250, 20), cv2.LINE_AA, 4)
            got = heading(mm)
            assert got is not None and abs((got - deg + 180) % 360 - 180) < 5, (size, deg, got)


def test_underground_floor_is_found_and_told_apart(tmp_path):
    """The game draws the floor you're on over a dimmed surface, and nothing but the surface when you're above it."""
    tmp_path /= "المكتب"  # a Windows user name OpenCV can't open files under by itself
    tmp_path.mkdir()
    m, cave = fake_map(1600, 1400), fake_map(500, 400, seed=5)
    alpha = np.zeros((400, 500), np.uint8)
    cv2.ellipse(alpha, (250, 200), (230, 180), 0, 0, 360, 255, -1)
    tiles.write_image(str(tmp_path / "3.png"), cv2.resize(np.dstack([cave, alpha]), None, fx=2, fy=2))  # HoYoLAB's images are twice the map's size
    floors = [{"id": 3, "x0": 600, "y0": 500, "x1": 1100, "y1": 900, "path": str(tmp_path / "3.png")}]
    t = MinimapTracker(m, str(tmp_path / "map_features.npz"), floors=floors)
    game = cv2.convertScaleAbs(m, alpha=0.23, beta=16)
    game[500:900, 600:1100][alpha > 0] = cave[alpha > 0]
    for img, floor in ((game, 3), (m, 0)):
        t.reset()
        for i, (x, y) in enumerate([(850, 700), (853, 702), (700, 640)]):
            fix = t.locate(fake_minimap(img, x, y, 0.83))
            assert fix and abs(fix.x - x) < 3 and abs(fix.y - y) < 3 and fix.floor == floor, (floor, i, fix)
    seen = [t.locate(fake_minimap(game, 700 + i, 640, 0.83)).floor for i in range(6)]
    assert seen == [0, 0, 0, 3, 3, 3]  # a floor that shows for a moment only is the game fading a menu out
    t.reset()  # and on the surface the game fading to black is not a cave: the map went dark and back each time
    fade = [1, .7, .4, .2, .1, .1, .1, .2, .4, .7, 1, 1]
    assert {t.locate((fake_minimap(m, 700 + i, 640, 0.83) * b).astype(np.uint8)).floor for i, b in enumerate(fade)} == {0}
    assert MinimapTracker(m, str(tmp_path / "map_features.npz")).locate(fake_minimap(game, 850, 700, 0.83)) is None  # what it was like without
    again = MinimapTracker(lambda: m, str(tmp_path / "map_features.npz"), m.shape[:2], floors=floors)  # from the cache
    assert again.locate(fake_minimap(game, 850, 700, 0.83)).floor == 3


def test_search_finds_you_in_a_city_and_under_pins():
    """A city's minimap is drawn 3x closer, and pins hide much of it. What isn't on the map is never found."""
    from ultimap.tracker import _ARROW

    def minimap(m, x, y, zoom, pins):
        mm, rng = fake_minimap(m, x, y, 0.835 / zoom), np.random.default_rng(3)
        for a, r in zip(rng.uniform(0, 2 * np.pi, pins), rng.uniform(30, 95, pins)):
            at = int(109 + r * np.cos(a)), int(109 + r * np.sin(a))
            cv2.circle(mm, at, 10, (255, 255, 255), -1)
            cv2.circle(mm, at, 8, (60, 50, 50), -1)
        return cv2.fillPoly(mm, [(_ARROW + 109).round().astype(np.int32)], (255, 250, 20))

    fine = lambda seed: cv2.resize(fake_map(seed=seed), None, fx=0.4, fy=0.4, interpolation=cv2.INTER_AREA)  # enough detail for a city
    m = fine(1)
    t = MinimapTracker(m)
    for zoom, x, y, pins in [(3, 400, 300, 0), (3, 900, 600, 15), (1, 600, 480, 25), (2, 300, 700, 15)]:
        t.reset()
        mm = minimap(m, x, y, zoom, pins)
        fix = next(filter(None, (t.search(mm) for _ in range(3))), None)  # one zoom per call
        assert fix and fix.is_global and abs(fix.x - x) < 3 and abs(fix.y - y) < 3 and abs(fix.scale * zoom - 0.835) < 0.01, (zoom, fix)
        t._rough = None  # the second look, which TeleportGuard asks for, is only at that spot
        assert t.search(mm)
        del t._rough
    t.reset()
    elsewhere, looked = minimap(fine(5), 400, 300, 3, 10), []
    rough = t._rough
    t._rough = lambda *a: looked.append(1) or rough(*a)
    assert not any(t.search(elsewhere) for _ in range(13))
    assert len(looked) == 4  # every zoom once, then after a pause


def test_index_lookup_finds_what_a_full_scan_finds():
    m = fake_map(1500, 1100)
    t = MinimapTracker(m)
    gray = np.pad(t._gray(m), 100)
    for x, y, w, h in [(0, 0, 1500, 1100), (-60, -40, 200, 90), (500, 500, 30, 700), (1400, 1000, 190, 190), (1500, 0, 50, 50)]:  # past the edges it's black
        assert np.array_equal(t._piece(x, y, w, h), gray[y + 100:y + h + 100, x + 100:x + w + 100])
    for x0, y0, x1, y1 in [(0, 0, 300, 300), (250, 250, 262, 900), (700, 400, 1500, 1100), (-50, -50, 5000, 5000), (1400, 1000, 1401, 1001)]:
        scan = np.flatnonzero(((t._kp_xy >= (x0, y0)) & (t._kp_xy < (x1, y1))).all(axis=1))
        assert sorted(t._near(x0, y0, x1, y1)) == sorted(scan)


def test_sources_give_the_minimap_only(tmp_path):
    from ultimap.capture import FileSource

    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[15:233, 59:277] = 200  # the minimap's place at 1080p
    cv2.imwrite(str(tmp_path / "shot.png"), frame)
    src = FileSource(str(tmp_path / "shot.png"))
    mm = src.read()
    assert mm.shape == (218, 218, 3) and mm.min() == 200
    assert src.size == (1920, 1080) and src.full().shape == frame.shape


def test_no_image_goes_through_opencvs_own_file_functions():
    """On Windows they fail without a word under a user name like المكتب: tiles.read_image and write_image don't."""
    for f in Path(tiles.__file__).parent.glob("*.py"):
        assert not re.search(r"cv2\.im(read|write)\(", f.read_text(encoding="utf-8")), f.name
    with pytest.raises(OSError):
        tiles.write_image("no such folder/map.png", np.zeros((9, 9, 3), np.uint8))


def test_standing_still_is_not_matched_again():
    from ultimap.app import TrackWorker
    from ultimap.capture import Source

    m = fake_map()
    mm = fake_minimap(m, 800, 700, 1.3)

    class Still(Source):  # the same picture 11 times, then the game closes
        closed, size, left = False, (1920, 1080), 11

        def corner(self):
            return np.zeros((360, 460, 3), np.uint8)

        def read(self):
            self.left -= 1
            self.closed = self.left == 0
            return mm

        def stop(self):
            pass

    t, fixes, matched = MinimapTracker(m), [], []
    locate = t.locate
    t.locate = lambda crop, **kw: matched.append(1) or locate(crop, **kw)
    w = TrackWorker(Still(), t)
    w.fix.connect(lambda *a: fixes.append(a))
    w.run()
    assert len(matched) == 2  # a first fix has to repeat (TeleportGuard); the rest is the same picture
    assert len(fixes) == 3 and fixes[0] == fixes[-1]  # still reported twice a second, for auto-collect


def test_follows_the_controller_layout_and_back():
    """There the game draws the minimap smaller and somewhere else, which put you in a wrong place."""
    from ultimap.app import TrackWorker
    from ultimap.capture import Source
    from ultimap.tracker import MINIMAP_RECT_1080P, _ARROW, find_minimap

    m = fake_map()

    def corner(x, y, size, at, n=True):
        mm = fake_minimap(m, x, y, 1.3)
        cv2.fillPoly(mm, [(_ARROW + 109).round().astype(np.int32)], (255, 250, 20), cv2.LINE_AA)
        if n:
            cv2.polylines(mm, [np.array([(104, 29), (104, 17), (114, 29), (114, 17)])], False, (255, 255, 255), 2, cv2.LINE_AA)
        img = np.full((360, 460, 3), 60, np.uint8)
        img[at[1]:at[1] + size, at[0]:at[0] + size] = cv2.resize(mm, (size, size), interpolation=cv2.INTER_AREA)
        return img

    class Game(Source):
        closed, size, now = False, (1920, 1080), None

        def corner(self):
            return self.now

    assert find_minimap(corner(800, 700, 180, (90, 40), n=False)) is None
    game = Game()
    w = TrackWorker(game, MinimapTracker(m))
    x = 800
    for size, at in ((218, (59, 15)), (180, (90, 40)), (218, (59, 15))):
        for i in range(12):
            x += 3
            game.now = corner(x, 700, size, at)
            w.follow_layout(game.read())
            state, fix = w.step(game.read())
        assert state == "fix" and abs(fix.x - x) < 4 and abs(fix.y - 700) < 4, (size, fix, x)
        assert np.abs(np.subtract(game.rect, (*at, size, size))).max() < 8, game.rect
    assert game.rect == MINIMAP_RECT_1080P
