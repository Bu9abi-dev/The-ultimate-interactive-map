import hashlib
import json
import os
import re
import urllib.error

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ultimap import app, importer
from ultimap.app import from_store, newer


def test_newer_release():
    assert newer("v0.1.20", "0.1.18")
    assert newer("v0.2.0", "0.1.99")
    assert not newer("v0.1.18", "0.1.18")
    assert not newer("v0.1.9", "0.1.18")  # numbers, not text
    assert not newer("v0.1.20", "dev")  # from source: git pull, not the installer
    assert not newer("latest", "0.1.18")


def test_not_the_store_build():
    assert not from_store()  # python.exe has no package identity


def test_error_kind():
    http = lambda code: urllib.error.HTTPError("u", code, "x", {}, None)
    assert importer.error_kind(urllib.error.URLError("no route")) == "offline"
    assert importer.error_kind(TimeoutError()) == "offline"
    assert importer.error_kind(http(503)) == "offline"
    assert importer.error_kind(http(400)) == "changed"
    assert importer.error_kind(KeyError("detail_v2")) == "changed"
    assert importer.error_kind(RuntimeError("HoYoLAB API error")) == "changed"
    assert importer.error_kind(OSError(28, "No space left on device")) == "disk"


def test_endpoint_gone_reads_as_changed(monkeypatch):
    monkeypatch.setattr(importer, "get", lambda url: None)  # 404: get() returns None
    try:
        importer.api("/v3/map/info", map_id=2)
    except Exception as e:
        assert importer.error_kind(e) == "changed"
    else:
        raise AssertionError("expected a failure")


def test_i18n_has_error_and_update_strings():
    web = os.path.join(os.path.dirname(importer.__file__), "web", "i18n")
    for lang in ("en", "ar", "de"):
        s = json.load(open(os.path.join(web, f"{lang}.json"), encoding="utf-8"))
        for kind in ("offline", "changed", "disk"):
            assert s[f"err.{kind}.title"] and s[f"err.{kind}.text"]
        assert "{v}" in s["update.available"]


SETUP = {"name": "UltimateMap-Setup.exe", "browser_download_url": "https://x/s.exe", "size": 9, "digest": "sha256:ab"}


def test_setup_file():
    zipped = {**SETUP, "name": "UltimateMap-portable.zip"}
    assert app.setup_file({"assets": [zipped, SETUP]}) == {"url": "https://x/s.exe", "size": 9, "sha256": "ab"}
    assert app.setup_file({"assets": [zipped]}) is None
    assert app.setup_file({"assets": [{**SETUP, "digest": None}]}) is None  # nothing to check the download against
    assert app.setup_file({}) is None


def test_download_is_checked(tmp_path, monkeypatch):
    data = os.urandom(700_000)  # a few chunks
    (tmp_path / "release.exe").write_bytes(data)
    monkeypatch.setattr(app, "SETUP", tmp_path / "setup.exe")
    file = {"url": (tmp_path / "release.exe").as_uri(), "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    def run(file, cancel=False):
        w, got = app.DownloadWorker(file), []
        w.done.connect(got.append)
        w.progress.connect(got.append)
        if cancel:
            monkeypatch.setattr(w, "isInterruptionRequested", lambda: True)
        w.run()
        return got

    got = run(file)
    assert got[-1] == "ready" and got[-2] == 100 and app.SETUP.read_bytes() == data
    assert run({**file, "sha256": "0" * 64})[-1] == "failed"  # never run a file GitHub doesn't list
    assert run({**file, "url": (tmp_path / "gone").as_uri()}) == ["failed"]
    assert run(file, cancel=True) == ["new"]


def test_whats_new_is_in_every_language():
    web = os.path.join(os.path.dirname(importer.__file__), "web")
    langs = {f[:-5] for f in os.listdir(os.path.join(web, "i18n"))}
    for item in json.load(open(os.path.join(web, "whatsnew.json"), encoding="utf-8")):
        assert set(item) == langs, item["en"]
        assert all(len(v) == 2 and all(s.strip() for s in v) for v in item.values()), item["en"]


def test_tour_starts_by_itself_once(tmp_path):
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings
    sent = []
    w = SimpleNamespace(setup_open=False, settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat), js=sent.append)
    start = lambda force=False: (app.MainWindow.start_tour(w, force), len(sent))[1]
    assert start() == 1 and w.setup_open  # hotkeys, auto-collect and auto-start wait
    assert start(True) == 1  # already open
    app.MainWindow.tour_done(w)
    assert start() == 1 and not w.setup_open
    assert start(True) == 2


def test_window_methods_are_not_overwritten():
    """A list once named self.close broke self.close(): the app stayed open next to the new version."""
    src = open(app.__file__, encoding="utf-8").read()
    src = src[src.index("class MainWindow"):src.index("\ndef main()")]
    assigned = set(re.findall(r"self\.(\w+)(?:: [^=\n]+)? = ", src))
    called = {n for n in re.findall(r"self\.(\w+)\(", src) if hasattr(app.MainWindow, n)}
    assert "close" in called and not assigned & called, assigned & called


def test_a_press_on_check_for_updates_is_always_answered(monkeypatch):
    from types import SimpleNamespace
    said, asked = [], []

    class Worker:
        running = False

        def __init__(self, manual):
            self.manual, self.done = manual, SimpleNamespace(connect=lambda f: None)
            asked.append(self)

        def isRunning(self):
            return self.running

        def start(self):
            self.running = True

    monkeypatch.setattr(app, "UpdateWorker", Worker)
    monkeypatch.setattr(app, "VERSION", "0.1.5")
    monkeypatch.setattr(app, "installed", lambda: False)
    w = SimpleNamespace(upd=None, js=lambda name, arg: said.append(arg["k"]) if name == "toast" else None)
    w.show_update = lambda **change: app.MainWindow.show_update(w, **change)
    w.on_update = lambda release: app.MainWindow.on_update(w, {"tag_name": release} if release else {}, asked[-1].manual)
    check = lambda manual: app.MainWindow.check_updates(w, manual)

    check(False)
    w.on_update("v0.1.5")
    assert said == []  # the check at the start keeps quiet
    check(True)  # pressed while that one still runs
    assert len(asked) == 1
    for tag, answer in (("v0.1.5", "update.latest"), (None, "update.failed"), ("v0.1.6", "update.available")):
        w.on_update(tag)
        assert said.pop() == answer
    assert said == ["update.checking"] and w.upd["v"] == "0.1.6"
    asked[-1].running = False
    w.upd["state"] = "loading"
    check(True)  # pressed during the download
    assert said[-1] == "update.loading" and len(asked) == 1
