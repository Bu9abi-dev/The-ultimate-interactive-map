"""The page stays blank on some PCs: the app starts over without the graphics card, once."""
import os
from types import SimpleNamespace

import pytest

from ultimap import app


@pytest.mark.parametrize("software, first, second, restarts", [
    (False, 1, 1, True),
    (False, 1, 30, False),  # only slow
    (False, 30, 1, False),  # fine at the first look
    (True, 1, 1, False),  # already without it: never in a loop
])
def test_restarts_without_the_graphics_card_when_blank_twice(monkeypatch, software, first, second, restarts):
    looks, started, saved = [first, second], [], {}
    monkeypatch.setattr(app, "colours", lambda view: looks.pop(0))
    monkeypatch.setattr(app, "QTimer", SimpleNamespace(singleShot=lambda ms, f: f()))
    monkeypatch.setattr(app.subprocess, "Popen", lambda cmd, env: started.append(cmd))
    win = SimpleNamespace(opts={"software": software}, isVisible=lambda: True, isMinimized=lambda: False, view=SimpleNamespace(page=lambda: SimpleNamespace(isVisible=lambda: True)),
                          settings=SimpleNamespace(setValue=saved.__setitem__, sync=lambda: None), close=lambda: None)
    win.check_drawn = lambda again=False: app.MainWindow.check_drawn(win, again)
    win.check_drawn()
    assert (len(started) == 1 and saved == {"software": "true"}) is restarts and bool(started) is restarts


@pytest.mark.parametrize("argv, saved, on", [([], None, False), ([], "true", True), (["--software"], None, True)])
def test_software_drawing_is_set_before_qt_starts(monkeypatch, argv, saved, on):
    store = {"software": saved} if saved else {}
    monkeypatch.setattr(app.sys, "argv", ["app", *argv])
    monkeypatch.setattr(app.os, "environ", {})
    app.draw_in_software(SimpleNamespace(value=store.get if saved else lambda k, d: store.get(k, d), setValue=store.__setitem__, sync=lambda: None))
    assert ("--disable-gpu" in os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")) is on
    assert ("QSG_RHI_PREFER_SOFTWARE_RENDERER" in os.environ) is on
