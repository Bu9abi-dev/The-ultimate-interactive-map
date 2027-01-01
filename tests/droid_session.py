"""A session of the Android app without Android: ultimap.droid on the stand-in for PySide6 that the APK brings, a made-up
map, and a host that plays the Kotlin side and a phone's screen. tests/test_droid.py runs it and reads what it prints.

Usage: python tests/droid_session.py <empty folder> <full|lite>, with android/app/src/main/python first on PYTHONPATH."""
import http.client
import http.server
import json
import logging
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import PySide6  # noqa: E402

assert PySide6.__version__ == "android", "the stand-in must come before the real PySide6 on the path"
from tools.make_demo import fake_map, fake_minimap  # noqa: E402
from ultimap import droid, tiles  # noqa: E402
from ultimap.tracker import _ARROW  # noqa: E402

home, lite = Path(sys.argv[1]), sys.argv[2] == "lite"
data = home / "catlas" / "data"
data.mkdir(parents=True)
(home / "cache").mkdir()
MAP = fake_map()
cv2.imwrite(str(data / "map.png"), MAP)
tiles.make_tiles(str(data / "map.png"), str(data / "tiles"))
(data / "markers.json").write_text(json.dumps(
    [{"id": "near", "type": "Common Chest", "icon": "icons/17.png", "x": 905.0, "y": 705.0}, {"id": "far", "type": "Anemoculus", "x": 2000.0, "y": 1500.0}]))


def offline(*args, **kwargs):
    raise OSError("no network in this test")


urllib.request.urlopen = offline
problems = []
handler = logging.Handler(logging.ERROR)
handler.emit = lambda r: problems.append(r.getMessage() + (f": {r.exc_info[1]!r}" if r.exc_info else ""))
logging.getLogger("ultimap").addHandler(handler)


class Frame:
    def __init__(self, corner, screen):
        self.data = cv2.cvtColor(corner, cv2.COLOR_BGR2RGBA).tobytes()
        self.h, self.w = corner.shape[:2]
        self.width, self.height = screen


class Host:
    """What the Kotlin object Host is to droid.py."""

    def __init__(self):
        self.js_calls, self.other, self.shown, self.files = [], [], None, {}  # shown: the badge over the game
        self.screen, self.at, self.layout, self.url, self.screens = False, None, (276, (161, 17)), None, 1
        self.badges, self.blank, self.shade = [], False, 60  # every badge as it was sent; blank: another app is on the screen, this grey
        self.pictures, self.blind = 0, False  # pictures read for the app; blind: a file that is no picture
        self.nets = []  # this device's networks: [interface, address]

    def __getattr__(self, name):
        return lambda *args: self.other.append((name, args))

    def js(self, code):
        fn = code.partition("(")[0]
        self.js_calls.append((fn, json.loads("[" + code[len(fn) + 1:-1] + "]")))

    def load(self, url):
        self.url = url
        return True

    def night(self):
        return False

    def device(self):
        return "Android 14, test phone"

    def clipboard(self):
        return ""

    def addresses(self):
        return json.dumps(self.nets)

    def capturing(self):
        return self.screen

    def askScreen(self, overlay, *texts):
        self.other.append(("askScreen", (overlay,)))
        self.screen = True
        droid.event("screen", "[true]")

    def stopScreen(self):
        self.other.append(("stopScreen", ()))
        self.screen = False

    def grab(self):
        """The top left of a phone's screen, a third of its height: the minimap with its arrow and N, where this phone has it."""
        if not self.screen or self.at is None:
            return None
        size, (left, top) = self.layout
        mm = fake_minimap(MAP, *self.at, 182 / 218)
        cv2.fillPoly(mm, [(_ARROW + 109).round().astype(np.int32)], (255, 250, 20), cv2.LINE_AA)
        cv2.polylines(mm, [np.array([(104, 29), (104, 17), (114, 29), (114, 17)])], False, (255, 255, 255), 2, cv2.LINE_AA)
        img = np.full((360, 648, 3), self.shade, np.uint8)
        if not self.blank:
            img[top:top + size, left:left + size] = cv2.resize(mm, (size, size), interpolation=cv2.INTER_AREA)
        if lite:  # it captures at 720 px of height
            img = cv2.resize(img, (432, 240), interpolation=cv2.INTER_AREA)
        return Frame(img, (1600, 720) if lite else (2400, 1080))

    def picture(self, data):
        """Android reads a picture file for the app, as the screen comes: red, green, blue, alpha."""
        img = None if self.blind else cv2.imdecode(np.frombuffer(bytes(data), np.uint8), cv2.IMREAD_COLOR)
        self.pictures += img is not None
        return None if img is None else Frame(img, img.shape[1::-1])

    def badge(self, text):
        self.badges.append(text)
        self.shown = json.loads(text)

    def displays(self):
        return self.screens

    def otherScreen(self):
        self.other.append(("otherScreen", ()))
        return self.screens > 1

    def saveAs(self, what, name, mime):
        droid.event("created", json.dumps([what, "content://picked/" + name, name]))

    def deliver(self, path, uri):
        self.files[uri] = Path(path).read_bytes()
        return True

    def last(self, fn):
        return next((a for f, a in reversed(self.js_calls) if f == fn), None)


