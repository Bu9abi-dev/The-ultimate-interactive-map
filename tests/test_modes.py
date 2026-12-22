import re
from pathlib import Path
from types import SimpleNamespace

from ultimap.app import MODES, SIZES, MainWindow

ON = {"explore": True, "gamePhoto": True, "overlay": True, "popout": True}
HTML = (Path(__file__).resolve().parents[1] / "ultimap" / "web" / "index.html").read_text(encoding="utf-8")


def drawn(mode, **opts):
    win = SimpleNamespace(opts={**ON, **opts, "mode": mode})
    return {k for k in ON if MainWindow.shows(win, k)}


def test_what_each_mode_draws_over_the_game():
    assert drawn("safe") == set()  # whatever the switches say
    assert drawn("nearby") == {"explore"}
    assert drawn("full") == set(ON)
    assert drawn("full", overlay=False) == set(ON) - {"overlay"}  # the switches still count


def test_panel_shows_only_the_switches_a_mode_allows():
    for key in ON:
        row = re.search(rf'<label class="switch" data-modes="([\w ]+)"[^\n]*data-opt="{key}"', HTML)
        assert set(row.group(1).split()) == {m for m, allowed in MODES.items() if key in allowed}, key


def test_size_sliders_follow_their_widget_and_start_in_range():
    sliders = dict(re.findall(r'<input type="range" id="(\w+)" data-size (min="\d+" max="\d+")', HTML))
    assert set(sliders) == set(SIZES)
    for key, limits in sliders.items():
        lo, hi = map(int, re.findall(r"\d+", limits))
        assert lo <= SIZES[key] <= hi, key
    for size, key in {"badgeSize": "explore", "photoSize": "gamePhoto", "iconSize": "overlay"}.items():
        modes = re.search(rf'data-modes="([\w ]+)">\s*<label for="{size}"', HTML).group(1)
        assert set(modes.split()) == {m for m, allowed in MODES.items() if key in allowed}, size


def test_a_picked_character_comes_before_the_items_you_switched_on():
    win = SimpleNamespace(characters=[{"id": "amber", "needs": [33, 55, 999]}], character="", opts={"items": "59 35 1000 x"},
                          route_items={33: {}, 35: {}, 55: {}, 59: {}})
    assert MainWindow.needs(win) == [59, 35]  # only what this map has
    win.character = "amber"
    assert MainWindow.needs(win) == [33, 55]


def test_nothing_is_right_here_while_the_position_may_be_old():
    from unittest.mock import MagicMock
    w = MagicMock(title="", pos=(0, 0), floor=0, nearby=[], closest=[], asked=set(), stale=False, opts={"radius": 40, "spot": "minimap"}, cap={"state": "tracking", "fixAt": 1.0})
    w.db.nearby_unclaimed.return_value = [({"id": "a", "type": "Common Chest", "x": 1, "y": 1}, 1.4)]
    w.route_pin.return_value, w.shows = None, lambda key: False
    w.set_stale = lambda: MainWindow.set_stale(w)
    w.update_nearby = lambda: MainWindow.update_nearby(w)
    w.update_nearby()
    assert [m["id"] for m in w.closest] == ["a"]
    MainWindow.on_paused(w)
    assert w.nearby == w.closest == [] and w.js.call_args.args == ("setNearby", [], [], True)
    w.update_nearby()  # something else changed while the menu is open: still nothing
    assert w.closest == []
