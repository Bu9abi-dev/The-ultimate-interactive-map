"""The map on your phone: a small web server on the home network, off until you turn it on.

The phone opens the app's own page (web/index.html). There, web/phone.js stands in for the Qt bridge: what the
app calls on its page arrives as server-sent events, and what the page calls on the app comes back as POSTs.
Everything lives under /<code>/, so without the code in the QR code every address is a 404.

The other way round, for a game on the phone: the PC's QR code leads to /<code>/play. That page opens Catlas for Android,
which shows its map in the same way and POSTs the port and code of it here (droid.py), and the PC opens that map."""
from __future__ import annotations

import hmac
import html
import json
import queue
import re
import secrets
import socket
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface

from .log import get as _logger

log = _logger("phone")
WEB = Path(__file__).resolve().parent / "web"
PORT = 47830  # fixed, so the phone's open tab still works after the app restarts
CODE_CHARS = "abcdefghjkmnpqrstuvwxyz23456789"  # no 0/o or 1/l/i, in case someone types it

# Page functions the app calls (MainWindow.js). STATE: the last call of each is replayed, in this order, to a phone
# that connects. EVENTS: passed on as they happen. PC_ONLY: never leave this PC (window titles, paths, screenshots...).
# tests/test_phone.py makes sure every function is in one of them.
STATE = ("init", "setArt", "setIconUrls", "setCharacters", "setMarkers", "setFloors", "setOpts", "setRouteItems", "setFarmed", "setSpots",
         "setRoute", "setProgress", "setStatus", "setPlayer", "setNearby", "setLine")
EVENTS = ("setClaimed", "setSkipped", "setPointInfo", "setRouteNext", "setRouteDoor", "setRouteName", "guideNone", "routeFailed",
          "recenter", "toast", "toastUndo", "setLang")
PC_ONLY = ("setAbout", "setAps", "setCapInfo", "setHoyo", "setKeys", "setMaps", "setPhone", "setPreview", "setProfiles", "setUpdate", "setWindows",
           "importFailed", "phonePlays", "showHello", "showNews", "showSetup", "startTour", "toastOld")
# Bridge slots a phone may call, with their argument types. Anything else is refused.
CALLS = {"toggleClaim": (str,), "claim": (str,), "undo": (), "setSkipped": (str, bool), "unskipAll": (), "pointInfo": (str,),
         "setOption": (str, str), "setCharacter": (str,), "farmItem": (int, str), "forgetFarmed": (int,), "skipStop": (), "startGuide": (str,),
         "clearRoute": (), "findMe": (), "relocate": (float, float)}
ANDROID = "https://github.com/Bu9abi-dev/The-ultimate-interactive-map/releases/tag/catlas-android-beta"  # where the phone app is
CODE = re.compile(f"[{CODE_CHARS}]{{10}}")
MARKER_CALLS = ("toggleClaim", "claim", "setSkipped", "pointInfo")  # their first argument must be a pin on this map
OPTIONS = ("chests", "oculi", "puzzles", "other", "hideClaimed", "allFloors", "rarity", "diff", "items", "level", "hold")
FILE = re.compile(r"(?:[a-z0-9_-][a-z0-9_.-]*/)*[a-z0-9_-][a-z0-9_.-]*\.(?:js|css|mp4|png|jpe?g|webp)", re.I)  # no "..", no drive letters


def new_code() -> str:
    return "".join(secrets.choice(CODE_CHARS) for _ in range(10))


def valid_call(name: str, args) -> bool:
    types = CALLS.get(name)
    return (types is not None and isinstance(args, list) and len(args) == len(types)
            and all(isinstance(a, (int, float) if t is float else t) for a, t in zip(args, types)))


def valid_map(args) -> bool:
    """[port, code] of the map on a phone that asks the PC to open it."""
    return (isinstance(args, list) and len(args) == 2 and type(args[0]) is int and 0 < args[0] < 65536
            and isinstance(args[1], str) and CODE.fullmatch(args[1]) is not None)


VIRTUAL = re.compile(r"virtual|vmware|vethernet|hyper-v|wsl|vpn|hamachi|zerotier|tailscale|\btap\b|\btun\b", re.I)


def lan_ip() -> str:
    """This PC's address on the home network: the one its internet traffic uses, unless that is a VPN's. "" when offline."""
    home = []
    up = QNetworkInterface.IsUp | QNetworkInterface.IsRunning
    for i in QNetworkInterface.allInterfaces():
        if (i.type() in (QNetworkInterface.Ethernet, QNetworkInterface.Wifi) and i.flags() & up == up
                and not VIRTUAL.search(i.humanReadableName())):
            home += [e.ip().toString() for e in i.addressEntries()
                     if e.ip().protocol() == QAbstractSocket.IPv4Protocol and not e.ip().isLinkLocal()]
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # sends nothing: UDP only looks up which address it would use
            route = s.getsockname()[0]
    except OSError:
        route = ""
    return route if route in home or not home else home[0]


