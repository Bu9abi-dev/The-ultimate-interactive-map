import os
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ultimap.app import MODES, SIZES, THEMES, MainWindow, PageView, upgrade_modes  # noqa: E402

ON = {"explore": True, "gamePhoto": True, "overlay": True, "path": True, "popout": True}
HTML = (Path(__file__).resolve().parents[1] / "ultimap" / "web" / "index.html").read_text(encoding="utf-8")


def drawn(mode, **opts):
    win = SimpleNamespace(opts={**ON, **opts, "mode": mode})
    return {k for k in ON if MainWindow.shows(win, k)}


def test_what_each_mode_draws_over_the_game():
    assert drawn("safe") == set()
    assert drawn("nearby", explore=False) == {"explore"}  # the switches are Custom's own
    assert drawn("full", overlay=False) == set(ON) - {"popout"}
    assert drawn("custom", overlay=False, popout=False) == {"explore", "gamePhoto", "path"}


def test_every_overlay_has_its_switch_in_every_mode():
    """In Custom only, players who wanted the way in the game never found the overlays that show it."""
    for key in ON:
        assert re.search(rf'<label class="switch"(?! data-modes)[^\n]*data-opt="{key}"', HTML), key
    assert "el.checked = draws(el.dataset.opt)" in HTML  # what is drawn, not what Custom would draw


def window(tmp_path, **saved):
    s = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
    for k, v in saved.items():
        s.setValue(k, v)
    upgrade_modes(s)
    w = MagicMock(settings=s, pos=None, opts={**{k: s.value(k, "false" if k == "popout" else "true") == "true" for k in ON}, "mode": s.value("mode", "safe")})
    w.shows = lambda k: MainWindow.shows(w, k)
    w.set = lambda k, v: MainWindow.set_option(w, k, v)
    w.drawn = lambda: {k for k in ON if w.shows(k)}
    return w


@pytest.mark.parametrize("saved, mode, draws", [
    ({}, "safe", set()),
    ({"mode": "full"}, "full", {"explore", "gamePhoto", "overlay", "path"}),
    ({"mode": "full", "overlay": "false"}, "custom", {"explore", "gamePhoto"}),  # the path went with the icons then
    ({"mode": "full", "popout": "true"}, "custom", set(ON)),
    ({"mode": "nearby", "explore": "false"}, "safe", set()),
])
def test_an_update_draws_nothing_new_over_the_game(tmp_path, saved, mode, draws):
    w = window(tmp_path, **saved)
    assert (w.opts["mode"], w.drawn()) == (mode, draws)


def test_custom_starts_from_what_is_drawn_and_is_remembered(tmp_path):
    w = window(tmp_path)
    w.set("mode", "custom")
    assert w.drawn() == set()  # from Safest: nothing until you switch it on
    w.set("path", "true")
    w.set("mode", "safe")
    assert w.drawn() == set()
    w.set("mode", "custom")
    assert w.drawn() == {"path"}


def test_a_hotkey_in_experimental_switches_one_thing_off(tmp_path):
    w = window(tmp_path, mode="full")
    w.set("overlay", "false")  # F10
    assert w.opts["mode"] == w.settings.value("mode") == "custom" and w.drawn() == {"explore", "gamePhoto", "path"}


def test_the_path_draws_without_the_icons(tmp_path):
    chest = {"id": "a", "type": "Common Chest", "icon": "", "ug": 0, "x": 30, "y": 0}
    w = MagicMock(title="", pos=(0, 0), floor=0, nearby=[], closest=[], asked=set(), stale=False, character="", scale=0.8,
                  opts={"radius": 40, "spot": "minimap", "iconSize": 100}, line=[[(0, 0), (30, 0)]], route={"stops": [chest], "next": 0, "name": "", "icon": ""})
    w.db.nearby_unclaimed.return_value, w.spots_around.return_value, w.route_pin.return_value = [(chest, 30)], [], None
    for on, items, path in ((("path",), 0, 1), (("overlay",), 1, 0), (("path", "overlay"), 1, 1)):
        w.shows = lambda key: key in on
        MainWindow.update_nearby(w)
        args = w.overlay.update_view.call_args.args
        assert (len(args[0]), len(args[4])) == (items, path), on
    w.overlay.hide.reset_mock()
    w.shows = lambda key: False
    MainWindow.update_nearby(w)
    w.overlay.hide.assert_called_once()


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


def test_the_page_shows_the_logo_the_icons_are_made_from():
    drawing = "".join((Path(__file__).resolve().parents[1] / "tools" / "logo-small.svg").read_text().strip().split("\n")[1:-1])
    assert f'<g id="logo">{drawing}</g>' in HTML  # two copies of one drawing: change both
    assert HTML.count('<use href="#logo"/>') == 6  # the panel and the five dialogs


def test_the_page_draws_the_hint_boxes_not_qt():
    assert PageView.event(None, QEvent(QEvent.ToolTip)) is True  # Qt's blinked at every small move of the pointer
    assert 'id="hintbox"' in HTML
