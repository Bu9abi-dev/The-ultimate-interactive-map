"""The debug APK on an Android emulator, with a made-up map and pictures in the place of the game (FakeGameActivity).
Does the page come up in Android's WebView, does the screen capture reach the tracker, does the page float over the game,
does the badge show there and claim at a touch, does Catlas move to a second screen and go on following from there,
does a second phone get the map from it.
Lite is installed as a person installs it, so Android's question about notifications comes up and is answered there.

.github/workflows/android.yml runs it after the build and prints the screenshots into the job's log.

Usage: python tests/android_e2e.py <debug apk> <full|lite> <folder for screenshots>, with one emulator on adb."""
import base64
import http.server
import json
import re
import subprocess
import sys
import tarfile
import threading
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


def say(*what, **how):
    print(*what, flush=True, **how)


def check(name: str, ok, detail=""):
    """One thing the test looked at. It goes on after a miss: the rest still tells something."""
    results[name] = bool(ok)
    if not ok:
        failed.append(name)
    say(("ok   " if ok else "MISS ") + name, detail)


def shot(name: str, page=False):
    """The device's first screen, or with page=True the app's page as the WebView draws it, wherever that is."""
    time.sleep(1.5)  # the emulator draws slowly
    if page:
        data = base64.b64decode((cdp("Page.captureScreenshot", format="png") or {}).get("data", ""))
    else:
        data = subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True, timeout=60).stdout
    img = cv2.imdecode(np.frombuffer(data, np.uint8), 1) if data else None
    if img is None:
        return say("no screenshot for", name)
    scale = 720 / max(img.shape[:2])
    cv2.imwrite(str(out / f"{'lite' if lite else 'full'}-{name}.jpg"), cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 60])


def cdp(method: str, **params):
    """Asks the app's page something through the WebView's debugging port (debug builds only)."""
    try:
        pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=5))
        page = next(p for p in pages if p["type"] == "page" and "appassets" in p["url"])
        ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)
        ws.send(json.dumps({"id": 1, "method": method, "params": params}))
        while (m := json.loads(ws.recv())).get("id") != 1:
            pass
        ws.close()
        return m["result"]
    except Exception:
        return None


def ev(expr: str):
    """Runs JavaScript in the app's page."""
    return ((cdp("Runtime.evaluate", expression=expr, returnByValue=True) or {}).get("result") or {}).get("value")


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


def fixes() -> int:
    """How often the app's own log says it found the player: once every ten seconds while it does. The page can't be
    asked: where nothing floats, it isn't on the screen and is told nothing."""
    return len(re.findall(r"'fixes': [1-9]", adb("logcat", "-d", "-s", "python.stderr:V")))


def ended() -> list[str]:
    """What Android's log says about a process of ours that crashed, hung or was ended, if one did."""
    ours = re.escape(PKG)
    marks = rf"ANR in {ours}|Killing \d+:{ours}|Process {ours}\b.*has died|Process: {ours}, PID|>>> {ours} <<<"
    return [line[-230:] for line in adb("logcat", "-d", "-b", "main,system,crash").splitlines() if re.search(marks, line)][:24]


def overlay() -> tuple | None:
    """Where the emulator draws its second screen on the main one: x, y, width, height."""
    found = re.search(r"Overlay #\d+[^}\n]*\}:.*?mAttrs=\{\((-?\d+),(-?\d+)\)\((\d+)x(\d+)\)", shell("dumpsys window windows"), re.S)
    return tuple(map(int, found.groups())) if found else None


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
    [{"id": "near", "type": "Common Chest", "icon": "icons/17.png", "x": 905.0, "y": 705.0, "floorId": 7, "floorShort": "B2"},  # a floor below: the badge names it
     {"id": "far", "type": "Anemoculus", "x": 2000.0, "y": 1500.0}]))