class PhoneServer(QObject):
    """Runs the web server in its own threads. Signals bring what phones do to the Qt thread, and only that thread
    touches `phones` and `state`."""
    called = Signal(str, list)  # bridge slot, arguments (checked by valid_call)
    joined = Signal(object)  # a phone's event queue, to be passed to join()
    left = Signal(object)
    changed = Signal()  # a phone came or went
    playing = Signal(str)  # a phone that runs Catlas and the game: the address of its map

    def __init__(self, data: Path, code: str, page_i18n):
        """page_i18n: callable giving the strings for a page opened now."""
        super().__init__()
        self.data, self.code, self.page_i18n = data, code, page_i18n
        self.file_url = json.dumps(QUrl.fromLocalFile(str(data)).toString())[1:-1]  # as it looks inside encoded JSON
        self.server: ThreadingHTTPServer | None = None
        self.phones: list[queue.Queue] = []
        self.state: dict[str, tuple] = {}  # page function -> its last arguments
        self.left.connect(self._leave)

    # ---------- on / off ----------
    def start(self):
        if self.server:
            return
        try:
            self.server = _Server(("", PORT), _Handler)
        except OSError as e:  # taken, e.g. by a second copy of the app
            log.warning("port %s: %s, using another", PORT, e)
            self.server = _Server(("", 0), _Handler)
        self.server.owner = self
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        log.info("phone map on, port %s", self.server.server_port)

    def stop(self):
        if self.server:
            self.drop_phones()
            self.server.shutdown()
            self.server.server_close()
            self.server = None
            log.info("phone map off")

    def drop_phones(self):
        for q in self.phones:
            _end(q)
        self.phones = []

    def url(self) -> str:
        ip = lan_ip()
        return f"http://{ip}:{self.server.server_port}/{self.code}/" if self.server and ip else ""

    # ---------- app -> phones ----------
    def send(self, fn: str, args: tuple):
        if fn in STATE:
            self.state[fn] = args
        elif fn not in EVENTS:
            return
        if self.phones:
            data = self.encode(fn, args)
            for q in list(self.phones):
                try:
                    q.put_nowait(data)
                except queue.Full:  # asleep or out of range for a while: it gets everything afresh when it's back
                    self.phones.remove(q)
                    _end(q)

    def encode(self, fn: str, args: tuple) -> bytes:
        """One event. Map files are file:// links on the PC's page; phones get them from <data> on this server."""
        return b"data: " + json.dumps([fn, *args]).replace(self.file_url, "data").encode() + b"\n\n"

    def join(self, q):
        """A phone connected: everything on the page so far, then what happens from now on."""
        if not self.server:  # turned off in the meantime
            return _end(q)
        for fn in STATE:
            if fn in self.state:
                q.put(self.encode(fn, self.state[fn]))
        self.phones.append(q)
        self.changed.emit()

    def _leave(self, q):
        if q in self.phones:
            self.phones.remove(q)
        self.changed.emit()


def _end(q: queue.Queue):
    with q.mutex:
        q.queue.clear()
    q.put(None)


class _Server(ThreadingHTTPServer):
    allow_reuse_address = sys.platform != "win32"  # there "reuse" lets two programs share the port; elsewhere restarting needs it
    owner: PhoneServer

    def handle_error(self, request, client_address):  # phones drop connections all the time
        log.debug("phone connection dropped", exc_info=True)


