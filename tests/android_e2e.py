"""The debug APK on an Android emulator, with a made-up map and pictures in the place of the game (FakeGameActivity).
Does the page come up in Android's WebView, does the screen capture reach the tracker, does the page float over the game,
does the badge show there and claim at a touch, does Catlas move to a second screen and go on following from there.

.github/workflows/android.yml runs it after the build and prints the screenshots into the job's log.

Usage: python tests/android_e2e.py <debug apk> <full|lite> <folder for screenshots>, with one emulator on adb."""
import json
import re
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np
import websocket

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.make_demo import fake_map, fake_minimap  # noqa: E402
from ultimap import tiles  # noqa: E402
from ultimap.tracker import _ARROW  # noqa: E402

apk, lite, out = sys.argv[1], sys.argv[2] == "lite", Path(sys.argv[3])
PKG = "dev.bu9abi.catlas" + (".lite" if lite else "")
GAME = f"{PKG}/dev.bu9abi.catlas.FakeGameActivity"
PORT = 9222 + lite
out.mkdir(parents=True, exist_ok=True)
results, failed = {}, []


def adb(*args, stdin=None, timeout=180) -> str:
    return subprocess.run(["adb", *args], stdin=stdin, capture_output=True, timeout=timeout).stdout.decode(errors="replace")


def shell(cmd: str) -> str:
    return adb("shell", cmd)


def say(*what):
    print(*what, flush=True)


def check(name: str, ok, detail=""):
    """One thing the test looked at. It goes on after a miss: the rest still tells something."""
    results[name] = bool(ok)
    if not ok:
        failed.append(name)
    say(("ok   " if ok else "MISS ") + name, detail)


def shot(name: str, display: str = ""):
    png = subprocess.run(["adb", "exec-out", "screencap", "-p", *(["-d", display] if display else [])], capture_output=True, timeout=60).stdout
    img = cv2.imdecode(np.frombuffer(png, np.uint8), 1)
    if img is None:
        return say("no screenshot for", name)
    scale = 720 / max(img.shape[:2])
    cv2.imwrite(str(out / f"{'lite' if lite else 'full'}-{name}.jpg"), cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 60])


def ev(expr: str):
    """Runs JavaScript in the app's page, through the WebView's debugging port (debug builds only)."""
    try:
        pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=5))
        page = next(p for p in pages if p["type"] == "page" and "appassets" in p["url"])
        ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=10, suppress_origin=True)
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": expr, "returnByValue": True}}))
        while (m := json.loads(ws.recv())).get("id") != 1:
            pass
        ws.close()
        return m["result"]["result"].get("value")
    except Exception:
        return None


