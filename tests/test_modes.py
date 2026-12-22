import os
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ultimap.app import MODES, SIZES, THEMES, MainWindow  # noqa: E402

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


def test_dark_mode_is_a_choice_or_what_windows_says():
    hints = (QApplication.instance() or QApplication([])).styleHints()
    win = SimpleNamespace(opts={"theme": "dark"}, sent=[])
    win.js = lambda *call: win.sent.append(call)
    try:
        MainWindow.apply_theme(win)
        assert win.opts["dark"]
        win.opts["theme"] = "light"
        MainWindow.apply_theme(win)
        assert not win.opts["dark"]
        MainWindow.windows_theme_changed(win, Qt.ColorScheme.Dark)  # Windows went dark: Light stays light
        assert not win.opts["dark"] and not win.sent
        win.opts["theme"] = "system"
        MainWindow.apply_theme(win)
        assert win.opts["dark"] == (hints.colorScheme() == Qt.ColorScheme.Dark)
        win.opts["dark"] = False
        MainWindow.windows_theme_changed(win, Qt.ColorScheme.Dark)
        assert win.opts["dark"] and win.sent == [("setOpts", win.opts)]
    finally:
        hints.setColorScheme(Qt.ColorScheme.Unknown)


def test_dark_mode_has_every_surface_and_text_colour():
    light, dark = (set(re.findall(r"--([\w-]+):", block)) for block in re.findall(r"\n  :root(?:\[data-theme=dark\])? \{\n(.*?)\n  \}", HTML, re.S))
    assert dark < light, "the dark block only gives other values to the light one's names"
    assert {"surface", "raised", "fill", "fill-hi", "fill-top", "hover", "line", "line-hi", "fg", "muted", "dim", "ink", "on-ink", "accent",
            "teal", "on-teal", "red", "green", "amber", "shade", "shadow"} <= dark
    assert set(re.findall(r'name="theme" value="(\w+)"', HTML)) == set(THEMES)


def test_the_panel_stays_calm_while_you_walk():
    """What the app sends ten times a second must not make the panel blink: see on_lost, set_state and update_nearby."""
    from unittest.mock import MagicMock
    now = 100.0
    w = MagicMock(cap={"state": "searching", "fixAt": now, "shownAt": 0.0}, nearby=[], closest=[], asked=set(), title="", pos=(0, 0), floor=0, stale=False,
                  opts={"radius": 40, "spot": "minimap"})
    w.set_state = lambda *a: MainWindow.set_state(w, *a)
    with patch("ultimap.app.time.monotonic", lambda: now):
        for n in range(30, 40):  # the number of matches differs in every frame
            w.set_state("tracking", {"k": "status.matches", "p": {"n": n}})
        MainWindow.on_lost(w, False)  # one frame without a match
        assert w.js.call_count == 1 and w.cap["state"] == "tracking"
        now += 1.1
        w.set_state("tracking", {"k": "status.matches", "p": {"n": 41}})
        MainWindow.on_lost(w, False)
        assert [c.args[1] for c in w.js.call_args_list] == ["tracking", "tracking", "searching"]
    w.route_pin.return_value, w.shows = None, lambda key: False
    pins = [{"id": i, "type": "Common Chest", "x": 0, "y": 0} for i in "ab"]
    for a, b, first in ((50, 51, "a"), (51, 50, "a"), (50, 51, "a"), (56, 50, "b"), (50, 51, "b")):  # halfway between two of them
        w.db.nearby_unclaimed.return_value = sorted(zip(pins, (a, b)), key=lambda n: n[1])
        MainWindow.update_nearby(w)
        assert w.nearby[0][0]["id"] == first