class _Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keeps connections open: a map view is dozens of tiles
    timeout = 60
    # fixed, because mimetypes reads the Windows registry, where other programs may have changed them
    extensions_map = {".js": "text/javascript", ".css": "text/css", ".mp4": "video/mp4", ".png": "image/png", ".webp": "image/webp",
                      ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}

    def log_message(self, *_):  # would print the code, and the installed app has no stderr
        pass

    def rest(self) -> str | None:
        """The address after /<code>/, or None without the right code."""
        code, _, rest = self.path.partition("?")[0].removeprefix("/").partition("/")
        return rest if hmac.compare_digest(code.encode(), self.server.owner.code.encode()) else None

    def translate_path(self, path) -> str:
        rest = self.rest()
        if not rest or not FILE.fullmatch(rest):
            return ""  # opens nothing: 404
        return str(self.server.owner.data / rest[5:] if rest.startswith("data/") else WEB / rest)

    def end_headers(self):
        self.send_header("Cache-Control", "max-age=86400" if "/data/hd-" in self.path else "no-cache")  # hd-<version> never changes
        self.send_header("Referrer-Policy", "no-referrer")  # pins may load pictures from HoYoLAB: keep the code out of that
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def do_GET(self):
        rest = self.rest()
        if rest == "":
            self.reply(200, page(self.server.owner).encode(), "text/html; charset=utf-8")
        elif rest == "play":
            self.reply(200, play_page(self.server.owner, self.headers.get("Host", "")).encode(), "text/html; charset=utf-8")
        elif rest == "events":
            self.events()
        else:
            super().do_GET()

    def do_POST(self):
        rest = self.rest() or ""
        name = rest.removeprefix("call/")
        try:
            size = int(self.headers.get("Content-Length", 0))
            args = json.loads(self.rfile.read(size)) if name and 0 <= size <= 4096 else None
        except ValueError:
            args = None
        if rest == "play" and valid_map(args):  # its address is where this came from, so it can't name another one
            self.server.owner.playing.emit(f"http://{self.client_address[0]}:{args[0]}/{args[1]}/")
            self.reply(204)
        elif valid_call(name, args):
            self.server.owner.called.emit(name, args)
            self.reply(204)
        else:
            self.close_connection = True  # the body may still be unread
            self.reply(404)

    def reply(self, status: int, body: bytes = b"", kind: str = "text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        if status != 204:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        owner, q = self.server.owner, queue.Queue(1000)  # about 50 s of tracking
        owner.joined.emit(q)
        try:
            while True:
                try:
                    data = q.get(timeout=10)
                except queue.Empty:
                    data = b"event: ping\ndata:\n\n"  # so each side notices when the other is gone
                if data is None:
                    break
                self.wfile.write(data)
        except OSError:
            pass
        finally:
            owner.left.emit(q)


QT_SCRIPT = '<script src="qrc:///qtwebchannel/qwebchannel.js"></script>'

# Added to the home screen, it opens without the browser's bars (the only way to get rid of them on an iPhone)
HEAD = '''<link rel="stylesheet" href="phone.css">
<link rel="icon" href="img/icon.png">
<link rel="apple-touch-icon" href="img/icon.png">
<meta name="apple-mobile-web-app-title" content="Catlas">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
'''


def page(owner: PhoneServer) -> str:
    """index.html with the phone's bridge, layout and strings in place of Qt's."""
    strings = json.dumps(owner.page_i18n()).replace("</", "<\\/")
    last = owner.state.get("setOpts") or owner.state.get("init") or ({},)  # the options, alone or in init's map data
    dark = last[0].get("opts", last[0]).get("dark")  # as on the PC, from the first paint on
    return ((WEB / "index.html").read_text(encoding="utf-8")
            .replace("<html", '<html data-theme="dark"' if dark else "<html", 1)
            .replace("<head>", f'<head>\n<base href="/{owner.code}/">', 1)
            .replace("initial-scale=1", "initial-scale=1, viewport-fit=cover", 1)
            .replace("</head>", HEAD + "</head>", 1)
            .replace(QT_SCRIPT, f'<script>window.I18N = {strings};</script>\n<script src="phone.js"></script>', 1))


def play_page(owner: PhoneServer, host: str) -> str:
    """What the phone's camera opens from the PC's second code: one button that starts Catlas there. A camera opens only
    web links, and a browser starts an app only on a tap. Without the app, the button leads to its download."""
    i18n = owner.page_i18n()
    t = lambda key: html.escape(i18n["strings"].get(key) or i18n["en"].get(key) or key)
    link = f"intent://{host}/{owner.code}/#Intent;scheme=catlas;S.browser_fallback_url={quote(ANDROID, safe='')};end"
    return f'''<!DOCTYPE html>
<html lang="{i18n["lang"]}" dir="{"rtl" if i18n["lang"] == "ar" else "ltr"}">
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Catlas</title><link rel="icon" href="img/icon.png">
<style>
  body {{ margin: 0; min-height: 100dvh; box-sizing: border-box; padding: 24px; display: grid; place-content: center; justify-items: center; gap: 16px; text-align: center;
    font: 17px/1.5 system-ui, sans-serif; color: #161B27; background: #F4F5F8; }}
  img {{ width: 88px; height: 88px; }} h1 {{ margin: 0; font-size: 24px; line-height: 1.25; }} p {{ margin: 0; max-width: 34ch; color: #4A5163; }}
  a {{ color: inherit; }} .go {{ box-sizing: border-box; width: min(320px, 100%); padding: 16px; border-radius: 14px; font-weight: 600; text-decoration: none; color: #fff; background: #1F2A44; }}
  @media (prefers-color-scheme: dark) {{ body {{ color: #F1F3F8; background: #12151D; }} p {{ color: #B4BBCB; }} .go {{ color: #12151D; background: #F1F3F8; }} }}
</style>
<img src="img/icon.png" alt=""><h1>{t("play.title")}</h1><p>{t("play.text")}</p>
<a class="go" href="{html.escape(link)}">{t("play.open")}</a><p><a href="{ANDROID}">{t("play.get")}</a></p>
'''