def wait(what: str, look, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        if (v := look()):
            return v
        time.sleep(0.5)
    say("timed out waiting for", what)


def call(slot: str, *args):
    ev(f"CatlasHost.call({json.dumps(slot)}, {json.dumps(json.dumps(list(args)))})")


def logcat(pattern: str) -> list[str]:
    return [line for line in adb("logcat", "-d", "-s", "Catlas:V").splitlines() if re.search(pattern, line)]


def tap_text(*labels) -> bool:
    """Presses a button of another app's screen, by what it says: Android's own question about the screen."""
    shell("uiautomator dump /sdcard/ui.xml")
    xml = shell("cat /sdcard/ui.xml")
    for label in labels:
        if (m := re.search(r'text="%s"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"' % re.escape(label), xml, re.I)):
            x1, y1, x2, y2 = map(int, m.groups())
            shell(f"input tap {(x1 + x2) // 2} {(y1 + y2) // 2}")
            return True
    return False


# ---------- a made-up map in the app's folder, and a walk across it as the game would show it ----------
w, h = map(int, re.search(r"(\d+)x(\d+)", shell("wm size")).groups())
W, H = max(w, h), min(w, h)  # the game is played with the screen on its side
density = int(re.search(r"(\d+)", shell("wm density")).group(1)) / 160
say(f"screen {W}x{H}, density {density}, Android {shell('getprop ro.build.version.release').strip()}")
work = out / ("work-lite" if lite else "work")
data = work / "files" / "catlas" / "data"
data.mkdir(parents=True)
MAP = fake_map()
cv2.imwrite(str(data / "map.png"), MAP)
tiles.make_tiles(str(data / "map.png"), str(data / "tiles"))
(data / "markers.json").write_text(json.dumps(
    [{"id": "near", "type": "Common Chest", "x": 905.0, "y": 705.0}, {"id": "far", "type": "Anemoculus", "x": 2000.0, "y": 1500.0}]))
game = work / "files" / "game"
game.mkdir()
s = H / 1080
size, left, top = round(276 * s), round(161 * s), round(17 * s)  # a phone's minimap, see droid.RECT
for i in range(40):  # east, past the chest, and back: 3 map px a picture
    at = (800 + 3 * (i if i < 20 else 40 - i), 700)
    mm = fake_minimap(MAP, *at, 182 / 218)
    cv2.fillPoly(mm, [(_ARROW + 109).round().astype(np.int32)], (255, 250, 20), cv2.LINE_AA)
    cv2.polylines(mm, [np.array([(104, 29), (104, 17), (114, 29), (114, 17)])], False, (255, 255, 255), 2, cv2.LINE_AA)
    img = np.full((H, W, 3), 60, np.uint8)
    cv2.putText(img, "not the game: pictures for the test", (W // 4, H // 2), cv2.FONT_HERSHEY_SIMPLEX, 1.5 * s, (130, 130, 130), 2, cv2.LINE_AA)
    img[top:top + size, left:left + size] = cv2.resize(mm, (size, size), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(game / f"{i:03}.png"), img)
with tarfile.open(work / "files.tar", "w") as tar:
    tar.add(work / "files", "files")

say(adb("install", "-r", "-g", apk, timeout=300).strip())
for op in ("PROJECT_MEDIA", "SYSTEM_ALERT_WINDOW"):  # Android's two questions, answered ahead: nobody is there to press yes
    shell(f"appops set {PKG} {op} allow")
with open(work / "files.tar", "rb") as f:
    say(adb("exec-in", "run-as", PKG, "tar", "-xf", "-", stdin=f).strip())
check("the test's map is in the app's folder", "map.png" in shell(f"run-as {PKG} ls files/catlas/data"))
adb("logcat", "-c")

# ---------- first start: the real page in Android's WebView, with the PC app's Python behind it ----------
started = time.time()
shell(f"am start -n {PKG}/dev.bu9abi.catlas.MainActivity")
pid = wait("the app", lambda: shell(f"pidof {PKG}").strip())
adb("forward", f"tcp:{PORT}", f"localabstract:webview_devtools_remote_{pid}")
lang = wait("the page", lambda: ev("!!document.getElementById('langPage') && !document.getElementById('langPage').hidden"), 240)
check("the page comes up and asks for a language", lang, f"after {time.time() - started:.0f} s")
shot("1-language")
ev("document.querySelector('#langList [lang=en]').click()")
time.sleep(1)
shot("2-hello")
ev("document.getElementById('helloOk').click()")
check("setup opens", wait("setup", lambda: ev("!document.getElementById('setup').hidden"), 120))
shot("3-setup")
ev("document.getElementById('setupClose').click()")
check("the map is drawn and the tracker has read it", wait("the index", lambda: ev("document.getElementById('loader').classList.contains('done')"), 240))
say("about:", ev("JSON.stringify(last.about)"), "| page errors so far:", [line[-160:] for line in adb("logcat", "-d", "-s", "chromium:E").splitlines()[-5:]])
time.sleep(2)
shot("4-map")

# ---------- Start: Android gives the screen, the page floats over the game, the tracker finds you ----------
call("setOption", "mode", "nearby")  # the badge over the game
call("setOption", "autoCollect", "false")  # the chest is claimed by a touch below, not by walking past it
time.sleep(1)
ev("document.getElementById('goTop').click()")
time.sleep(3)
if not logcat("screen capture:"):  # this Android asks all the same
    say("Android's question about the screen:", tap_text("Start now", "Start", "Share screen", "Share entire screen", "Start recording"))
capture = wait("the capture", lambda: logcat("screen capture:"), 30)
check("Android's screen capture starts", capture, capture[-1][-40:] if capture else "")
check("its service is running, with a notification", "TrackService" in shell(f"dumpsys activity services {PKG}"))
shell("input keyevent KEYCODE_HOME")
time.sleep(3)
floating = ev("document.body.classList.contains('pip')")
if lite:
    check("Lite: leaving does not make a floating window", not floating)
else:
    check("Full: leaving makes the page a floating window", floating, str(logcat("shown")[-2:]))
shell(f"am start -n {GAME}")
tracking = wait("a fix", lambda: ev("last.status && last.status[0] === 'tracking'"), 120)
check("the tracker finds you on the captured screen", tracking, str(ev("JSON.stringify(last.status)")))
time.sleep(4)
shot("5-over-the-game")
if not lite:
    check("the floating map follows you", ev("map.hasLayer(player) && follow"), str(ev("JSON.stringify([map.getZoom(), map.getSize()])")))

# ---------- the badge over the game: it shows next to the chest and claims at a touch ----------
badge = wait("the badge", lambda: logcat("badge at"), 60)
check("the badge shows over the game", badge and "Catlas badge" in shell("dumpsys window windows"), badge[-1][-30:] if badge else "")
if badge:
    x, y = map(int, re.search(r"badge at (\d+),(\d+)", badge[-1]).groups())
    shot("6-badge")
    shell(f"input tap {x + round(100 * density)} {y + round(30 * density)}")  # the Claim button: right of the icon
    claimed = wait("the claim", lambda: "near" in shell(f"run-as {PKG} cat files/catlas/claimed.json"), 20)
    check("a touch on the badge claims the chest", claimed, shell(f"run-as {PKG} ls files/catlas"))
    check("the game stays in front", "FakeGameActivity" in shell("dumpsys activity activities | grep -E 'ResumedActivity|mFocusedApp'"))
if not lite:  # close the floating window: tracking goes on for the badge
    shell(f"am start -n {PKG}/dev.bu9abi.catlas.MainActivity")
    time.sleep(3)
    check("a touch on the floating window opens Catlas again", not ev("document.body.classList.contains('pip')"), str(logcat("shown")[-1:]))
    shot("7-back-in-catlas")

# ---------- two screens: Catlas goes to the second one and follows from there ----------
shell(f"am start -n {PKG}/dev.bu9abi.catlas.MainActivity")
time.sleep(2)
shell("settings put global overlay_display_devices 1240x1080/320")
time.sleep(4)
call("setOption", "twoScreens", "true")
moved = wait("the move", lambda: [line for line in logcat("shown beside on screen") if not line.rstrip().endswith("screen 0")], 20)
check("Catlas moves to the second screen", moved, str(logcat("shown|other screen")[-3:]))
check("the switch stays on", ev("cfg.opts.twoScreens"))
shell(f"am start --display 0 -n {GAME}")
time.sleep(6)
check("it goes on following from there", ev("last.status && last.status[0] === 'tracking'"), str(ev("JSON.stringify(last.status)")))
shot("8-game-screen")
if moved:
    shot("9-second-screen", re.search(r"screen (\d+)", moved[-1]).group(1))
shell("settings put global overlay_display_devices null")
time.sleep(3)

# ---------- Stop ends the capture ----------
call("stop")
time.sleep(3)
check("Stop ends the screen capture", "TrackService" not in shell(f"dumpsys activity services {PKG}"))
say("the app's own log:")
say(shell(f"run-as {PKG} sh -c 'tail -n 25 files/catlas/logs/*.log'"))
say("from Android's log:")
say("\n".join(line[-220:] for line in adb("logcat", "-d", "-s", "Catlas:V", "AndroidRuntime:E", "python.stderr:V").splitlines()[-60:]))
shell(f"am force-stop {PKG}")
say("RESULT", json.dumps({"flavor": "lite" if lite else "full", "failed": failed, "checks": results}))
sys.exit(1 if failed else 0)