def wait(what, check, seconds=30):
    end = time.monotonic() + seconds
    while not check():
        if time.monotonic() > end:
            raise SystemExit(f"timed out waiting for {what}; problems: {problems}; last calls: {host.js_calls[-8:]} {host.other[-8:]}")
        time.sleep(0.02)


def walk(steps, check):
    """Go east, a few map px a frame, until check() holds."""
    for _ in range(steps):
        host.at = (host.at[0] + 3, host.at[1])
        time.sleep(0.25 if lite else 0.12)
        if check():
            return
    raise SystemExit(f"walked {steps} steps in vain; {win().opts['mode']} {win().nearby} {win().closest} {win().stale} {host.shown} {win().badge.slots} {win().badge.up}; problems: {problems}; at: {host.at} {win().pos} {win().cap['state']}; rect: {win().worker and win().worker.source.rect}")


win = lambda: droid.WINDOW
player = lambda: win().pos
found = lambda: player() and abs(player()[0] - host.at[0]) < 6 and abs(player()[1] - host.at[1]) < 6 and win().cap["state"] == "tracking"
out, host = {}, Host()
threading.Thread(target=droid.main, args=(host, str(home), str(home / "cache"), "de_DE", lite), daemon=True).start()

# the page: made for the WebView, in the phone's language, and told everything once it says it is ready
wait("the page", lambda: host.url)
page = (home / "catlas" / "index.html").read_text(encoding="utf-8")
out["url"], out["page"] = host.url, [s in page for s in ("phone.js", "android.js", "android.css", "window.ANDROID", droid.SITE, '"lang": "de"')]
out["qt_left"] = "qwebchannel" in page
droid.call("ready", "[]")
droid.call("noSuchSlot", "[]")
droid.call("installUpdate", "[]")  # the PC's. Not from here
droid.call("__init__", "[]")
wait("the map", lambda: host.last("init") and host.last("setMarkers"))
out["tiles"] = host.last("init")[0]["tileUrl"]
out["hello"] = bool(host.last("showHello"))
wait("the index", lambda: host.last("setProgress") and host.last("setProgress")[1] == 1.0)

# HoYoLAB's map art is WebP, which the OpenCV in the APK can't read: Android reads it. An unread map must not be saved as an empty one
tile, box, read = cv2.imencode(".webp", MAP[:256, :256])[1].tobytes(), {"padding": [0, 0], "original_map_size": [1024, 512]}, host.pictures
art = droid.importer.stitch(box, lambda tx, ty: tile)
out["art"] = [list(art.shape), float(np.abs(art[:, :256].astype(int) - MAP[:256, :256]).mean()) < 8, host.pictures - read, read]
host.blind = True
try:
    droid.importer.stitch(box, lambda tx, ty: tile)
except RuntimeError as e:
    out["art"].append(str(e))
host.blind = False

