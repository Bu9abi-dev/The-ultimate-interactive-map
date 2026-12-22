import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

from ultimap.app import KEY, ClaimBadge  # noqa: E402

A, B, C = ({"id": i, "type": "Chest"} for i in "abc")


@pytest.fixture
def badge():
    app = QApplication.instance() or QApplication([])
    b = ClaimBadge()
    b.app = app
    yield b
    b.close()


def on(b):
    return [(s.marker_id, s.key.text()) for s in b.slots if s.isVisibleTo(b)]


def show(b, *markers):
    return b.show_markers(list(markers), "Right of minimap", (0, 0, 1920, 1080))


def test_two_markers_each_get_a_key(badge):
    assert show(badge, A, B) == ["a", "b"] and on(badge) == [("a", KEY["claim"]), ("b", KEY["claim2"])]
    assert show(badge, A, B) == []  # same ones: no need to fetch their photos again
    show(badge)
    assert not badge.isVisible() and on(badge) == []


def test_claimed_one_blinks_and_fades_before_it_goes(badge):
    show(badge, A, B)
    badge.claimed({"a"})
    show(badge, B, C)  # the next fix: b is first now, c has to wait for a's place
    assert on(badge) == [("a", "✓"), ("b", KEY["claim"])]
    badge.slots[0].anim.setCurrentTime(badge.slots[0].BLINK_MS)
    assert badge.slots[0].marker_id is None and badge.isVisible()
    show(badge, B, C)
    assert on(badge) == [("b", KEY["claim"]), ("c", KEY["claim2"])]


def test_last_one_keeps_the_badge_up_while_it_fades(badge):
    show(badge, A)
    badge.claimed({"a"})
    show(badge)
    assert badge.isVisible() and on(badge) == [("a", "✓")]
    show(badge, A)  # undone
    assert on(badge) == [("a", KEY["claim"])] and not badge.slots[0].leaving
    badge.claimed({"a"})
    show(badge)
    badge.slots[0].anim.setCurrentTime(badge.slots[0].BLINK_MS)
    assert not badge.isVisible()


def test_photos_never_cover_the_minimap(badge):
    show(badge, A, B)
    for i in "ab":
        badge.set_info(i, {"content": "Behind the waterfall, " * 6})
    assert badge.x() >= 277  # its right edge at 1080p
