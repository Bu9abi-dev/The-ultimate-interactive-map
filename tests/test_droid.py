"""The Android app's Python side (ultimap/droid.py), on the stand-in for PySide6 that the APK brings instead of Qt.
Each flavor runs a whole session in a process of its own: tests/droid_session.py."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SHIM = ROOT / "android" / "app" / "src" / "main" / "python"
I18N = ROOT / "ultimap" / "web" / "i18n"


@pytest.mark.skipif(sys.platform == "win32", reason="Android's paths and timing: the Android workflow runs it on Linux")
@pytest.mark.parametrize("flavor", ["full", "lite"])
def test_a_session_on_a_phone(tmp_path, flavor):
    env = os.environ | {"PYTHONPATH": str(SHIM), "PYTHONIOENCODING": "utf-8"}
    run = subprocess.run([sys.executable, str(ROOT / "tests" / "droid_session.py"), str(tmp_path), flavor], env=env, capture_output=True, text=True, timeout=300)
    result = [line for line in run.stdout.splitlines() if line.startswith("RESULT ")]
    assert result, run.stdout[-2000:] + run.stderr[-4000:]
    out = json.loads(result[0][7:])
    lite = flavor == "lite"
    assert out["problems"] == []  # nothing raised anywhere: every part of Qt the logic touches is stood in for
    assert all(out["page"]) and not out["qt_left"] and out["url"].startswith("https://appassets.androidplatform.net/fs/") and out["url"].endswith("/catlas/index.html?")
    assert out["tiles"].startswith("https://appassets.androidplatform.net/fs/") and out["tiles"].endswith("/tiles/{z}/{x}_{y}.jpg") and out["hello"]
    assert out["art"] == [[256, 512, 3], True, 2, 1, "2 of 2 map art tiles could not be read"]  # read by Android: at the start, then the map's
    assert out["found"] and out["size"] == ([1600, 720] if lite else [2400, 1080])
    assert out["asked_overlay"] is True and "setPlayer" in out["held"]
    assert out["badge"] == {"claim": "Abhaken", "skip": "Überspringen", "spot": ["center", 960, 70], "ids": ["near"]}  # German: the phone's language
    assert out["badge_done"] == [True] and out["modes"] == ["explore", "gamePhoto", "overlay", "path"]
    assert out["blink"] == [10, [1.0, 0], 3200]  # a claim blinks as on the PC: four times, then it fades
    assert out["moved"] == ["right 1700 400", ["right", 1700, 400]]  # dragged by a finger: that is its place now
    # the floating map on the game's minimap: tracking rests instead of reading our own map, says why, and goes on once it is off
    assert out["over"] == ["android.overMinimap", [True], True, [False]]
    assert out["slow"] == ([] if lite else ["android.slow"])
    # Experimental: the chest as a pin on the game's minimap, in its place and gold as the one to claim (this map has no icon files);
    # no route, so no line. It left when the tracker missed and came back, or the session would have stopped there
    assert out["minimap"] == [True, True, True, ["#F2C46D", "", False], 1, [], ""]
    assert out["badge_sent_once"] and out["only_the_shown"]  # a finger on the badge keeps its touch, and claims only what it shows
    assert out["gave_up"] == ["error", "android.gaveUp"]  # another app on the screen for half an hour: reading it ends
    assert out["after_stop"] == ["Genshin Impact", False]
    # a second phone as the map: off until asked for, then served on the Wi-Fi's address, or the hotspot's when that is on
    assert out["phone_off"] == [False, False, ""] and out["phone_link"] == [True, "data:image/svg+xml"] and out["hotspot"] == "192.168.214.71"
    assert out["phone_page"] == [True, True, False, True] and out["phone_code"] == [404, 404, 404]
    assert out["phone_gets"] == [True, True, True, True, 1] and out["phone_claims"] == [False, 204]
    assert out["phone_links"] == [] and not out["phone_server"]  # no address only the WebView knows; and off again
    # a PC's QR code: one question, for the one link that could be a PC at home. Then nothing floats and the PC knows the map's port and code
    assert out["pair_ask"] == [["paired", True]] and out["pair_link"] == "http://192.168.1.50:47830/abcdefghjk/play"
    assert out["pair_told"] and out["pair_set"] == ["safe", False, False]
    assert out["floats"] is not lite and out["floats_after"] is lite  # the map over the game: Full's default, Lite's choice
    assert out["rare_previews"] >= 2  # the page sees what the app reads, also while it reads only every 3 seconds
    assert out["one_screen"] is False and out["two_screens"] == [True, False]  # on the other screen nothing needs to float
    assert max(abs(a - b) for a, b in zip(out["layout"], (236, 30, 300, 300))) < 12
    assert out["caught_up"][:3] == [True, False, True] and out["caught_up"][3] == 1
    main = out["copy"]["profiles"]["Main"]
    assert out["copy"]["claimed"] == main["claimed"] == ["near"] and out["copy"]["device"] == "phone" and out["copy"]["settings"]["lang"] == "de"
    assert out["whole"] == [["Main", "Alt"], True, True, "f8"] and out["whole_undone"] == [["Main"], False, ["far"]]
    assert out["diag"] == [["diagnostics.json", "frame.jpg", "minimap.png"], [240, 432] if lite else [360, 648], "Android 14, test phone"]
    assert out["toasts"] == ["msg.backedUp", "msg.diagSaved"] and out["picked_file_gone"]
    assert out["empty_map"] == [False, True]
    assert out["ended"] == "error" and out["off"] == [False, True, False] and out["settings"] == ["1700", "400", "right"]


def test_android_has_its_own_words_in_every_language():
    """web/i18n-android/<lang>.json: Android's text in place of the PC's (no Windows, no hotkeys), plus its own."""
    base = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in I18N.glob("*.json")}
    mine = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (I18N.parent / "i18n-android").glob("*.json")}
    assert set(mine) == set(base) >= {"en", "ar", "de", "ru"}
    ph = re.compile(r"\{(\w+)\}")
    for lang, words in mine.items():
        assert set(words) == set(mine["en"]), (lang, set(words) ^ set(mine["en"]))
        for k, v in words.items():
            assert v.strip() and sorted(ph.findall(v)) == sorted(ph.findall(mine["en"][k])), (lang, k)
            assert k in base["en"] or k.startswith("android."), k  # a PC key it replaces, or one of its own
            assert not re.search(r"\b(ban-?proof|safe to use|undetectable|100% safe)\b", v, re.I), (lang, k)  # the risk is never zero
    used = set(re.findall(r'"(android\.\w+)"', (ROOT / "ultimap" / "droid.py").read_text(encoding="utf-8") + (ROOT / "ultimap" / "web" / "android.js").read_text(encoding="utf-8")))
    used -= {"android.js", "android.css"}
    assert len(used) > 10 and used <= set(mine["en"]), used - set(mine["en"])
    said = " ".join(mine["en"].values())
    assert "Windows" not in said and "PC" not in said and "hotkey" not in said.lower()


def test_the_pc_never_loads_the_android_side():
    for f in (ROOT / "ultimap").glob("*.py"):
        if f.name != "droid.py":
            assert not re.search(r"^\s*(from|import)\b.*\bdroid\b", f.read_text(encoding="utf-8"), re.M), f.name
    assert not (ROOT / "ultimap" / "PySide6").exists()  # the stand-in lives with the Android project only
