import json
import os
import urllib.error

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ultimap import importer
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