game = work / "files" / "game"
game.mkdir()
s = H / 1080
size, left, top = round(276 * s), round(161 * s), round(17 * s)  # a phone's minimap, see droid.RECT
for i in range(300):  # east up to the chest, 3 map px a picture, and 130 s beside it, for all that is tried there; then from the start again
    at = (800 + 3 * min(i, 35), 700)
    mm = fake_minimap(MAP, *at, 182 / 218)
    cv2.fillPoly(mm, [(_ARROW + 109).round().astype(np.int32)], (255, 250, 20), cv2.LINE_AA)
    cv2.polylines(mm, [np.array([(104, 29), (104, 17), (114, 29), (114, 17)])], False, (255, 255, 255), 2, cv2.LINE_AA)
    img = np.full((H, W, 3), 60, np.uint8)
    cv2.putText(img, "not the game: pictures for the test", (W // 4, H // 2), cv2.FONT_HERSHEY_SIMPLEX, 1.5 * s, (130, 130, 130), 2, cv2.LINE_AA)
    img[top:top + size, left:left + size] = cv2.resize(mm, (size, size), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(game / f"{i:03}.png"), img)
with tarfile.open(work / "files.tar", "w") as tar:
    tar.add(work / "files", "files")

shell("settings put global overlay_display_devices null; wm user-rotation free; settings delete global hide_error_dialogs")  # as a fresh device
say(adb("install", "-r", *([] if lite else ["-g"]), apk, timeout=300).strip())  # -g: yes to notifications ahead. Lite is asked
for op in ("PROJECT_MEDIA", "SYSTEM_ALERT_WINDOW"):  # Android's two other questions, answered ahead: nobody is there to press yes
    shell(f"appops set {PKG} {op} allow")
shell("settings put secure immersive_mode_confirmations confirmed")  # or Android explains full screen, over the game's corner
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
red = re.search(r"webp: \(8, 8, 3\) \[(\d+), (\d+), (\d+)\]", adb("logcat", "-d", "-s", "python.stderr:V"))
check("Android reads WebP for the app, which HoYoLAB's map art is", red and int(red[1]) < 70 and int(red[3]) > 180, red[0] if red else str(logcat("webp")[-1:]))
shot("1-language")
ev("document.querySelector('#langList [lang=en]').click()")
time.sleep(1)
shot("2-hello")
ev("document.getElementById('helloOk').click()")
check("setup opens", wait("setup", lambda: ev("!document.getElementById('setup').hidden"), 120))
shot("3-setup")
check("no field has the keyboard up before anyone asked", ev("!document.activeElement.matches('.txt, .search')"), str(ev("document.activeElement.id")))
ev("document.getElementById('setupNext').click()")
check("setup asks: one screen or two, and has this phone's answer", ev("document.querySelector('#setup [name=how]:checked').value === 'one' && !document.querySelector('#setup section:not([hidden]) [name=how]').hidden"),
      str(ev("document.getElementById('setupTitle').textContent")))
shot("3-screens")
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
if lite:
    check("Android asks whether Catlas may show notifications", tap_text("Allow"))
    time.sleep(3)
if not logcat("screen capture:"):  # this Android asks all the same
    say("Android's question about the screen:", tap_text("Start now", "Start", "Share screen", "Share entire screen", "Start recording"))
capture = wait("the capture", lambda: logcat("screen capture:"), 30)
check("Android's screen capture starts", capture, capture[-1][-40:] if capture else "\n".join(ended() + [line[-200:] for line in adb("logcat", "-d", "-s", "Catlas:V", "AndroidRuntime:E", "python.stderr:V").splitlines()[-25:]]))
check("its service is running, with a notification", "TrackService" in shell(f"dumpsys activity services {PKG}"))
shell("input keyevent KEYCODE_HOME")
time.sleep(3)
floats = lambda: ev("document.body.classList.contains('pip')")
if lite:
    check("Lite: leaving does not make a floating window", not floats())
else:  # a busy emulator once took 5 s over it
    check("Full: leaving makes the page a floating window", wait("the floating window", floats, 20), str(logcat("shown")[-2:]))
shell(f"am start -n {GAME}")
check("the tracker finds you on the captured screen", wait("a fix", fixes, 120), str(ev("JSON.stringify(last.status)")))
time.sleep(4)
shot("5-over-the-game")
pinned = lambda: shell("dumpsys activity activities | grep -i -E 'mode=pinned|pinned.*Rect|mBounds=Rect' | head -8")
told = lambda: [line[-40:] for line in logcat(r"float \[")[-3:]]  # where the app itself says its floating window is


def floating() -> tuple | None:
    """The floating window's place on the screen, as Android lists it: ours is square and small."""
    rects = [tuple(map(int, r)) for r in re.findall(r"Rect\((\d+), (\d+) - (\d+), (\d+)\)", shell("dumpsys activity activities | grep -A 14 'mode=pinned'"))]
    return next((r for r in rects if 0 < r[2] - r[0] < W // 2 and abs((r[2] - r[0]) - (r[3] - r[1])) < 4), None)


if not lite:
    check("the floating map follows you", ev("map.hasLayer(player) && follow"), str(ev("JSON.stringify([map.getZoom(), map.getSize()])")))
    small = floating()
    check("it starts about as large as the game's minimap, not a third of the screen's height", small and (small[2] - small[0]) / density < 130,
          f"{small}, {(small[2] - small[0]) / density:.0f} dp of {H / density:.0f}" if small else pinned())
    say("where the app says it floats:", told())
    # the floating map dragged onto the game's minimap: the app would read its own map there. It rests and says so on that map.
    # Done here, before the badge is put anywhere: a drag that starts on the badge moves the badge
    said = lambda how: adb("logcat", "-d", "-s", "python.stderr:V").count(f"map is {how} the game's minimap")

    def drag(x1, y1, x2, y2, steps=50):
        """A finger's drag, its moves 12 ms apart, played by monkey. "input swipe" waits until each move is handled. That
        takes this emulator so long that Android sees a finger at rest when it lifts, and it sends a floating window that
        is dropped at rest to its right edge, wherever that was."""
        at = lambda i: f"{x1 + (x2 - x1) * i // steps},{y1 + (y2 - y1) * i // steps}"
        finger = lambda action, where: f"DispatchPointer(1,1,{action},{where},1,5,0,1,1,0,0)"  # 0 down, 2 move, 1 up
        moves = [line for i in range(1, steps + 1) for line in ("UserWait(12)", finger(2, at(i)))]
        script = out / "drag.txt"
        script.write_text("\n".join(["type= raw events", "count= 1", "speed= 1.0", "start data >>", finger(0, at(0)), *moves, finger(1, at(steps))]) + "\n")
        adb("push", str(script), "/data/local/tmp/drag.txt")
        return shell("monkey -f /data/local/tmp/drag.txt 1")

    def on_minimap():
        """Android lists the floating window there, and a second later still: not on its way back to another edge."""
        r = floating()
        time.sleep(1)
        return r and r == floating() and r[0] < left + size and r[2] > left and r[1] < top + size and r[3] > top

    check("on its way in, still as large as the screen, it is not taken for lying on the minimap", not said("on"), str(told()))
    if small:
        played = drag((small[0] + small[2]) // 2, (small[1] + small[3]) // 2, 150, top + size // 2)  # Android puts it at the left edge from there
        if not wait("the floating window on the minimap", on_minimap, 10):
            say("the test could not put the floating window on the minimap: what the app does there is not checked here.", floating(), played[-300:])
        else:
            over = wait("the app to see it", lambda: said("on"), 20)
            check("on the game's minimap the floating map stops tracking and says why", over and ev("document.body.classList.contains('over')"),
                  f"{floating()} {told()} {ev('JSON.stringify(last.status)')}")
            shot("5a-map-on-the-minimap")
            small, before = floating(), fixes()
            drag((small[0] + small[2]) // 2, (small[1] + small[3]) // 2, W - 150, H // 2)  # not by the bottom's middle: Android closes it there
            off = wait("the floating map off the minimap", lambda: said("off"), 20)
            check("dragged off it, tracking goes on", off and wait("a fix", lambda: fixes() > before, 40) and not ev("document.body.classList.contains('over')"),
                  f"{floating()} {told()}")

# ---------- Experimental: the chest as a pin on the game's own minimap, which the screen capture reads too ----------
call("setOption", "mode", "full")
drawn = lambda: "Catlas minimap" in shell("dumpsys window windows")
mini = wait("the pin on the minimap", lambda: logcat("minimap at") and drawn(), 60)
check("Experimental draws on the game's minimap", mini, str(logcat("minimap")[-2:]))
if mini:
    before = fixes()
    time.sleep(25)  # the app's log counts its fixes every ten seconds
    check("and the tracker goes on finding you under it", fixes() > before and drawn(), str([line[-60:] for line in logcat("minimap")[-3:]]))
    say("the drawing was put up", len(logcat("minimap at")), "time(s): once more for every time the tracker missed")
    shot("5b-on-the-minimap")
call("setOption", "mode", "nearby")
check("Medium takes it off the minimap", wait("the minimap free", lambda: not drawn(), 20))

# ---------- the badge over the game: it shows next to the chest and claims at a touch ----------
badge = wait("the badge", lambda: logcat("badge at"), 60)
check("the badge shows over the game", badge and "Catlas badge" in shell("dumpsys window windows"), badge[-1][-30:] if badge else "")
if badge:
    at = lambda: tuple(map(int, re.search(r"badge at (\d+),(\d+) (\d+)x(\d+)", logcat("badge at")[-1]).groups()))
    x, y, wide, high = at()
    shot("6-badge")
    check("Claim and Skip have their room beside the icon, with the floor's name under them", wide > 170 * density, f"{wide / density:.0f} x {high / density:.0f} dp")
    # a tap on its icon folds it to that icon, and another opens it
    shell(f"input tap {x + round(30 * density)} {y + round(30 * density)}")
    folded = wait("the badge folded", lambda: logcat("badge folded: true") and at()[2] < 80 * density, 10)
    check("a tap on its icon folds the badge to a bubble", folded, str(at()))
    shot("6b-badge-folded")
    x, y = at()[:2]
    shell(f"input tap {x + round(26 * density)} {y + round(26 * density)}")
    check("and a tap on the bubble opens it", wait("the badge open", lambda: logcat("badge folded: false") and at()[2] > 170 * density, 10), str(at()))
    # a finger drags it to the right half of the screen: it stays there, and that is the Position setting from then on
    x, y = at()[:2]
    shell(f"input swipe {x + round(30 * density)} {y + round(30 * density)} {W * 3 // 4} {H // 3} 1200")  # clear of the floating map, which starts in the bottom corner
    moved = wait("the badge dropped", lambda: logcat("badge dropped at") and at()[0] > W // 2, 10)
    saved = lambda: re.search(r'"spot":\s*"(right [^"]*)"', shell(f"run-as {PKG} cat files/catlas/settings-ultimap-ultimap.json"))
    check("a finger drags the badge to where it stays", moved and wait("its place saved", saved, 10), f"{at()} {logcat('badge dropped')[-1:]}")
    x, y = at()[:2]
    shot("6c-badge-moved")
    shell(f"input tap {x + round(100 * density)} {y + round(30 * density)}")  # the Claim button: right of the icon
    claimed = wait("the claim", lambda: "near" in shell(f"run-as {PKG} cat files/catlas/claimed.json"), 20)
    check("a touch on the badge claims the chest", claimed, shell(f"run-as {PKG} ls files/catlas"))
    check("the game stays in front", "FakeGameActivity" in shell("dumpsys activity activities | grep -E 'ResumedActivity|mFocusedApp'"))
if not lite:
    shell(f"am start -n {PKG}/dev.bu9abi.catlas.MainActivity")
    time.sleep(3)
    check("Catlas opens to full size again from the floating window", not ev("document.body.classList.contains('pip')"), str(logcat("shown")[-1:]))
    check("and the page is its own size, not zoomed", ev("visualViewport.scale === 1 && Math.abs(innerWidth - visualViewport.width) < 1"),
          str(ev("JSON.stringify([visualViewport.scale, innerWidth, innerHeight, screen.width, devicePixelRatio])")))
    shot("7-back-in-catlas")
    # the floating window closed with its X: the game should still be followed, for the badge
    shell("input keyevent KEYCODE_HOME")
    time.sleep(3)
    shell(f"am start -n {GAME}")
    time.sleep(3)
    say("the floating window, as Android lists it:", pinned())
    if (small := floating()):
        x1, y1, x2, y2 = small
        shell(f"input tap {(x1 + x2) // 2} {(y1 + y2) // 2}")  # its buttons come up, for a few seconds
        time.sleep(1)
        shell(f"input tap {x2 - round(24 * density)} {y1 + round(24 * density)}")  # the X in its corner
        time.sleep(5)
        before = fixes()
        if "mode=pinned" in pinned():
            say("the test could not close the floating window: what follows that is not checked")
        else:
            check("with the floating window closed the screen is still read", "TrackService" in shell(f"dumpsys activity services {PKG}"), str([line[-28:] for line in logcat("shown")[-3:]]))
            check("and the game is still followed", wait("a fix", lambda: fixes() > before, 40))
        shot("7b-floating-window-closed")

# ---------- two screens: Catlas goes to the second one and follows from there ----------
# As on an AYN Thor: the main screen is wide by nature, the second one is smaller. (With a main screen that has to turn
# for the game, this emulator left it upright and drew the game on its side once a second screen was there.)
shell("wm user-rotation lock 1")
shell(f"am start -n {PKG}/dev.bu9abi.catlas.MainActivity")
check("Catlas opens again", wait("the page", lambda: ev("typeof cfg === 'object' && !!cfg && document.getElementById('loader').classList.contains('done')"), 90))
shell("settings put global overlay_display_devices 1240x1080/320")
time.sleep(4)
# The emulator shows its second screen as a window at half size in the main screen's top left corner, over the game's
# minimap: dragged to the bottom right, where a second screen never is anyway
for _ in range(3):  # once the window stayed where it was, and the tracker saw no minimap
    at = overlay()
    x, y, w, h = at or (0, 0, 600, 600)
    if x > W // 3:
        break
    shell(f"input swipe {x + w // 2} {y + h // 2} {W - 300} {H - 180} 800")
    time.sleep(1.5)
    if not at:  # this Android doesn't say where it is: one try, as before
        break
say("the emulator's window for its second screen:", overlay())
call("setOption", "twoScreens", "true")
moved = wait("the move", lambda: [line for line in logcat("shown beside on screen") if not line.rstrip().endswith("screen 0")], 20)
check("Catlas moves to the second screen", moved, str(logcat("shown|other screen")[-3:]))
check("the switch stays on", ev("cfg.opts.twoScreens"))
check("the page is as wide as the second screen, not zoomed", ev("visualViewport.scale === 1 && Math.abs(innerWidth - visualViewport.width) < 1"),
      str(ev("JSON.stringify([visualViewport.scale, innerWidth, innerHeight, screen.width, devicePixelRatio])")))
before = fixes()
shell(f"am start --display 0 -n {GAME}")
check("it goes on following from there", wait("a fix", lambda: fixes() > before and ev("last.status && last.status[0] === 'tracking'"), 90), str(ev("JSON.stringify(last.status)")))
check("the map shows what Catlas reads", wait("the preview", lambda: ev("!document.getElementById('seen').hidden && document.querySelector('#seen img').naturalWidth > 0"), 20),
      str(ev("JSON.stringify([document.getElementById('seen').hidden, document.getElementById('seen').dataset.s])")))
shot("8-game-screen")
shot("9-second-screen", page=True)

# ---------- a second phone as the map: this machine plays that phone, through adb ----------
call("setPhone", True)
link = wait("the link", lambda: ev("last.phone && last.phone.on && last.phone.url"), 30) or ""
check("the map for a second phone is on, with a link to this device", re.fullmatch(r"http://[\d.]+:\d+/\w+/", link), link or str(ev("JSON.stringify(last.phone)")))
if link:
    code, there = link.split("/")[3], link.split("/")[2].split(":")[1]
    adb("forward", f"tcp:{PORT + 100}", f"tcp:{there}")
    here, told = f"http://127.0.0.1:{PORT + 100}/", set()
    try:
        page = urllib.request.urlopen(here + code + "/", timeout=20).read().decode()
        with urllib.request.urlopen(here + code + "/events", timeout=30) as stream:
            end = time.time() + 40
            while time.time() < end and not {"init", "setMarkers", "setPlayer"} <= told:
                line = stream.readline().decode()
                told |= {json.loads(line[6:])[0]} if line.startswith("data: [") else set()
    except OSError as e:
        page = str(e)
    check("the other phone's browser gets the page from the app", "phone.js" in page and "android.js" not in page, page[:120])
    check("and is told the map, the pins and where you are", {"init", "setMarkers", "setPlayer"} <= told, str(sorted(told)))
    try:
        urllib.request.urlopen(here + "nocode/", timeout=20)
        check("without the link's code there is nothing", False)
    except OSError as e:
        check("without the link's code there is nothing", getattr(e, "code", 0) == 404, str(e))
    call("setPhone", False)
    check("and it is off again", wait("off", lambda: ev("last.phone && !last.phone.on"), 20))
say("screens:", re.findall(r"mDisplayId=\d+|mCurrentOrientation=\d|DisplayDeviceInfo\{\"[^\"]*\"", shell("dumpsys display"))[:12])
shell("settings put global overlay_display_devices null; wm user-rotation free")
time.sleep(3)

# ---------- Stop ends the capture ----------
call("stop")
time.sleep(3)
check("Stop ends the screen capture", "TrackService" not in shell(f"dumpsys activity services {PKG}"))

# ---------- the QR code of Catlas on a PC: its link opens the app, which asks, and tells the PC where its map is ----------
told = []


class Pc(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        told.append([self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))])
        self.send_response(204)
        self.end_headers()


threading.Thread(target=http.server.HTTPServer(("127.0.0.1", PORT + 200), Pc).serve_forever, daemon=True).start()
shell(f"am start -a android.intent.action.VIEW -c android.intent.category.BROWSABLE -d catlas://10.0.2.2:{PORT + 200}/abcdefghjk/ {PKG}")  # 10.0.2.2: this machine, seen from the emulator
time.sleep(3)
shot("10-pair")
check("a PC's link asks first", not told and tap_text("Show it"))
wait("the PC to be told", lambda: told, 30)
at = json.loads(ev("JSON.stringify(last.phone)") or "{}").get("url") or ""
check("then the PC knows where the map is", told and told[0][0] == "/abcdefghjk/play" and at.endswith(":{}/{}/".format(*told[0][1])), f"{told} {at}")
check("the app ran through all of it in one piece", shell(f"pidof {PKG}").strip() == pid and not ended(), f"process {pid}, now {shell(f'pidof {PKG}').strip()}")
if (why := ended()):
    say("Android's log on that:", *why, sep="\n")
    say(shell("dumpsys activity lastanr | head -70"))
say("the app's own log:")
say(shell(f"run-as {PKG} sh -c 'tail -n 25 files/catlas/logs/*.log'"))
say("from Android's log:")
say("\n".join(line[-220:] for line in adb("logcat", "-d", "-s", "Catlas:V", "AndroidRuntime:E", "python.stderr:V").splitlines()[-60:]))
shell(f"am force-stop {PKG}")
say("RESULT", json.dumps({"flavor": "lite" if lite else "full", "failed": failed, "checks": results}))
sys.exit(1 if failed else 0)
