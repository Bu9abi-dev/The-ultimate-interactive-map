import sys
from types import SimpleNamespace

import numpy as np
import pytest

from ultimap import capture


@pytest.mark.parametrize("lacks, started, held", [
    ((), {"draw_border": False, "minimum_update_interval": 100}, 0),  # Windows 11 24H2
    (("minimum_update_interval",), {"draw_border": False}, .08),  # Windows 11 before it
    (("draw_border", "minimum_update_interval"), {}, .08),  # Windows 10
    (("window_hwnd",), None, None),  # Graphics Capture doesn't work at all: screen copy takes over
])
def test_starts_with_what_this_windows_offers(monkeypatch, lacks, started, held):
    starts, slept = [], []

    class WindowsCapture:
        def __init__(self, **options): self.options = options
        def event(self, f): setattr(self, f.__name__, f)

        def start_free_threaded(self):
            for o in lacks:
                if o in self.options:
                    raise Exception(f"{o} is not supported by the Graphics Capture API on this platform.")
            starts.append(self)

    monkeypatch.setitem(sys.modules, "windows_capture", SimpleNamespace(WindowsCapture=WindowsCapture))
    monkeypatch.setattr(capture, "find_window", lambda title: 7)
    monkeypatch.setattr(capture.time, "sleep", slept.append)
    if started is None:
        with pytest.raises(Exception, match="not supported"):
            capture.WindowSource("Genshin Impact")
        return
    source = capture.WindowSource("Genshin Impact")
    assert [s.options for s in starts] == [{"cursor_capture": False, "window_hwnd": 7} | started]
    starts[0].on_frame_arrived(SimpleNamespace(frame_buffer=np.zeros((1080, 1920, 4), np.uint8)), None)
    assert source.read() is not None and source.size == (1920, 1080)
    assert slept == [held]


@pytest.mark.parametrize("ours, front, top, covered", [
    ((100, 100, 1440, 900), True, False, True),  # one screen, the game fills it
    ((100, 100, 1440, 900), False, False, False),  # alt-tabbed to the map
    ((1920, 0, 1440, 900), True, False, False),  # on the second screen
    ((1000, 100, 1440, 900), True, False, False),  # partly on it
    ((100, 100, 1440, 900), True, True, False),  # kept above the game
])
def test_knows_when_the_game_covers_the_map(monkeypatch, ours, front, top, covered):
    monkeypatch.setattr(capture, "window_rect", lambda title: (0, 0, 1920, 1080))
    monkeypatch.setattr(capture, "client_rect", lambda hwnd: ours)
    monkeypatch.setattr(capture, "is_foreground", lambda title: front)
    monkeypatch.setattr(capture, "on_top", lambda hwnd: top)
    assert capture.covers("Genshin Impact", 7) is covered
