"""The page stays blank on some PCs: the app starts over without the graphics card, once."""
import os
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent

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


def test_a_picture_gets_time_to_be_finished_and_is_drawn_again(monkeypatch):
    now, asked, starts = [100.0], [], []
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(app, "QMetaObject", SimpleNamespace(invokeMethod=lambda page, slot: asked.append(slot) or True))
    timer = SimpleNamespace(start=starts.append, interval=lambda: starts[-1])
    view = SimpleNamespace(since=None, mine=False, patience=.02, again=timer, focusProxy=lambda: None)
    tick, other = SimpleNamespace(type=lambda: QEvent.Timer), SimpleNamespace(type=lambda: QEvent.MouseMove)
    held = []
    for _ in range(5):  # Qt's timer, every 5 ms
        held.append(app.PageView.eventFilter(view, None, tick))
        now[0] += .0051
    assert held == [True, True, True, True, False] and not app.PageView.eventFilter(view, None, other)
    view.patience = 0.0
    while len(asked) < len(starts):  # each redraw ends in a drawing of its own, which must not start the next round
        app.PageView.redraw(view)
        assert not app.PageView.eventFilter(view, None, tick)
    assert starts == [50, 100, 200, 400]


def test_qt_still_has_the_slot_that_draws_again():
    from PySide6.QtQuickWidgets import QQuickWidget
    assert QQuickWidget.staticMetaObject.indexOfSlot("triggerUpdate()") >= 0
