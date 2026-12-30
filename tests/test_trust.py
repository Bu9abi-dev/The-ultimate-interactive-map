"""What the app promises in About & safety, README and PRIVACY.md."""
import re
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from PySide6.QtCore import Qt

from ultimap import app, log
from ultimap.app import HotkeyRelay, MainWindow
from ultimap.version import VERSION


@pytest.mark.parametrize("hotkeys, setup, ours, title, game, listens", [
    (True, False, True, None, False, True),  # this app in front
    (True, False, False, "Genshin Impact", True, True),  # the game in front
    (True, False, False, "Genshin Impact", False, False),  # a browser in front
    (True, False, False, None, True, False),  # no game picked yet
    (True, True, True, "Genshin Impact", True, False),  # first page, setup or tour open
    (False, False, True, "Genshin Impact", True, False),  # switched off
])
def test_listens_to_the_keyboard_only_with_the_game_or_the_app_in_front(monkeypatch, hotkeys, setup, ours, title, game, listens):
    monkeypatch.setattr(app, "is_foreground", lambda t: game)
    monkeypatch.setattr(app, "QGuiApplication", SimpleNamespace(applicationState=lambda: Qt.ApplicationActive if ours else Qt.ApplicationInactive))
    win = SimpleNamespace(opts={"hotkeys": hotkeys}, setup_open=setup, title=title)
    assert MainWindow.keys_on(win) is listens


def test_hoyolab_is_asked_under_the_apps_own_name():
    from ultimap import importer
    assert importer.HEADERS == {"User-Agent": "Catlas"}  # no browser's name, no HoYoLAB page as Referer


def test_relay_starts_and_stops_the_listener():
    made = []

    class Listener:
        def __init__(self, **_):
            self.running, self.alive = False, False
            made.append(self)

        def start(self): self.alive = True
        def stop(self): self.running = self.alive = False
        def is_alive(self): return self.alive

    relay = HotkeyRelay()
    relay.keyboard = SimpleNamespace(Listener=Listener)
    relay.listen(False)
    assert not made  # nothing before it's told to
    relay.listen(True)
    relay.listen(True)
    assert len(made) == 1 and made[0].alive
    relay.listen(False)
    assert made[0].alive  # its thread hasn't begun, so stop() would be lost: the next call does it
    made[0].running = True
    relay.listen(False)
    assert not made[0].alive
    relay.listen(True)
    assert len(made) == 2


def test_diagnostics_have_the_version_and_no_user_name():
    assert log.system_info()["version"] == VERSION
    for path in (r"C:\Users\Dana Lee\AppData\x.py", r'"C:\\Users\\Dana Lee\\AppData\\x.py"', "file:///C:/Users/Dana Lee/x.py", r"c:\users\DANALE~1\Temp"):
        clean = log.scrub(f'File "{path}", line 5')
        assert "dana" not in clean.lower() and "line 5" in clean and "you" in clean, clean


def test_report_link_carries_only_what_the_dialog_showed(monkeypatch):
    opened = []
    monkeypatch.setattr(app, "QDesktopServices", SimpleNamespace(openUrl=lambda u: opened.append(u.toString(u.ComponentFormattingOption.FullyEncoded))))
    win = SimpleNamespace(store=False)
    win.report_info = lambda: MainWindow.report_info(win)
    for name in ("repo", "report", "https://example.com", "feedback"):
        MainWindow.open_link(win, name)
    assert len(opened) == 3 and opened[0] == app.REPO
    url = urlsplit(opened[1])
    assert url.path.endswith("/issues/new")
    assert parse_qs(url.query) == {"body": [app.tr("report.form") + "\n\n" + win.report_info()]}
    assert VERSION in win.report_info()
    form = urlsplit(opened[2])
    assert form.netloc == "docs.google.com" and list(parse_qs(form.query).values()) == [["pp_url"], [win.report_info()]]


def test_feedback_and_support_are_always_in_sight_and_in_settings():
    page = (Path(app.HERE) / "web" / "index.html").read_text(encoding="utf-8")
    rail, settings = page.split('<div class="extras">')[1].split("</nav>")[0], page.split('<section data-in="settings">')[1].split("</section>")[0]
    for part in (rail, settings):
        assert re.search(r'class="[^"]*\bfeedback\b', part) and 'data-link="tip"' in part


@pytest.mark.parametrize("saved, shown", [({}, True), ({"helloSeen": "true"}, False), ({"done": "true"}, False)])
def test_first_page_comes_once_and_setup_waits_for_it(monkeypatch, saved, shown):
    monkeypatch.setattr(app, "map_ready", lambda: False)
    calls = []
    win = SimpleNamespace(settings=SimpleNamespace(value=saved.get, setValue=saved.__setitem__), setup_key=lambda: "done", setup_open=False,
                          js=lambda *a: calls.append(a), maybe_setup=lambda wait: calls.append(("setup", wait)))
    MainWindow.say_hello(win)
    assert win.setup_open is shown and calls == ([("showHello", {"wait": True})] if shown else [])
    if shown:
        MainWindow.hello_done(win)
        assert not win.setup_open and saved["helloSeen"] == "true" and calls[-1] == ("setup", False)


@pytest.mark.parametrize("frozen, store, saved, limited, accepted, hands_over", [
    (True, False, None, True, True, True),  # default
    (True, False, None, True, False, False),  # said No to Windows
    (True, False, None, False, True, False),  # already administrator, or not an administrator's account
    (True, False, "false", True, True, False),  # switched off
    (True, True, None, True, True, False),  # Microsoft Store
    (False, False, None, True, True, False),  # from source
])
def test_starts_as_administrator_by_default(monkeypatch, frozen, store, saved, limited, accepted, hands_over):
    monkeypatch.setattr(app.sys, "frozen", frozen, raising=False)
    monkeypatch.setattr(app, "from_store", lambda: store)
    monkeypatch.setattr(app, "can_elevate", lambda: limited)
    monkeypatch.setattr(app, "relaunch_as_admin", lambda: accepted)
    assert app.start_as_admin(SimpleNamespace(value=lambda k, d: saved or d)) is hands_over