# tracking: Android is asked for the screen, the minimap is where the one measured phone has it
droid.call("setOption", '["mode", "nearby"]')
droid.call("setOption", '["autoCollect", "false"]')  # the chest is claimed on the badge below, not by walking past it
droid.call("helloDone", "[]")
host.at = (800, 700)
droid.call("startWindow", '["Genshin Impact"]')
wait("the screen", lambda: host.screen)
droid.event("shown", '["gone"]')  # the person goes over to the game
walk(40, found)
out["found"], out["size"] = True, win().cap["stats"].get("size") or wait("stats", lambda: win().cap["stats"].get("size")) or win().cap["stats"]["size"]
out["asked_overlay"] = [a for n, a in host.other if n == "askScreen"][-1][0]
out["held"] = sorted(win().held)  # the page isn't on the screen: it is told nothing, the last of each waits

# the badge over the game, with buttons: walk up to the chest and claim it there
walk(40, lambda: (host.shown or {}).get("slots"))
out["badge"] = {k: host.shown[k] for k in ("claim", "skip", "spot")} | {"ids": [s["id"] for s in host.shown["slots"]]}
out["blink"] = [len(host.shown["blink"]), host.shown["blink"][-1], host.shown["blinkMs"]]  # how a claim blinks there: the PC's own numbers
for _ in range(6):  # more fixes beside it: the badge is not sent again, or a finger on it would lose its touch
    walk(1, lambda: True)
out["badge_sent_once"] = all(a != b for a, b in zip(host.badges, host.badges[1:]))

# Experimental: the chest is also a pin on the game's own minimap, where the screen capture reads. It is where the chest is,
# it goes at once when the tracker misses, and it comes back with the next fixes
mini = lambda: [a[0] != "null" and json.loads(a[0]) for n, a in host.other if n == "minimap"]
droid.call("setOption", '["mode", "full"]')
wait("the pin on the minimap", lambda: mini() and mini()[-1] and mini()[-1]["pins"])
m, (x, y), (x0, y0, side, _) = mini()[-1], player(), win().worker.source.rect
u, pin = win().scale * (720 if lite else 1080) / 1080, mini()[-1]["pins"][0]
out["minimap"] = [max(abs(a - b) for a, b in zip(m["at"], (x0, y0, side))) < 0.2, abs(pin[0] - side / 2 - (905 - x) / u) < 8, abs(pin[1] - side / 2 - (705 - y) / u) < 8,
                  pin[5:], len(m["pins"]), m["line"], m["hop"]]
host.blank = True
wait("the minimap free again", lambda: mini()[-1] is False, 10)
host.blank = False
wait("the pin back", lambda: mini()[-1] and mini()[-1]["pins"], 20)
droid.call("setOption", '["mode", "nearby"]')
wait("no pins in Medium", lambda: mini()[-1] is False, 10)
wait("the badge back", lambda: (host.shown or {}).get("slots"), 20)
droid.event("badge", '["claim", "far"]')  # not what the badge shows: a touch claims only that
droid.event("badge", '["claim", "near"]')
wait("the claim", lambda: "near" in win().db.claimed)
out["only_the_shown"] = "far" not in win().db.claimed
out["badge_done"] = [s["done"] for s in host.shown["slots"]]
wait("the badge to go", lambda: not host.shown, 5)
# a finger drags the badge: where it is dropped is its place from then on, as the Position setting. Only a place counts as one
droid.event("badge", '["spot", "right 1700 400"]')
droid.event("badge", '["spot", "up 1 2"]')
wait("the badge's new place", lambda: win().opts["spot"] == "right 1700 400")
out["moved"] = [win().badge.spot, list(droid.app.spot_at(win().badge.spot))]
out["modes"] = sorted(droid.MODES["full"])

# another phone: a camera cutout pushes the minimap right, and it is larger
host.layout = (300, (236, 30))
walk(60, lambda: found() and abs(win().worker.source.rect[2] - 300) < 12)
out["layout"] = [round(v) for v in win().worker.source.rect]

# a slow or hot device, ten seconds in a row: said once, and only by the full app, which has a lighter one to offer.
# Over the game nobody reads that, so it waits until the person is back in Catlas
for _ in range(30):
    droid.PySide6.post(lambda: win().on_stats({**win().cap["stats"], "fixes": 5, "ms": 90}))
wait("the slow pictures to be counted", lambda: win().slow < 0 or lite and win().slow >= 10)

