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

    # paper-plane arrow pointing north: tip, right wing, back notch, left wing
    plane = np.array([[0, -12], [9, 9], [0, 3], [-9, 9]], float)
    for deg in (0, 90, 200, 315):
        a = np.radians(deg)
        rot = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
        mm = np.full((218, 218, 3), (60, 120, 90), np.uint8)
        cv2.fillPoly(mm, [(plane @ rot.T + 109).round().astype(np.int32)], (255, 210, 40))  # BGR cyan
        got = heading(mm)
        assert got is not None and abs((got - deg + 180) % 360 - 180) < 15, (deg, got)
