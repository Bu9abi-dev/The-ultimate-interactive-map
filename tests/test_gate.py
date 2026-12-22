import cv2
import numpy as np

from tools.make_demo import fake_map, fake_minimap
from ultimap.gate import MinimapGate, TeleportGuard
from ultimap.tracker import MinimapTracker

MAP = fake_map()


def with_n(mm, angle=0.0):
    """Draw the minimap's white "N" over the crop, semi-transparent like the game; angle: rotated minimap."""
    h = mm.shape[0]
    a = np.radians(angle)
    cx, cy = h / 2 + np.sin(a) * h * 0.385, h / 2 - np.cos(a) * h * 0.385
    over = mm.copy()
    cv2.putText(over, "N", (int(cx - 9), int(cy + 9)), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (235, 235, 235), 2, cv2.LINE_AA)
    return cv2.addWeighted(over, 0.8, mm, 0.2, 0)


def walk(n=12, angle=lambda i: 0.0):
    return [with_n(fake_minimap(MAP, 700 + 37 * i, 600 + 23 * i, 1.3), angle(i)) for i in range(n)]


def menu(seed):
    """Something that isn't the minimap: inventory-like flat panels with text, or a piece of the big map."""
    rng = np.random.default_rng(seed)
    if seed % 2:
        img = np.full((218, 218, 3), rng.integers(20, 200, 3), np.uint8)
        for k in range(6):
            cv2.putText(img, "Inventory"[: 3 + k], (5, 30 + 30 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (230, 230, 230), 1)
        return img
    x, y = rng.integers(0, 2600), rng.integers(0, 2100)
    return cv2.resize(MAP[y:y + 300, x:x + 300], (218, 218))


def test_gate_learns_the_n_and_spots_menus():
    g = MinimapGate()
    frames = walk()
    assert g.visible(frames[0]) is None  # not sure yet: never blocks before it has learned
    for f in frames[:8]:
        g.learn(f)
    assert g.armed
    for f in frames[8:]:  # new terrain under the same N
        assert g.visible(f) is True
    hidden = [g.visible(menu(s)) for s in range(10)]
    assert hidden[0] is True  # one odd frame (an icon over the N) isn't enough to pause
    assert all(v is False for v in hidden[1:])
    assert g.visible(frames[9]) is True  # back to the game: resumes at once


def test_gate_never_learns_the_big_map():
    g = MinimapGate()
    for _ in range(12):  # the game's map standing still over the minimap: every frame is alike, and it can be tracked too
        g.learn(menu(0))
    assert not g.armed


def test_gate_stays_off_when_the_minimap_rotates():
    g = MinimapGate()
    for f in walk(14, angle=lambda i: 50.0 * i):
        g.learn(f)
    assert not g.armed and g.visible(menu(1)) is None


def test_guard_takes_local_fixes_and_nearby_global_ones():
    t = TeleportGuard()
    assert t.accept(100, 100, False, 1.0)
    assert t.accept(130, 110, True, 1.0)  # re-found within 60 px


def test_guard_needs_a_far_global_fix_to_repeat():
    t = TeleportGuard()
    t.accept(100, 100, False, 1.0)
    assert not t.accept(2000, 1500, True, 1.0)  # one chance match: ignored
    assert not t.accept(600, 900, True, 1.0)  # somewhere else again: counting restarts
    assert t.accept(620, 880, True, 1.0)  # same spot twice in a row: a real teleport
    assert t.last == (620, 880)


def test_guard_first_fix_also_needs_confirmation_and_checks_scale():
    t = TeleportGuard()
    assert not t.accept(500, 500, True, 1.0)
    assert t.accept(510, 505, True, 1.0)
    assert not t.accept(3000, 100, True, 1.75) and not t.accept(3000, 100, True, 1.75)  # big-map zoom, not minimap
    t.reset()
    assert t.last is None and not t.accept(3000, 100, True, 2.0)  # Find me: scale forgotten, still needs two
    assert t.accept(3000, 100, True, 2.0)
    assert not t.accept(500, 500, True, 1.0) and t.accept(500, 500, True, 1.0)  # the minimap's other zoom: half as wide


def test_guard_relocate_to_a_picked_spot():
    t = TeleportGuard()
    t.reset(1000, 1000)
    assert t.accept(1040, 1010, True)


def test_tracker_relocate_searches_locally_there():
    tr = MinimapTracker(MAP)
    tr.relocate(1520, 1180, 1.3)
    fix = tr.locate(fake_minimap(MAP, 1500, 1200, 1.3))
    assert fix and not fix.is_global and abs(fix.x - 1500) < 3 and abs(fix.y - 1200) < 3
