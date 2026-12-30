"""Catlas Beta is an app of its own: it starts with a copy of what Catlas has and shares nothing with it."""
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings  # noqa: E402

from ultimap import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def test_the_two_apps_share_nothing():
    code = ("import json, sys, ultimap.version as v; v.BETA = sys.argv[1] == 'beta'; from ultimap import app as a; "
            "print(json.dumps([a.NAME, a.FOLDER, a.SETTINGS, a.LATEST, a.LINKS['releases'], a.SETUP.name]))")
    catlas, beta = (json.loads(subprocess.run([sys.executable, "-c", code, n], cwd=ROOT, capture_output=True, text=True, check=True).stdout)
                    for n in ("catlas", "beta"))
    assert all(a != b for a, b in zip(catlas, beta)), (catlas, beta)
    assert catlas == ["Catlas", "UltimateMap", ["ultimap", "ultimap"], app.LATEST, app.LINKS["releases"], "UltimateMap-Setup.exe"]
    iss = (ROOT / "installer" / "UltimateMap.iss").read_text(encoding="utf-8")
    build = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert "\\".join(beta[2]) in iss and beta[5].removesuffix(".exe") in iss  # the installer sets the language there
    assert beta[4].endswith("/catlas-beta") and "gh release create catlas-beta out/* --prerelease" in build


def test_the_source_is_never_the_beta():
    assert not app.BETA  # beta becomes main one day: only the build may switch this on


def test_first_start_copies_settings_and_claims(tmp_path, monkeypatch):
    old, mine = tmp_path / "UltimateMap", tmp_path / "CatlasBeta"
    old.mkdir()
    (old / "claimed.json").write_text('["1"]')
    (old / "skipped.json").write_text('["2"]')
    monkeypatch.setattr(app, "QStandardPaths", SimpleNamespace(writableLocation=lambda _: str(mine), AppDataLocation=0))
    catlas, beta = (QSettings(str(tmp_path / f"{n}.ini"), QSettings.IniFormat) for n in ("catlas", "beta"))
    for k, v in {"version": "0.1.9", "backupDir": "C:/OneDrive", "lang": "en", "asAdmin": "false", "setupDone/claimed.json": "true"}.items():
        catlas.setValue(k, v)
    beta.setValue("lang", "ar")  # picked in its installer

    app.start_beta(beta, catlas)
    assert {k: beta.value(k) for k in beta.allKeys()} == {"lang": "ar", "asAdmin": "false", "setupDone/claimed.json": "true"}
    assert (mine / "claimed.json").read_text() == '["1"]' and (mine / "skipped.json").read_text() == '["2"]'

    beta.setValue("version", "0.1.10")
    (mine / "claimed.json").write_text('["1", "3"]')
    (old / "claimed-alt.json").write_text("[]")
    app.start_beta(beta, catlas)  # only once
    assert (mine / "claimed.json").read_text() == '["1", "3"]' and not (mine / "claimed-alt.json").exists()
    assert (old / "claimed.json").read_text() == '["1"]' and catlas.value("version") == "0.1.9"


def test_takes_the_map_catlas_has(tmp_path, monkeypatch):
    old = tmp_path / "UltimateMap" / "data"
    monkeypatch.setattr(app, "DATA", tmp_path / "CatlasBeta" / "data")
    monkeypatch.setattr(app, "QSettings", lambda *a: SimpleNamespace(value=lambda k, d: {"dataLang/2": "ar-sa"}.get(k, d)))
    for f in ("map.png", "tiles/meta.json", "maps/7/markers.json", "maps/7/tiles/meta.json"):
        (old / f).parent.mkdir(parents=True, exist_ok=True)
        (old / f).write_text("x")
    w = app.ImportWorker(2, "en-us")
    assert not w.copy_map()  # its download hasn't finished
    (old / "markers.json").write_text("x")
    assert w.copy_map() and w.lang == "ar-sa" and (app.DATA / "map.png").exists() and not (app.DATA / "maps").exists()
    assert app.ImportWorker(7).copy_map() and app.map_ready(7)
    assert not app.ImportWorker(9).copy_map()


def test_updates_come_from_its_own_release(monkeypatch):
    release = {"tag_name": "catlas-beta", "name": "Catlas Beta 0.1.20",
               "assets": [{"name": "Catlas-Beta-Setup.exe", "browser_download_url": "u", "size": 5_000_000, "digest": "sha256:ab"}]}
    monkeypatch.setattr(app, "VERSION", "0.1.19")
    offered = []
    w = SimpleNamespace(show_update=lambda **u: offered.append((u["v"], u["mb"])), js=lambda *a: None)
    app.MainWindow.on_update(w, release, False)
    assert not offered and app.setup_file(release) is None  # Catlas never offers a beta, even if GitHub returned one
    monkeypatch.setattr(app, "BETA", True)
    monkeypatch.setattr(app, "SETUP", Path("Catlas-Beta-Setup.exe"))
    app.MainWindow.on_update(w, release, False)
    app.MainWindow.on_update(w, {**release, "name": "Catlas Beta 0.1.19"}, False)
    assert offered == [("0.1.20", 5)]
