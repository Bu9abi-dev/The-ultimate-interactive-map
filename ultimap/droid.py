"""Catlas on Android: the PC app's own logic (app.MainWindow) with Android in the place of Windows and Qt.

The APK brings a stand-in for PySide6 (android/app/src/main/python/PySide6) that has signals, threads, timers and
settings, and draws nothing. The page runs in a WebView, the game's picture comes from Android's screen capture, and the
badge over the game is an Android view. All of that is behind `host`, the Kotlin object Host.

Three ways to see the map while you play. On a phone the page itself floats over the game, as Android's
picture-in-picture. On a device with two screens (an AYN Thor) Catlas sits on the other one, as it does on a PC's second
monitor. Or a second phone shows it in its browser (phone.py, as from the PC), and nothing is over the game.
Never imported on the PC."""
from __future__ import annotations

import base64
import ipaddress
import json
import math
import re
import sys
import threading
import time
import urllib.request
from functools import lru_cache
from pathlib import Path

import numpy as np
import PySide6
from PySide6.QtCore import QObject, QSettings, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFileDialog, QInputDialog

from . import app, i18n, importer, phone, tracker
from . import log as applog
from .app import HERE, MODES, VERSION, MainWindow, TrackWorker, map_dir, msg
from .capture import Source
from .markers import write_backup

log = applog.get("droid")
RELEASE = app.REPO + "/releases/tag/catlas-android-beta"  # the one pre-release every Android build replaces
SITE = "https://appassets.androidplatform.net/fs"  # the WebView's address for a file: the Kotlin side serves the app's own folders there
# Where the minimap is on a phone, at 1080 px of height: measured on one 20:9 phone. Other screens have it elsewhere,
# and TrackWorker.follow_layout finds it there within two seconds.
RECT = (161, 17, 276, 276)
LATEST = ("setPlayer", "setNearby", "setStatus", "setCapInfo", "setPreview", "setProgress")  # page functions of which only the last call counts
EVENTS = ("shown", "screen", "screen_gone", "created", "opened", "text", "badge", "night", "float", "pair", "paired")  # what the Kotlin side may tell us
HOST = None  # the Kotlin object Host; main() sets both
WINDOW: "Droid | None" = None
GIVE_UP = 1800  # seconds without a fix after which tracking stops: the capture shows every app, and costs battery
OVER = MODES["full"]  # what shows in windows of its own over the game: Android has to allow those. The floating map is the app itself
SLOW = 60  # ms a picture: above that, ten seconds in a row, following you is heavy work for this device (a fast phone takes 25)
PC = re.compile(rf"catlas://((\d+(?:\.\d+){{3}}):\d{{1,5}}/{phone.CODE.pattern}/)")  # the link behind a PC's QR code, see phone.play_page
# The page's buttons for these are hidden here: they are the PC's (its updater, its hotkeys)
PC_ONLY = {"startFile", "installUpdate", "cancelUpdate", "restartAsAdmin", "recordKey", "setHotkey", "resetHotkeys"}
# Network interfaces by name. The mobile network's or a VPN's: no second phone is there. The device's own hotspot or tether
MOBILE, HOTSPOT = re.compile(r"rmnet|ccmni|pdp|clat|tun|ppp|dummy|radio"), re.compile(r"^(ap|swlan|softap|wlan[1-9]|rndis|bt-pan)")

# A phone's minimap is larger than the PC's and further from the corner, more so beside a camera cutout
tracker.SIZES = range(140, 345, 4)
tracker.CORNER_1080P = (0, 0, 648, 360)
# Over the game Catlas draws the badge and, in Experimental, pins and the route's line on the game's minimap (MiniMap).
# The floating map ("popout") is no overlay mode here: it's the page itself, made small by Android.
MODES.update(custom=("explore", "gamePhoto", "overlay", "path"))
app.LATEST = app.REPO.replace("https://github.com/", "https://api.github.com/repos/") + "/releases/tags/catlas-android-beta"
app.LINKS["releases"] = RELEASE


