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
    assert newer("v2.1", "0.1.289") and newer("v2.10", "2.9") and newer("v3.1", "2.99")  # two parts since 2.1
    assert not newer("v0.1.289", "2.1")
    assert newer("0.58", "0.1.48") and newer("1.90", "0.89")  # Android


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
    for lang in ("en", "ar", "de", "ru"):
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


def fake_install(tmp_path, monkeypatch, *names):
    """A folder with an installed (or unzipped) copy of the app, version 0.1.7, and these files."""
    for n in ("UltimateMap.exe", "catlas-0.1.7/base_library.zip", *names):
        (tmp_path / n).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / n).write_bytes(b"x")
    monkeypatch.setattr(app.sys, "executable", str(tmp_path / "UltimateMap.exe"))
    monkeypatch.setattr(app, "SETUP", tmp_path / "temp" / "setup.exe")


def test_an_update_installs_over_this_copy(tmp_path, monkeypatch):
    fake_install(tmp_path, monkeypatch)
    assert f"/DIR={tmp_path}" in app.setup_command() and "/PORTABLE=1" in app.setup_command()  # the zip
    (tmp_path / "unins000.exe").touch()
    assert f"/DIR={tmp_path}" in app.setup_command() and "/PORTABLE=1" not in app.setup_command()


def test_clean_up_deletes_only_older_versions(tmp_path, monkeypatch):
    fake_install(tmp_path, monkeypatch, "UltimateMap.exe.old", "temp/setup.exe", "catlas-0.1.6/base_library.zip", "catlas-0.1.6/PySide6/Qt.dll",
                 "catlas-0.1.10/base_library.zip", "catlas-pictures/cat.png", "_internal/base_library.zip")
    monkeypatch.setattr(app, "VERSION", "0.1.7")
    app.clean_up()
    left = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()}
    assert left == {"UltimateMap.exe", "catlas-0.1.7/base_library.zip", "catlas-pictures/cat.png", "_internal/base_library.zip",
                    "catlas-0.1.10/base_library.zip"}  # an update that is being installed
    app.clean_up()  # nothing to do


def test_download_is_checked(tmp_path, monkeypatch):
    data = os.urandom(700_000)  # a few chunks
    (tmp_path / "release.exe").write_bytes(data)
    monkeypatch.setattr(app, "SETUP", tmp_path / "setup.exe")
    ran = []
    monkeypatch.setattr(app.subprocess, "run", lambda cmd, **k: ran.append((cmd[0], k["check"])))
    file = {"url": (tmp_path / "release.exe").as_uri(), "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    def run(file, cancel=False):
        w, got = app.InstallWorker(file), []
        w.state.connect(got.append)
        w.progress.connect(got.append)
        if cancel:
            monkeypatch.setattr(w, "isInterruptionRequested", lambda: True)
        w.run()
        return got

    got = run(file)
    assert got[-3:] == [100, "installing", "installed"] and app.SETUP.read_bytes() == data
    assert ran == [(str(app.SETUP), True)]
    assert run({**file, "sha256": "0" * 64})[-1] == "failed"  # never run a file GitHub doesn't list
    assert run({**file, "url": (tmp_path / "gone").as_uri()}) == ["failed"]
    assert run(file, cancel=True) == ["new"]
    assert len(ran) == 1

    def refuse(cmd, **k):
        raise app.subprocess.CalledProcessError(5, cmd)
    monkeypatch.setattr(app.subprocess, "run", refuse)
    assert run(file)[-2:] == ["installing", "failed"]  # e.g. No to Windows' prompt: the old version stays open


def test_whats_new_is_in_every_language():
    web = os.path.join(os.path.dirname(importer.__file__), "web")
    langs = {f[:-5] for f in os.listdir(os.path.join(web, "i18n"))}
    for item in json.load(open(os.path.join(web, "whatsnew.json"), encoding="utf-8")):
        assert item.pop("store", False) is False, item["en"]
        assert set(item) == langs, item["en"]
        assert all(len(v) == 2 and all(s.strip() for s in v) for v in item.values()), item["en"]


def test_store_build_leaves_out_news_it_does_not_have(tmp_path):
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings

    def titles(store):
        s = QSettings(str(tmp_path / f"{store}.ini"), QSettings.IniFormat)
        s.setValue("done", "true")
        sent = []
        w = SimpleNamespace(settings=s, store=store, setup_key=lambda: "done", js=lambda f, news: sent.extend(n["en"][0] for n in news["items"]))
        app.MainWindow.whats_new(w)
        return set(sent)
    assert titles(False) - titles(True) == {"Updates with one click", "Hotkeys ready from the start", "Updates without the setup window"}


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


def test_an_old_map_is_offered_an_update_once_a_week(tmp_path, monkeypatch):
    import time
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings
    meta = tmp_path / "tiles" / "meta.json"
    meta.parent.mkdir()
    meta.write_text("{}")
    monkeypatch.setattr(app, "map_dir", lambda: tmp_path)
    sent = []
    w = SimpleNamespace(settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat), js=lambda *a: sent.append(a))
    app.MainWindow.map_old(w)
    assert sent == []  # downloaded just now
    old = time.time() - 45.5 * 86400
    os.utime(meta, (old, old))
    app.MainWindow.map_old(w), app.MainWindow.map_old(w)
    assert sent == [("toastOld", 45)]  # told once, not at every start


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
    w.upd["state"] = "installing"
    check(True)
    assert said[-1] == "update.installing" and len(asked) == 1