# back in the app: what waited arrives, in order, and tracking rests while our own page covers the screen
before = len(host.js_calls)
droid.event("shown", '["full"]')
wait("the page to catch up", lambda: len(host.js_calls) > before and not win().held)
late = [f for f, _ in host.js_calls[before:]]
out["slow"] = [a[0]["k"] for f, a in host.js_calls[before:] if f == "toast" and isinstance(a[0], dict)]
out["caught_up"] = ["setClaimed" in late, "toastUndo" in late, late.index("setClaimed") < late.index("setPlayer"), late.count("setPlayer")]

# the map over the game: the page itself floats there, small. Full does that unless switched off, Lite only when switched on.
# It is told where you are as you walk, and the game behind it is still tracked
out["floats"] = [a[0] for n, a in host.other if n == "pip"][-1]
droid.event("shown", '["beside"]')
before = len(host.js_calls)
walk(30, lambda: found() and sum(f == "setPlayer" for f, _ in host.js_calls[before:]) > 3)
# the floating map dragged onto the game's minimap: nothing is read from under it, tracking rests and the map says why.
# Dragged off again, it goes on
(W, H), k = ((1600, 720), 720 / 1080) if lite else ((2400, 1080), 1)
droid.event("float", json.dumps([round(400 * k), round(250 * k), round(300 * k), round(300 * k), W, H]))  # its corner on the minimap's corner
wait("tracking to rest", lambda: win().over and win().cap["state"] == "paused")
out["over"], was = [json.loads(win().cap["shown"][1])["k"], host.last("ANDROID.over")], player()
host.at = (host.at[0] + 30, host.at[1])
time.sleep(1.5)
out["over"].append(player() == was)
droid.event("float", json.dumps([W - round(320 * k), H - round(320 * k), round(300 * k), round(300 * k), W, H]))
wait("tracking to go on", lambda: not win().over and found(), 20)
out["over"].append(host.last("ANDROID.over"))
droid.event("float", "[]")
droid.call("setOption", '["popout", "%s"]' % ("true" if lite else "false"))
floats = lambda: [a[0] for n, a in host.other if n == "pip"][-1]
wait("the switch", lambda: win().opts["popout"] is lite and floats() is lite)  # the host is told a moment after the option is set
out["floats_after"] = floats()

# a copy of the claims goes where the person picked; diagnostics too, with the minimap's corner and never the whole screen
droid.call("exportClaims", "[]")
wait("the copy", lambda: len(host.files) == 1)
out["copy"] = json.loads(next(iter(host.files.values())))
droid.call("saveDiagnostics", "[true]")
wait("diagnostics", lambda: len(host.files) == 2)
import io, zipfile  # noqa: E402,E401
z = zipfile.ZipFile(io.BytesIO(list(host.files.values())[1]))
frame = cv2.imdecode(np.frombuffer(z.read("frame.jpg"), np.uint8), 1)
out["diag"] = [sorted(n for n in z.namelist() if not n.startswith("logs/")), list(frame.shape[:2]), json.loads(z.read("diagnostics.json"))["android"]]
out["toasts"] = [a[0]["k"] for f, a in host.js_calls if f == "toast" and isinstance(a[0], dict)][-2:]

# a file comes back in, under its name
back = home / "cache" / "skipped.json"
back.write_text('["far"]')
droid.event("opened", json.dumps(["claims", [str(back)]]))
wait("the import", lambda: "far" in win().db.skipped)
out["picked_file_gone"] = not back.exists()
# a whole file from a PC: its profile and settings arrive, but not its hotkeys or what it draws over the game
mode = win().opts["mode"]
back = home / "cache" / "catlas.json"
back.write_text(json.dumps({"claimed": [], "skipped": [], "device": "pc", "profile": "Main", "profiles": {"Main": {"claimed": ["far"]}, "Alt": {"skipped": ["near"]}},
                            "settings": {"mode": "custom", "hideClaimed": "true", "hotkey/claim": "f1", "theme": "dark"}}))
droid.event("opened", json.dumps(["claims", [str(back)]]))
wait("the whole file", lambda: "far" in win().db.claimed and win().opts["dark"])
out["whole"] = [list(win().profiles), win().opts["mode"] == mode, win().opts["hideClaimed"], droid.app.HOTKEYS["claim"]]
droid.call("undo", "[]")
wait("its undo", lambda: "far" not in win().db.claimed and not win().opts["hideClaimed"])  # the settings go back after the claims
out["whole_undone"] = [win().profiles, win().opts["hideClaimed"], sorted(win().db.skipped)]

