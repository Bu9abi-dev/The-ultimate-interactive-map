import re
from pathlib import Path
from types import SimpleNamespace

from ultimap.app import MODES, MainWindow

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
