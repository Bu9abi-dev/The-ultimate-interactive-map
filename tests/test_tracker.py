import cv2
import numpy as np

from tools.make_demo import fake_map, fake_minimap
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


def test_feature_cache_roundtrip(tmp_path):
    m = fake_map(1200, 1000)
    p = str(tmp_path / "f.npz")
    a = MinimapTracker(m, cache_path=p)
    b = MinimapTracker(m, cache_path=p)
    assert np.array_equal(a._desc, b._desc)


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
    m, cave = fake_map(1600, 1400), fake_map(500, 400, seed=5)
    alpha = np.zeros((400, 500), np.uint8)
    cv2.ellipse(alpha, (250, 200), (230, 180), 0, 0, 360, 255, -1)
    cv2.imwrite(str(tmp_path / "3.png"), cv2.resize(np.dstack([cave, alpha]), None, fx=2, fy=2))  # HoYoLAB's images are twice the map's size
    floors = [{"id": 3, "x0": 600, "y0": 500, "x1": 1100, "y1": 900, "path": str(tmp_path / "3.png")}]
    t = MinimapTracker(m, str(tmp_path / "map_features.npz"), floors=floors)
    game = cv2.convertScaleAbs(m, alpha=0.23, beta=16)
    game[500:900, 600:1100][alpha > 0] = cave[alpha > 0]
    for img, floor in ((game, 3), (m, 0)):
        t.reset()
        for i, (x, y) in enumerate([(850, 700), (853, 702), (700, 640)]):
            fix = t.locate(fake_minimap(img, x, y, 0.83))
            assert fix and abs(fix.x - x) < 3 and abs(fix.y - y) < 3 and fix.floor == floor, (floor, i, fix)
    assert MinimapTracker(m, str(tmp_path / "map_features.npz")).locate(fake_minimap(game, 850, 700, 0.83)) is None  # what it was like without
    assert len(MinimapTracker(m, str(tmp_path / "map_features.npz"), floors=floors)._desc) == len(t._desc)  # from the cache