# another app is on the screen: after a minute Catlas looks less often, and after half an hour it stops by itself
droid.event("shown", '["gone"]')
host.blank = True
wait("the game to go", lambda: win().cap["state"] in ("paused", "searching"))
win().seen -= 100
wait("the rest", lambda: win().worker.source.rare)
# it goes on looking, less often, and shows what it sees each time: nothing may raise meanwhile (problems)
previews = []
win().worker.preview.connect(previews.append)
for host.shade in (120, 180):
    wait("a picture of what it sees", lambda: len(previews) * 60 + 60 >= host.shade, 8)
host.shade = 60
out["rare_previews"] = len(previews)
win().seen -= droid.GIVE_UP
wait("giving up", lambda: not win().worker and not host.screen, 15)
out["gave_up"] = [win().cap["state"], json.loads(win().cap["shown"][1])["k"]]  # the page isn't on the screen: it is told once it is
host.blank = False
droid.call("startWindow", '["Genshin Impact"]')
wait("the screen again", lambda: host.screen and win().worker)

# Android takes the screen away: tracking ends and says so. Stop ends the capture
droid.event("screen_gone", "[]")
wait("the end", lambda: not win().worker and not host.screen)
out["ended"] = win().cap["state"]
droid.call("startWindow", '["Genshin Impact"]')
wait("the screen again", lambda: host.screen and win().worker)
droid.call("stop", "[]")
wait("stop", lambda: not host.screen and not win().worker)
out["after_stop"] = [win().title, droid.app.is_foreground(win().title)]  # no badge now: what is on the screen may be anything

# two screens: a phone has no other one, and says so. On a Thor Catlas goes over to it, and nothing floats
droid.event("shown", '["full"]')
droid.call("setOption", '["popout", "true"]')
droid.call("setOption", '["twoScreens", "true"]')
wait("the answer", lambda: any(f == "toast" and a[0].get("k") == "android.oneScreen" for f, a in host.js_calls[-4:]))
out["one_screen"] = win().opts["twoScreens"]
host.screens = 2
droid.call("setOption", '["twoScreens", "true"]')
wait("the other screen", lambda: win().opts["twoScreens"])
moves = len([1 for n, _ in host.other if n == "otherScreen"])
droid.call("startWindow", '["Genshin Impact"]')
wait("the screen once more", lambda: host.screen and win().worker)
out["two_screens"] = [len([1 for n, _ in host.other if n == "otherScreen"]) > moves, [a[0] for n, a in host.other if n == "pip"][-1]]
droid.call("stop", "[]")
wait("stop", lambda: not host.screen and not win().worker)

# a second phone as the map: off until asked for. Its link has this device's address on the Wi-Fi, or on its own hotspot
out["phone_off"] = [bool(win().phone.server), host.last("setPhone")[0]["on"], droid.lan_ip()]
host.nets = [["rmnet_data0", "10.40.1.7"], ["wlan0", "192.168.1.23"]]
droid.call("setPhone", "[true]")
wait("the link", lambda: host.last("setPhone")[0]["on"])
port, code, link = win().phone.server.server_port, win().phone.code, host.last("setPhone")[0]
out["phone_link"] = [link["url"] == f"http://192.168.1.23:{port}/{code}/", link["qr"][:18]]
host.nets.append(["swlan0", "192.168.214.71"])
out["hotspot"] = droid.lan_ip()


