import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent, QMouseEvent, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ultimap.app import BADGE_SPOTS, KEY, ClaimBadge, PlaceEditor, PopoutMap, game_area, minimap_box, spot_at, spot_of  # noqa: E402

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


# ---------- where the player puts them ----------
GAMES = [QRectF(0, 0, 1920, 1080), QRectF(100, 50, 1280, 720), QRectF(0, 0, 3440, 1440), QRectF(-2560, 0, 2560, 1440)]


@pytest.mark.parametrize("game", GAMES)
def test_a_place_of_your_own_comes_back_to_the_same_point(badge, game):
    rect = tuple(map(int, game.getRect()))
    for fx, fy in ((.2, .5), (.5, .1), (.5, .9), (.9, .5)):
        x, y = game.x() + fx * game.width(), game.y() + fy * game.height()
        badge.show_markers([A], spot_of(x, y, game), rect)
        at = badge.parts()["spot"][1]
        assert abs(at.x() - x) <= 1 and abs(at.y() - y) <= 1, (fx, fy)
        again = spot_of(at.x(), at.y(), game)
        badge.put("spot", again)
        assert badge.parts()["spot"][1] == at  # the arrow keys start from where it is: it must not creep


def test_places_are_measured_from_the_nearest_side():
    assert [spot_of(x, 540, GAMES[0]) for x in (300, 1000, 1800)] == ["left 300 540", "center 1000 540", "right 1800 540"]
    assert spot_of(3440 - 120, 720, GAMES[2]) == "right 1830 540"  # an ultrawide screen: as far from its right edge
    assert spot_of(-50, 5000, GAMES[0]) == "left 0 1080"
    assert spot_at("right 1830 540") == ("right", 1830, 540) and spot_at("Top centre") == BADGE_SPOTS["Top centre"]
    for odd in ("", "left", "middle 1 2", "left 1", "left -5 2", "Somewhere"):
        assert spot_at(odd) == next(iter(BADGE_SPOTS.values()))


@pytest.mark.parametrize("game", GAMES[:3])
def test_neither_badge_nor_photo_can_cover_the_minimap_or_leave_the_game(badge, game):
    badge.show_markers([A, B], "left 168 124", tuple(map(int, game.getRect())))
    for i in "ab":
        badge.set_info(i, {"img": QPixmap(8, 8), "content": "Behind the waterfall, " * 6})
    mini = minimap_box(game, badge.minimap).toAlignedRect()
    for own in ("", "left 20 20", "left 168 124", "left 168 240", "center 960 1080", "right 1920 0"):
        badge.put("photoSpot", own)
        for spot in ("left 168 124", "left 0 0", "center 960 1080", "right 1920 1080"):
            badge.put("spot", spot)
            for win in (badge, badge.apart) if own else (badge,):
                assert win.isVisible() and not win.geometry().intersects(mini), (own, spot)
                assert game.toRect().contains(win.geometry()), (own, spot)


def test_a_photo_with_its_own_place_comes_and_goes_with_the_badge(badge):
    badge.photo_spot = "right 1700 800"
    show(badge, A)
    assert badge.isVisible() and not badge.apart.isVisible()  # no photo yet
    badge.set_info("a", {"img": QPixmap(8, 8), "content": "Dig here"})
    assert badge.apart.isVisible() and badge.parts()["photoSpot"][1] == QPoint(1700, 800) and badge.height() < 120
    badge.claimed({"a"})
    show(badge)
    slot = badge.slots[0]
    slot.anim.setCurrentTime(round(slot.BLINK[1][0] * slot.BLINK_MS))  # the first blink
    assert slot.card_fade.isEnabled() and slot.card_fade.opacity() < .3
    show(badge, A)  # undone
    assert not slot.card_fade.isEnabled() and badge.apart.isVisible()
    badge.photo_spot = ""
    show(badge, A)
    assert not badge.apart.isVisible() and badge.parts()["photoSpot"][0].height() > 135 and badge.height() > 200  # under it again
    badge.photo_spot = "right 1700 800"
    show(badge, A)
    badge.hide()
    assert not badge.apart.isVisible()


def test_the_game_on_a_second_screen_with_its_own_scaling(monkeypatch):
    screens = [SimpleNamespace(geometry=lambda g=g: QRect(*g), devicePixelRatio=lambda k=k: k)
               for g, k in (((0, 0, 1920, 1080), 1.0), ((1920, 0, 2560, 1440), 1.5))]  # Qt keeps a screen's corner, its size is in its own px
    monkeypatch.setattr(QGuiApplication, "screens", lambda: screens)
    monkeypatch.setattr(QGuiApplication, "primaryScreen", lambda: screens[0])
    assert game_area((1920, 0, 3840, 2160)) == (QRectF(1920, 0, 2560, 1440), 1.5)
    assert game_area((2220, 300, 1920, 1080)) == (QRectF(2120, 200, 1280, 720), 1.5)
    assert game_area((0, 0, 1920, 1080)) == game_area(None) == (QRectF(0, 0, 1920, 1080), 1.0)


def test_drag_and_arrow_keys_place_the_overlays(badge, tmp_path):
    popout = PopoutMap(QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    show(badge, A)
    badge.set_info("a", {"img": QPixmap(8, 8)})
    badge.held = True
    badge.hide()
    assert badge.isVisible()  # the game's menu opens, tracking stops: what you are placing stays
    ed, got = PlaceEditor(badge, popout, GAMES[0]), []
    ed.dropped.connect(lambda *a: got.append(a))

    def mouse(kind, x, y):
        QApplication.sendEvent(ed, QMouseEvent(kind, QPointF(ed.mapFromGlobal(QPoint(x, y))), QPointF(x, y), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))

    def drag(a, b):
        mouse(QEvent.MouseButtonPress, *a), mouse(QEvent.MouseMove, *b), mouse(QEvent.MouseButtonRelease, *b)

    press = lambda key, mod=Qt.NoModifier: QApplication.sendEvent(ed, QKeyEvent(QEvent.KeyPress, key, mod))
    drag((318, 124), (1700, 500))
    assert got.pop() == ("spot", "right 1700 500") and ed.picked == "spot" and not badge.photo_spot  # its photo came along
    drag((1000, 1000), (20, 20))  # nothing there
    assert not got
    at = badge.parts()["photoSpot"][1]
    drag((at.x(), at.y()), (960, 800))
    assert got.pop() == ("photoSpot", "center 960 800") and badge.parts()["spot"][1] == QPoint(1700, 500)
    middle = ed.bar.pos()
    drag((960, 800), (960, 540))  # onto the text, which makes room
    assert ed.bar.y() > middle.y() and not ed.bar.geometry().intersects(badge.parts()["photoSpot"][0])
    drag((960, 540), (960, 800))
    assert ed.bar.pos() == middle
    press(Qt.Key_Left)
    press(Qt.Key_Up, Qt.ShiftModifier)
    assert got[-1] == ("photoSpot", "center 950 799")
    done = []
    ed.done.connect(lambda: done.append(1))
    press(Qt.Key_Escape)
    assert done
    ed.close()
    popout.close()
    badge.held = False