def picture(data: bytes) -> np.ndarray | None:
    """importer.decode for Android. HoYoLAB's map art is WebP, which the OpenCV in the APK can't read (its build has JPEG
    and PNG only): the map came out empty, and tracking found nothing on it. Android itself reads it."""
    f = HOST.picture(data)
    return None if f is None else np.ascontiguousarray(np.frombuffer(bytes(f.data), np.uint8).reshape(f.h, f.w, 4)[:, :, 2::-1])


def lan_ip() -> str:
    """phone.lan_ip for Android: this device's address on the Wi-Fi it is on, or on its own hotspot. With both up the
    hotspot's wins: a second phone that could use the Wi-Fi needs no hotspot."""
    found = [(name, ip) for name, ip in json.loads(HOST.addresses() or "[]") if not MOBILE.search(name)]
    return min(found, key=lambda net: not HOTSPOT.search(net[0]), default=("", ""))[1]


def forget_empty_maps():
    """Build 0.1.12 read no WebP and saved maps with nothing on them. Without its meta.json a map is made again: the art
    it downloaded is still there."""
    for meta in app.DATA.rglob("tiles/meta.json"):
        whole = app.read_image(str(meta.with_name("0") / "0_0.jpg"))
        if whole is not None and whole.std(axis=(0, 1)).max() < 2:  # one colour all over
            log.info("%s is empty: the map is made again", meta.parent)
            meta.unlink()


RED = "UklGRjoAAABXRUJQVlA4IC4AAADQAQCdASoIAAgAAoBCJaACdLoB+AADsAD+5fo/+LORiO2Z//VofLQ+Wh+3YAAA"  # a WebP of 8 x 8 px, red