def ask(path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    c.request("POST" if body else "GET", path, body)
    return c.getresponse()


# the other phone's browser gets the page in this one's language, and nothing without the link's code
page = ask(f"/{code}/").read().decode()
out["phone_page"] = [s in page for s in (f'<base href="/{code}/">', "phone.js", "android.js", "Catlas auf dem Handy mit dem Spiel")]
out["phone_code"] = [ask(path).status for path in ("/", "/wrong/", f"/{code}x/events")]
# while you play, this device's own page can't be seen: the other phone is told where you are all the same
droid.event("shown", '["gone"]')
droid.call("startWindow", '["Genshin Impact"]')
wait("the screen for the phone", lambda: host.screen and win().worker and found())
stream, got = ask(f"/{code}/events"), {}
while "setPlayer" not in got:
    line = stream.readline().decode()
    if line.startswith("data: ["):
        got[json.loads(line[6:])[0]] = json.loads(line[6:])[1:]
tile = got["init"][0]["tileUrl"]  # the map's files come from this server, not from the WebView's addresses
out["phone_links"] = [fn for fn, args in got.items() if droid.SITE in json.dumps(args)]
some = next((win().phone.data / tile[5:]).parents[1].rglob("*.jpg")).relative_to(win().phone.data).as_posix()
out["phone_gets"] = [tile.startswith("data/"), ask(f"/{code}/data/{some}").read()[:3] == b"\xff\xd8\xff", {"init", "setMarkers", "setOpts"} <= set(got),
                     abs(got["setPlayer"][0] - host.at[0]) < 6, len(win().phone.phones)]
# what is tapped there is claimed here
was = "far" in win().db.claimed
out["phone_claims"] = [was, ask(f"/{code}/call/toggleClaim", '["far"]').status]
wait("the claim", lambda: ("far" in win().db.claimed) is not was)
stream.close()
droid.event("shown", '["full"]')
droid.call("stop", "[]")
wait("stop", lambda: not host.screen and not win().worker)
droid.call("setPhone", "[false]")
wait("the phone map off", lambda: not host.last("setPhone")[0]["on"])

# a PC's QR code opens the app: it asks, and only about an address on a home network. On yes the map goes on and the PC is told
for where in ("8.8.8.8:80/abcdefghjk", "127.0.0.1:80/abcdefghjk", "192.168.1.999:80/abcdefghjk", "192.168.1.50:80/../x", "192.168.1.50:47830/abcdefghjk"):
    droid.event("pair", json.dumps([f"catlas://{where}/"]))
wait("the question", lambda: [1 for n, _ in host.other if n == "ask"])
out["pair_ask"] = [[a[0], "192.168.1.50" in a[1]] for n, a in host.other if n == "ask"]
told = []


class Pc(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        told.append([self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))])
        self.send_response(204)
        self.end_headers()


pc = http.server.HTTPServer(("127.0.0.1", 0), Pc)
threading.Thread(target=pc.serve_forever, daemon=True).start()
out["pair_link"] = win().pc
win().pc = f"http://127.0.0.1:{pc.server_port}/abcdefghjk/play"
droid.event("paired", "[]")
wait("the PC", lambda: told and host.last("toast")[0] == {"k": "android.pair.done", "p": {}})
out["pair_told"] = told == [["/abcdefghjk/play", [win().phone.server.server_port, win().phone.code]]]
out["pair_set"] = [win().opts["mode"], win().opts["popout"], win().opts["twoScreens"]]
droid.call("setPhone", "[false]")
wait("the phone map off again", lambda: not host.last("setPhone")[0]["on"])

# tracking switched off: no start, no index
droid.call("setOption", '["track", "false"]')
droid.call("startWindow", '["Genshin Impact"]')
droid.call("captureInfo", "[]")
n = len(host.js_calls)
wait("the answer", lambda: len(host.js_calls) > n)
out["off"] = [host.screen, win().tracker is None, win().opts["track"]]
out["settings"] = sorted(json.loads((home / "catlas" / "settings-ultimap-ultimap.json").read_text())["spot"].split())
out["phone_server"] = bool(win().phone.server)

# a map that an older build saved with nothing on it is made again at the next start; one with art on it stays
empty = data / "maps" / "7" / "tiles"
(empty / "0").mkdir(parents=True)
cv2.imwrite(str(empty / "0" / "0_0.jpg"), np.full((256, 256, 3), (35, 15, 15), np.uint8))
(empty / "meta.json").write_text("{}")
droid.forget_empty_maps()
out["empty_map"] = [(empty / "meta.json").exists(), (data / "tiles" / "meta.json").exists()]
out["problems"] = problems
print("RESULT " + json.dumps(out), flush=True)  # os._exit() below writes nothing out by itself
os._exit(0)
