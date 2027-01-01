import html
import http.client
import json
import queue
import re
import threading
from pathlib import Path

import pytest
from PySide6.QtCore import Qt, QUrl

from ultimap import phone

ROOT = Path(__file__).resolve().parents[1] / "ultimap"
CODE = "k7mq2xhdab"


@pytest.fixture
def served(tmp_path, monkeypatch):
    """A running server over a small data folder, and get(path) -> (status, headers, body)."""
    (tmp_path / "tiles").mkdir()
    (tmp_path / "tiles" / "0_0.jpg").write_bytes(b"tile")
    (tmp_path / "markers.json").write_text("[]")
    monkeypatch.setattr(phone, "PORT", 0)
    s = phone.PhoneServer(tmp_path, CODE, lambda: {"lang": "en", "strings": {"x": "</script>"}, "en": {}})
    s.start()

    def ask(path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", s.server.server_port, timeout=5)
        c.request("GET" if body is None else "POST", path, body)
        r = c.getresponse()
        return r.status, r.headers, r.read()

    yield s, ask
    s.stop()


def test_every_page_function_is_sorted():
    used = set(re.findall(r'\bjs\("(\w+)"', (ROOT / "app.py").read_text(encoding="utf-8")))
    lists = phone.STATE + phone.EVENTS + phone.PC_ONLY
    assert len(lists) == len(set(lists))
    assert used == set(lists), "a new self.js(...) function goes in STATE, EVENTS or PC_ONLY in ultimap/phone.py"


def test_every_call_is_a_bridge_slot():
    slots = set(re.findall(r"@Slot\([^)]*\)\n    def (\w+)", (ROOT / "app.py").read_text(encoding="utf-8")))
    assert set(phone.CALLS) <= slots and set(phone.MARKER_CALLS) <= set(phone.CALLS)


def test_panel_sections_have_a_page():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    sections = re.findall(r"\n  <section([^>]*)>", html.split('<aside class="panel"')[1].split("</aside>")[0])
    pages = [re.search(r'data-in="(\w+)"', s) for s in sections]
    assert sections and all(pages), "a panel section goes on a page: data-in"
    titles = json.loads((ROOT / "web" / "i18n" / "en.json").read_text(encoding="utf-8"))
    for page in {m[1] for m in pages}:
        assert f"page.{page}" in titles and f'data-go="{page}"' in html, f"{page} has a title and a button that opens it"
    under_settings = {"settings", *re.findall(r'(\w+): "settings"', re.search(r"const PARENT = .*", html)[0])}
    assert not [s for s, m in zip(sections, pages) if "data-phone" in s and m[1] in under_settings], "the phone has pages of its own and no settings"


def test_page_and_files_need_the_code(served):
    _, ask = served
    for path in ("/", "/events", "/wrongcode1/", "/index.html", "/phone.js", "/data/tiles/0_0.jpg", f"/{CODE}x/"):
        assert ask(path)[0] == 404, path
    status, headers, body = ask(f"/{CODE}/")
    text = body.decode()
    assert status == 200 and "qrc:" not in text and '<script src="phone.js">' in text and 'href="phone.css"' in text
    assert '"x": "<\\/script>"' in text  # strings can't close the script they sit in
    assert ask(f"/{CODE}/phone.js")[1]["Content-Type"] == "text/javascript"
    assert ask(f"/{CODE}/data/tiles/0_0.jpg")[2] == b"tile"


def test_only_page_and_picture_files_are_served(served):
    _, ask = served
    for path in ("data/markers.json", "data/../app.py", "../app.py", "index.html", "data/", "data/tiles/", "..%2fapp.py", "data//etc/x.png",
                 "data/C:/x.png", "data/tiles\\0_0.jpg", "data/.hidden.png", "i18n/en.json"):
        assert ask(f"/{CODE}/{path}")[0] == 404, path


def test_calls_are_checked(served):
    s, ask = served
    got = []
    s.called.connect(lambda name, args: got.append((name, args)), Qt.DirectConnection)
    assert ask(f"/{CODE}/call/setSkipped", '["hoyolab-1", true]')[0] == 204
    assert ask(f"/{CODE}/call/relocate", "[1, 2.5]")[0] == 204
    for name, body in (("setSkipped", '["hoyolab-1"]'), ("setSkipped", '[1, true]'), ("claim", "{}"), ("claim", "not json"), ("claim", '["' + "x" * 5000 + '"]'),
                       ("startWindow", '["x"]'), ("chooseBackup", "[]"), ("restartAsAdmin", "[]"), ("deleteLater", "[]"), ("", "[]")):
        assert ask(f"/{CODE}/call/{name}", body)[0] == 404, name
    assert ask("/wrongcode1/call/undo", "[]")[0] == 404
    assert got == [("setSkipped", ["hoyolab-1", True]), ("relocate", [1, 2.5])]


def test_a_phone_with_the_game_hands_over_its_map(served):
    """The PC's second code leads to a page whose button opens Catlas there; the phone then says where its map is."""
    s, ask = served
    got = []
    s.playing.connect(got.append, Qt.DirectConnection)
    status, _, body = ask(f"/{CODE}/play")
    page = html.unescape(body.decode())
    assert status == 200 and f"intent://127.0.0.1:{s.server.server_port}/{CODE}/#Intent;scheme=catlas;" in page and phone.ANDROID in page
    assert ask("/wrongcode1/play")[0] == 404 and ask("/wrongcode1/play", '[47830, "abcdefghjk"]')[0] == 404
    for body in ('["abcdefghjk", 47830]', '[0, "abcdefghjk"]', '[70000, "abcdefghjk"]', '[true, "abcdefghjk"]', '[80, "abc/../def"]', '[80]', '"x"', "not json"):
        assert ask(f"/{CODE}/play", body)[0] == 404, body
    assert ask(f"/{CODE}/play", '[47830, "abcdefghjk"]')[0] == 204
    assert got == ["http://127.0.0.1:47830/abcdefghjk/"]  # the address it came from


def events(q):
    out = []
    while not q.empty():
        d = q.get()
        out.append(d and json.loads(d.removeprefix(b"data: ")))
    return out


def test_a_phone_gets_the_state_then_what_happens(served):
    s, _ = served
    file = QUrl.fromLocalFile(str(s.data)).toString()
    s.send("setMarkers", ([{"id": "a"}], [], []))
    s.send("init", ({"tileUrl": file + "/tiles/{z}/{x}_{y}.jpg"},))
    s.send("setPlayer", (1, 1, 0))
    s.send("setPlayer", (2, 2, 0))
    s.send("toast", ("before it joined",))
    q = queue.Queue(8)
    s.join(q)
    assert events(q) == [["init", {"tileUrl": "data/tiles/{z}/{x}_{y}.jpg"}], ["setMarkers", [{"id": "a"}], [], []], ["setPlayer", 2, 2, 0]]
    s.send("setClaimed", ("a", True))
    s.send("setWindows", (["a private window title"], None))
    assert events(q) == [["setClaimed", "a", True]]
    for i in range(9):  # it stopped reading: dropped, so it reconnects and starts afresh
        s.send("setPlayer", (i, 0, 0))
    assert s.phones == [] and events(q) == [None]


def test_events_stream_and_new_code(served):
    s, ask = served
    joined = threading.Event()
    s.joined.connect(lambda q: (s.join(q), joined.set()), Qt.DirectConnection)
    s.send("setStatus", ("tracking", ""))
    c = http.client.HTTPConnection("127.0.0.1", s.server.server_port, timeout=5)
    c.request("GET", f"/{CODE}/events")
    r = c.getresponse()
    assert r.headers["Content-Type"] == "text/event-stream" and joined.wait(5)
    assert r.readline() == b'data: ["setStatus", "tracking", ""]\n'
    s.code = phone.new_code()
    s.drop_phones()
    assert r.read() == b"\n"  # connection closed
    assert ask(f"/{CODE}/")[0] == 404 and ask(f"/{s.code}/")[0] == 200


def test_address_prefers_the_home_network():
    ip = phone.lan_ip()
    assert ip == "" or re.fullmatch(r"\d+(\.\d+){3}", ip)
    for name in ("vEthernet (WSL)", "VirtualBox Host-Only Network", "VMware Network Adapter VMnet8", "Radmin VPN", "Tailscale"):
        assert phone.VIRTUAL.search(name), name
    assert not phone.VIRTUAL.search("Wi-Fi") and not phone.VIRTUAL.search("Ethernet 2")


def test_a_phone_that_joins_gets_the_photo_of_what_is_next_to_you():
    from types import SimpleNamespace
    from ultimap.app import MainWindow
    joined, wanted = [], []
    w = SimpleNamespace(db=None, phone=SimpleNamespace(state={}, join=joined.append), asked={"hoyolab-1"},
                        info=SimpleNamespace(want=wanted.append))
    MainWindow.on_phone_joined(w, "events")
    assert joined == ["events"] and wanted == ["hoyolab-1"]


def test_page_starts_in_the_pc_look(served):
    s, get = served
    assert b"<html data-theme" not in get(f"/{CODE}/")[2]
    s.send("init", ({"opts": {"dark": True}},))
    assert b'<html data-theme="dark" lang=' in get(f"/{CODE}/")[2]