@lru_cache(None)
def words(lang: str) -> dict:
    """The language's strings with Android's own in place of the PC's (web/i18n-android)."""
    try:
        mine = json.loads((i18n.DIR.parent / "i18n-android" / f"{i18n.base(lang)}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        mine = {}
    return i18n.strings(lang) | mine


def tr(key: str) -> str:
    return words(i18n.CURRENT).get(key) or words(i18n.DEFAULT).get(key) or key


class AndroidSource(Source):
    """The screen as Android's screen capture shows it. Only its top left corner comes over from the Kotlin side."""
    mode = "screen"
    rect = RECT

    def __init__(self, host, away):
        self.host, self.away = host, away  # away(): is the game's screen free of our own page, so it may show the game
        self.closed, self.size = False, None
        self.rare = False  # the game hasn't been seen for a minute: look only every 3 seconds
        self._corner, self._looked = None, 0.0

    def read(self) -> np.ndarray | None:
        now = time.monotonic()
        if not self.away() or self.rare and now - self._looked < 3:  # our own page is on the screen: nothing to find there
            return None
        self._looked = now
        return super().read()

    def corner(self) -> np.ndarray | None:
        f = self.host.grab()  # None: the picture hasn't changed
        if f is not None:
            self.size = (f.width, f.height)
            rgba = np.frombuffer(bytes(f.data), np.uint8).reshape(f.h, f.w, 4)
            self._corner = np.ascontiguousarray(rgba[:, :, 2::-1])  # as OpenCV has it: blue first
        return self._corner

    def full(self) -> np.ndarray | None:
        """For diagnostics: the corner the minimap is in, as last seen with another app in front. Never the whole screen."""
        return self._corner

    def stop(self):
        pass  # Droid.stop() ends the capture, unless tracking goes on


class View(QObject):
    """What MainWindow takes for its QWebEngineView: the WebView, through the host."""

    def __init__(self):
        super().__init__()
        self.url = ""

    def page(self):
        return self

    settings = page

    def load(self, url):
        self.url = SITE + str(Path(PySide6.FOLDERS["data"]) / "index.html") + "?" + url.toString().partition("?")[2]
        HOST.load(self.url)

    def reload(self):
        WINDOW.install_i18n()
        if not HOST.load(self.url) and app.map_ready():
            WINDOW.load_map()  # no screen of ours is up, as its floating window was closed: the game is followed without the page


class Badge(QObject):
    """app.ClaimBadge for Android: the one or two things next to you, over the game. Here it can be touched, as there
    are no hotkeys: Claim and Skip are buttons on it, and a finger drags it to where it should be (Droid.on_badge)."""
    BLINK_MS = app.BadgeSlot.BLINK_MS

    def __init__(self):
        super().__init__()
        self.slots: list[dict] = []
        self.minimap, self.keys, self._icons = RECT, False, {}
        self.sizes, self.spot, self.up, self.sent = (100, 100), "", False, "null"

    def set_sizes(self, badge, photo):
        self.sizes = (badge, photo)
        self.forget()

    def forget(self):
        self.slots = []
        self.push()

    def isVisible(self) -> bool:
        return self.up

    def hide(self):
        if self.up:
            self.up = False
            self.push()

    close = hide

    def show_markers(self, markers, spot, game_rect) -> list[str]:
        ids, new = [m["id"] for m in markers], []
        leaving = [s for s in self.slots if s["done"] and s["id"] not in ids]  # claimed: it blinks, then goes
        slots = []
        for m in markers[:2 - len(leaving)]:
            s = next((s for s in self.slots if s["id"] == m["id"]), None)
            if not s:
                icon = map_dir() / m["icon"] if m.get("icon") else None
                s = {"id": m["id"], "icon": str(icon) if icon and icon.exists() else "", "letter": m["type"][:1], "img": "", "hint": "",
                     "floor": f"▼ {m.get('floorShort') or tr('underground')}" if m.get("floorId") else ""}
                new.append(m["id"])
            slots.append(s | {"done": False})
        self.slots, self.spot, self.up = leaving + slots, spot, True
        self.push()
        return new

    def set_info(self, marker_id, info):
        for s in self.slots:
            if s["id"] == marker_id:
                s.update(img=info.get("img") or "", hint=info.get("content") or "")
                self.push()

    def claimed(self, ids):
        for s in self.slots:
            if s["id"] in ids and self.up and not s["done"]:
                s["done"] = True
                QTimer.singleShot(self.BLINK_MS, lambda s=s: self._left(s))
        self.push()

    def _left(self, slot):
        if slot["done"] and slot in self.slots:
            self.slots.remove(slot)
            self.push()

    def push(self):
        said = json.dumps({
            "slots": self.slots, "spot": app.spot_at(self.spot), "minimap": self.minimap,
            "badge": self.sizes[0], "photo": self.sizes[1], "claim": tr("popup.claim"), "skip": tr("setup.skip"),
            "blink": app.BadgeSlot.BLINK, "blinkMs": self.BLINK_MS}) if self.up and self.slots else "null"
        if said != self.sent:  # every fix comes here: drawn anew, the badge would lose the finger that is on it
            self.sent = said
            HOST.badge(said)


class MiniMap(QObject):
    """app.MinimapOverlay for Android: pins and the route's line on the game's own minimap, in a window no finger
    touches. This says what to draw, in px of a screen 1080 px high from the window's corner; Mini.kt draws it.

    Unlike the PC's window capture, Android's screen capture sees what is drawn there. On an AYN Thor's minimap the
    tracker went on finding the player with 8 pins, the line and 3 arrows on it, and got slow with twice as much
    (own.py and own_worker.py, with the device's pictures in the project files). So: never more than PINS, at the PC's
    size, and nothing for a moment after a miss, which gives the tracker a clean picture to find you again."""
    PINS, REST = 6, 1.0

    def __init__(self):
        super().__init__()
        self._icons, self.sent, self.rest = {}, "null", 0.0

    def hide(self):
        if self.sent != "null":
            self.sent = "null"
            HOST.minimap("null")

    close = hide

    def miss(self):
        self.rest = time.monotonic() + self.REST
        self.hide()

    def update_view(self, items, scale, near_id, game_rect, path=(), hop=False, pct=100, minimap=RECT):
        seen = WINDOW.worker and WINDOW.worker.source.size
        if not seen or time.monotonic() < self.rest:
            return self.hide()
        x0, y0, side = minimap[:3]
        u = scale * seen[1] / 1080  # map px in one of ours: the tracker's scale is in px of the captured picture
        c, r, f = side / 2, side * 0.46, side / 218  # as MinimapOverlay.paintEvent, whose minimap is 218 px wide
        ico, gap = side * 0.09 * pct / 100, side * 0.07
        pts = [(c + x / u, c + y / u) for leg in path for x, y in leg]
        far = lambda p: math.hypot(p[0] - c, p[1] - c)
        line = pts[next((k for k, q in enumerate(pts) if far(q) > gap), len(pts)):]  # from gap px out: your own arrow stays clear
        if pts and far(pts[0]) > gap:
            line.insert(0, tuple(c + (v - c) * gap / far(pts[0]) for v in pts[0]))
        pins, arrows = [], []
        for m, dx, dy in items:  # nearest first
            px, py, stop = dx / u, dy / u, m.get("route")
            dist, colour = math.hypot(px, py), app.ROUTE_HEX if stop else app.CAT_HEX[app.category(m)]
            icon = map_dir() / m["icon"] if m.get("icon") else None
            if dist <= r - ico / 2 and len(pins) < self.PINS:
                strong = m["id"] == near_id or stop == 1
                pins.append([c + px, c + py, ico, ico / 2 + (4 if strong else 2) * f, (2.5 if stop == 1 else 2) * f,
                             "#F2C46D" if m["id"] == near_id else colour, str(icon) if icon and icon.exists() else "", bool(m.get("floorId"))])
            elif dist > r - ico / 2 and (stop == 1 or not stop and len(arrows) < 3):  # off the minimap: an arrow on its rim
                arrows.append([c + px / dist * (r - 2 * f), c + py / dist * (r - 2 * f), px / dist, py / dist, colour])
        if not (line or pins or arrows or hop):
            return self.hide()  # no empty window over the game
        said = json.dumps({"at": [x0, y0, side], "r": r, "f": f, "line": line, "stops": [(c + leg[-1][0] / u, c + leg[-1][1] / u) for leg in path],
                           "pins": pins, "arrows": arrows, "hop": tr("guide.pill") if hop else ""}, separators=(",", ":"))
        said = re.sub(r"(\.\d)\d+", r"\1", said)  # tenths of a px are plenty
        if said != self.sent:
            self.sent = said
            HOST.minimap(said)


class Nothing(QObject):
    """app.PopoutMap: not drawn on Android, where the map over the game is the page itself."""
    SIZE = ()
    closed, dropped = Signal(), Signal()

    def __init__(self, *args):
        super().__init__()
        self._icons = {}

    saved = lambda self: {}
    hide = close = clear = resize = update = update_view = show_hint = restore = lambda self, *args, **kwargs: None


class Droid(MainWindow):
    DEVICE = "phone"

    def __init__(self, host, lite: bool):
        self.host, self.lite = host, lite
        self.shown = True  # our page can be seen. Else what it is told waits, so a page nobody sees costs the game nothing
        self.covers = True  # and it covers the game's screen: nothing to track there. Not when it floats over the game or is on the other screen
        self.held: dict[str, str] = {}  # the last call of each LATEST function while it wasn't
        self.queue: list[str] = []  # and every other call, in order
        self.mute = self.keep = False  # no toasts for a moment; stop() leaves the screen capture running
        self.seen = 0.0  # when the game was last found on the screen
        self.over = False  # the floating map lies on the game's minimap: there is nothing to read there but our own map
        self.later: list[str] = []  # what to say once the person is back in Catlas: over the game nobody reads a toast
        self.slow = 0  # seconds in a row that following took long
        super().__init__()
        self.title = "Genshin Impact"  # there is always one game to follow, and no window to name
        self.key_timer.stop()  # no keyboard, no window to rest
        self.auto_timer.stop()  # and no game window to wait for: Android asks for the screen each time
        self.opts["track"] = self.settings.value("track", "true") == "true"
        self.opts["twoScreens"] = self.settings.value("twoScreens", "true" if host.displays() > 1 else "false") == "true"

    # ---------- the page ----------
    def js(self, fn: str, *args):
        code = f"{fn}({', '.join(json.dumps(a) for a in args)})"
        if self.mute and fn == "toast":
            return
        self.phone.send(fn, args)  # the map on a second phone: it is told at once, whether or not our own page can be seen
        if self.shown:
            self.host.js(code)
        elif fn in LATEST:
            self.held[fn] = code
        elif fn not in ("toast", "toastUndo"):  # those are read when they come up, or not at all
            self.queue.append(code)

    def on_shown(self, how: str):
        """"full": our page covers the game's screen. "beside": both can be seen, as the page floats over the game or
        is on the other screen. "gone": the page can't be seen."""
        self.shown, covered, self.covers = how != "gone", self.covers, how == "full"
        if covered and not self.covers:
            self.seen = time.monotonic()  # the game's screen is free again: time in Catlas isn't time without the game
        if self.covers != covered and self.pos:
            self.update_nearby()  # the badge: over the game, never over our own page
        if self.covers:
            for text in self.later:
                self.js("toast", text)
            self.later = []
        if self.shown:
            for code in self.queue + list(self.held.values()):
                self.host.js(code)
            self.queue, self.held = [], {}

    def on_page_ready(self):
        self.queue, self.held = [], {}  # a new page: it gets everything afresh
        said = self.cap.get("shown")
        super().on_page_ready()
        if self.worker and said:  # in another language while tracking, which rests under our own page: no fix would tell it
            self.cap["shown"] = said
            self.js("setStatus", said[0], json.loads(said[1]))
            if self.pos:
                self.js("setPlayer", *self.pos, self.heading, self.floor)

    def i18n_payload(self):
        return super().i18n_payload() | {"strings": words(i18n.CURRENT), "en": words(i18n.DEFAULT)}

    def install_i18n(self):
        """The page as the WebView loads it: index.html with the phone's layout, Android's bridge and the strings."""
        strings = json.dumps(self.i18n_payload()).replace("</", "<\\/")
        me = json.dumps({"lite": self.lite})
        html = ((HERE / "web" / "index.html").read_text(encoding="utf-8")
                .replace("<head>", f'<head>\n<base href="{SITE}{HERE / "web"}/">', 1)
                # one size, always: back from the small window over the game, the WebView once kept the page 1.4 times too large
                .replace("initial-scale=1", "initial-scale=1, minimum-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover", 1)
                .replace("</head>", '<link rel="stylesheet" href="phone.css">\n<link rel="stylesheet" href="android.css">\n</head>', 1)
                .replace(phone.QT_SCRIPT, f'<script>window.I18N = {strings}; window.ANDROID = {me};</script>\n'
                                          '<script src="phone.js"></script>\n<script src="android.js"></script>', 1))
        (Path(PySide6.FOLDERS["data"]) / "index.html").write_text(html, encoding="utf-8")  # not the cache: Android may empty that

    def apply_theme(self):
        choice = self.opts["theme"]
        self.opts["dark"] = choice == "dark" or choice == "system" and bool(self.host.night())

    def on_night(self, dark: bool):
        if self.opts["theme"] == "system" and dark != self.opts["dark"]:
            self.opts["dark"] = dark
            self.js("setOpts", self.opts)

    def send_about(self):
        self.js("setAbout", {"version": VERSION, "admin": False, "adminNotice": False, "store": False, "beta": True,
                             "report": self.report_info(), "updates": self.opts["updates"]})

    def send_windows(self):
        self.js("setWindows", ["Genshin Impact"], "Genshin Impact")  # so Start starts: there are no windows to pick from

    def report_info(self) -> str:
        return f"Catlas Android{' Lite' if self.lite else ''} {VERSION}, {self.host.device()}"

    def diagnostics_info(self) -> dict:
        return super().diagnostics_info() | {"android": self.host.device(), "lite": self.lite}

    def whats_new(self):
        """The list in whatsnew.json is the PC's. Here: only that the app was updated."""
        updated = self.settings.value("version", VERSION) != VERSION
        self.settings.setValue("version", VERSION)
        if updated:
            self.js("toast", msg("update.done", v=VERSION))

    def start_tour(self, force=False):
        pass  # the walkthrough points at the PC's buttons

    def on_update(self, release, manual):
        tag = (release.get("name") or "").split(" ")[-1]  # "Catlas Android Beta 0.1.20": its tag never changes
        if app.newer(tag, VERSION):
            self.show_update(v=tag, mb=0, state="new", pct=0)  # mb 0: the page offers the release page, Android installs from there
        if manual:
            self.js("toast", msg("update.available", v=tag) if app.newer(tag, VERSION) else
                    msg("update.dev" if VERSION == "dev" else "update.latest" if tag else "update.failed"))

    def reset_sizes(self):
        for k, d in app.SIZES.items():
            self.set_option(k, d)

    # ---------- tracking ----------
    def start_index(self):
        if self.opts.get("track", True):
            super().start_index()
        else:  # tracking is switched off: the index it needs is the heaviest thing the app does
            self.js("setProgress", msg("stage.ready"), 1.0)

    def set_option(self, key, value):
        super().set_option(key, value)
        if key == "track":
            if self.opts["track"]:
                self.start_index()
            else:
                self.stop()
                self.tracker = None
                app.TRACKERS.clear()  # the memory is what it was switched off for
        if key in ("mode", *OVER) and any(self.shows(k) for k in OVER):
            self.host.askOverlay(tr("android.overlayAsk"), tr("android.overlayYes"), tr("update.cancel"))  # only if it isn't allowed yet
        if key == "twoScreens" and self.opts[key] and not self.host.otherScreen():
            super().set_option(key, "false")
            self.js("toast", msg("android.oneScreen"))
        if key in ("popout", "twoScreens"):
            self.float_map()

    def float_map(self):
        """While tracking on one screen, leaving Catlas makes it a small window over the game instead of hiding it."""
        self.host.pip(bool(self.worker) and self.opts["popout"] and not self.opts["twoScreens"])

    def start_window(self, title):
        """Start was pressed. Android asks the person for the screen, every time: on_screen() has the answer."""
        if not self.opts["track"]:
            return
        self.cap["error"] = ""
        if self.host.capturing():  # another map of the same game: the capture went on, see switch_map
            return self.on_screen(True)
        self.set_state("searching", msg("android.asking"))
        self.host.askScreen(any(self.shows(k) for k in OVER), tr("android.overlayAsk"), tr("android.overlayYes"),
                            tr("update.cancel"), tr("android.reading"), tr("track.halt"))  # the last two: on Android's notification

    def on_screen(self, ok: bool):
        if not ok:
            self.set_state("error", msg("android.noScreen"))
            return
        if self.opts["twoScreens"]:
            self.host.otherScreen()  # the game is on the main screen: Android lets an app read only that one
        self.start(AndroidSource(self.host, lambda: not self.covers and not self.over))

    def on_screen_gone(self):
        """Android ended the capture: stopped from its own notification, or another app took the screen."""
        if self.worker:
            self.worker.source.closed = True  # the worker ends, then on_capture_ended() says so

    def on_float(self, *at):
        """Where the floating map is: x, y, width, height on the game's screen, then that screen's size, all in px.
        Nothing: it doesn't float. On the game's minimap it would be read in the minimap's place, and you'd be found
        wherever our own map looks like the game's. So tracking rests, and the floating map says why."""
        over = False
        if at:
            (x, y, w, h), k = at[:4], 1080 / min(at[4:])  # the minimap's place is in px of a screen 1080 px high
            mx, my, mw, mh = self.worker.source.rect if self.worker else RECT
            over = (x - 8) * k < mx + mw and (x + w + 8) * k > mx and (y - 8) * k < my + mh and (y + h + 8) * k > my
        if over == self.over:
            return
        self.over = over
        log.info("the floating map is %s the game's minimap", "on" if over else "off")
        self.host.js(f"ANDROID.over({json.dumps(over)})")
        if not over:
            self.seen = time.monotonic()  # as in on_shown: time under our own map isn't time without the game
        elif self.worker:
            self.badge.hide()
            self.overlay.hide()
            self.set_state("paused", msg("android.overMinimap"))
            self.set_stale()

    def on_stats(self, st):
        """A weak phone, or a hot one that Android slows down: TrackWorker.IDLE makes it look less often by itself. The
        full app says once where the lighter one is. (Whole-map searches, which take seconds, come without a fix.)"""
        super().on_stats(st)
        self.slow = self.slow + 1 if st["fixes"] and st["ms"] > SLOW else 0
        if self.slow == 10 and not self.lite:
            log.info("following is slow here: %s", st)
            self.later.append(msg("android.slow"))
            self.slow = -10 ** 9  # once

    def on_fix(self, *fix):
        if self.over:  # it was on its way when the floating map came onto the minimap
            return
        self.seen = time.monotonic()
        if self.worker:
            self.worker.source.rare = False
        super().on_fix(*fix)

    def on_paused(self):
        super().on_paused()
        self.no_fix()

    def on_lost(self, checking):
        super().on_lost(checking)
        self.no_fix()

    def no_fix(self):
        """A menu, a loading screen, or another app on the screen: the capture can't tell which. Look less often after
        a minute, and stop after half an hour. Meanwhile nothing of ours is on the game's minimap, where it looks."""
        self.overlay.miss()
        gone = time.monotonic() - self.seen
        if self.worker and gone > GIVE_UP:
            self.stop()
            self.set_state("error", msg("android.gaveUp"))
        elif self.worker:
            self.worker.source.rare = gone > 60

    def start(self, source):
        self.keep, self.seen = True, time.monotonic()
        try:
            super().start(source)
        finally:
            self.keep = False
        self.float_map()

    def stop(self):
        super().stop()
        if not self.keep:
            self.host.stopScreen()
            self.float_map()

    def switch_map(self, map_id, resume_title=None):
        self.keep = bool(resume_title)  # the game went to another map: the same capture carries on there
        try:
            super().switch_map(map_id, resume_title)
        finally:
            self.keep = False

    # ---------- the map on a PC: its QR code opened us (phone.play_page) ----------
    def on_pair(self, link: str):
        """Any web page can have such a link: so only an address on a home network counts, and the person is asked."""
        pc = PC.fullmatch(link)
        try:
            home = pc and ipaddress.ip_address(pc[2])
        except ValueError:
            home = None
        if home and home.is_private and not home.is_loopback:
            self.pc = f"http://{pc[1]}play"
            self.host.ask("paired", tr("android.pair.ask").replace("{ip}", pc[2]), tr("android.pair.yes"), tr("update.cancel"))

    def on_paired(self):
        for k, v in (("twoScreens", "false"), ("popout", "false"), ("mode", "safe")):  # as setup's "second phone or computer" does
            self.set_option(k, v)
        self.set_phone(True)
        mine = json.dumps([self.phone.server.server_port, self.phone.code]).encode()

        def tell():
            try:
                urllib.request.build_opener(urllib.request.ProxyHandler({})).open(self.pc, mine, timeout=6).close()
                said = "android.pair.done"
            except OSError as e:
                log.warning("the PC doesn't answer: %s", e)
                said = "android.pair.failed"
            PySide6.post(lambda: self.js("toast", msg(said)))
        threading.Thread(target=tell, daemon=True).start()

    def on_badge(self, action: str, marker_id: str):
        if action == "spot":  # a finger dropped the badge there: its place from now on, as the Position setting has it
            if re.fullmatch(r"(left|center|right) \d{1,5} \d{1,5}", marker_id):
                self.badge.spot = self.opts["spot"] = marker_id
                self.settings.setValue("spot", marker_id)
                self.js("setOpts", self.opts)
                self.badge.push()
            return
        if marker_id not in [m["id"] for m in self.closest]:
            return  # the sample, or a badge that has changed under the finger
        if action == "claim":
            self.claim_from_panel(marker_id)
        elif action == "skip":
            self.set_skipped([marker_id], True)

    # ---------- files: Android's pickers answer later, so each of these comes in two halves ----------
    def export_claims(self):
        if self.db:
            self.host.saveAs("claims", f"catlas-{time.strftime('%Y%m%d')}.json", "application/json")

    def save_diagnostics(self, with_frame=False, path=None):
        self.with_frame = with_frame
        self.host.saveAs("diagnostics", f"ultimap-diagnostics-{time.strftime('%Y%m%d-%H%M')}.zip", "application/zip")

    def on_created(self, what: str, uri: str, name: str):
        """The person picked where a file goes: write it in our own folder, then Android copies it there."""
        tmp = Path(PySide6.FOLDERS["cache"]) / ("out.json" if what == "claims" else "out.zip")
        self.mute = True  # the PC's toast names a path on the PC
        try:
            if what == "claims":
                write_backup(str(tmp), self.db, **self.everything())
                ok, said = True, msg("msg.backedUp", p=len(self.profiles))
            else:
                ok, said = bool(super().save_diagnostics(self.with_frame, str(tmp))), msg("msg.diagSaved", path=name)
        finally:
            self.mute = False
        ok = ok and bool(self.host.deliver(str(tmp), uri))
        tmp.unlink(missing_ok=True)
        self.js("toast", said if ok else msg("android.notSaved", name=name))

    def import_claims(self, start=""):
        if self.db:
            self.host.pick("claims", True)

    def on_opened(self, what: str, paths: list):
        """The person picked files: the Kotlin side has copied them into our own folder, under their names."""
        QFileDialog.reply = paths
        try:
            super().import_claims()
        finally:
            QFileDialog.reply = ""
            for p in paths:
                Path(p).unlink(missing_ok=True)

    def new_profile(self):
        self.host.askText("profile", i18n.tr("profile.new"), i18n.tr("qt.profilePrompt"))

    def on_text(self, what: str, text: str):
        QInputDialog.reply = text
        try:
            super().new_profile()
        finally:
            QInputDialog.reply = ""

    def choose_backup(self):
        pass  # a folder that backs up by itself: Android gives no path to one. "Save a copy" is there instead


def call(name: str, args: str):
    """The page calls a Bridge slot, as it does through QWebChannel on the PC. From any thread, and maybe before
    main() is done: the loop runs it once the window is there."""
    if name in SLOTS:
        PySide6.post(lambda: getattr(WINDOW.bridge, name)(*json.loads(args)))


def event(name: str, args: str):
    """The Kotlin side tells us something. From any thread."""
    if name in EVENTS:
        PySide6.post(lambda: getattr(WINDOW, "on_" + name)(*json.loads(args)))


SLOTS = {n for n, f in vars(app.Bridge).items() if callable(f) and not n.startswith("_")} - PC_ONLY


def main(host, home: str, cache: str, locale: str, lite: bool):
    """Called once by the Kotlin side, on a thread of its own, and runs for as long as the app does."""
    global HOST, WINDOW
    HOST = host
    PySide6.FOLDERS.update(data=str(Path(home) / "catlas"), cache=cache)
    PySide6.LOCALE = locale
    QUrl.FILES = SITE
    QDesktopServices.open = host.openLink
    QGuiApplication.Clipboard.read = staticmethod(host.clipboard)
    app.DATA = Path(home) / "catlas" / "data"
    app.DATA.mkdir(parents=True, exist_ok=True)
    applog.setup(Path(home) / "catlas" / "logs")
    log.info("start %s lite=%s %s", applog.system_info(), lite, host.device())
    importer.decode = picture
    phone.lan_ip = lan_ip
    red = picture(base64.b64decode(RED))  # in every log, and the emulator test looks for it: without it there is no map
    log.info("webp: %s %s", getattr(red, "shape", None), None if red is None else red[0, 0].tolist())
    sys.excepthook = lambda *exc: log.critical("uncaught exception", exc_info=exc)
    threading.excepthook = lambda a: log.critical("uncaught exception in %s", a.thread, exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    app.ClaimBadge, app.MinimapOverlay, app.PopoutMap, app.PageView = Badge, MiniMap, Nothing, View
    # "the game is in front": it is followed and our page isn't over its screen. After Stop, anything may be there
    app.is_foreground = lambda title: bool(WINDOW.worker) and not WINDOW.covers
    TrackWorker.IDLE = 2.0 if lite else 1.0  # a phone has the game to run as well: at most half of one core, a third in Lite
    if lite:  # lighter: half as many pictures a second, no full-size map art, and the map doesn't float unless you switch it on
        TrackWorker.PERIOD = 0.2
        app.HdArt.load = lambda self, map_id: None
    settings = QSettings(*app.SETTINGS)
    if not settings.contains("spot"):
        settings.setValue("spot", "Top centre")  # the PC's first choice, beside the minimap, is where a phone has its buttons
        settings.setValue("popout", "false" if lite else "true")  # the map over the game: on, as that is how a phone shows it
    forget_empty_maps()
    WINDOW = Droid(host, lite)
    PySide6.run()
