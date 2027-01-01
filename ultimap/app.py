"""Desktop app: capture the game, track the minimap, follow you on the map, quick-claim nearby chests.

The whole UI is the web page in ultimap/web/index.html; this file wires it to capture, tracking and claims.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from collections import Counter, OrderedDict
from dataclasses import replace
from itertools import islice, takewhile
from pathlib import Path
from urllib.parse import urlencode

import cv2
import numpy as np
from PySide6.QtCore import QByteArray, QCoreApplication, QEvent, QLocale, QMetaObject, QObject, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSettings, QSize, QStandardPaths, Qt, QThread, QTimer, QTranslator, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineScript, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QInputDialog, QLabel,
                               QMainWindow, QPushButton, QVBoxLayout, QWidget)

from . import hotkeys, i18n, importer, phone
from . import log as applog
from .i18n import msg, tr
from .version import BETA, VERSION

try:
    import segno
except ImportError:  # running from source without the new requirement: the phone dialog shows the link without its QR code
    segno = None

from .capture import (GAME_TITLES, FileSource, ScreenSource, WindowSource, covers, find_window, is_foreground, list_windows,
                      open_game, window_dpi, window_rect)
from .gate import DRAWN_N, MinimapGate, TeleportGuard, n_signature, similarity
from .markers import LEVELS, AutoCollect, MarkerDB, category, claimable, on_level, read_backup, skip_file, wanted, write_backup
from .respawn import back_at
from .routes import _d, detour, door, located, next_stop, region_route, teleport_to
from .terrain import Terrain, ahead, curve
from .tiles import TILE, read_image, tile_level, to_view, view_tiles
from .tracker import MINIMAP_RECT_1080P, MinimapTracker, find_minimap, heading

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"  # dev checkout; the installed app points this at AppData in main()
MAP_ID = 2  # HoYoLAB map shown now (importer.MAPS); MainWindow sets it from settings
MAP_OLD = 30  # days after which the app offers "Update map": a Genshin version with new pins comes every 6 weeks
HOTKEYS = dict(hotkeys.DEFAULTS)  # action -> combo; MainWindow puts your own keys in
CATS = ("chests", "oculi", "puzzles", "other")
# Overlay mode -> what draws over the game in it. "safe" (the default): nothing. "custom": those of these that are switched on.
MODES = {"safe": (), "nearby": ("explore",), "full": ("explore", "gamePhoto", "overlay", "path"),
         "custom": ("explore", "gamePhoto", "overlay", "path", "popout")}
THEMES = ("system", "light", "dark")  # Settings > Appearance; system: the same as Windows
SIZES = {"panelW": 380, "cardW": 400, "badgeSize": 100, "photoSize": 100, "iconSize": 100}  # the page and the photo card in px, the rest in % of the original
# settings that a Catlas file brings back only to the same kind of device, a PC or a phone; so do its hotkeys
PER_DEVICE = {"mode", *MODES["custom"], "spot", "photoSpot", *SIZES, "track", "twoScreens", "popoutZoom", "popoutGeometry"}
CLAIM_KEYS = ("claim", "claim2")  # hotkey for the first and the second thing next to you
KEY = {n: hotkeys.label(k) for n, k in HOTKEYS.items()}  # as shown on screen
log = applog.get("app")
REPO = "https://github.com/Bu9abi-dev/The-ultimate-interactive-map"
# Catlas Beta is an app of its own next to Catlas. Whatever it reads or writes needs a name of its own here.
NAME = "Catlas Beta" if BETA else "Catlas"
FOLDER = "CatlasBeta" if BETA else "UltimateMap"  # in AppData: claims and log, and the map
SETTINGS = ("ultimap", "beta" if BETA else "ultimap")  # QSettings
LINKS = {"repo": REPO, "releases": REPO + ("/releases/tag/catlas-beta" if BETA else "/releases"), "hoyolab": "https://act.hoyolab.com/ys/app/interactive-map/", "appsample": "https://genshin-impact-map.appsample.com/",
         "android": phone.ANDROID, "tip": "https://ko-fi.com/bu9abidev", "report": REPO + "/issues/new",
         "feedback": "https://docs.google.com/forms/d/e/1FAIpQLSfV1tBf-uGQ7eTzvzh8I-YIdXBeynb10k56GwN7F0LMvjBQYQ/viewform"}
# "latest" is never a pre-release, which the beta is: one release that every beta build replaces
LATEST = REPO.replace("https://github.com/", "https://api.github.com/repos/") + ("/releases/tags/catlas-beta" if BETA else "/releases/latest")
SETUP = Path(tempfile.gettempdir()) / ("Catlas-Beta-Setup.exe" if BETA else "UltimateMap-Setup.exe")  # an update waits here to be run; clean_up() deletes it


def newer(tag: str, current: str) -> bool:
    """Is release tag "v0.1.20" newer than this build's "0.1.18"? A build from source ("dev") never is."""
    num = lambda s: tuple(int(n) for n in re.findall(r"\d+", s))
    return current != "dev" and bool(num(tag)) and num(tag) > num(current)


def upgrade_modes(settings):
    """Settings from before "custom", when the switches counted in every mode and the route path came with the icons:
    keep drawing exactly what was drawn."""
    if settings.contains("path"):
        return
    on = {k: settings.value(k, "false" if k == "popout" else "true") == "true" for k in ("explore", "gamePhoto", "overlay", "popout")}
    mode = settings.value("mode", "safe")
    if mode == "nearby" and not on["explore"]:
        settings.setValue("mode", "safe")
    elif mode == "full" and on != {"explore": True, "gamePhoto": True, "overlay": True, "popout": False}:
        settings.setValue("mode", "custom")
    settings.setValue("path", "true" if on["overlay"] else "false")


def setup_file(release: dict) -> dict | None:
    """The installer in a GitHub release: {url, size, sha256}. None without one, or without a SHA256 to check it against."""
    for a in release.get("assets") or []:
        kind, _, sha = (a.get("digest") or "").partition(":")
        if a.get("name") == SETUP.name and kind == "sha256" and sha:
            return {"url": a["browser_download_url"], "size": a["size"], "sha256": sha}
    return None


def setup_command() -> list[str]:
    """Runs the downloaded installer over this copy of the app with no window and no questions, while the app stays open:
    every version has its own library folder, and the running exe is moved aside (installer/UltimateMap.iss)."""
    here = Path(sys.executable).parent
    cmd = [str(SETUP), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCLOSEAPPLICATIONS", f"/DIR={here}"]
    if not (here / "unins000.exe").exists():  # the portable zip: only its files, nothing in the Start menu or in Windows' list of apps
        cmd += ["/PORTABLE=1", "/CURRENTUSER"]
    return cmd


def clean_up():
    """What an update leaves behind: its installer, and the version before it, which was still running back then."""
    exe = Path(sys.executable)
    for f in (SETUP, exe.with_name(exe.name + ".old")):
        try:
            f.unlink(missing_ok=True)
        except OSError:  # still in use: next time
            log.info("can't delete %s yet", f.name)
    for f in exe.parent.glob("catlas-*/base_library.zip"):  # PyInstaller's file: never somebody's own folder of that name
        if newer(VERSION, f.parent.name):  # not a newer one: an update may be putting that there right now
            try:  # Windows doesn't rename a folder with a file in use, so a copy that still runs keeps all of its files
                shutil.rmtree(f.parent.rename(exe.parent / "catlas-old"), ignore_errors=True)
            except OSError:
                log.info("can't delete %s yet", f.parent.name)


def is_admin() -> bool:
    """True when this process runs elevated (Windows). Genshin runs elevated, and Windows keeps keyboard
    hooks of normal apps from seeing keys while an elevated window has focus, so F6-F10 need this."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def from_store() -> bool:
    """True in the Microsoft Store build: Windows gives a packaged (MSIX) app an identity, any other exe has none.
    The Store updates that build and signs it, and a packaged app may not restart itself as administrator (its player can start it that way, from the Start menu)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        return ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(ctypes.c_uint32(0)), None) == 122  # name exists, buffer too small
    except (AttributeError, OSError):
        return False


def relaunch_as_admin() -> bool:
    """Start a second copy of the app elevated (UAC prompt) with the same arguments. True if it started."""
    if sys.platform != "win32":
        return False
    import ctypes
    if getattr(sys, "frozen", False):  # the installed exe
        exe, args = sys.executable, sys.argv[1:]
    else:  # from source: python run.py ... or python -m ultimap.app ...
        exe, script = sys.executable, os.path.abspath(sys.argv[0])
        args = (["-m", "ultimap.app"] if Path(script) == Path(__file__).resolve() else [script]) + sys.argv[1:]
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, subprocess.list2cmdline(args), os.getcwd(), 1)
    return rc > 32  # <= 32: an error, e.g. the UAC prompt was declined


def can_elevate() -> bool:
    """True when Windows can make this process administrator as the same user: an administrator's account, running with
    its limited token. From any other account the prompt wants someone else's password, and the app would then run as
    that person, without your claims."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    k, a = ctypes.WinDLL("kernel32"), ctypes.WinDLL("advapi32")
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    a.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    a.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    token, kind, n = wintypes.HANDLE(), wintypes.DWORD(), wintypes.DWORD()
    if not a.OpenProcessToken(k.GetCurrentProcess(), 8, ctypes.byref(token)):  # TOKEN_QUERY
        return False
    ok = a.GetTokenInformation(token, 18, ctypes.byref(kind), 4, ctypes.byref(n))  # TokenElevationType
    k.CloseHandle(token)
    return bool(ok) and kind.value == 3  # TokenElevationTypeLimited


def start_as_admin(settings: QSettings) -> bool:
    """At the start of the installed app, unless switched off in Settings: hand over to a copy that runs as administrator,
    so hotkeys reach it in game. False: carry on here, also when you said No to Windows' prompt."""
    return (getattr(sys, "frozen", False) and not from_store() and settings.value("asAdmin", "true") == "true"
            and can_elevate() and relaunch_as_admin())


def draw_in_software(settings: QSettings):
    """Before Qt starts: leave the graphics card out of it, once the page stayed blank on this PC (see check_drawn), the
    switch in Settings is on or the app was started with --software."""
    if "--software" in sys.argv:
        settings.setValue("software", "true")
        settings.sync()
    if settings.value("software", "false") == "true":
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "") + " --disable-gpu"  # the page
        os.environ["QSG_RHI_PREFER_SOFTWARE_RENDERER"] = "1"  # the window around it


def colours(view) -> int:
    """How many colours the page shows, looking at a dot every 50 px. Under 4: nothing was drawn."""
    img = view.grab().toImage()
    return len({img.pixel(x, y) for x in range(0, img.width(), 50) for y in range(0, img.height(), 50)})


def start_beta(settings: QSettings, catlas: QSettings):
    """First start of Catlas Beta: copy the settings and claims of Catlas, which stay as they are. Not its backup folder,
    or both apps would keep their claims in the same files."""
    if settings.contains("version"):  # saved once the first start got as far as the page
        return
    for k in catlas.allKeys():
        if k not in ("version", "backupDir") and not settings.contains(k):  # the language may be there: picked in the installer
            settings.setValue(k, catlas.value(k))
    settings.sync()  # it may start itself again as administrator now
    mine = Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
    mine.mkdir(parents=True, exist_ok=True)
    for f in mine.with_name("UltimateMap").glob("*.json"):
        if not (mine / f.name).exists():
            shutil.copy2(f, mine)


def claims_dir() -> Path:
    """Claims live in the user's AppData, so re-cloning the repo or re-importing the map keeps them."""
    d = Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
    d.mkdir(parents=True, exist_ok=True)
    old = DATA / "claimed.json"  # where the first prototype kept them
    if old.exists() and not (d / "claimed.json").exists():
        shutil.move(old, d / "claimed.json")
    return d


def profile_file(name: str) -> str:
    """Claims file of a local profile. "Main" keeps the original name so old claims carry over."""
    slug = re.sub(r"[^\w-]+", "-", name).strip("-")[:40] or "profile"
    return "claimed.json" if name == "Main" else f"claimed-{slug}.json"


def onedrive_dir() -> str:
    """Suggested backup folder: OneDrive syncs it to the cloud, so a dead PC loses nothing."""
    od = os.environ.get("OneDrive") or os.environ.get("OneDriveConsumer")
    return str(Path(od) / FOLDER) if od else ""


def map_dir(map_id: int | None = None) -> Path:
    """Data folder of a map: Teyvat stays in DATA (older installs), the others in DATA/maps/<id>."""
    map_id = MAP_ID if map_id is None else map_id
    return DATA if map_id == 2 else DATA / "maps" / str(map_id)


def map_ready(map_id: int | None = None) -> bool:
    d = map_dir(map_id)
    return (d / "markers.json").exists() and (d / "tiles" / "meta.json").exists()


TRACKERS: dict[int, MinimapTracker] = {}  # built feature indexes, kept so switching maps back is instant
_build_lock = threading.Lock()
_building: set[int] = set()


def read_floors(map_id: int | None = None) -> list[dict]:
    """The map's underground layers with their box in map px, and "path": the image, "" if it isn't on disk."""
    d = map_dir(map_id)
    try:
        floors = json.loads((d / "floors.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [f | {"path": str(d / f["img"]) if (d / f["img"]).exists() else ""} for f in floors if f.get("x0") is not None and f["id"]]


def get_tracker(map_id: int, progress=None) -> MinimapTracker:
    with _build_lock:  # one build at a time: two writers of the same map_features.npz would clash
        if map_id not in TRACKERS:
            d = map_dir(map_id)
            if progress:
                progress("Loading map image", 0.02)
            meta = json.loads((d / "tiles" / "meta.json").read_text(encoding="utf-8"))
            TRACKERS[map_id] = MinimapTracker(lambda: read_image(str(d / "map.png")), str(d / "map_features.npz"),
                                              (meta["height"], meta["width"]), progress, [f for f in read_floors(map_id) if f["path"]])
        return TRACKERS[map_id]


def peek_tracker(map_id: int) -> MinimapTracker | None:
    """Tracker if built; otherwise start building it in the background and return None."""
    if map_id not in TRACKERS and map_id not in _building:
        _building.add(map_id)
        threading.Thread(target=get_tracker, args=(map_id,), daemon=True).start()
    return TRACKERS.get(map_id)


class ImportWorker(QThread):
    """First launch (or 'Update map'): download map art + pins from HoYoLAB, with progress."""
    progress = Signal(str, float)
    failed = Signal(str, str)  # importer.error_kind, error text

    def __init__(self, map_id: int, lang: str = "en-us"):
        super().__init__()
        self.map_id, self.lang = map_id, lang  # lang: HoYoLAB's, for pin and region names
        self.ok = False

    def run(self):
        from .importer import run_import
        try:
            if BETA and not map_ready(self.map_id) and self.copy_map():
                self.ok = True
                return
            run_import(str(map_dir(self.map_id)), map_id=self.map_id, lang=self.lang, progress=lambda s, f: self.progress.emit(s, f))
            self.ok = True
        except Exception as e:  # network down, API changed...: show it, keep the app usable for a retry
            log.exception("map download failed")
            self.failed.emit(importer.error_kind(e), f"{type(e).__name__}: {e}")

    def copy_map(self) -> bool:
        """Catlas Beta: take the map that Catlas has downloaded, if there is one, instead of downloading it again."""
        new = map_dir(self.map_id)
        old = DATA.parent.with_name("UltimateMap") / "data" / new.relative_to(DATA)
        if not (old / "markers.json").exists():
            return False
        self.progress.emit("Copying the map from Catlas", 0.1)
        later = ("markers.json", "maps")  # markers.json says the map is complete, so it goes last; maps: the other maps
        try:
            shutil.copytree(old, new, ignore=lambda d, names: later if Path(d) == old else (), dirs_exist_ok=True)
            shutil.copy2(old / "markers.json", new)
        except OSError as e:  # shutil.Error too
            log.warning("can't copy the map: %s", e)
            return False
        self.lang = QSettings("ultimap", "ultimap").value(f"dataLang/{self.map_id}", "en-us")
        return map_ready(self.map_id)


class UpdateWorker(QThread):
    """Asks GitHub for the latest release. Sends nothing about you; done({}) when it can't tell (offline...)."""
    done = Signal(dict, bool)  # GitHub's release or {}, asked with a button

    def __init__(self, manual: bool):
        super().__init__()
        self.manual = manual

    def run(self):
        release = {}
        try:
            req = urllib.request.Request(LATEST, headers={"User-Agent": "UltimateMap", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                release = json.load(r)
        except (OSError, ValueError) as e:
            log.info("update check failed: %s", e)
        self.done.emit(release, self.manual)


class InstallWorker(QThread):
    """Downloads the new version's installer to SETUP, checks it is the file GitHub lists and runs it."""
    progress = Signal(int)  # percent of the download
    state = Signal(str)  # "installing", then "installed" (the new version is opening) or "failed"; "new": you cancelled, so back to the offer

    def __init__(self, file: dict):
        super().__init__()
        self.file = file  # see setup_file

    def run(self):
        try:
            if not self.fetch():
                self.state.emit("new")
                return
            self.state.emit("installing")
            # Reset PyInstaller's variables: the new version would inherit them and take itself for a part of this one.
            subprocess.run(setup_command(), env=os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"}, check=True)
            self.state.emit("installed")
        except Exception:  # connection lost, disk full, not the listed file, blocked by an antivirus...: say so, the app stays as it is
            log.exception("update failed")
            self.state.emit("failed")

    def fetch(self) -> bool:
        sha, got, shown = hashlib.sha256(), 0, 0
        req = urllib.request.Request(self.file["url"], headers={"User-Agent": "UltimateMap"})
        with urllib.request.urlopen(req, timeout=15) as r, open(SETUP, "wb") as out:
            while chunk := r.read(1 << 18):
                if self.isInterruptionRequested():
                    return False
                out.write(chunk)
                sha.update(chunk)
                got += len(chunk)
                if (pct := min(100, got * 100 // self.file["size"])) != shown:
                    shown = pct
                    self.progress.emit(pct)
        if sha.hexdigest() != self.file["sha256"]:
            raise ValueError(f"SHA256 of the download is {sha.hexdigest()}, GitHub lists {self.file['sha256']}")
        return True


class IndexWorker(QThread):
    """Builds/loads the map feature index off the UI thread and reports progress."""
    progress = Signal(str, float)
    done = Signal(int, object)  # map id, tracker

    def __init__(self, map_id: int):
        super().__init__()
        self.map_id = map_id

    def run(self):
        self.done.emit(self.map_id, get_tracker(self.map_id, progress=lambda s, f: self.progress.emit(s, f)))


class IconWorker(QThread):
    """Fetches pin icons an earlier import missed, so pins stop showing letters, and underground layers
    (floor tags, overlay images) an older import never had. First it puts the names into your language, if they're in
    another one. Silent on failure."""
    done = Signal(int, int)  # map id, how many things were added
    renamed = Signal(int, str)  # map id, HoYoLAB's language its names are in now

    def __init__(self, lang: str = "en-us", want: str = ""):
        super().__init__()
        self.lang = lang  # the language the map's names are in, so additions match them
        self.want = want or lang  # the one they should be in
        self.map_id = MAP_ID  # fixed at start: a map switch mid-run mustn't mix two maps' files

    def run(self):
        n, lang, m = 0, self.lang, self.map_id
        out = str(map_dir(m))
        if self.want != lang:
            try:
                importer.rename(out, self.want, m)
                n, lang = 1, self.want
                self.renamed.emit(m, lang)
            except Exception as e:  # offline: the old names stay, try again next launch
                log.warning("names stay in %s: %s", lang, e)
        try:
            n += importer.ensure_puzzles(out, lang=lang, map_id=m)
        except Exception as e:
            log.warning("puzzle download failed: %s", e)
        try:
            n += importer.ensure_icons(out, lang=lang, map_id=m)
        except Exception as e:  # offline, host refused...: letters stay, try again next launch
            log.warning("icon refresh failed: %s", e)
        try:
            n += importer.ensure_floors(out, lang=lang, map_id=m)
        except Exception as e:
            log.warning("underground layers refresh failed: %s", e)
        try:
            n += importer.ensure_regions(out, lang=lang, map_id=m)
        except Exception as e:
            log.warning("region refresh failed: %s", e)
        self.done.emit(m, n)


class PointInfo(QObject):
    """Where-exactly hint + photo per HoYoLAB pin, fetched once off the UI thread and cached in DATA/photos."""
    ready = Signal(str, dict)  # marker id, {"content": str, "img": local path or ""}

    def __init__(self):
        super().__init__()
        self.cache: dict[str, dict] = {}
        self.busy: set[str] = set()

    def want(self, marker_id: str):
        lang = i18n.hoyolab_lang()  # hints come in the UI language where HoYoLAB has it
        key = f"{lang}:{marker_id}"
        if key in self.cache:
            self.ready.emit(marker_id, self.cache[key])
        elif marker_id.startswith("hoyolab-") and key not in self.busy:
            self.busy.add(key)
            threading.Thread(target=self._fetch, args=(marker_id, MAP_ID, lang), daemon=True).start()

    def _fetch(self, marker_id, map_id, lang="en-us"):
        pid = marker_id.removeprefix("hoyolab-")
        key = f"{lang}:{marker_id}"
        d = DATA / "photos"
        try:
            d.mkdir(parents=True, exist_ok=True)
            meta = d / (f"{pid}.json" if lang == "en-us" else f"{pid}.{lang}.json")  # en-us: name older caches used
            info = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
            if not info.get("img") and not info.get("allLangs"):  # caches from before photos came from every language
                try:
                    info = importer.point_info(int(pid), lang=lang, map_id=map_id) | {"allLangs": True}
                    meta.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
                except OSError:
                    if not info:  # offline with an old cache: its hint still helps
                        raise
            img = ""
            if info.get("img"):
                ext = Path(info["img"].split("?")[0]).suffix.lower()
                path = d / (pid + (ext if ext in (".png", ".jpg", ".jpeg", ".webp") else ".png"))
                if not path.exists():
                    try:
                        data = importer.get(info["img"])
                        if data:
                            path.write_bytes(data)
                    except OSError as e:  # photo host unreachable: hint text alone still helps
                        log.info("photo %s skipped: %s", pid, e)
                img = str(path) if path.exists() else ""
            out = {"content": info.get("content") or "", "img": img}
            self.cache[key] = out
            self.ready.emit(marker_id, out)
        except Exception as e:  # nice-to-have: never break tracking over it
            log.warning("point info %s failed: %s", pid, e)
            self.ready.emit(marker_id, {"content": "", "img": ""})  # the panel waits with the last pin's photo until this one's is here
        finally:
            self.busy.discard(key)


def farm_key(map_id: int, item: int, spot: dict | None = None) -> str:
    """A farm spot's name in MarkerDB.farmed; without spot, what those of the item start with."""
    return f"{map_id}/{item}/" + (f"{spot['x']}/{spot['y']}" if spot else "")


class RouteData(QObject):
    """Farming-route items and spots from HoYoLAB, fetched off the UI thread (cached in <map dir>/routes)."""
    items = Signal(int, list)  # map id, [{id, name, group, count, icon}]
    icons = Signal(int)  # map id: item icons downloaded (or their links saved)
    spots = Signal(int, list, list)  # map id, label ids, [{x, y, ug, item}]
    guide = Signal(int, str, list, int)  # map id, route name, stops (see region_route), the item it's for (0: what's left)
    line = Signal(int, list)  # which one was asked for, the line on the map: points per leg (see terrain.py)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.terrain: dict[int, Terrain | None] = {}  # map id -> what its picture says about the ground
        self.lock = threading.Lock()  # one download at a time: they share cache files, and the next one then finds it cached
        self.doors: dict[int, list[dict]] = {}  # map id -> ways underground (importer.doors), there once a route has loaded

    def load_items(self, map_id):
        threading.Thread(target=self._items, args=(map_id, i18n.hoyolab_lang()), daemon=True).start()

    def _items(self, map_id, lang):
        items = self._run(self.items, map_id, importer.route_items, (), lang)
        if items:  # the list shows first; icons trickle in after
            importer.route_icons(str(map_dir(map_id)), items)
            self.icons.emit(map_id)

    def _doors(self, map_id, lang) -> list[dict]:
        if map_id not in self.doors:
            try:
                self.doors[map_id] = importer.doors(str(map_dir(map_id)), map_id=map_id, lang=lang)
            except Exception as e:  # offline, or a map without any: the line goes straight to underground pins
                log.warning("cave entrances failed: %s", e)
        return self.doors.get(map_id, [])

    def land(self, map_id) -> Terrain | None:
        if map_id not in self.terrain:
            try:
                self.terrain[map_id] = Terrain(str(map_dir(map_id)), map_id, read_floors(map_id))
            except Exception as e:  # routes work without it: straight over everything
                log.warning("terrain failed: %s", e)
                self.terrain[map_id] = None
        return self.terrain[map_id]

    def far(self, map_id):
        """How far it is from one place to another, as routes.py takes it."""
        land = self.terrain.get(map_id)
        return land.walk if land else _d

    def plan_line(self, map_id, n, stops):
        threading.Thread(target=self._line, args=(map_id, n, stops), daemon=True).start()

    def _line(self, map_id, n, stops):
        try:
            legs = self.land(map_id).line(stops, self.doors.get(map_id, []))
        except Exception as e:
            log.warning("route line failed: %s", e)
            legs = curve([(s["x"], s["y"]) for s in stops])
        self.line.emit(n, legs)

    def load_spots(self, map_id, label_ids):
        threading.Thread(target=self._run, args=(self.spots, map_id, importer.spots_of, (label_ids,), i18n.hoyolab_lang()),
                         daemon=True).start()

    def plan_guide(self, map_id, name, left, start):
        threading.Thread(target=self._guide, args=(map_id, name, left, start, i18n.hoyolab_lang()), daemon=True).start()

    def plan_farm(self, map_id, item, area, pins, start, farmed=(), level="all"):
        """A route through every spot of an item, in one nation or ("") on the whole map. pins: the map's, they know the nations.
        farmed: keys (see farm_key) of the spots to leave out, because they're still growing back. level: see markers.LEVELS."""
        threading.Thread(target=self._farm, args=(map_id, item, area, pins, start, i18n.hoyolab_lang(), farmed, level), daemon=True).start()

    def _farm(self, map_id, item, area, pins, start, lang, farmed=(), level="all"):
        spots = self._run(None, map_id, importer.route_points, (item["id"],), lang)
        if spots is not None:
            spots = [{**s, "id": f"stop-{k}"} for k, s in enumerate(located(spots, pins))]
            spots = [s for s in spots if area in ("", s["area"])] or spots  # it doesn't grow there: go where it does
            spots = [s for s in spots if on_level(level, s["ug"]) and farm_key(map_id, item["id"], s) not in farmed]
            self._guide(map_id, item["name"], spots, start, lang, item["id"])

    def _guide(self, map_id, name, left, start, lang, item=0):
        ways = []
        try:  # without the lock: its file is its own, and icon downloads can hold that for a while
            ways = importer.waypoints(str(map_dir(map_id)), map_id=map_id, lang=lang)
        except Exception as e:  # offline: the route still works, it just can't say where to teleport
            log.warning("waypoints failed: %s", e)
        self.guide.emit(map_id, name, region_route(left, ways, start, self._doors(map_id, lang), best_first=bool(item), terrain=self.land(map_id)), item)

    def _run(self, signal, map_id, fn, args, lang="en-us"):
        try:
            with self.lock:
                out = fn(str(map_dir(map_id)), *args, map_id=map_id, lang=lang)
            if signal:
                signal.emit(map_id, *args, out)
            return out
        except Exception as e:  # offline, API changed...: the rest of the app keeps working
            log.warning("route data failed: %s", e)
            self.failed.emit(str(e))


class HdArt(QObject):
    """Full-size map art, downloaded once the map is already usable (minutes; resumes next launch if you quit)."""
    started = Signal(int)  # map id
    ready = Signal(int, dict)  # map id, hd.json

    def __init__(self):
        super().__init__()
        self.busy: set[int] = set()

    def load(self, map_id):
        if map_id not in self.busy:
            self.busy.add(map_id)
            threading.Thread(target=self._run, args=(map_id,), daemon=True).start()

    def _run(self, map_id):
        try:
            hd = importer.ensure_hd(str(map_dir(map_id)), map_id=map_id, started=lambda: self.started.emit(map_id))
            if hd:
                self.ready.emit(map_id, hd)
        except Exception as e:  # offline, disk full...: the normal art stays, try again next launch
            log.warning("full-size art failed: %s", e)
        finally:
            self.busy.discard(map_id)


class TrackWorker(QThread):
    fix = Signal(float, float, float, int, bool, float, int)  # x, y, scale, inliers, is_global, heading (-1 = unknown), floor (0 = surface)
    lost = Signal(bool)  # True: a far-away match is waiting to repeat before we believe it
    paused = Signal()  # a menu or the big map covers the minimap
    preview = Signal(str)  # minimap crop as a JPEG data URL
    elsewhere = Signal(int)  # the minimap matches another downloaded map: switch to it
    stats = Signal(object)  # about once a second: {fps, ms, w, h, armed, ...} for the capture screen
    failed = Signal(str)  # reading or matching a frame raised: the error text
    ended = Signal()  # the source closed by itself (game closed or minimised)

    STRONG = 25  # inliers of a local match that prove the minimap is there, whatever the menu check says
    SAME = 0.5  # mean difference (of 255) below which two minimap crops count as the same picture: you are standing still
    EVERY = 5  # while nothing can change (standing still, a menu, lost for a while) only every fifth frame is matched: 2 a second
    PERIOD = 0.1  # seconds from one frame to the next: 10 a second is plenty for walking speed
    IDLE = 0.0  # Android: rest at least this many times as long as the frame took, so a slow or hot phone isn't kept busy

    def __init__(self, source, tracker: MinimapTracker, others=()):
        super().__init__()
        self.source, self.tracker, self.running = source, tracker, True
        self.others = list(others)  # other downloaded map ids to try once we've been lost a while
        self.gate, self.guard = MinimapGate(), TeleportGuard()
        self.cmd = None  # ("find",) or ("relocate", x, y), set from the UI thread, run at the next frame
        self.latest = None  # last minimap crop, for diagnostics
        self.places = []  # where find_minimap() saw it in a row, while it isn't where we look

    def follow_layout(self, mm):
        """The controller layout has the minimap somewhere else and smaller: look there once it was seen there 3 times."""
        if similarity(n_signature(mm), DRAWN_N) >= self.gate.like_n:  # the N is where it should be
            self.places.clear()
            return False
        at = find_minimap(self.source.corner())
        x, y, w, _ = self.source.rect
        if at is None or np.hypot(at[0] - x - w / 2, at[1] - y - w / 2) < 4:  # not there, or only the N is covered
            self.places.clear()
            return False
        if self.places and np.abs(np.subtract(at, self.places[0])).max() > 12:
            self.places.clear()
        self.places.append(at)
        if len(self.places) < 3:
            return False
        cx, cy, size = np.median(self.places, axis=0)
        self.places.clear()
        kx, ky, kw, _ = MINIMAP_RECT_1080P
        back = np.hypot(cx - kx - kw / 2, cy - ky - kw / 2) < 4 and abs(size - kw) < 12
        self.source.rect = MINIMAP_RECT_1080P if back else (float(cx - size / 2), float(cy - size / 2), float(size), float(size))
        log.info("another layout: the minimap is at %s", [round(v) for v in self.source.rect])
        self.gate.reset()
        self.guard.scale = None
        if self.tracker.last:  # the same map on fewer or more pixels
            self.tracker.last = replace(self.tracker.last, scale=self.tracker.last.scale * w / self.source.rect[2])
        return True

    def step(self, mm):
        """One frame: menu check, match, teleport guard. Returns ("fix", Fix) / ("paused", None) / ("lost", Fix|None)."""
        vis = self.gate.visible(mm)
        prev = self.tracker.last
        f = self.tracker.locate(mm, quick=vis is False)
        if not f and vis is not False:
            f = self.tracker.search(mm)
        if vis is False and not (f and not f.is_global and f.inliers >= self.STRONG):
            self.tracker.last = prev  # keep the last good position while the menu is up
            self.guard.pending.clear()
            return "paused", None
        if f and self.guard.accept(f.x, f.y, f.is_global, f.scale):
            if not f.is_global and f.inliers >= 20:
                self.gate.learn(mm)
            return "fix", f
        if f:
            self.tracker.last = prev  # unconfirmed jump: keep searching from where we were
        return "lost", f

    def run(self):
        # One core, steadily: OpenCV's pool spread each frame over every core and kept them spinning in between, which
        # cost more than it saved and hitched the game. Back to its default below, for building a map's index.
        cv2.setNumThreads(1)
        n, lost_since, probe, hits = 0, None, 0, {}
        win = {"t": time.perf_counter(), "frames": 0, "ms": 0.0, "fix": 0, "global": 0, "inl": 0, "paused": 0, "errors": 0}
        logged, errors = time.perf_counter(), 0
        seen, state, fix, shown = None, None, None, False  # the last crop that was matched, what came of it, and is the preview up to date
        previewed = 0.0  # when the page last got one
        while self.running and not self.source.closed:
            t0 = time.perf_counter()
            cmd, self.cmd = self.cmd, None
            if cmd and cmd[0] == "find":
                self.tracker.reset()
                self.guard.reset()
                log.info("Find me: whole-map search")
            elif cmd and cmd[0] == "relocate":
                self.tracker.relocate(cmd[1], cmd[2])
                self.guard.reset(cmd[1], cmd[2])
                log.info("Relocate: searching around %.0f, %.0f", cmd[1], cmd[2])
            try:
                mm = self.source.read()
                if mm is not None and (self.places or n % self.EVERY == 0) and self.follow_layout(mm):
                    mm = self.source.read()
                if mm is not None:
                    self.latest = mm
                    win["frames"] += 1
                    same = seen is not None and seen.shape == mm.shape and cv2.absdiff(mm, seen).mean() < self.SAME
                    shown &= same
                    # Matching is the costly part, so it waits while it couldn't tell us anything new: the picture hasn't
                    # changed since a fix, a menu still covers the minimap, or nothing has matched for 3 seconds (a
                    # domain, a loading screen). A far-away match that is waiting to repeat gets its next frame at once.
                    still = state == "fix" and same and fix[-1] == self.tracker.floor_seen  # else a new floor still has to prove itself
                    slow = (state == "paused" and self.gate.visible(mm) is False
                            or state == "lost" and t0 - lost_since > 3 and not self.guard.pending)
                    # (a source that already reads only now and then, as Android's does without the game in sight, has every picture matched)
                    matched = bool(cmd) or not (still or slow and n % self.EVERY and not getattr(self.source, "rare", False))
                    if matched:
                        seen = mm
                        state, f = self.step(mm)
                        if state == "fix":
                            lost_since = None
                            hd = heading(mm)
                            fix = (f.x, f.y, f.scale, f.inliers, f.is_global, -1.0 if hd is None else hd, f.floor)
                        elif state == "lost":
                            self.lost.emit(f is not None)
                            lost_since = lost_since or t0
                            if f is None and self.others and t0 - lost_since > 3:  # one other map per try
                                mid = self.others[probe % len(self.others)]
                                probe += 1
                                t = peek_tracker(mid)
                                g = t and (t.reset() or t.locate(mm))
                                prev = hits.get(mid)
                                # two fixes in a row at the same spot: a single match could be chance
                                if g and prev and abs(g.x - prev.x) + abs(g.y - prev.y) < 60:
                                    log.info("Minimap matches map %s: switching", mid)
                                    self.elsewhere.emit(mid)
                                    self.running = False
                                hits[mid] = g
                    if state == "fix" and (matched or n % self.EVERY == 0):  # standing still: now and then, so auto-collect keeps counting
                        win["fix"] += 1
                        win["global"] += fix[4]
                        win["inl"] += fix[3]
                        self.fix.emit(*fix)
                    elif state == "paused":
                        win["paused"] += 1
                        self.paused.emit()
                    n += 1
                    if not shown and t0 - previewed >= 1:  # once a second is enough to see what the app sees
                        shown, previewed = True, t0
                        jpg = cv2.imencode(".jpg", mm, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
                        self.preview.emit("data:image/jpeg;base64," + base64.b64encode(jpg).decode())
                errors = 0
            except Exception as e:  # never let the thread die silently: log it, show it, keep trying
                errors += 1
                win["errors"] += 1
                if errors in (1, 10) or errors % 100 == 0:
                    log.exception("frame failed (%s in a row)", errors)
                    self.failed.emit(f"{type(e).__name__}: {e}")
                if errors >= 300:  # ~30 s of nothing but errors: give up, the status says why
                    break
            win["ms"] += (time.perf_counter() - t0) * 1000
            now = time.perf_counter()
            if now - win["t"] >= 1.0:
                dt = now - win["t"]
                st = {"fps": round(win["frames"] / dt, 1), "ms": round(win["ms"] / max(win["frames"] + win["errors"], 1)),
                      "size": self.source.size, "fixes": win["fix"], "global": win["global"], "paused": win["paused"],
                      "inliers": round(win["inl"] / max(win["fix"], 1)), "armed": self.gate.armed, "errors": win["errors"]}
                self.stats.emit(st)
                if now - logged >= 10:  # low rate: enough to see what tracking was like before a problem
                    log.info("tracking: %s", st)
                    logged = now
                win = {"t": now, "frames": 0, "ms": 0.0, "fix": 0, "global": 0, "inl": 0, "paused": 0, "errors": 0}
            took = time.perf_counter() - t0
            rest = 0.0 if self.guard.pending else min(self.IDLE * took, 5)  # a far-away match gets its second look at once
            until = t0 + took + max(rest, self.PERIOD - took)
            while self.running and not self.cmd and (left := until - time.perf_counter()) > 0:  # Stop and Find me don't wait for it
                time.sleep(min(left, 0.1))
        cv2.setNumThreads(-1)
        if self.running:  # the source ended by itself
            log.warning("capture ended: source closed=%s", self.source.closed)
            self.ended.emit()
        try:
            self.source.stop()
        except Exception:
            log.exception("stopping capture failed")


class Bridge(QObject):
    """Slots the page calls through QWebChannel. Thin: everything goes to MainWindow."""

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.w = win

    @Slot()
    def ready(self): self.w.on_page_ready()

    @Slot(str)
    def toggleClaim(self, marker_id): self.w.set_claimed(marker_id, marker_id not in self.w.db.claimed)

    @Slot()
    def refreshWindows(self): self.w.send_windows()

    @Slot(str)
    def startWindow(self, title): self.w.start_window(title)

    @Slot()
    def startFile(self): self.w.pick_file()

    @Slot()
    def stop(self):
        self.w.stop()
        self.w.auto_ok = False  # you stopped it: stay stopped until the game is reopened

    @Slot(str, str)
    def setOption(self, key, value): self.w.set_option(key, value)

    @Slot()
    def undo(self): self.w.undo_claim()

    @Slot()
    def updateMap(self): self.w.start_import()

    @Slot()
    def checkUpdates(self): self.w.check_updates(manual=True)

    @Slot()
    def installUpdate(self): self.w.install_update()

    @Slot()
    def cancelUpdate(self): self.w.install.requestInterruption()

    @Slot()
    def hideUpdate(self): self.w.upd = None

    @Slot()
    def exportClaims(self): self.w.export_claims()

    @Slot()
    def importClaims(self): self.w.import_claims()

    @Slot()
    def openHoyolabList(self): QDesktopServices.openUrl(QUrl(importer.FOUND_URL.format(MAP_ID)))

    @Slot(bool)
    def readHoyolab(self, from_file): self.w.read_hoyolab(from_file)

    @Slot()
    def addHoyolab(self): self.w.add_hoyolab()

    @Slot()
    def dropHoyolab(self): self.w.drop_hoyolab()

    @Slot()
    def readAppsample(self): self.w.read_appsample()

    @Slot()
    def addAppsample(self): self.w.add_appsample()

    @Slot()
    def hoyolabState(self): self.w.send_hoyolab()

    @Slot(str, bool, str)
    def markRegion(self, key, explored, kind): self.w.mark_regions([key], explored, kind)

    @Slot(str)
    def startGuide(self, spec): self.w.start_guide(json.loads(spec))

    @Slot(str, bool)
    def setSkipped(self, marker_id, skipped): self.w.set_skipped([marker_id], skipped)

    @Slot()
    def unskipAll(self): self.w.set_skipped(self.w.db.skipped, False)

    @Slot(str, str)
    def setHotkey(self, name, combo): self.w.set_hotkey(name, combo)

    @Slot()
    def resetHotkeys(self): self.w.use_hotkeys(dict(hotkeys.DEFAULTS))

    @Slot()
    def resetSizes(self): self.w.reset_sizes()

    @Slot()
    def placeOverlays(self): self.w.place_overlays()

    @Slot(bool)
    def recordKey(self, on): self.w.record_key(on)

    @Slot(str)
    def setProfile(self, name): self.w.switch_profile(name)

    @Slot()
    def newProfile(self): self.w.new_profile()

    @Slot()
    def chooseBackup(self): self.w.choose_backup()

    @Slot(str)
    def pointInfo(self, marker_id): self.w.info.want(marker_id)

    @Slot(str)
    def setMap(self, map_id): self.w.switch_map(int(map_id))

    @Slot(str)
    def markRegions(self, keys_json): self.w.mark_regions(json.loads(keys_json), True)

    @Slot(str)
    def renameProfile(self, name): self.w.rename_profile(name)

    @Slot()
    def runSetup(self): self.w.maybe_setup(force=True)

    @Slot()
    def helloDone(self): self.w.hello_done()

    @Slot()
    def setupDone(self): self.w.setup_done()

    @Slot(bool)
    def runTour(self, force): self.w.start_tour(force)

    @Slot()
    def tourDone(self): self.w.tour_done()

    @Slot(int, str)
    def farmItem(self, label_id, area): self.w.start_farm(label_id, area)

    @Slot(int)
    def forgetFarmed(self, label_id): self.w.forget_farmed(label_id)

    @Slot()
    def skipStop(self): self.w.skip_stop()

    @Slot()
    def clearRoute(self): self.w.clear_route()

    @Slot(str)
    def setCharacter(self, char_id): self.w.set_character(char_id)

    @Slot(str)
    def setLang(self, code): self.w.set_lang(code)

    @Slot()
    def findMe(self): self.w.find_me()

    @Slot(float, float)
    def relocate(self, x, y): self.w.relocate(x, y)

    @Slot()
    def captureInfo(self): self.w.send_cap()

    @Slot(bool)
    def saveDiagnostics(self, with_frame): self.w.save_diagnostics(with_frame)

    @Slot(str)
    def claim(self, marker_id): self.w.claim_from_panel(marker_id)

    @Slot()
    def restartAsAdmin(self): self.w.restart_as_admin()

    @Slot()
    def hideAdminNotice(self): self.w.settings.setValue("adminNoticeHidden", "true")

    @Slot(str)
    def openLink(self, name): self.w.open_link(name)

    @Slot(bool)
    def setPhone(self, on): self.w.set_phone(on)

    @Slot()
    def newPhoneCode(self): self.w.new_phone_code()


# Where the badge sits over the game, in 1920x1080 coords of its centre. Anchor says which edge
# the x is measured from, so the spot stays put on ultrawide screens.
BADGE_SPOTS = {
    "Right of minimap": ("left", 318, 124),
    "Below minimap": ("left", 168, 290),
    "Top centre": ("center", 960, 70),
    "Above health bar": ("center", 960, 940),
    "Right side": ("right", 1840, 640),
}


def spot_at(spot: str) -> tuple[str, int, int]:
    """One of BADGE_SPOTS by its name, or a place of the player's own, written like them: "left 318 124"."""
    own = re.fullmatch(r"(left|center|right) (\d{1,5}) (\d{1,5})", spot)
    return (own[1], int(own[2]), int(own[3])) if own else BADGE_SPOTS.get(spot, next(iter(BADGE_SPOTS.values())))


def spot_of(x: float, y: float, game: QRectF) -> str:
    """The other way round: the place of a point on the screen, measured from the side of the game it is on."""
    s, x, y = game.height() / 1080, min(max(x - game.x(), 0), game.width()), min(max(y - game.y(), 0), game.height())
    side, x = (("left", x / s) if x < game.width() / 3 else ("right", 1920 - (game.width() - x) / s) if x > game.width() * 2 / 3
               else ("center", 960 + (x - game.width() / 2) / s))
    return f"{side} {max(0, round(x))} {round(y / s)}"


def game_area(rect) -> tuple[QRectF, float]:
    """The game's window (real px, as Windows says; None: as if it filled the main screen) in Qt's px, and how many real
    px go into one. Qt keeps each screen's corner where Windows has it and only scales from there."""
    screen = QGuiApplication.primaryScreen()
    if not rect:
        return QRectF(screen.geometry()), screen.devicePixelRatio()
    x, y, w, h = rect
    for s in QGuiApplication.screens():
        g, k = s.geometry(), s.devicePixelRatio()
        if 0 <= x + w / 2 - g.x() < g.width() * k and 0 <= y + h / 2 - g.y() < g.height() * k:
            screen = s
    o, k = screen.geometry().topLeft(), screen.devicePixelRatio()
    return QRectF(o.x() + (x - o.x()) / k, o.y() + (y - o.y()) / k, w / k, h / k), k


def minimap_box(game: QRectF, minimap) -> QRectF:
    """Where the game shows its minimap, in Qt's px."""
    x, y, w, h = (v * game.height() / 1080 for v in minimap)
    return QRectF(game.x() + x, game.y() + y, w, h)


class BadgeSlot(QWidget):
    """One marker on the badge: round icon, the key that claims it, and its photo and hint once fetched."""
    SIZE = 64
    PHOTO = (240, 135)
    BOX = "background: rgba(15,15,35,200); color: #E2E8F0; border-radius: 6px;"
    BLINK = tuple((i / 9, v) for i, v in enumerate((1, 0.15, 1, 0.15, 1, 0.15, 1, 0.15, 1, 0)))  # time, opacity: four blinks, then fade out
    BLINK_MS = 3200  # the page's --blink and Badge.kt's BLINK_MS are the same

    def __init__(self, parent):
        super().__init__(parent)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(2)
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignCenter)
        self.key = QLabel()  # plus "▼ B1" when the marker is underground
        self.key.setAlignment(Qt.AlignCenter)
        self.photo = QLabel()
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.card = QWidget()  # the photo and its hint: under the badge, or in ClaimBadge.apart
        card = QVBoxLayout(self.card)
        card.setContentsMargins(0, 0, 0, 0)
        card.setSpacing(2)
        for w in (self.photo, self.hint):
            card.addWidget(w)
        for w in (self.icon, self.key, self.card):
            self.lay.addWidget(w)
        self.fade = QGraphicsOpacityEffect(self)
        self.fade.setEnabled(False)
        self.setGraphicsEffect(self.fade)
        self.anim = QPropertyAnimation(self.fade, b"opacity", self)
        self.anim.setDuration(self.BLINK_MS)
        for t, v in self.BLINK:
            self.anim.setKeyValueAt(t, v)
        self.card_fade = QGraphicsOpacityEffect(self.card)  # the same for a card that isn't under the badge
        self.card_fade.setEnabled(False)
        self.card.setGraphicsEffect(self.card_fade)
        self.anim.valueChanged.connect(self.card_fade.setOpacity)
        self.set_sizes(100, 100)
        self.clear()

    @property
    def leaving(self) -> bool:
        return self.anim.state() == QPropertyAnimation.Running

    def clear(self):
        self.stay()
        self.marker_id = None
        self.card.hide()
        self.hide()

    def stay(self):
        self.anim.stop()
        self.fade.setEnabled(False)
        self.card_fade.setEnabled(False)

    def show_marker(self, marker: dict, pm: QPixmap, key: str) -> bool:
        """True when this is a different marker than the one shown before."""
        new = marker["id"] != self.marker_id
        if new:
            self.clear()
            self.marker_id = marker["id"]
        elif self.leaving:  # its claim was undone
            self.stay()
        if pm.isNull():
            self.icon.setText(marker["type"][:1])  # no icon downloaded: first letter of the type
        else:
            self.icon.setPixmap(pm)
        self._style("#F59E0B")
        self.key.setText((key + (f"  ▼ {marker.get('floorShort') or tr('underground')}" if marker.get("floorId") else "")).strip())
        self.key.setVisible(bool(self.key.text()))
        self.show()
        return new

    def leave(self):
        """Claimed: all green with a tick, blink, fade out."""
        self._style("#22C55E", "rgba(34,197,94,150)")
        self.key.setText("✓")
        self.key.show()
        self.fade.setEnabled(True)
        self.card_fade.setEnabled(self.card.parent() is not self)
        self.anim.start()

    def set_sizes(self, badge: int, photo: int):
        """In % of the original: the icon with its key, and the photo with its hint."""
        self.side = self.SIZE * badge // 100
        self.photo_wh = [v * photo // 100 for v in self.PHOTO]
        self.icon.setFixedSize(self.side, self.side)
        self.key.setMinimumWidth(self.side)  # centred under the icon, whichever side the badge lines up on
        self.key.setStyleSheet(self.BOX + f"font: 600 {max(10, 12 * badge // 100)}px 'Segoe UI'; padding: 1px 6px;")
        self.photo.setFixedSize(*self.photo_wh)
        self.hint.setStyleSheet(self.BOX + f"font: {max(10, 12 * photo // 100)}px 'Segoe UI'; padding: 4px 8px;")

    def set_info(self, info: dict):
        pm = QPixmap(info["img"]) if info.get("img") else QPixmap()
        if not pm.isNull():  # crop to fill, then round the corners
            w, h = self.photo_wh
            pm = pm.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            pm = pm.copy((pm.width() - w) // 2, (pm.height() - h) // 2, w, h)
            out = QPixmap(w, h)
            out.fill(Qt.transparent)
            p = QPainter(out)
            p.setRenderHint(QPainter.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(0, 0, w, h), 10, 10)
            p.setClipPath(clip)
            p.drawPixmap(0, 0, pm)
            p.end()
            self.photo.setPixmap(out)
        self.photo.setVisible(not pm.isNull())
        self.hint.setText(info.get("content") or "")
        # wrapped labels don't report their height to the layout: size it ourselves, ≤ photo width
        w = min(self.photo_wh[0], self.hint.sizeHint().width())
        self.hint.setFixedSize(w, self.hint.heightForWidth(w))
        self.hint.setVisible(bool(info.get("content")))
        self.card.setVisible(not pm.isNull() or bool(info.get("content")))

    def _style(self, border: str, fill: str = "rgba(15,15,35,190)"):
        self.icon.setStyleSheet(f"background: {fill}; border: 3px solid {border};"
                                f"border-radius: {self.side // 2}px;")


class ClaimBadge(QWidget):
    """What's next to you, over the game: one marker, or two side by side when both are in reach, each with its own
    claim key. Never takes focus or clicks."""
    SIDE = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.minimap = MINIMAP_RECT_1080P  # where the game shows it now
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.slots = [BadgeSlot(self), BadgeSlot(self)]
        for s in self.slots:
            lay.addWidget(s, 0, Qt.AlignTop)
            s.anim.finished.connect(lambda s=s: self._left(s))
        self._icons: dict[str, QPixmap] = {}
        self._at = ("", None)  # spot, game rect of the last show, to re-place when the size changes
        self.keys = True  # show the claim keys: only where they work, see MainWindow.keys_reach_game
        self.photo_spot = ""  # the photos' own place, as spot_at() takes it; "": under the badge
        self.held = False  # PlaceEditor is open: nothing hides it
        self.apart = QWidget(None, self.windowFlags())  # the photos, once they have a place of their own
        self.apart.setAttribute(Qt.WA_ShowWithoutActivating)
        self.apart.setAttribute(Qt.WA_TranslucentBackground)
        row = QHBoxLayout(self.apart)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

    def hide(self):
        if not self.held:
            super().hide()

    def hideEvent(self, e):
        self.apart.hide()
        super().hideEvent(e)

    def set_sizes(self, badge: int, photo: int):
        for s in self.slots:
            s.set_sizes(badge, photo)
        self._icons.clear()  # scaled for the old size
        self.forget()  # photos are drawn again at this size

    def forget(self):
        """Treat what's near as new: its photo is fetched again, or stays away if it was switched off."""
        for s in self.slots:
            s.clear()

    def set_info(self, marker_id: str, info: dict):
        for s in self.slots:
            if s.marker_id == marker_id:
                s.set_info(info)
                self._place()

    def claimed(self, ids):
        for s in self.slots:
            if s.marker_id in ids and self.isVisible():
                s.leave()

    def _left(self, slot: BadgeSlot):
        slot.clear()
        self._place()

    def show_markers(self, markers: list[dict], spot: str, game_rect) -> list[str]:
        """markers: the one or two to claim, in key order; none hides the badge once a claimed one has faded.
        Returns the ids that weren't on it before."""
        self._at = (spot, game_rect)
        ids, new = [m["id"] for m in markers], []
        busy = [s for s in self.slots if s.leaving and s.marker_id not in ids]
        for s in self.slots:
            if s not in busy and s.marker_id not in ids:
                s.clear()
        used = list(busy)
        for i, m in enumerate(markers):
            # while one fades out the other keeps its place, and a third waits for the next fix
            s = next((s for s in self.slots if s.marker_id in (m["id"], None) and s not in used), None) if busy else self.slots[i]
            if s:
                used.append(s)
                if s.show_marker(m, self._icon(m), KEY[CLAIM_KEYS[i]] if self.keys else ""):
                    new.append(m["id"])
        for s in self.slots:
            if s not in used:
                s.clear()
        self._place()
        return new

    def _icon(self, marker: dict) -> QPixmap:
        path = marker.get("icon")
        if path not in self._icons:
            pm = QPixmap(str(map_dir() / path)) if path else QPixmap()
            side = self.slots[0].side * 5 // 8
            self._icons[path] = pm.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation) if not pm.isNull() else pm
        return self._icons[path]

    def _place(self):
        if not any(s.marker_id for s in self.slots):
            self.hide()
            return
        spot, own = self._at[0], self.photo_spot
        for s in self.slots:
            card = s.card.layout()
            if (s.card.parent() is s) == bool(own):
                up = not s.card.isHidden()
                self.apart.layout().addWidget(s.card, 0, Qt.AlignTop) if own else s.lay.addWidget(s.card)
                s.card.setVisible(up)
            for w in (s.icon, s.key, s.card):
                s.lay.setAlignment(w, self.SIDE[spot_at(spot)[0]])
            for w in (s.photo, s.hint):
                card.setAlignment(w, self.SIDE[spot_at(own or spot)[0]])
            card.activate()
            s.lay.activate()
        half = self.slots[0].side // 2  # whole px, as in parts()
        self._put(self, spot, half, half)
        if own and any(not s.card.isHidden() for s in self.slots):
            self._put(self.apart, own, *(v // 2 for v in self.slots[0].photo_wh))
        else:
            self.apart.hide()

    def _put(self, win, spot, half_w, half_h):
        """Show one of the two windows at its place; half_w, half_h: from its corner to the middle of its icon or photo."""
        win.layout().activate()
        win.adjustSize()
        game, _ = game_area(self._at[1])
        anchor, x, y = spot_at(spot)
        s, w, h = game.height() / 1080, win.width(), win.height()
        # a second marker, and photos under the badge, grow away from the side it is measured from
        left = {"left": x * s - half_w, "center": game.width() / 2 + (x - 960) * s - w / 2,
                "right": game.width() - (1920 - x) * s + half_w - w}[anchor]
        # keep all of it (photo and hint included) on the game screen
        left = min(max(game.x() + left, game.x()), game.x() + game.width() - w)
        top = min(max(game.y() + y * s - half_h, game.y()), game.y() + game.height() - h)
        mini = minimap_box(game, self.minimap)  # and off the game's minimap, which tracking reads
        if game.y() + y * s < mini.bottom():
            left = max(left, mini.right() + 8)
        else:
            top = max(top, mini.bottom() + 8)
        win.move(round(left), round(top))
        win.show()

    def put(self, key: str, spot: str):
        """Move one of the parts() while it is dragged."""
        if key == "photoSpot":
            self.photo_spot = spot
        else:
            self._at = (spot, self._at[1])
        self._place()

    def parts(self) -> dict[str, tuple[QRect, QPoint]]:
        """What PlaceEditor moves, by the option that says where it is: its box on the screen, and the point in it that
        the option names."""
        at = lambda *ws: [QRect(w.mapToGlobal(QPoint(0, 0)), w.size()) for w in ws if not w.isHidden()]
        mid = lambda r: r.topLeft() + QPoint(r.width() // 2, r.height() // 2)
        s = self.slots[0]
        boxes = at(s.icon, s.key)
        out = {"spot": (boxes[0].united(boxes[-1]), mid(boxes[0]))}
        if not s.card.isHidden():
            out["photoSpot"] = (at(s.card)[0], mid(at(s.photo, s.card)[0]))
        return out


CAT_HEX = {"chests": "#F2C46D", "oculi": "#4FD1C5", "puzzles": "#F472B6", "other": "#A78BFA",
           "farm": "#A3E635", "foe": "#F87171"}  # items: to gather, to fight
ROUTE_HEX = "#2DD4BF"  # farming route stops (teal), apart from the gold nearest-target line
CAT_COLORS, ROUTE_COLOR = {k: QColor(v) for k, v in CAT_HEX.items()}, QColor(ROUTE_HEX)


def icon_pixmap(cache: dict, path: str | None, size: int) -> QPixmap:
    key = (path, size)
    if key not in cache:
        pm = QPixmap(str(map_dir() / path)) if path else QPixmap()
        cache[key] = pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation) if not pm.isNull() else pm
    return cache[key]


def marker_color(m: dict) -> QColor:
    return ROUTE_COLOR if m.get("route") else CAT_COLORS[category(m)]


def paint_marker(p: QPainter, pt: QPointF, m: dict, ico: int, icons: dict, near_id):
    """A marker as the overlays draw it: icon on a dark disc, ringed in its colour (gold for the claimable one)."""
    stop = m.get("route")  # farming route: 1 = next stop, 2, 3 = the ones after
    ring = ico / 2 + (4 if m["id"] == near_id or stop == 1 else 2)
    p.setPen(QPen(QColor("#F2C46D") if m["id"] == near_id else marker_color(m), 2.5 if stop == 1 else 2))
    p.setBrush(QColor(7, 8, 12, 150))
    p.drawEllipse(pt, ring, ring)
    pm = icon_pixmap(icons, m.get("icon"), ico)
    if not pm.isNull():
        p.drawPixmap(int(pt.x() - pm.width() / 2), int(pt.y() - pm.height() / 2), pm)
    if m.get("floorId"):  # underground: small gold ▼ at the lower right, "go down to reach it"
        t, k = pt + QPointF(ring * 0.75, ring * 0.75), max(4.0, ico * 0.28)
        p.setPen(QPen(QColor(7, 8, 12, 230), 1.5))
        p.setBrush(QColor("#F2C46D"))
        p.drawPolygon(QPolygonF([t + QPointF(-k, -k * 0.6), t + QPointF(k, -k * 0.6), t + QPointF(0, k * 0.8)]))


def paint_arrow(p: QPainter, tip: QPointF, ux: float, uy: float, col: QColor):
    """Small arrow on a rim, pointing (ux, uy) at something just out of view."""
    back, side = tip - QPointF(ux * 11, uy * 11), QPointF(-uy * 6, ux * 6)
    p.setPen(QPen(QColor(7, 8, 12, 200), 1.5))
    p.setBrush(col)
    p.drawPolygon(QPolygonF([tip, back + side, back - side]))


def paint_path(p: QPainter, you: QPointF, legs: list[list[tuple[float, float]]], scale: float, gap: float):
    """The walk ahead: from you through the next stops, a leg to each (px from you, scale px of them in one here).
    Starts gap px out, so your own arrow stays clear."""
    if not legs:
        return
    pts = [you + QPointF(x / scale, y / scale) for leg in legs for x, y in leg]
    d = pts[0] - you
    n = (d.x() ** 2 + d.y() ** 2) ** 0.5
    out = next((k for k, q in enumerate(pts) if (q.x() - you.x()) ** 2 + (q.y() - you.y()) ** 2 > gap ** 2), len(pts))
    line = QPolygonF(([you + d * (gap / n)] if n > gap else []) + pts[out:])
    p.setBrush(Qt.NoBrush)
    for col, w in ((QColor(7, 8, 12, 170), 5.5), (ROUTE_COLOR, 3)):  # dark edge: shows on snow and sea alike
        p.setPen(QPen(col, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline(line)
    p.setPen(QPen(QColor(7, 8, 12, 170), 1.5))
    p.setBrush(ROUTE_COLOR)
    for leg in legs:  # under the icons: with those switched off, this is where to stop
        p.drawEllipse(you + QPointF(*leg[-1]) / scale, 4, 4)


def paint_teleport(p: QPainter, bottom: QPointF):
    """"Teleport" on a small pill, its bottom edge centred on a point."""
    f = QFont("Segoe UI")
    f.setPixelSize(12)
    f.setWeight(QFont.DemiBold)
    p.setFont(f)
    text = tr("guide.pill")
    w = p.fontMetrics().horizontalAdvance(text) + 18
    r = QRectF(bottom.x() - w / 2, bottom.y() - 20, w, 20)
    p.setPen(QPen(ROUTE_COLOR, 1.5))
    p.setBrush(QColor(7, 8, 12, 225))
    p.drawRoundedRect(r, 10, 10)
    p.setPen(QColor("#EEF1F7"))
    p.drawText(r, Qt.AlignCenter, text)


class MinimapOverlay(QWidget):
    """Draws marker icons on top of the game's own minimap, plus rim arrows toward things just off it.

    It is a separate transparent window that ignores the mouse: nothing touches the game process."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.items: list[tuple[dict, float, float]] = []  # marker, dx, dy in map px from the player
        self.scale = 0.83  # map px per minimap screen px (physical); updated from every fix
        self.near_id = None
        self.path: list[list[tuple[float, float]]] = []  # the route's line up to the next teleport, a leg per stop, like items' dx, dy
        self.hop = False  # the route says to teleport now
        self.pct = 100  # icon size
        self._icons = {}

    def update_view(self, items, scale, near_id, game_rect, path=(), hop=False, pct=100, minimap=MINIMAP_RECT_1080P):
        game, self.dpr = game_area(game_rect)
        box = minimap_box(game, minimap)
        self.setGeometry(*(int(v) for v in (box.x(), box.y(), box.width(), box.height())))
        self.items, self.scale, self.near_id, self.path, self.hop, self.pct = items, scale, near_id, path, hop, pct
        self.show()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        size = self.width()
        c = QPointF(size / 2, size / 2)
        r = size * 0.46  # visible map circle inside the minimap frame
        clip = QPainterPath()
        clip.addEllipse(c, r, r)
        ico = max(14, int(size * 0.09)) * self.pct // 100
        arrows = 0
        p.save()
        p.setClipPath(clip)
        k = self.scale * self.dpr
        paint_path(p, c, self.path, k, size * 0.07)
        p.restore()
        for m, dx, dy in self.items:  # nearest first
            # map px -> minimap physical px -> our logical px
            px, py = dx / self.scale / self.dpr, dy / self.scale / self.dpr
            dist = (px * px + py * py) ** 0.5
            stop = m.get("route")
            if dist <= r - ico / 2:
                p.save()
                p.setClipPath(clip)
                paint_marker(p, c + QPointF(px, py), m, ico, self._icons, self.near_id)
                p.restore()
            elif (stop == 1 or not stop and arrows < 3) and dist > 0:  # route: arrow to the next stop only  # off the minimap: small arrow on the rim pointing at it
                arrows += not stop
                ux, uy = px / dist, py / dist
                paint_arrow(p, c + QPointF(ux * (r - 2), uy * (r - 2)), ux, uy, marker_color(m))
        if self.hop:
            paint_teleport(p, QPointF(size / 2, size - 1))
        p.end()


class PopoutMap(QWidget):
    """Small always-on-top map around you, for windowed play or a second screen: north up, you in the middle.

    Drawn from the map's own tiles. Drag to move, drag the lower right corner to resize, scroll to zoom."""
    ZOOMS = (0.5, 0.7, 1.0, 1.4, 2.0)  # map px per screen px
    SIZE = (280, 280)
    BG = QColor(15, 15, 35)  # the colour the tiles are padded with, so the map's edge blends in
    closed = Signal()
    dropped = Signal()  # moved or resized: MainWindow.keep_clear saves it

    def __init__(self, settings: QSettings):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)  # for the rounded corners
        self.setMouseTracking(True)
        self.setMinimumSize(160, 160)
        self.setMaximumSize(1200, 1200)
        self.settings = settings
        zoom = float(settings.value("popoutZoom", 1.0))
        self.scale = min(self.ZOOMS, key=lambda z: abs(z - zoom))
        geo = settings.value("popoutGeometry")
        if not (geo and self.restoreGeometry(geo)):
            self.resize(*self.SIZE)
            self.home()
        self.at: tuple[float, float] | None = None  # player in map px; None: show the hint
        self.hd: float | None = None
        self.items: list[tuple[dict, float, float]] = []  # same as the overlay's: marker, dx, dy
        self.near_id = None
        self.path, self.hop = [], False  # same as the overlay's
        self.floor: dict | None = None  # the underground floor you're on
        self._floor = (None, None)  # its id, QPixmap
        self.hint = "popout.hint"
        self._tiles: OrderedDict = OrderedDict()  # (z, x, y) -> QPixmap, least recently drawn first
        self._layer = (None, None)  # (z, tiles) it shows, QPixmap
        self._icons = {}
        self._meta = None
        self._drag = None  # what the left button went down on ("move", "size", "close"), where, and our geometry then
        self._wheel = 0
        self._hover = self._over_close = False

    def home(self):
        """Where it is until you drag it."""
        g = QGuiApplication.primaryScreen().availableGeometry()
        self.move(g.right() - self.width() - 24, g.top() + 96)

    def keep(self):
        self.settings.setValue("popoutGeometry", self.saveGeometry())

    def update_view(self, at, heading, items, near_id, path=(), hop=False, floor=None):
        self.at, self.items, self.near_id, self.path, self.hop, self.floor = at, items, near_id, path, hop, floor
        if heading is not None:
            self.hd = heading
        self.show()
        self.update()

    def saved(self) -> dict:
        """Its place and zoom for a Catlas file."""
        return {"popoutZoom": str(self.scale), "popoutGeometry": bytes(self.saveGeometry().toBase64()).decode()}

    def restore(self, new: dict):
        if "popoutZoom" in new and (zoom := next((z for z in self.ZOOMS if str(z) == new["popoutZoom"]), None)):
            self.scale = zoom
            self.settings.setValue("popoutZoom", zoom)
        if "popoutGeometry" in new and self.restoreGeometry(QByteArray.fromBase64(new["popoutGeometry"].encode())):
            self.settings.setValue("popoutGeometry", self.saveGeometry())
        self.update()

    def show_hint(self, key):
        self.at, self.hint = None, key
        self.show()
        self.update()

    def clear(self):
        """Another map, or new art: drop cached tiles and icons."""
        self._tiles.clear()
        self._icons.clear()
        self._meta, self._layer, self.hd = None, (None, None), None

    def tile(self, z, x, y) -> QPixmap:
        key = (z, x, y)
        if key in self._tiles:
            self._tiles.move_to_end(key)
        else:
            self._tiles[key] = QPixmap(str(map_dir() / "tiles" / str(z) / f"{x}_{y}.jpg"))
            if len(self._tiles) > 64:
                self._tiles.popitem(last=False)
        return self._tiles[key]

    def layer(self, z, tiles) -> QPixmap:
        """The view's tiles in one pixmap: drawn separately at a fraction of a pixel, their edges show as seams.
        Rebuilt only when the view crosses into other tiles."""
        if self._layer[0] != (z, tiles):
            (x0, y0), (x1, y1) = tiles[0], tiles[-1]
            pm = QPixmap((x1 - x0 + 1) * TILE, (y1 - y0 + 1) * TILE)
            pm.fill(self.BG)
            q = QPainter(pm)
            for tx, ty in tiles:
                q.drawPixmap((tx - x0) * TILE, (ty - y0) * TILE, self.tile(z, tx, ty))
            q.end()
            self._layer = ((z, tiles), pm)
        return self._layer[1]

    def meta(self) -> dict:
        if self._meta is None:
            try:
                self._meta = json.loads((map_dir() / "tiles" / "meta.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._meta = {}
        return self._meta

    def close_rect(self) -> QRectF:
        return QRectF(self.width() - 32, 8, 24, 24)

    def grip_rect(self) -> QRectF:
        return QRectF(self.width() - 20, self.height() - 20, 20, 20)

    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), self.BG)
        if self.at:
            self.paint_map(p, w, h)
        else:
            f = QFont("Segoe UI")
            f.setPixelSize(13)
            p.setFont(f)
            p.setPen(QColor("#9AA3B5"))
            p.drawText(QRectF(24, 0, w - 48, h), Qt.AlignCenter | Qt.TextWordWrap, tr(self.hint))
        p.setRenderHint(QPainter.Antialiasing)
        panel = QPainterPath()
        panel.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
        corners = QPainterPath()
        corners.addRect(QRectF(self.rect()))
        p.setCompositionMode(QPainter.CompositionMode_DestinationOut)  # cut the corners round, antialiased
        p.fillPath(corners.subtracted(panel), Qt.black)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(panel)
        if self._hover:
            r = self.close_rect()
            p.setPen(QPen(QColor(255, 255, 255, 40), 1))
            p.setBrush(QColor(7, 8, 12, 235 if self._over_close else 190))
            p.drawEllipse(r)
            p.setPen(QPen(QColor("#F2C46D") if self._over_close else QColor("#EEF1F7"), 1.8, Qt.SolidLine, Qt.RoundCap))
            c, d = r.center(), 4.0
            p.drawLine(c + QPointF(-d, -d), c + QPointF(d, d))
            p.drawLine(c + QPointF(d, -d), c + QPointF(-d, d))
            for pen in (QPen(QColor(7, 8, 12, 170), 4, Qt.SolidLine, Qt.RoundCap), QPen(QColor("#EEF1F7"), 1.5, Qt.SolidLine, Qt.RoundCap)):
                p.setPen(pen)  # resize grip, outlined so it shows on snow too
                for i in (4, 8):
                    p.drawLine(QPointF(w - 7 - i, h - 7), QPointF(w - 7, h - 7 - i))
        p.end()

    def paint_map(self, p: QPainter, w: int, h: int):
        (cx, cy), s, meta = self.at, self.scale, self.meta()
        top = meta.get("maxZoom", 0)
        z = tile_level(s / self.devicePixelRatioF(), top)
        tiles = meta and view_tiles(cx, cy, w, h, s, z, top, meta["width"], meta["height"])
        if tiles:
            k = TILE * 2 ** (top - z)  # map px per tile
            (x0, y0), (x1, y1) = tiles[0], tiles[-1]
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(*to_view(x0 * k, y0 * k, cx, cy, s, w, h), (x1 - x0 + 1) * k / s, (y1 - y0 + 1) * k / s),
                         self.layer(z, tiles), QRectF(0, 0, (x1 - x0 + 1) * TILE, (y1 - y0 + 1) * TILE))
        if self.floor:  # like the game: the surface goes dark, the floor you're on stays bright
            f = self.floor
            if self._floor[0] != f["id"]:
                self._floor = (f["id"], QPixmap(f["path"]))
            p.fillRect(QRectF(0, 0, w, h), QColor(18, 21, 22, 196))
            p.drawPixmap(QRectF(*to_view(f["x0"], f["y0"], cx, cy, s, w, h), (f["x1"] - f["x0"]) / s, (f["y1"] - f["y0"]) / s),
                         self._floor[1], QRectF(self._floor[1].rect()))
        p.setRenderHint(QPainter.Antialiasing)
        c, ico, view = QPointF(w / 2, h / 2), 20, QRectF(0, 0, w, h)
        paint_path(p, c, self.path, s, 14)
        for m, dx, dy in reversed(self.items):  # nearest first in the list: draw it last, on top
            pt = c + QPointF(dx / s, dy / s)
            if view.adjusted(-ico, -ico, ico, ico).contains(pt):
                paint_marker(p, pt, m, ico, self._icons, self.near_id)
        # out of view: an arrow on the rim toward the next route stop and the nearest target
        firsts = (next((i for i in self.items if i[0].get("route") == 1), None), next((i for i in self.items if not i[0].get("route")), None))
        for m, dx, dy in filter(None, firsts):
            if not view.contains(c + QPointF(dx / s, dy / s)):
                d = (dx * dx + dy * dy) ** 0.5
                ux, uy = dx / d, dy / d
                t = min((w / 2 - 6) / abs(ux) if ux else 1e9, (h / 2 - 6) / abs(uy) if uy else 1e9)
                paint_arrow(p, c + QPointF(ux * t, uy * t), ux, uy, marker_color(m))
        you = QPainterPath()  # an arrow along your heading, a dot until there is one
        if self.hd is None:
            you.addEllipse(QPointF(0, 0), 6.5, 6.5)
        else:
            you.addPolygon(QPolygonF([QPointF(0, -12), QPointF(9, 9), QPointF(0, 4.5), QPointF(-9, 9)]))
            you.closeSubpath()
        p.translate(c)
        p.rotate(self.hd or 0)
        p.strokePath(you, QPen(QColor(7, 8, 12, 150), 6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))  # stands out on busy art
        p.setPen(QPen(QColor("#FFFFFF"), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor("#F2C46D"))
        p.drawPath(you)
        p.resetTransform()
        if self.hop:
            paint_teleport(p, QPointF(w / 2, h - 10))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            pt = e.position()
            kind = "close" if self.close_rect().contains(pt) else "size" if self.grip_rect().contains(pt) else "move"
            self._drag = (kind, e.globalPosition().toPoint(), self.geometry())

    def mouseMoveEvent(self, e):
        if self._drag:
            kind, start, geo = self._drag
            d = e.globalPosition().toPoint() - start
            if kind == "move":
                self.move(geo.topLeft() + d)
            elif kind == "size":
                self.resize(geo.width() + d.x(), geo.height() + d.y())
            return
        pt = e.position()
        over = self.close_rect().contains(pt)
        self.setCursor(Qt.PointingHandCursor if over else Qt.SizeFDiagCursor if self.grip_rect().contains(pt) else Qt.ArrowCursor)
        if over != self._over_close:
            self._over_close = over
            self.update()

    def mouseReleaseEvent(self, e):
        kind = self._drag and self._drag[0]
        self._drag = None
        if kind == "close" and self.close_rect().contains(e.position()):
            self.hide()
            self.closed.emit()
        elif kind:
            self.dropped.emit()

    def wheelEvent(self, e):
        self._wheel += e.angleDelta().y()  # touchpads send small steps: add them up to whole notches
        steps = int(self._wheel / 120)
        if steps:
            self._wheel -= steps * 120
            i = min(len(self.ZOOMS) - 1, max(0, self.ZOOMS.index(self.scale) - steps))  # up: closer
            self.scale = self.ZOOMS[i]
            self.settings.setValue("popoutZoom", self.scale)
            self.update()

    def enterEvent(self, _):
        self._hover = True
        self.update()

    def leaveEvent(self, _):
        self._hover = self._over_close = False
        self.update()


class PlaceEditor(QWidget):
    """Over the game while the player says where each overlay goes: drag one, or pick one with Tab and move it with the
    arrow keys. It doesn't matter which window is on top: the overlays let a click through, and where they are the dimming
    has a hole. Only the pop-out map takes the mouse when it is, and then moves itself."""
    dropped = Signal(str, str)  # the option that says where it is, its new value
    reset = Signal()
    done = Signal()
    # the page's dark look, as it lies over the game
    LOOK = ("#bar { background: #1D2027; border: 1px solid #4B5261; border-radius: 16px; }"
            "QLabel { color: #A9AFBD; font: 14px 'Segoe UI'; } #title { color: #E7E9EE; font: 600 18px 'Segoe UI'; }"
            "QPushButton { background: #272B34; color: #E7E9EE; border: 1px solid #4B5261; border-radius: 10px; min-height: 42px; padding: 0 18px; font: 600 14px 'Segoe UI'; }"
            "QPushButton:hover { background: #313641; } #done { background: #B4C4E8; color: #141925; border-color: #B4C4E8; }"
            "#done:hover { background: #C6D3F0; } QPushButton:focus { border: 2px solid #7FA8FF; } #done:focus { border: 2px solid #FFFFFF; }")

    def __init__(self, badge: ClaimBadge, popout: PopoutMap, game: QRectF):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(tr("place.title"))
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setGeometry(game.toRect())
        self.badge, self.popout, self.game = badge, popout, game
        self.picked = next(iter(self.parts()), None)  # what the arrow keys move
        self._drag = None  # from the pointer to the point that is moved
        self.bar = bar = QFrame(self, objectName="bar")
        bar.setStyleSheet(self.LOOK)
        rows, buttons = QVBoxLayout(bar), QHBoxLayout()
        rows.setContentsMargins(24, 20, 24, 20)
        rows.setSpacing(10)
        text = QLabel(tr("place.text"))
        text.setWordWrap(True)
        text.setFixedWidth(min(420, int(game.width()) - 80))
        for w in (QLabel(tr("place.title"), objectName="title"), text):
            rows.addWidget(w)
        for key, name, signal in (("place.reset", "reset", self.reset), ("place.done", "done", self.done)):
            b = QPushButton(tr(key), objectName=name)
            b.clicked.connect(signal)
            buttons.addWidget(b)
        rows.addSpacing(6)
        rows.addLayout(buttons)
        bar.adjustSize()
        self.make_room()
        popout.installEventFilter(self)
        self.setFocus()

    def parts(self) -> dict[str, tuple[QRect, QPoint]]:
        """ClaimBadge.parts(), and the pop-out map."""
        map_ = {"popout": (self.popout.geometry(), self.popout.pos())} if self.popout.isVisible() else {}
        return (self.badge.parts() if self.badge.isVisible() else {}) | map_

    def make_room(self):
        """The text in the middle, else at the bottom or the top: where it covers no overlay."""
        x, room = (self.width() - self.bar.width()) // 2, self.height() - self.bar.height()
        places = [QRect(QPoint(x, y), self.bar.size()) for y in (room // 2, room - 24, 24)]
        taken = [box.translated(-self.pos()) for box, _ in self.parts().values()]
        self.bar.setGeometry(next((p for p in places if not any(p.intersects(t) for t in taken)), places[0]))
        self.update()

    def put(self, at: QPoint, drop: bool):
        if self.picked == "popout":
            self.popout.move(at)
            if drop:
                self.popout.dropped.emit()
        else:
            spot = spot_of(at.x(), at.y(), self.game)
            self.badge.put(self.picked, spot)
            if drop:
                self.dropped.emit(self.picked, spot)
        self.make_room() if drop else self.update()

    def under(self, pos: QPoint) -> str | None:
        return next((k for k, (box, _) in self.parts().items() if box.adjusted(-6, -6, 6, 6).contains(pos)), None)

    def mousePressEvent(self, e):
        pos = e.globalPosition().toPoint()
        key = e.button() == Qt.LeftButton and self.under(pos)
        if key:
            self.picked, self._drag = key, self.parts()[key][1] - pos
            self.setFocus()
            self.update()

    def mouseMoveEvent(self, e):
        pos = e.globalPosition().toPoint()
        if self._drag is not None:
            self.put(pos + self._drag, False)
        self.setCursor(Qt.SizeAllCursor if self._drag is not None or self.under(pos) else Qt.ArrowCursor)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self.put(e.globalPosition().toPoint() + self._drag, True)
            self._drag = None

    def keyPressEvent(self, e):
        step = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(e.key())
        if e.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter):
            self.done.emit()
        elif step and self.picked:
            self.put(self.parts()[self.picked][1] + QPoint(*step) * (1 if e.modifiers() & Qt.ShiftModifier else 10), True)

    def focusNextPrevChild(self, forward: bool) -> bool:
        keys = list(self.parts())
        at = keys.index(self.picked) + (1 if forward else -1) if self.hasFocus() and self.picked in keys else -1
        if 0 <= at < len(keys):
            self.picked = keys[at]
            self.update()
            return True
        return super().focusNextPrevChild(forward)

    def eventFilter(self, _, e):
        if e.type() in (QEvent.Move, QEvent.Resize):
            self.update()  # its outline
        return False

    def paintEvent(self, _):
        p = QPainter(self)
        mini, parts, clear = minimap_box(self.game, self.badge.minimap), self.parts(), QColor(7, 8, 12, 1)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), QColor(7, 8, 12, 120))
        # the minimap stays bright, as tracking may read it from the screen. Not quite clear: then Windows would send the click to the game
        for box in (mini, *(QRectF(b) for b, _ in parts.values())):
            p.fillRect(box.translated(-self.game.topLeft()), clear)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.Antialiasing)
        self.frame(p, mini, tr("place.minimap"), QColor("#B4BBC9"), Qt.DashLine)
        names = {"spot": tr("opt.explore"), "photoSpot": tr("place.photo"), "popout": tr("opt.popout")}
        for key, (box, _) in parts.items():
            self.frame(p, QRectF(box).adjusted(-3, -3, 3, 3), names[key], QColor("#F2C46D" if key == self.picked else "#F2F4F8"))
        p.end()

    def frame(self, p: QPainter, box: QRectF, name: str, colour: QColor, line=Qt.SolidLine):
        """An outline with its name over it, or under it where there is no room."""
        box = box.translated(-self.game.topLeft())
        p.setPen(QPen(colour, 2, line))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(box, 10, 10)
        f = QFont("Segoe UI")
        f.setPixelSize(13)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        w = p.fontMetrics().horizontalAdvance(name) + 16
        x = min(max(box.center().x() - w / 2, 4), self.width() - w - 4)
        tag = QRectF(x, box.top() - 28 if box.top() > 30 else box.bottom() + 6, w, 22)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(7, 8, 12, 225))
        p.drawRoundedRect(tag, 11, 11)
        p.setPen(colour)
        p.drawText(tag, Qt.AlignCenter, name)


class HotkeyRelay(QObject):
    """Watches the keyboard, only while told to listen, and emits the action whose key (HOTKEYS) was pressed. Any other
    key is dropped on the spot: not kept, logged or sent."""
    pressed = Signal(str)

    def __init__(self):
        super().__init__()
        self._h = None
        try:
            from pynput import keyboard
        except ImportError:
            keyboard = None
        self.keyboard = keyboard

    def listen(self, on: bool):
        if on and self.keyboard and not self._h:
            self._h = self._listener()
            self._h.start()
        elif not on and self._h and (self._h.running or not self._h.is_alive()):  # still starting: it would miss stop(), so next time
            self._h.stop()
            self._h = None

    def _listener(self):
        held: set[str] = set()  # modifiers that are down
        last: dict[str | None, float] = {}  # keys that are down: when each was last reported

        def name(key):
            return hotkeys.key_name(getattr(key, "name", None), getattr(key, "vk", None))

        def down(key):
            k, now = name(key), time.monotonic()
            if k in hotkeys.MODS:
                held.add(k)
                return
            repeat = now - last.get(k, -9) < 1.1  # held down. By time, as a release can be missed when another window takes over
            last[k] = now
            action = None if repeat else hotkeys.match(HOTKEYS, k, held)
            if action:
                self.pressed.emit(action)

        def up(key):
            held.discard(name(key))
            last.pop(name(key), None)

        return self.keyboard.Listener(on_press=down, on_release=up)


class PageView(QWebEngineView):
    """Qt puts the page's picture in the window without asking whether the graphics card has finished it. A card that is
    busy with the game then shows it half drawn, with torn squares, until the page changes again. So the window gives an
    NVIDIA card a moment, and is drawn again a few times after each picture.
    shortcut: Qt has no way to ask the card, so the times are a guess. Draw without the graphics card always works."""
    patience = 0.0  # seconds

    def __init__(self):
        super().__init__()
        self.since = None  # when Qt first wanted to show the picture that is waiting
        self.mine = False  # the next drawing is one of redraw()'s
        self.again = QTimer(self)
        self.again.setSingleShot(True)
        self.again.timeout.connect(self.redraw)

    def event(self, e):
        return e.type() == QEvent.ToolTip or super().event(e)  # the page draws its own hint boxes: Qt's blinked at every small move of the pointer

    def eventFilter(self, page, e):
        """The page's widget draws when its timer fires, which is every 5 ms until it gets through."""
        if e.type() != QEvent.Timer:
            return False
        now = time.monotonic()
        self.since = self.since or now
        if now - self.since < self.patience:
            return True
        self.since = None
        if not self.mine:
            self.again.start(50)
        self.mine = False
        return False

    def redraw(self):
        self.mine = QMetaObject.invokeMethod(self.focusProxy(), "triggerUpdate")
        if self.again.interval() < 400:
            self.again.start(self.again.interval() * 2)


class MainWindow(QMainWindow):
    DEVICE = "pc"  # in a Catlas file, see use_settings

    def __init__(self):
        super().__init__()
        self.setWindowTitle(NAME)
        self.settings = QSettings(*SETTINGS)
        geo = self.settings.value("geometry")  # where you left the window; Qt moves it back onto a screen that is there
        if not (geo and self.restoreGeometry(geo)):
            # never larger than the screen (1080p at 150% is 1280x720 to Qt), or its edges and buttons end up outside it
            self.resize(QSize(1440, 900).boundedTo(QGuiApplication.primaryScreen().availableSize() * 0.9))
        i18n.CURRENT = i18n.pick(self.settings.value("lang"), QLocale.system().name())
        self.setLayoutDirection(Qt.RightToLeft if self.lang_dir() == "rtl" else Qt.LeftToRight)  # Qt dialogs
        global MAP_ID
        MAP_ID = int(self.settings.value("mapId", 2))
        if MAP_ID not in importer.MAPS:
            MAP_ID = 2
        self.resume_title: str | None = None  # game window to track again after an automatic map switch
        self.after_load: str | None = None  # toast to show once the reloaded page is up
        self.import_error: dict | None = None  # failed "Update map", shown once the page is back
        self.update_asked = self.draw_checked = False
        self.upd: dict | None = None  # the "new version" notice: {v, mb, state: new / loading / failed, pct}
        self.upd_file: dict | None = None  # its installer, see setup_file; None = can't install it from here
        flag = lambda k, d="true": self.settings.value(k, d) == "true"
        upgrade_modes(self.settings)
        mode = self.settings.value("mode", "safe")
        theme = self.settings.value("theme", "system")
        self.opts = {"mode": mode if mode in MODES else "safe", "theme": theme if theme in THEMES else "system",
                     "updates": flag("updates"), "explore": flag("explore"), "overlay": flag("overlay"), "path": flag("path"), "hideClaimed": flag("hideClaimed", "false"),
                     "gamePhoto": flag("gamePhoto"),  # photo under the in-game badge too (off: in the app only)
                     "allFloors": flag("allFloors", "false"),  # every underground map in view, zoomed in; was "floors", renamed so it starts off again for everyone
                     "autoCollect": flag("autoCollect"),  # claim what you walk up to (Undo toast)
                     "hold": flag("hold", "false"),  # a guided route stays on its stop until you claim or skip it, see holding
                     "popout": flag("popout", "false"),  # small always-on-top map window
                     "autoStart": flag("autoStart"),  # start tracking when the game is open
                     "asAdmin": flag("asAdmin"),  # see start_as_admin
                     "software": flag("software", "false"),  # see draw_in_software
                     "hotkeys": flag("hotkeys"),  # off: never listens to the keyboard, see keys_on
                     # narrow the pins down: chest kinds and difficulty ratings, space-separated (see markers.wanted); "" = all
                     "rarity": self.settings.value("rarity", "17 44 45 46"),  # all but Remarkable Chests
                     "diff": self.settings.value("diff", ""),
                     "level": self.settings.value("level", "all"),  # one of markers.LEVELS, see level()
                     "items": self.settings.value("items", ""),  # enemies, flowers, ores... switched on in the panel: label ids, space-separated
                     "radius": int(self.settings.value("radius", 40)),
                     "spot": self.settings.value("spot", next(iter(BADGE_SPOTS))),  # where the badge is, see spot_at
                     "photoSpot": self.settings.value("photoSpot", ""),  # and its photo; "": under it
                     **{k: int(self.settings.value(k, d)) for k, d in SIZES.items()},
                     **{c: flag(c, "false" if c == "other" else "true") for c in CATS}}
        self.apply_theme()
        self.scale = 0.83
        self.hoyo_new: set[str] = set()  # read from HoYoLAB's list, waiting for a yes
        # claimed id, [ids claimed together], ("skip", [ids]) ("reset", [ids], imported ids), ("import", [claimed], [skipped]) or
        # ("everything", ...), see bring_back
        self.undo_stack: list = []
        self.aps_new: set[str] = set()  # read from AppSample's list, waiting for a yes
        self.worker: TrackWorker | None = None
        self.tracker: MinimapTracker | None = None
        self.pending_source = None
        self.title: str | None = None
        self.pos: tuple[float, float] | None = None
        self.floor = 0  # id of the underground / other floor you're on, 0: the surface
        self.floors: dict[int, dict] = {}  # see read_floors
        self.heading: float | None = None  # degrees clockwise from north, from the last fix
        # capture screen: mode (window / screen / file / None), last error, when we last matched
        self.cap = {"mode": None, "error": "", "fixAt": None, "stats": {}, "state": "idle", "shownAt": 0.0}
        self.snap = (None, None)  # last minimap crop and whole frame of a stopped worker, for diagnostics
        self.nearby: list[tuple[dict, float]] = []
        self.closest: list[dict] = []  # the one or two of them a key claims, in key order
        self.stale = False  # paused, or lost for a while: you may be elsewhere by now, so nothing is "right here"
        self.auto = AutoCollect()
        self.just: list[dict] = []  # what auto-collect claimed with this fix
        self.setup_open = False  # first page, setup or walkthrough showing: no hotkeys, no tracking by itself
        self.profiles: list[str] = list(self.settings.value("profiles", ["Main"], type=list)) or ["Main"]
        self.profile: str = self.settings.value("profile", "Main")
        if self.profile not in self.profiles:
            self.profile = self.profiles[0]
        self.backup_dir: str = self.settings.value("backupDir", "")
        self.asked: set[str] = set()  # markers whose photo and hint the page has asked for and still shows
        self.db: MarkerDB | None = None  # loaded once the map data is on disk
        self.badge = ClaimBadge()
        self.badge.set_sizes(self.opts["badgeSize"], self.opts["photoSize"])
        self.badge.photo_spot = self.opts["photoSpot"]
        self.placer: PlaceEditor | None = None  # while the overlays are being placed
        self.flash = QTimer(self, singleShot=True)  # running: overlays show for a moment while you're in the panel, see set_option
        self.flash.timeout.connect(lambda: self.update_nearby() if self.pos else self.badge.hide())
        self.overlay = MinimapOverlay()
        self.popout = PopoutMap(self.settings)
        self.popout.closed.connect(lambda: self.set_option("popout", "false"))
        self.popout.dropped.connect(self.keep_clear)
        self.info = PointInfo()
        self.hd = HdArt()
        self.hd.started.connect(lambda mid: mid == MAP_ID and self.js("toast", msg("msg.hdStart")))
        self.hd.ready.connect(self.on_hd)
        self.routes = RouteData()
        self.routes.items.connect(self.on_route_items)
        self.routes.spots.connect(self.on_spots)
        self.routes.guide.connect(self.on_guide)
        self.routes.icons.connect(self.on_route_icons)
        self.routes.line.connect(self.on_line)
        self.line: list[list] = []  # drawn from you to where you're going, points per leg: along the route, or to the nearest pin
        self.line_for, self.line_n, self.line_busy = None, 0, False  # what for, the last one asked for, whether it's still being worked out
        self.routes.failed.connect(lambda msg: self.js("routeFailed", msg))
        self.route_item = int(self.settings.value("routeItem", 0))  # last farmed item, kept between runs
        # {"id", "name", "icon", "stops", "next": index, "farm"}. Stops are pins with their own id, type and icon, with a
        # {"waypoint": True} wherever you should teleport first. farm: every spot of an item, "done" once you've been there
        self.route: dict | None = None
        self.route_items: dict[int, dict] = {}
        # farming filter: pick a character and the map, minimap icons and route list show only what they need
        self.characters: list[dict] = json.loads((HERE / "web" / "characters.json").read_text(encoding="utf-8"))
        self.character: str = self.settings.value("character", "")
        self.spots: list[dict] = []  # their spots, or those of the items switched on in the panel; marker-like: {id, item, type, icon, cat: "farm" or "foe", x, y, floorId}
        self.info.ready.connect(self.on_point_info)

        code = self.settings.value("phoneCode") or phone.new_code()
        self.settings.setValue("phoneCode", code)
        self.phone = phone.PhoneServer(DATA, code, self.i18n_payload)
        self.phone.called.connect(self.on_phone_call)
        self.phone.joined.connect(self.on_phone_joined)
        self.phone.changed.connect(self.send_phone)
        self.phone.playing.connect(self.on_phone_plays)
        if flag("phone", "false"):
            self.phone.start()

        self.view = PageView()
        self.nvidia = any("NVIDIA" in card for card in applog.graphics_cards())
        self.view.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
        self.view.page().setBackgroundColor(Qt.black)
        self.bridge = Bridge(self)
        ch = QWebChannel(self.view.page())
        ch.registerObject("bridge", self.bridge)
        self.view.page().setWebChannel(ch)
        self.install_i18n()
        url = QUrl.fromLocalFile(str(HERE / "web" / "index.html"))
        if self.opts["dark"]:
            url.setQuery("dark")  # the page reads it before its first paint
        self.view.load(url)
        QGuiApplication.styleHints().colorSchemeChanged.connect(self.windows_theme_changed)
        self.setCentralWidget(self.view)

        self.recording = False  # the panel is waiting for a new hotkey: pressing one shouldn't also do its action
        self.show_hotkeys(hotkeys.load({n: self.settings.value(f"hotkey/{n}") for n in hotkeys.DEFAULTS}))
        self.hotkeys = HotkeyRelay()
        self.hotkeys.pressed.connect(self.on_hotkey)
        self.hotkeys_ok = self.hotkeys.keyboard is not None
        self.admin, self.store = is_admin(), from_store()
        self.badge.keys = self.keys_reach_game()
        self.key_timer = QTimer(self)
        self.key_timer.timeout.connect(lambda: (self.hotkeys.listen(self.keys_on()), self.rest()))
        self.key_timer.start(250)

        self.auto_ok = True  # may start tracking by itself; see auto_start
        self.auto_timer = QTimer(self)
        self.auto_timer.timeout.connect(self.auto_start)
        self.auto_timer.start(3000)

    def js(self, fn: str, *args):
        self.view.page().runJavaScript(f"{fn}({', '.join(json.dumps(a) for a in args)})")
        self.phone.send(fn, args)

    # ---------- language ----------
    def lang_dir(self):
        return i18n.layout(i18n.CURRENT)

    def i18n_payload(self):
        return {"lang": i18n.base(i18n.CURRENT), "dir": self.lang_dir(), "strings": i18n.strings(i18n.CURRENT),
                "en": i18n.strings(i18n.DEFAULT), "langs": i18n.languages(),
                "ask": {c: tr("lang.ask", c) for c, _ in i18n.languages()}}

    def install_i18n(self):
        """Strings go into the page before its own script runs, so it never flashes English first."""
        scripts = self.view.page().scripts()
        for old in scripts.find("ultimap-i18n"):
            scripts.remove(old)
        s = QWebEngineScript()
        s.setName("ultimap-i18n")
        s.setInjectionPoint(QWebEngineScript.DocumentCreation)
        s.setWorldId(QWebEngineScript.MainWorld)
        s.setSourceCode(f"window.I18N = {json.dumps(self.i18n_payload(), ensure_ascii=False)};")
        scripts.insert(s)

    def data_lang(self, map_id=None):
        """HoYoLAB language the map's pins were downloaded in."""
        return self.settings.value(f"dataLang/{MAP_ID if map_id is None else map_id}", "en-us")

    def set_lang(self, code):
        code = i18n.pick(code)
        if code == i18n.CURRENT:
            return
        i18n.CURRENT = code
        self.settings.setValue("lang", code)
        self.setLayoutDirection(Qt.RightToLeft if self.lang_dir() == "rtl" else Qt.LeftToRight)
        self.install_i18n()  # for the next reload
        self.js("setLang", self.i18n_payload())
        self.show_hotkeys(HOTKEYS)
        self.js("setKeys", KEY)
        self.send_maps()
        if self.db and not self.icon_worker.isRunning():  # else on_icons does it
            self.start_icons()  # pin and region names in the new language
        self.routes.load_items(MAP_ID)  # farming item names in the new language
        self.badge.forget()  # re-fetch hints in the new language
        self.asked = set()
        self.popout.update()  # its hint
        if self.db:
            self.name_pins()
            self.send_markers()
        self.update_nearby()

    # ---------- page setup ----------
    def rest(self):
        """Playing on one screen, the game covers this window: don't draw a map nobody sees, the game needs the graphics
        card. What the page is told still arrives, so it is right the moment you're back."""
        if self.isVisible() and not self.isMinimized():  # else Qt has stopped the page itself
            self.view.page().setVisible(not (self.title and covers(self.title, int(self.winId()))))
        self.view.patience = .02 if self.nvidia and open_game() else 0.0  # see PageView

    def check_drawn(self, again=False):
        """On some PCs, most likely ones with two graphics cards, the page runs but never shows: a black window. Blank
        twice, seconds apart: start over without the graphics card, and stay that way."""
        if self.opts["software"] or not self.isVisible():
            return
        if self.isMinimized() or not self.view.page().isVisible():
            QTimer.singleShot(5000, self.check_drawn)
        elif colours(self.view) < 4:
            log.warning("the page is blank%s", ", restarting without the graphics card" if again else "")
            if not again:
                QTimer.singleShot(4000, lambda: self.check_drawn(True))
                return
            self.settings.setValue("software", "true")
            self.settings.sync()
            subprocess.Popen([sys.executable, *sys.argv[1:]], env=os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"})
            self.close()

    def on_page_ready(self):
        if getattr(sys, "frozen", False) and not self.draw_checked:
            self.draw_checked = True  # once per start
            QTimer.singleShot(5000, self.check_drawn)
        if (page := self.view.focusProxy()) and not self.opts["software"]:  # Android has no such widget
            page.installEventFilter(self.view)  # see PageView
        self.cap.pop("shown", None)  # fresh page: send the status again
        self.setup_open = False  # and nothing is open on it
        self.say_hello()
        self.asked = set()
        self.phone.state.clear()  # maybe another map: phones start over too
        self.send_phone()
        self.js("setKeys", KEY)
        self.send_about()
        self.send_maps()
        if map_ready():
            self.load_map()
        else:
            self.start_import()
        if self.import_error:  # an "Update map" that failed: the page reloaded onto the map we still have
            self.js("importFailed", self.import_error)
            self.import_error = None
        if self.upd:  # page reloaded, maybe during the download
            self.js("setUpdate", self.upd)
        if self.opts["updates"] and not self.store and not self.update_asked:
            self.check_updates(manual=False)

    def check_updates(self, manual: bool):
        self.update_asked = True  # once per launch
        busy = {"loading": "update.loading", "installing": "update.installing"}.get(self.upd and self.upd["state"])
        if manual:  # a press always gets an answer: this one now, the result after it
            self.js("toast", msg(busy or "update.checking"))
        if getattr(self, "update_worker", None) and self.update_worker.isRunning():
            self.update_worker.manual |= manual  # the check at the start is still running: answer you too
            return
        if busy:
            return
        self.update_worker = UpdateWorker(manual)
        self.update_worker.done.connect(self.on_update)
        self.update_worker.start()

    def on_update(self, release, manual):
        tag = (release.get("name" if BETA else "tag_name") or "").split(" ")[-1]  # "Catlas Beta 0.1.20": its tag never changes
        if newer(tag, VERSION):
            self.upd_file = setup_file(release)
            self.show_update(v=tag.lstrip("v"), mb=round(self.upd_file["size"] / 1e6) if self.upd_file else 0, state="new", pct=0)
            if manual:
                self.js("toast", msg("update.available", v=tag.lstrip("v")))
        elif manual:
            self.js("toast", msg("update.dev" if VERSION == "dev" else "update.latest" if tag else "update.failed"))

    def show_update(self, **change):
        self.upd = (self.upd or {}) | change
        self.js("setUpdate", self.upd)

    def install_update(self):
        if not self.upd_file or self.upd["state"] in ("loading", "installing"):
            return
        self.show_update(state="loading", pct=0)
        self.retire(getattr(self, "install", None))
        self.install = InstallWorker(self.upd_file)
        self.install.progress.connect(lambda pct: self.show_update(pct=pct))
        self.install.state.connect(self.on_install)
        self.install.start()

    def on_install(self, state):
        if state == "installed":
            self.close()  # claims are saved on every change; the installer has just started the new version
        else:
            self.show_update(state=state)

    def whats_new(self):
        """First launch of a new version: what was added to whatsnew.json since the last one you ran, or only a toast
        when nothing was. A first install has nothing to compare with, and the setup wizard to show."""
        news = json.loads((HERE / "web" / "whatsnew.json").read_text(encoding="utf-8"))
        new = [n for n in news[int(self.settings.value("newsSeen", 0)):] if n.get("store", True) or not self.store]  # "store": false isn't in the Microsoft Store build
        updated = self.settings.value("version", VERSION) != VERSION
        self.settings.setValue("newsSeen", len(news))
        self.settings.setValue("version", VERSION)
        if self.settings.value(self.setup_key()) != "true":
            return
        if new:
            self.js("showNews", {"v": VERSION, "items": new[::-1]})  # closing it calls start_tour
            return
        if updated:
            self.js("toast", msg("update.done", v=VERSION))
        else:
            self.map_old()
        self.start_tour()

    def map_old(self):
        """Offers "Update map" when the map was downloaded over MAP_OLD days ago, once a week at most."""
        now = time.time()
        days = int((now - (map_dir() / "tiles" / "meta.json").stat().st_mtime) / 86400)  # written when the map was downloaded
        if days > MAP_OLD and now - float(self.settings.value("mapOldTold", 0)) > 7 * 86400:
            self.settings.setValue("mapOldTold", now)
            self.js("toastOld", days)

    def send_about(self):
        """Version for About & safety, and whether to show the "hotkeys need administrator" notice: on Windows
        when not elevated (the game always is), unless you've hidden it."""
        notice = sys.platform == "win32" and not self.admin and self.settings.value("adminNoticeHidden", "false") != "true"
        self.js("setAbout", {"version": VERSION, "admin": self.admin, "adminNotice": notice, "store": self.store, "beta": BETA, "report": self.report_info(),
                             "updates": self.opts["updates"]})

    def restart_as_admin(self):
        if relaunch_as_admin():
            self.close()  # claims are saved on every change; the elevated copy takes over
        else:
            self.js("toast", msg("admin.failed"))

    def report_info(self) -> str:
        """What Feedback fills in, in the form or on GitHub. The dialog shows it first, as opening the link already sends it."""
        return f"{NAME} {VERSION}{' (Microsoft Store)' if self.store else ''}, {platform.platform()}"

    def open_link(self, name):
        if name in LINKS:  # only our fixed links, never a URL from the page
            fill = {"report": {"body": tr("report.form") + "\n\n" + self.report_info()},
                    "feedback": {"usp": "pp_url", "entry.1807102158": self.report_info()}}.get(name)  # entry: the form's "Version and device"
            QDesktopServices.openUrl(QUrl(LINKS[name] + ("?" + urlencode(fill) if fill else "")))

    def send_maps(self):
        self.js("setMaps", {"list": [[i, tr(f"map.{i}")] for i in importer.MAPS], "current": MAP_ID})

    def switch_map(self, map_id: int, resume_title: str | None = None):
        global MAP_ID
        if map_id == MAP_ID or map_id not in importer.MAPS:
            return
        if getattr(self, "import_worker", None) and self.import_worker.isRunning():
            self.js("toast", msg("msg.waitDownload"))
            self.send_maps()
            return
        self.auto_ok |= bool(self.worker)  # was tracking: carry on once the other map is ready
        self.stop()
        MAP_ID = map_id
        self.settings.setValue("mapId", map_id)
        self.resume_title, self.pos, self.floor = resume_title, None, 0
        self.route, self.spots, self.route_items = None, [], {}  # spots are per map
        self.badge._icons.clear()
        self.overlay._icons.clear()
        self.popout.clear()
        self.popout.hide()  # back with the first fix on the new map
        if map_ready():
            self.reload_page()
        else:
            self.start_import()  # downloads it, then reloads the page onto it

    def on_elsewhere(self, map_id):
        self.after_load = msg("msg.switched", map=tr(f"map.{map_id}"))
        self.switch_map(map_id, self.title)

    def start_import(self):
        self.auto_ok |= bool(self.worker)
        self.stop()
        self.tracker = None  # start_index builds the next one
        TRACKERS.pop(MAP_ID, None)  # the art may change: re-index
        self.import_worker = ImportWorker(MAP_ID, i18n.hoyolab_lang())
        self.import_worker.progress.connect(lambda s, f: self.js("setProgress", i18n.stage(s), f * 0.999))  # 100% = fully ready
        self.import_worker.failed.connect(self.on_import_failed)
        self.import_worker.finished.connect(self.on_imported)
        self.import_worker.start()

    def on_import_failed(self, kind, err):
        """The error screen. With a map already on disk the page reloads onto it first (on_imported), so show
        the screen once it's back; without one, show it now over the loader."""
        self.import_error = {"kind": kind, "error": err, "hasMap": map_ready()}
        if not self.import_error["hasMap"]:
            self.js("importFailed", self.import_error)
            self.import_error = None

    def on_imported(self):
        w = self.import_worker
        if w.ok:
            self.settings.setValue(f"dataLang/{w.map_id}", w.lang)
            self.popout.clear()  # the tiles were cut again
            self.routes.terrain.pop(w.map_id, None)
        if map_ready():
            self.reload_page()

    def reload_page(self):
        self.tracker = None  # map changed: re-index
        self.view.reload()  # page calls ready() again, which loads the new map

    def open_db(self):
        backup = str(Path(self.backup_dir) / profile_file(self.profile)) if self.backup_dir else None
        self.db = MarkerDB(str(map_dir() / "markers.json"), str(claims_dir() / profile_file(self.profile)), backup)
        self.undo_stack.clear()
        self.kinds = [m["type"] for m in self.db.markers]  # as downloaded
        self.name_pins()
        if self.db.restored:
            self.js("toast", msg("msg.recovered", n=self.db.restored))

    def name_pins(self):
        """What each pin is, in a language HoYoLAB lacks. Not saved with the map, so a better translation reaches every map."""
        names = {kind: i18n.name(kind) for kind in set(self.kinds)}
        for m, kind in zip(self.db.markers, self.kinds):
            m["type"] = names[kind]

    def send_markers(self):
        self.js("setMarkers", self.db.markers, sorted(self.db.claimed), sorted(self.db.skipped))
        self.send_farmed()

    def send_profiles(self):
        self.js("setProfiles", {"list": self.profiles, "current": self.profile, "backup": self.backup_dir})

    def switch_profile(self, name):
        if name not in self.profiles or name == self.profile:
            return
        self.profile = name
        self.settings.setValue("profile", name)
        self.open_db()
        if self.route and not self.route["farm"]:  # planned from what the other profile had left
            self.clear_route()
        self.send_markers()
        self.send_profiles()
        self.update_nearby()
        self.maybe_setup()

    def rename_profile(self, name):
        """Setup wizard: give the current profile a name. Its claims file (and backup copy) moves along."""
        name, old = name.strip()[:40], self.profile
        if not name or name == old or not self.db:
            return
        src, dst = claims_dir() / profile_file(old), claims_dir() / profile_file(name)
        if name in self.profiles or dst.exists():
            self.js("toast", msg("msg.profileExists", name=name))
            self.send_profiles()
            return
        if src.exists():
            os.replace(src, dst)
        for kind in ("skipped", "imported", "farmed", "undone"):
            if (side := Path(skip_file(str(src), kind))).exists():
                os.replace(side, skip_file(str(dst), kind))
        if self.backup_dir:
            b = Path(self.backup_dir)
            try:
                for f in (str, skip_file):
                    a, z = Path(f(str(b / profile_file(old)))), Path(f(str(b / profile_file(name))))
                    if a.exists() and not z.exists():
                        os.replace(a, z)
            except OSError as e:  # backup folder offline: open_db writes a fresh copy there
                log.warning("backup rename skipped: %s", e)
        self.profiles[self.profiles.index(old)] = name
        self.profile = name
        self.settings.setValue("profiles", self.profiles)
        self.settings.setValue("profile", name)
        done = self.settings.value(self.setup_key(old))
        self.settings.remove(self.setup_key(old))
        if done:
            self.settings.setValue(self.setup_key(), done)
        self.open_db()
        self.db.save()
        self.send_profiles()

    def new_profile(self):
        name, ok = QInputDialog.getText(self, tr("profile.new"), tr("qt.profilePrompt"))
        name = name.strip()[:40]
        if ok and name and name not in self.profiles:
            self.profiles.append(name)
            self.settings.setValue("profiles", self.profiles)
            self.switch_profile(name)

    def choose_backup(self):
        start = self.backup_dir or onedrive_dir()
        if start:
            Path(start).mkdir(parents=True, exist_ok=True)
        path = QFileDialog.getExistingDirectory(self, tr("qt.backupDialog"), start)
        if not path or not self.db:
            return
        self.backup_dir = path
        self.settings.setValue("backupDir", path)
        self.open_db()  # merges anything already in that folder
        self.db.save()  # and writes this profile's claims there now
        self.keep_copy()
        self.send_markers()
        self.send_profiles()
        self.js("toast", msg("msg.backupOn"))

    def load_map(self):
        self.open_db()
        meta = json.loads((map_dir() / "tiles" / "meta.json").read_text(encoding="utf-8"))
        meta["tileUrl"] = QUrl.fromLocalFile(str(map_dir() / "tiles")).toString() + "/{z}/{x}_{y}.jpg"
        try:
            meta["iconUrls"] = json.loads((map_dir() / "icons" / "urls.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta["iconUrls"] = {}
        try:
            meta["hd"] = self.hd_art(json.loads((map_dir() / "hd.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            meta["hd"] = None
            self.hd.load(MAP_ID)
        meta["dataUrl"] = QUrl.fromLocalFile(str(map_dir())).toString() + "/"
        meta["keys"] = KEY
        meta["spots"] = list(BADGE_SPOTS)
        meta["modes"] = MODES
        meta["opts"] = self.opts
        meta["guide"] = json.loads(self.settings.value("guide", "null"))  # what the last guided route went through
        meta["farmArea"] = self.settings.value("farmArea", "")
        meta["hotkeysOk"] = self.hotkeys_ok
        self.js("init", meta)
        self.js("setCharacters", self.characters, self.character)
        self.send_markers()
        self.send_floors()
        self.send_profiles()
        self.send_windows()
        if self.after_load:
            self.js("toast", self.after_load)
            self.after_load = None
        self.start_index()
        self.retire(getattr(self, "icon_worker", None))
        self.start_icons()
        self.maybe_setup(wait=True)
        self.whats_new()
        self.routes.load_items(MAP_ID)
        if self.route:  # page reloaded (e.g. same map re-imported): draw it again
            self.send_route()

    def hd_art(self, hd):
        return hd | {"url": QUrl.fromLocalFile(str(map_dir() / hd["dir"])).toString() + "/{z}/{x}_{y}.webp"}

    def on_hd(self, map_id, hd):
        if map_id == MAP_ID:
            self.js("setArt", self.hd_art(hd))
            self.js("toast", msg("msg.hdReady"))

    def start_icons(self):
        self.icon_worker = w = IconWorker(self.data_lang(), i18n.hoyolab_lang())
        w.renamed.connect(lambda map_id, lang: self.settings.setValue(f"dataLang/{map_id}", lang))
        w.done.connect(self.on_icons)
        w.finished.connect(lambda: w is self.icon_worker and w.want != i18n.hoyolab_lang() and self.start_icons())  # another was picked meanwhile
        w.start()

    def on_icons(self, map_id, fetched):
        if map_id != MAP_ID:  # finished after a map switch
            return
        try:  # icons that failed to download: the page can still load them straight from HoYoLAB
            self.js("setIconUrls", json.loads((map_dir() / "icons" / "urls.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        if fetched and self.db:
            self.badge._icons.clear()
            self.overlay._icons.clear()
            self.popout._icons.clear()
            undo = self.undo_stack[:]
            self.open_db()  # puzzles/floor tags/names were added to markers.json on disk
            self.undo_stack[:] = undo  # same pins, same claims
            self.send_markers()
            self.send_floors()
        self.maybe_setup()  # regions are tagged now (or never will be this launch)

    def say_hello(self):
        """The very first page: what the app reads and never touches. Up while the map downloads; setup comes after it."""
        if "true" not in (self.settings.value("helloSeen"), self.settings.value(self.setup_key())):
            self.setup_open = True
            self.js("showHello", {"wait": not map_ready()})

    def hello_done(self):
        self.setup_open = False
        self.settings.setValue("helloSeen", "true")
        w = getattr(self, "icon_worker", None)
        self.maybe_setup(wait=w is not None and w.isRunning())  # it adds the regions, then on_icons opens setup

    def setup_key(self, profile=None):
        return "setupDone/" + profile_file(profile or self.profile)  # file slug: safe as a settings key

    def maybe_setup(self, wait=False, force=False):
        """First-run wizard, once per profile. wait: hold off until markers carry their region tags."""
        if not self.db or self.setup_open or (not force and self.settings.value(self.setup_key()) == "true"):
            return
        if wait and (not any("area" in m for m in self.db.markers) or self.data_lang() != i18n.hoyolab_lang()):
            return  # IconWorker adds the regions, in your language; on_icons calls us again
        self.setup_open = True
        self.js("showSetup", {"profile": self.profile, "onedrive": onedrive_dir()})

    def setup_done(self):
        self.setup_open = False
        self.settings.setValue(self.setup_key(), "true")
        self.start_tour()

    def start_tour(self, force=False):
        """The walkthrough of the panel: by itself once per install, or from "Show me around" (force)."""
        if self.setup_open or not force and self.settings.value("tourSeen") == "true":
            return
        self.setup_open = True
        self.js("startTour")

    def tour_done(self):
        self.setup_open = False
        self.settings.setValue("tourSeen", "true")

    def send_floors(self):
        """Underground layers for the map: boxes in map px, and whether the overlay image is on disk."""
        self.floors = {f["id"]: f for f in read_floors()}
        self.js("setFloors", [{k: f.get(k) for k in ("id", "name", "short", "x0", "y0", "x1", "y1", "img")} | {"has": bool(f["path"])}
                              for f in self.floors.values()])

    def on_point_info(self, marker_id, info):
        info = {**info, "content": i18n.hint(info["content"])}
        if self.shows("gamePhoto"):
            self.badge.set_info(marker_id, info)
        img = info["img"] and QUrl.fromLocalFile(info["img"]).toString()
        self.js("setPointInfo", marker_id, {"content": info["content"], "img": img})

    def send_windows(self):
        titles = list_windows()
        self.js("setWindows", titles, next((t for t in titles if t in GAME_TITLES), None))

    def retire(self, worker):
        """A page reload or map switch replaces a worker that may still be running: keep it alive until it
        ends, because Qt aborts the whole app when a running QThread is garbage-collected."""
        if worker is not None and worker.isRunning():
            worker.setParent(self)
            worker.finished.connect(worker.deleteLater)

    def start_index(self):
        self.retire(getattr(self, "index_worker", None))
        self.index_worker = IndexWorker(MAP_ID)
        self.index_worker.progress.connect(lambda s, f: self.js("setProgress", i18n.stage(s), f))
        self.index_worker.done.connect(self.on_indexed)
        self.index_worker.start()

    def on_indexed(self, map_id, tracker):
        if map_id != MAP_ID:  # finished after the user switched away
            return
        self.tracker = tracker
        self.js("setProgress", msg("stage.ready"), 1.0)
        if self.resume_title:
            title, self.resume_title = self.resume_title, None
            self.start_window(title)
        elif self.pending_source:
            src, self.pending_source = self.pending_source, None
            self.start(src)

    # ---------- tracking ----------
    def auto_start(self):
        """Every few seconds: start tracking once the game is open, and again when it was closed or minimised and is
        back. Once per time it's open, so pressing Stop (or a capture that fails) isn't undone 3 seconds later."""
        title = open_game()
        if not title:
            self.auto_ok = True
        elif self.auto_ok and self.opts["autoStart"] and self.tracker and not (self.worker or self.setup_open):
            self.auto_ok = False
            self.start_window(title)

    def pick_file(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("qt.mediaDialog"), "", tr("qt.mediaFilter") + " (*.png *.jpg *.mp4 *.mkv *.avi)")
        if path:
            self.title = None
            self.cap["error"] = ""
            self.start(FileSource(path))

    def start_window(self, title):
        if not find_window(title):
            log.warning("game window not found: %r", title)
            self.set_state("error", msg("status.cantFind", title=title))
            return
        self.cap["error"] = ""
        log.info("start: window %r rect=%s dpi=%s", title, window_rect(title), window_dpi(title))
        try:
            src = WindowSource(title)
        except Exception as e:  # Windows can refuse Graphics Capture; copy the screen instead
            log.exception("Graphics Capture failed, using screen copy")
            self.cap["error"] = f"Graphics Capture: {type(e).__name__}: {e}"
            try:
                src = ScreenSource(title)
            except Exception as e2:
                log.exception("screen copy failed too")
                self.cap["error"] += f" | Screen copy: {type(e2).__name__}: {e2}"
                self.set_state("error", msg("status.captureError", error=str(e2)))
                self.send_cap()
                return
            self.js("toast", msg("msg.screenCopy"))
        self.title = title
        self.start(src)

    def start(self, source):
        self.stop()
        if self.tracker is None:  # still indexing: start as soon as it's done
            self.pending_source = source
            self.set_state("searching", msg("status.waitIndex"))
            return
        self.tracker.reset()
        # auto-switch only follows a game window: a test file stays on the map you picked
        others = [m for m in importer.MAPS if m != MAP_ID and map_ready(m)] if self.title else []
        self.cap.update(mode=getattr(source, "mode", "file"), fixAt=None, stats={})
        log.info("tracking started: mode=%s map=%s", self.cap["mode"], MAP_ID)
        self.worker = TrackWorker(source, self.tracker, others)
        self.worker.elsewhere.connect(self.on_elsewhere)
        self.worker.fix.connect(self.on_fix)
        self.worker.lost.connect(self.on_lost)
        self.worker.paused.connect(self.on_paused)
        self.worker.stats.connect(self.on_stats)
        self.worker.failed.connect(self.on_capture_failed)
        self.worker.ended.connect(self.on_capture_ended)
        self.worker.preview.connect(lambda url: self.js("setPreview", url))
        self.worker.start()
        self.set_state("searching", msg("status.looking"))

    def stop(self):
        self.auto.reset()
        if self.worker:
            self.worker.running = False
            self.worker.wait(2000)
            self.snap = (self.worker.latest, self.full_frame(self.worker.source))
            self.worker = None
            log.info("tracking stopped")
        self.pending_source = None
        self.closest = []
        self.badge.hide()
        self.overlay.hide()
        if not self.pos:  # never found you: nothing to show (it keeps your last position otherwise)
            self.popout.hide()
        self.cap["mode"] = None
        self.set_state("idle", msg("status.idle"))

    # ---------- capture status ----------
    def set_state(self, state, sub):
        """Status card, sent only when it changes (fix/lost/paused arrive ~10 times a second), the number of matches once
        a second: it's different in every frame."""
        key, now = (state, json.dumps(sub, sort_keys=True)), time.monotonic()
        if key != self.cap.get("shown") and not (state == self.cap["state"] == "tracking" and now - self.cap["shownAt"] < 1):
            self.cap["shown"], self.cap["shownAt"], self.cap["state"] = key, now, state
            self.js("setStatus", state, sub)

    def on_lost(self, checking):
        if self.cap["state"] == "tracking" and time.monotonic() - self.cap["fixAt"] < 1:
            return  # a frame or two without a match is normal: no "Searching" that is gone before you can read it
        self.set_state("searching", msg("status.checking" if checking else "status.looking"))
        if self.cap["fixAt"] and time.monotonic() - self.cap["fixAt"] > 2:  # not for a frame or two
            self.set_stale()

    def set_stale(self):
        if not self.stale:
            self.stale = True
            self.update_nearby()

    def on_paused(self):
        if self.cap["state"] != "paused":
            log.info("paused: minimap hidden (menu or map open)")
        self.auto.pause()
        self.badge.hide()
        self.overlay.hide()
        self.set_state("paused", msg("status.menuOpen"))
        self.set_stale()

    def on_stats(self, st):
        self.cap["stats"] = st
        self.send_cap()

    def on_capture_failed(self, err):
        self.cap["error"] = err
        self.send_cap()

    def on_capture_ended(self):
        mode = self.cap["mode"]
        self.stop()
        self.auto_ok = False
        self.cap["error"] = self.cap["error"] or "capture ended"
        self.set_state("error", msg("status.captureEnded" if mode != "file" else "status.captureError", error=self.cap["error"]))
        self.send_cap()

    def cap_info(self) -> dict:
        st = self.cap["stats"]
        rect = self.title and self.cap["mode"] in ("window", "screen") and window_rect(self.title)
        return {"mode": self.cap["mode"] or "none", "state": self.cap["state"], "error": self.cap["error"],
                "fixAge": None if self.cap["fixAt"] is None else round(time.monotonic() - self.cap["fixAt"], 1),
                "size": st.get("size"), "fps": st.get("fps"), "ms": st.get("ms"), "armed": st.get("armed"),
                "inliers": st.get("inliers"), "rect": rect or None, "running": bool(self.worker)}

    def send_cap(self):
        self.js("setCapInfo", self.cap_info())

    def find_me(self):
        if not self.worker:
            self.js("toast", msg("msg.notTracking"))
            return
        self.worker.cmd = ("find",)
        self.set_state("searching", msg("status.looking"))
        self.js("toast", msg("msg.findMe"))

    def relocate(self, x, y):
        if not self.worker:
            self.js("toast", msg("msg.notTracking"))
            return
        self.worker.cmd = ("relocate", float(x), float(y))
        self.js("toast", msg("msg.relocated"))

    def diagnostics_info(self) -> dict:
        """What goes in diagnostics.json: no backup folder, profile names, window titles or claims."""
        screens = [{"size": [sc.size().width(), sc.size().height()], "dpr": sc.devicePixelRatio(),
                    "dpi": round(sc.logicalDotsPerInch()), "primary": sc == QGuiApplication.primaryScreen()}
                   for sc in QGuiApplication.screens()]
        return {"app": applog.system_info(), "time": time.strftime("%Y-%m-%d %H:%M:%S"), "capture": self.cap_info(),
                "dpi": self.title and window_dpi(self.title), "screens": screens, "map": MAP_ID, "lang": i18n.CURRENT,
                "options": self.opts, "markers": len(self.db.markers) if self.db else 0,
                "claimed": len(self.db.claimed) if self.db else 0, "backup": bool(self.backup_dir),
                "profiles": len(self.profiles), "hotkeys": self.hotkeys_ok, "admin": self.admin, "store": self.store, "minimapRect1080p": self.worker.source.rect if self.worker else MINIMAP_RECT_1080P}

    def save_diagnostics(self, with_frame=False, path=None):
        desk = QStandardPaths.writableLocation(QStandardPaths.DesktopLocation) or str(Path.home())
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, tr("qt.diagDialog"),
                                                  str(Path(desk) / f"ultimap-diagnostics-{time.strftime('%Y%m%d-%H%M')}.zip"),
                                                  "Zip (*.zip)")
        if not path:
            return None
        mm, frame = (self.worker.latest, with_frame and self.full_frame(self.worker.source)) if self.worker else self.snap
        try:
            log.info("saving diagnostics (full frame: %s)", with_frame)
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                for f in applog.files():
                    z.writestr(f"logs/{f.name}", applog.scrub(f.read_text(encoding="utf-8", errors="replace")))
                z.writestr("diagnostics.json", applog.scrub(json.dumps(self.diagnostics_info(), indent=2, ensure_ascii=False)))
                if mm is not None:
                    z.writestr("minimap.png", cv2.imencode(".png", mm)[1].tobytes())
                if with_frame and frame is not None:
                    s = min(1.0, 960 / frame.shape[1])
                    small = cv2.resize(frame, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
                    z.writestr("frame.jpg", cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes())
        except OSError as e:
            log.exception("diagnostics failed")
            self.js("toast", msg("msg.diagFailed", error=str(e)))
            return None
        self.js("toast", msg("msg.diagSaved", path=path))
        return path

    @staticmethod
    def full_frame(source):
        """A whole game frame for the diagnostics screenshot, or None."""
        try:
            return source.full()
        except Exception:  # e.g. the game closed: diagnostics go without it
            log.debug("no full frame", exc_info=True)
            return None

    def on_fix(self, x, y, scale, inliers, is_global, hd, floor=0):
        self.pos, self.scale, self.heading, self.stale = (x, y), scale, hd, False
        if floor != self.floor:
            self.floor = floor
            self.auto.pause()  # leaving the level isn't walking away from a chest, and time on another one isn't time at it
            log.info("floor: %s", self.floors.get(floor, {}).get("name", floor) if floor else "surface")
        self.cap["fixAt"] = time.monotonic()
        if is_global:
            log.info("global fix at %.0f, %.0f (%d inliers, scale %.2f)", x, y, inliers, scale)
        self.js("setPlayer", x, y, hd, floor)
        self.set_state("tracking", msg("status.matchesRelocated" if is_global else "status.matches", n=inliers))
        if self.opts["autoCollect"] and self.db and not self.setup_open and not self.holding():
            offer = self.offered()  # on a route: only its stops
            mine = lambda m: self.db.left(m) and m["id"] not in self.db.undone and wanted(m, **offer)
            near = [n for n in self.db.nearby_unclaimed(x, y, self.auto.away, n=8, **offer)
                    if (n[0].get("floorId") or 0) == floor and mine(n[0])]  # not the chest on the hill above your cave
            got = [m for m in self.auto.update(near, time.monotonic(), (x, y)) if mine(m)]
            if got:  # one save, one undo step, one toast, however many were picked up together
                self.db.claimed |= {m["id"] for m in got}
                self.db.save()
                step = got[0]["id"] if len(got) == 1 else [m["id"] for m in got]
                self.undo_stack = (self.undo_stack + [step])[-50:]
                self.just = got
                for m in got:
                    self.js("setClaimed", m["id"], True)
                self.js("toastUndo", msg("msg.claimedMore", type=got[0]["type"], n=len(got) - 1) if len(got) > 1
                        else msg("msg.claimed", type=got[0]["type"]))
        self.update_nearby()

    def level(self) -> str:
        """Surface pins, underground ones or all. A map without floors (Enkanomiya, the Chasm's mines) is one level: always all."""
        return self.opts["level"] if self.floors else "all"

    def only(self) -> dict:
        """The panel's filters, as markers.wanted() takes them."""
        return {"cats": {c for c in CATS if self.opts[c]}, "rarity": self.opts["rarity"].split(), "diff": self.opts["diff"].split(), "level": self.level()}

    def holding(self) -> bool:
        """On a guided route that stays on a stop until you claim or skip it yourself (opts["hold"])."""
        r = self.route
        return bool(self.opts["hold"] and r and not r["farm"] and r["next"] < len(r["stops"]))

    def offered(self) -> dict:
        """What you can claim around you, as markers.wanted() takes it: while a route runs only its own stops (a farming
        route has none to claim), else what the filters show."""
        r = self.route
        return {"ids": {s.get("id") for s in r["stops"]}} if r and r["next"] < len(r["stops"]) else self.only()

    def shows(self, key) -> bool:
        """Does this overlay draw over the game: always in a mode that has it, in "custom" when it's switched on."""
        return key in MODES[self.opts["mode"]] and (self.opts["mode"] != "custom" or self.opts[key])

    def minimap(self) -> tuple:
        """Where the game shows its minimap now, in px of a screen 1080 px high."""
        return self.worker.source.rect if self.worker else MINIMAP_RECT_1080P

    def update_nearby(self):
        self.advance_route()
        if not self.pos:
            self.update_line()
            return
        offer = self.offered()
        around = self.db.nearby_unclaimed(*self.pos, 700, n=60, deep=bool(self.floor), **offer)
        # the nearest one keeps its place until another is clearly closer: halfway between two, its photo went back and forth
        first = next((n for n in around[:4] if self.nearby and n[0]["id"] == self.nearby[0][0]["id"] and n[1] < around[0][1] + 5), None)
        if first:
            around.remove(first)
            around.insert(0, first)
        stop = None if self.stale else self.route_pin()
        if stop:  # at the route's stop: that's what the badge, the claim key and the skip key mean, even if something else is closer
            around = [stop] + [n for n in around if n[0]["id"] != stop[0]["id"]]
        self.nearby = [] if self.stale else around[:4]
        self.update_line()
        self.closest = claimable([m["id"] for m in self.closest], self.nearby, self.opts["radius"], stop and stop[0]["id"])
        ids = [m["id"] for m in self.closest]
        self.js("setNearby", [{"id": m["id"], "type": m["type"], "icon": m.get("icon"), "d": d,
                               "floor": m.get("floorShort") or "▼" if m.get("floorId") else ""} for m, d in self.nearby], ids, self.stale)
        want = {*ids, *(m["id"] for m, _ in self.nearby[:1])}  # photo + hint: what's next to you, and the nearest thing
        for mid in want - self.asked:
            self.info.want(mid)
        self.asked = want
        rect = self.title and window_rect(self.title)
        in_game = self.flash.isActive() or not self.title or is_foreground(self.title)  # don't float over your browser after alt-tab
        flash = self.placer or self.flash.isActive() and not self.closest  # a sample badge is up
        if self.shows("explore") and in_game and not flash:
            self.badge.minimap = self.minimap()
            if self.just:  # auto-collect claimed it as you walked on: back on the badge to blink, if something else has taken its place
                self.badge.show_markers(self.just[:2], self.opts["spot"], rect)
                self.badge.claimed({m["id"] for m in self.just})
            new = self.badge.show_markers(self.closest, self.opts["spot"], rect)
            for mid in new if self.shows("gamePhoto") else ():
                self.info.want(mid)
        elif not flash:
            self.badge.hide()
        self.just = []
        near_id = ids[0] if ids else None
        on_minimap = self.worker and in_game and not self.stale
        icons, line = on_minimap and self.shows("overlay"), on_minimap and self.shows("path")
        items, mini, path, hop = [], [], [], False  # items: on the pop-out map, mini: on the game's minimap
        if icons or line or self.shows("popout"):
            place = lambda ms: [(m, m["x"] - self.pos[0], m["y"] - self.pos[1]) for m in ms]
            on_route, mine = "ids" in offer, [m for m, _ in around]
            shown = [m for m, _ in self.db.nearby_unclaimed(*self.pos, 700, n=60, deep=bool(self.floor), **self.only())] if on_route else mine
            items = place(([] if self.character else shown) + self.spots_around())
            mini = place(mine) if on_route else items  # the small one shows nothing but the route
            if self.route:  # next 1-3 route stops first, so the next one always gets its rim arrow
                r = self.route
                hop = r["next"] < len(r["stops"]) and bool(r["stops"][r["next"]].get("waypoint"))
                walk = takewhile(lambda s: not s.get("waypoint"), r["stops"][r["next"]:])  # up to the next teleport
                first = list(islice(filter(self.to_get, walk), 3))
                if first and self.line:
                    path = [[(x - self.pos[0], y - self.pos[1]) for x, y in leg] for leg in ahead(self.line, self.pos)[:30]]
                ids = {s["id"] for s in first}  # these pins are drawn as stops, not twice
                steps = [({"id": s["id"], "type": s.get("type", r["name"]), "icon": s.get("icon", r["icon"]),
                           "floorId": s["ug"], "route": k + 1}, s["x"] - self.pos[0], s["y"] - self.pos[1])
                         for k, s in enumerate(first)]
                items, mini = (steps + [i for i in some if i[0]["id"] not in ids] for some in (items, mini))
        if icons or line:
            self.overlay.update_view(mini if icons else [], self.scale, near_id, rect, path if line else [], line and hop, self.opts["iconSize"], self.worker.source.rect)
        else:
            self.overlay.hide()
        if self.shows("popout"):  # unlike the overlay, stays up when the game isn't in front: it's for a second screen
            self.popout.update_view(self.pos, self.heading, items, near_id, path, hop, self.floors.get(self.floor))

    def update_line(self):
        """Keep the line on the map going to where you're going: ask for another when that changes, or when you've left it."""
        if self.stale:
            return
        r, here, way = self.route, self.here(), {}
        if r and r["next"] < len(r["stops"]):
            s, *rest = r["stops"][r["next"]:]
            to = [s] + [o for o in takewhile(lambda o: not o.get("waypoint"), rest) if self.to_get(o)]
            here = None if s.get("waypoint") else here
            way = here and r.get("door") or {}  # behind a mirror the map is drawn elsewhere: the line ends at the mirror, and inside there's none
            if way.get("apart"):
                to = [] if way.get("leave") else [{**way, "floor": self.floor}]
        else:
            to = [{**m, "floor": m.get("floorId") or 0} for m, _ in self.nearby[:1]]
        how, stops = (MAP_ID, here and here["floor"], way.get("point")), [(s["x"], s["y"]) for s in to]
        if self.line_for == (how, stops):
            if self.line_busy or not here or not self.line or min(math.dist(self.pos, p) for p in self.line[0]) < 25:
                return
        elif here and len(self.line) > 1 and not self.line_busy and self.line_for == (how, [self.line_for[1][0], *stops]):  # got one: on to the next
            self.line_for = how, stops
            self.on_line(self.line_n, self.line[1:])
            return
        self.line_for = how, stops
        self.line_n += 1
        self.line_busy = len(to) + bool(here) > 1
        if self.line_busy:
            self.routes.plan_line(MAP_ID, self.line_n, ([here] if here else []) + to)
        elif self.line:
            self.on_line(self.line_n, [])

    def on_line(self, n, legs):
        if n == self.line_n:  # not one you've changed your mind about since
            self.line, self.line_busy = legs, False
            self.js("setLine", legs)

    # ---------- farming routes ----------
    def on_route_items(self, map_id, items):
        if map_id != MAP_ID:
            return
        items = [i | {"name": i18n.name(i["name"])} for i in items]
        self.route_items = {i["id"]: i for i in items}
        self.js("setRouteItems", items, self.route_item)
        if self.route and self.route["id"] in self.route_items:  # language changed: rename the current route
            self.route["name"] = self.route_items[self.route["id"]]["name"]
            self.js("setRouteName", self.route["name"])
        self.load_spots()

    def set_character(self, char_id):
        self.character = char_id
        self.settings.setValue("character", char_id)
        self.load_spots()

    def needs(self) -> list[int]:
        """Label ids to show the spots of: what the picked character needs, else the items switched on in the panel."""
        on = next((c["needs"] for c in self.characters if c["id"] == self.character), None)
        if on is None:
            on = [int(i) for i in self.opts["items"].split() if i.isdecimal()]  # may come from a phone
        return [i for i in on if i in self.route_items]

    def load_spots(self):
        needs = self.needs()
        self.spots = [s for s in self.spots if s["item"] in needs]  # those stay up while the new ones load
        if needs:
            self.routes.load_spots(MAP_ID, needs)
        self.js("setSpots", self.spots)
        self.update_nearby()

    def on_spots(self, map_id, label_ids, spots):
        if map_id != MAP_ID or label_ids != self.needs():  # an older request
            return
        self.spots = []
        for s in reversed(spots):  # their specialty comes first: draw it last, on top of the enemies
            it = self.route_items[s["item"]]
            self.spots.append({"id": f"farm-{len(self.spots)}", "item": it["id"], "type": it["name"], "icon": it["icon"],
                               "cat": "foe" if it["group"] == "Enemies" else "farm",
                               "x": s["x"], "y": s["y"], "floorId": s["floor"] or -int(s["ug"])})
        self.js("setSpots", self.spots)
        self.update_nearby()

    def spots_around(self) -> list[dict]:
        """The 60 closest of the spots on the map within 700 map px, nearest first (like nearby_unclaimed)."""
        level = self.level()
        near = [(d, s) for s in self.spots if on_level(level, s["floorId"]) and (d := (s["x"] - self.pos[0]) ** 2 + (s["y"] - self.pos[1]) ** 2) <= 700 ** 2]
        return [s for _, s in sorted(near, key=lambda n: n[0])[:60]]

    def on_route_icons(self, map_id):
        if map_id != MAP_ID:
            return
        self.overlay._icons.clear()
        self.popout._icons.clear()
        if self.route:
            self.send_route()  # redraw stops with the downloaded icon
        try:  # item icons that failed to download: the page loads them straight from HoYoLAB
            self.js("setIconUrls", json.loads((map_dir() / "icons" / "urls.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    def start_farm(self, label_id, area):
        """Guided route through every spot of an item (crystal cores, a flower, an enemy...), in a nation or ("") the whole map.
        0: none, you unpicked it."""
        if not label_id:
            self.route_item = 0
            self.settings.setValue("routeItem", 0)
        if not self.db or label_id not in self.route_items:  # may come from a phone
            return
        self.route_item = label_id
        self.settings.setValue("routeItem", label_id)
        self.settings.setValue("farmArea", area)
        self.routes.plan_farm(MAP_ID, self.route_items[label_id], area, self.db.markers, self.here(),
                              {k for k, t in self.db.farmed.items() if t > time.time()}, self.level())

    def forget_farmed(self, label_id):
        """Put the item's farmed spots back on its next route, for when you only passed by."""
        if self.db:
            mine = farm_key(MAP_ID, label_id)
            self.db.set_farmed({k: t for k, t in self.db.farmed.items() if not k.startswith(mine)})
            self.send_farmed()

    def send_farmed(self):
        """For each item on this map, when its farmed spots are back."""
        out = {}
        for k, t in self.db.farmed.items():
            map_id, item, *_ = k.split("/")
            if map_id == str(MAP_ID):
                out.setdefault(item, []).append(t)
        self.js("setFarmed", out)

    def start_guide(self, spec):
        """Guided route through what's left on this map. spec, as the panel sends it: {"area": nation or "" for the whole
        map, "region": one of its regions or "*" for all, "cats": what to include}. The other filters count too, see only()."""
        area, region, cats = str(spec["area"]), str(spec["region"]), [c for c in CATS if c in spec["cats"]]  # may come from a phone
        self.settings.setValue("guide", json.dumps({"area": area, "region": region, "cats": cats}))
        only = self.only() | {"cats": set(cats)}
        left = [{"id": m["id"], "type": m["type"], "icon": m.get("icon"), "x": m["x"], "y": m["y"], "ug": bool(m.get("floorId")), "floor": m.get("floorId") or 0,
                 "place": m.get("region") or m.get("area") or ""} for m in self.db.markers
                if (not area or m.get("area") == area and region in ("*", m.get("region", ""))) and self.db.left(m) and wanted(m, **only)]
        if left:
            name = area if region == "*" else region or area
            self.routes.plan_guide(MAP_ID, name or tr(f"map.{MAP_ID}"), left, self.here())
        else:
            self.js("guideNone")

    def on_guide(self, map_id, name, stops, item):
        if map_id != MAP_ID:
            return
        if not stops:
            self.js("guideNone", bool(item) and self.level() == "all")  # else it may be the filter, not that all are farmed
            return
        self.route = {"id": item or "guide", "name": name, "icon": self.route_items.get(item, {}).get("icon"), "stops": stops, "next": 0,
                      "farm": bool(item)}
        self.line = []  # that one led to the nearest pin, or along another route
        self.send_route(fit=not stops[0].get("waypoint"))  # a waypoint: the page goes there by itself
        self.update_nearby()

    def here(self) -> dict | None:
        """Where you are, as routes.py takes it. None while not tracking."""
        return self.pos and {"x": self.pos[0], "y": self.pos[1], "floor": self.floor}

    def send_route(self, fit: bool = False):
        self.js("setRoute", self.route, fit)

    def to_get(self, stop) -> bool:
        return not stop.get("done") and self.db.left(stop)

    def skip_stop(self):
        """Farming: leave out the next spot or, when told to teleport (you may not have that waypoint), all until the teleport after."""
        r = self.route
        if not r or not r["farm"] or r["next"] >= len(r["stops"]):
            return
        first, *rest = r["stops"][r["next"]:]
        for s in takewhile(lambda s: not s.get("waypoint"), rest) if first.get("waypoint") else [first]:
            s["done"] = True
        self.update_nearby()

    def advance_route(self):
        """Next stop claimed or skipped (farming: been there): move on to the one after."""
        r = self.route
        if not r:
            return
        stops, got, doors, farmed = r["stops"], [], self.routes.doors.get(MAP_ID, []), {}
        if r["farm"] and self.pos:  # it grows back, so there's nothing to claim: a spot is done once you've been at it and walk on
            for k, s in enumerate(stops):
                if s.get("waypoint") or s.get("done"):
                    continue
                if s.get("floor", 0) == self.floor and math.dist((s["x"], s["y"]), self.pos) <= max(10, self.opts["radius"] / 2):  # half the badge's radius: you're at it
                    if not s.get("been"):
                        farmed[farm_key(MAP_ID, r["id"], s)] = back_at(self.route_items[r["id"]], time.time())
                    s["been"] = True
                elif s.get("been"):
                    s["done"] = True
                    got.append(k)
        farmed = {k: t for k, t in farmed.items() if t > time.time()}  # not a boss or a tree: those are back right away
        if farmed:  # saved on arrival, so it's kept however the route ends
            self.db.set_farmed(self.db.farmed | farmed)
            self.send_farmed()
        far = self.routes.far(MAP_ID)
        i, hop = next_stop(stops, self.to_get, self.here(), r["next"], doors, far)
        if self.pos and not self.holding() and math.dist(self.pos, r.get("looked", (-99, -99))) > 10:  # not with every fix: a route can have 10,000 stops
            r["looked"] = self.pos
            if new := detour(stops, i, self.to_get, self.here(), doors, far):  # you're next to something that comes much later: get it now
                r["stops"] = new
                r["next"] = next_stop(new, self.to_get)[0]
                self.send_route()
                self.advance_route()
                return
        if hop and not (i and stops[i - 1].get("waypoint")):  # strayed (or died): it's quicker to teleport back
            stops.insert(i, teleport_to(stops[i]))
            r["next"] = i
            self.send_route()
            return
        i -= hop
        if i != r["next"] or got:
            r["next"] = i
            self.js("setRouteNext", i, got)
            if i == len(stops):
                self.js("toast", msg("msg.routeDone", name=r["name"], n=sum(not s.get("waypoint") for s in stops)))
        way = self.pos and i < len(stops) and not stops[i].get("waypoint") and door(self.here(), stops[i], doors) or None
        if way != r.get("door"):  # the stop is underground and you aren't, or the other way round: through here first
            r["door"] = way
            if way and way.get("point"):
                self.info.want(f"hoyolab-{way['point']}")  # its photo
            self.js("setRouteDoor", way)

    def route_pin(self) -> tuple[dict, float] | None:
        """The guided route's next pin and its distance, once you're within the badge radius of it."""
        r = self.route
        s = r["stops"][r["next"]] if r and not r["farm"] and r["next"] < len(r["stops"]) else {}
        if "id" not in s or r.get("door") or (d := ((s["x"] - self.pos[0]) ** 2 + (s["y"] - self.pos[1]) ** 2) ** 0.5) > self.opts["radius"]:
            return None
        m = next((m for m in self.db.markers if m["id"] == s["id"]), None)
        return m and (m, d)

    def clear_route(self):
        self.route, self.line = None, []
        self.js("setRoute", None)
        self.update_nearby()

    def apply_theme(self):
        """opts["dark"]: what the Appearance choice comes to. Qt's own parts, such as the title bar, go along."""
        hints, choice = QGuiApplication.styleHints(), self.opts["theme"]
        hints.setColorScheme({"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}.get(choice, Qt.ColorScheme.Unknown))
        self.opts["dark"] = choice == "dark" or choice == "system" and hints.colorScheme() == Qt.ColorScheme.Dark

    def windows_theme_changed(self, scheme):
        dark = scheme == Qt.ColorScheme.Dark
        if self.opts["theme"] == "system" and dark != self.opts["dark"]:
            self.opts["dark"] = dark
            self.js("setOpts", self.opts)

    def set_option(self, key, value):
        if (key == "mode" and value not in MODES or key == "theme" and value not in THEMES or key == "level" and value not in LEVELS
                or key == "dark"):  # dark is worked out, never set
            return
        if self.opts["mode"] != "custom" and (key in MODES["custom"] or (key, value) == ("mode", "custom") and not self.settings.contains("explore")):
            # a hotkey, or Custom for the first time: your own choice starts from what is drawn now
            was = {k: self.shows(k) for k in MODES["custom"]}
            self.opts.update(was, mode="custom")
            for k, on in was.items():
                self.settings.setValue(k, "true" if on else "false")
            self.settings.setValue("mode", "custom")
        self.opts[key] = int(value) if key == "radius" or key in SIZES else value if key in ("mode", "theme", "spot", "photoSpot", "rarity", "diff", "items", "level") else value == "true"
        self.settings.setValue(key, value)
        if key == "theme":
            self.apply_theme()
        self.js("setOpts", self.opts)
        if key in ("autoCollect", "hold"):
            self.auto.reset()
        if key == "autoStart":
            self.auto_ok = True
        if key == "items":
            self.load_spots()
        if key == "hotkeys":
            self.badge.keys = self.keys_reach_game()
        if key in ("gamePhoto", "mode"):
            self.badge.forget()
        if key == "photoSpot":
            self.badge.photo_spot = value
        if key in ("badgeSize", "photoSize"):
            self.badge.set_sizes(self.opts["badgeSize"], self.opts["photoSize"])
        if key in ("popout", "mode") and not self.shows("popout"):
            self.popout.hide()
        elif key in ("popout", "mode") and not self.pos:  # update_nearby() shows the map once there is a fix
            self.popout.show_hint("status.looking" if self.worker else "popout.hint")
        if key in ("spot", "badgeSize", "photoSize", "iconSize") and not self.placer:
            self.flash.start(1500)
            if key != "iconSize":
                self.show_sample(self.title and window_rect(self.title))
        self.update_nearby()

    def show_sample(self, rect, photo=None):
        """A badge that stands for the real ones, so you can see where they are and how big. photo: if none was seen yet."""
        if self.shows("explore"):
            self.badge.show_markers([{"id": "sample", "type": "Chest", "icon": "icons/17.png"}], self.opts["spot"], rect)
            photo = next((i for i in reversed(self.info.cache.values()) if i["img"]), photo)
            if photo and self.shows("gamePhoto"):
                self.badge.set_info("sample", photo)

    # ---------- where the overlays are ----------
    def place_overlays(self):
        """Every overlay that is on, over the game, to drag to where this player wants it. Each drop is kept at once."""
        if self.placer:
            self.placer.activateWindow()
            return
        title = self.title or open_game()
        rect = title and window_rect(title)
        if not rect or not rect[3]:  # not open, or minimised: place them on the main screen instead
            rect = None
        game, _ = game_area(rect)
        blank = QPixmap(480, 270)
        blank.fill(QColor("#33405E"))
        self.badge.minimap = self.minimap()
        self.badge.forget()  # one just claimed may still be blinking in the sample's place
        self.show_sample(rect, {"img": blank, "content": tr("place.sample")})
        self.badge.held = True
        if self.shows("popout"):
            self.popout.show()
        self.placer = PlaceEditor(self.badge, self.popout, game)
        self.placer.setLayoutDirection(self.layoutDirection())
        self.placer.dropped.connect(self.set_option)
        self.placer.reset.connect(self.reset_places)
        self.placer.done.connect(self.places_done)
        self.placer.show()
        self.placer.activateWindow()
        if rect and self.frameGeometry().intersects(game.toRect()):
            self.lower()  # one screen: this window lies over the game. Minimised, it would hand the mouse to the game

    def reset_places(self):
        self.set_option("photoSpot", "")
        self.set_option("spot", next(iter(BADGE_SPOTS)))
        self.badge.put("spot", self.opts["spot"])
        self.popout.home()
        self.popout.keep()
        self.placer.make_room()

    def places_done(self):
        placer, self.placer, self.badge.held = self.placer, None, False
        self.popout.removeEventFilter(placer)
        placer.close()
        placer.deleteLater()
        self.badge.hide()
        self.raise_()
        self.activateWindow()
        self.update_nearby()

    def keep_clear(self):
        """The pop-out map was dropped on the game's minimap, which tracking reads: it goes beside it."""
        rect = self.title and window_rect(self.title)
        game = self.placer.game if self.placer else rect and game_area(rect)[0]
        mini = game and minimap_box(game, self.minimap()).toRect()
        if mini and mini.intersects(self.popout.geometry()):
            self.popout.move(mini.right() + 8, self.popout.y())
        self.popout.keep()

    def reset_sizes(self):
        for k, d in SIZES.items():
            self.set_option(k, d)
        self.popout.resize(*self.popout.SIZE)
        self.popout.keep()

    # ---------- phone as a second screen (phone.py) ----------
    def set_phone(self, on):
        self.settings.setValue("phone", "true" if on else "false")
        self.phone.start() if on else self.phone.stop()
        self.send_phone()

    def new_phone_code(self):
        """Phones that have the old link are out until they scan again."""
        self.phone.code = phone.new_code()
        self.settings.setValue("phoneCode", self.phone.code)
        self.phone.drop_phones()
        self.send_phone()

    def send_phone(self):
        url = self.phone.url()
        qr = lambda link: segno.make(link, error="m").svg_data_uri(border=2) if url and segno else ""
        self.js("setPhone", {"on": bool(self.phone.server), "url": url, "connected": bool(self.phone.phones), "qr": qr(url), "playQr": qr(url + "play")})

    def on_phone_plays(self, url):
        """The game runs on a phone, with Catlas for Android: its map opens in this PC's browser."""
        QDesktopServices.openUrl(QUrl(url))
        self.js("phonePlays")

    def on_phone_joined(self, events):
        if self.db and "setMarkers" in self.phone.state:  # with what was claimed or skipped since it was sent
            self.phone.state["setMarkers"] = (self.db.markers, sorted(self.db.claimed), sorted(self.db.skipped))
        self.phone.join(events)
        for mid in self.asked:  # photo and hint of what's next to you
            self.info.want(mid)

    def on_phone_call(self, name, args):
        if not self.db or name in phone.MARKER_CALLS and not any(m["id"] == args[0] for m in self.db.markers):
            return
        if name != "setOption" or args[0] in phone.OPTIONS:
            getattr(self.bridge, name)(*args)

    # ---------- claims / hotkeys ----------
    def set_claimed(self, marker_id, claimed):
        self.db.set_claimed(marker_id, claimed)
        if claimed:
            self.undo_stack = (self.undo_stack + [marker_id])[-50:]
            self.badge.claimed({marker_id})
        self.js("setClaimed", marker_id, claimed)
        self.update_nearby()

    def set_skipped(self, ids, skipped):
        """"Skip for now": still unclaimed, but no longer something to walk to."""
        ids = list(ids)
        if not self.db or not ids:
            return
        self.db.set_skipped(ids, skipped)
        self.js("setSkipped", sorted(self.db.skipped))
        if skipped:
            self.undo_stack = (self.undo_stack + [("skip", ids)])[-50:]
            m = next((m for m in self.db.markers if m["id"] == ids[0]), None)
            self.js("toastUndo", msg("msg.skipped", type=m["type"] if m else ""))
        self.update_nearby()

    def claim_from_panel(self, marker_id):
        """The claim keys and the Claim buttons in the page, for when hotkeys can't reach the game."""
        if not self.db or marker_id in self.db.claimed:
            return
        m = next((m for m, _ in self.nearby if m["id"] == marker_id), None)
        self.set_claimed(marker_id, True)
        if m:
            self.js("toastUndo", msg("msg.claimed", type=m["type"]))

    def undo_claim(self):
        if self.undo_stack:
            mid = self.undo_stack.pop()
            self.auto.spared |= set(mid) if isinstance(mid, list) else set()
            if mid[0] == "skip":
                self.set_skipped(mid[1], False)
            elif mid[0] == "import":
                self.auto.spared |= set(mid[1])
                self.db.claimed -= set(mid[1])
                self.db.skipped -= set(mid[2])
                self.db.save()
                self.send_markers()
            elif mid[0] == "everything":
                self.forget_everything(*mid[1:])
            elif isinstance(mid, (list, tuple)):  # a whole region or nation, marked explored or reset
                if isinstance(mid, tuple):
                    self.db.claimed |= set(mid[1])
                    self.db.imported |= mid[2]
                else:
                    self.db.claimed -= set(mid)
                self.db.save()
                self.send_markers()
            else:
                self.db.set_claimed(mid, False)
                self.js("setClaimed", mid, False)
            self.js("toast", msg("msg.undone"))
            self.update_nearby()

    def mark_regions(self, keys, explored, kind=""):
        """keys: ["area|region", ...], "area|*" for a whole nation, "*|*" for the map. kind: only one category ("oculi") or
        one sort of marker, by its icon; "" = everything. Explored claims it, otherwise unclaims it. One save, one undo
        step, and undo puts back exactly what was claimed before."""
        want = {tuple(k.partition("|")[::2]) for k in keys}
        if not want or not self.db:
            return
        picked = [m for m in self.db.markers if {(m.get("area"), m.get("region", "")), (m.get("area"), "*"), ("*", "*")} & want
                  and kind in ("", category(m), m.get("icon"))]
        ids = {m["id"] for m in picked}
        area, region = next(iter(want))
        one = len(want) == 1
        name = {"name": tr("guide.wholeMap") if area == "*" else area if region in ("", "*") else region} if one else {"count": len(want)}
        if kind and picked:
            name["what"] = tr("cat." + kind) if kind in CATS else picked[0]["type"]
        if explored:
            new = ids - self.db.claimed
            step = sorted(new)
            self.db.claimed |= new
            note = msg("msg.kindClaimed" if "what" in name else "msg.regionExplored" if one else "msg.regionsExplored", n=len(new), **name)
        else:
            new = ids & self.db.claimed
            step = ("reset", sorted(new), new & self.db.imported)
            self.db.claimed -= new
            note = msg("msg.kindReset" if "what" in name else "msg.regionReset" if one else "msg.regionsReset", n=len(new), **name)
        if new:
            self.undo_stack = (self.undo_stack + [step])[-50:]
        self.db.save()
        self.send_markers()
        self.js("toastUndo" if new else "toast", note)
        self.update_nearby()

    def export_claims(self):
        if not self.db:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("row.save"), f"catlas-{time.strftime('%Y%m%d')}.json", "JSON (*.json)")
        if path:
            write_backup(path, self.db, **self.everything())
            self.js("toast", msg("msg.backedUp", p=len(self.profiles)))

    # ---------- a Catlas file: every profile and the settings (markers.write_backup) ----------
    def profile_db(self, name) -> MarkerDB:
        if name == self.profile:
            return self.db
        return MarkerDB(str(map_dir() / "markers.json"), str(claims_dir() / profile_file(name)),
                        str(Path(self.backup_dir) / profile_file(name)) if self.backup_dir else None)

    def everything(self) -> dict:
        return {"device": self.DEVICE, "profile": self.profile, "profiles": {n: self.profile_db(n).lists() for n in self.profiles},
                "settings": self.saved_settings()}

    def saved_settings(self) -> dict:
        """What you chose, as text. Not what belongs to this copy of the app: folders, the window's place, the phone's code."""
        text = lambda v: ("false", "true")[v] if isinstance(v, bool) else str(v)
        return {**{k: text(v) for k, v in self.opts.items() if k not in ("dark", "software")}, "lang": i18n.CURRENT, "character": self.character,
                **{f"hotkey/{n}": k for n, k in HOTKEYS.items()}, **self.popout.saved()}

    def use_settings(self, new: dict, device: str) -> dict:
        """Put saved settings in place. What can't be read is left as it is, and so is what depends on the screen or the
        keyboard when they come from the other kind of device. Returns what was there before, for undo."""
        was = self.saved_settings()
        new = {k: v for k, v in new.items() if k in was and isinstance(v, str) and v != was[k]
               and (device == self.DEVICE or k not in PER_DEVICE and not k.startswith("hotkey/"))
               and (not isinstance(self.opts.get(k), int) or isinstance(self.opts[k], bool) or v.isdecimal() and 0 < int(v) <= 2000)}
        if "lang" in new:
            self.set_lang(new["lang"])
        if "character" in new:
            self.set_character(new["character"])
            self.js("setCharacters", self.characters, self.character)
        if any(k.startswith("hotkey/") for k in new):
            self.use_hotkeys(hotkeys.load({n: new.get(f"hotkey/{n}", HOTKEYS[n]) for n in HOTKEYS}))
        self.popout.restore(new)
        for k in sorted(new.keys() & self.opts.keys(), key=lambda k: k == "mode"):  # mode last: a switch of what shows over the game makes it Custom
            self.set_option(k, new[k])
        return {k: was[k] for k in new}

    def bring_back(self, data: dict):
        """A whole Catlas file. Profiles come back under their own names, added to the ones that are here."""
        profiles, profile = {n.strip()[:40]: p for n, p in data["profiles"].items()}, self.profile
        made = [n for n in profiles if n not in self.profiles]
        added = {n: self.profile_db(n).merge(p) for n, p in profiles.items()}
        self.profiles += made
        self.settings.setValue("profiles", self.profiles)
        for n in profiles:
            self.settings.setValue(self.setup_key(n), "true")
        was = self.use_settings(data["settings"], data["device"])
        if profile not in profiles and data["profile"] in profiles:  # a new PC only has "Main", which nobody has used yet
            self.switch_profile(data["profile"])
        else:
            self.send_markers()
            self.send_profiles()
            self.update_nearby()
        self.undo_stack = (self.undo_stack + [("everything", added, made, profile, was)])[-50:]
        count = lambda kind: sum(len(a[kind]) for a in added.values())
        self.js("toastUndo", msg("msg.broughtBack", p=len(profiles), n=count("claimed"), s=count("skipped")))

    def forget_everything(self, added, made, profile, was):
        """Undo of bring_back."""
        for n, new in added.items():
            self.profile_db(n).take_out(new)
            self.auto.spared |= new["claimed"]
        stack, self.undo_stack = self.undo_stack, []
        self.switch_profile(profile)
        self.undo_stack = stack
        for n in made:
            if n != self.profile and not any(self.profile_db(n).lists().values()):  # claimed something in it since: it stays
                self.profiles.remove(n)
                self.settings.remove(self.setup_key(n))
        self.settings.setValue("profiles", self.profiles)
        self.use_settings(was, self.DEVICE)
        self.send_markers()
        self.send_profiles()

    def keep_copy(self):
        """The same file in the backup folder, where the claims are already kept as you go."""
        if self.backup_dir and self.db:
            try:
                write_backup(str(Path(self.backup_dir) / "catlas-backup.json"), self.db, **self.everything())
            except OSError as e:  # OneDrive or the drive is away
                log.warning("no copy in the backup folder: %s", e)

    def send_hoyolab(self, note=None, add=False):
        """The import dialog's bottom part. note: what to say, add: ask whether to add what was read."""
        if not add:
            self.hoyo_new = set()
        self.js("setHoyo", {"note": note, "add": add, "imported": len(self.db.imported) if self.db else 0})

    def read_hoyolab(self, from_file):
        """Look at the copied (or saved) list and say what it would claim. Nothing changes before add_hoyolab()."""
        if not self.db:
            return
        if from_file:
            d = Path(QStandardPaths.writableLocation(QStandardPaths.DownloadLocation))
            saved = sorted([*d.glob("mark_map_point_list*"), *d.glob("ultimap-hoyolab*")], key=lambda f: f.stat().st_mtime)
            path, _ = QFileDialog.getOpenFileName(self, tr("hoyo.pick"), str(saved[-1] if saved else d), "JSON (*.json *.txt)")
            if not path:
                return
            try:
                text = Path(path).read_text(encoding="utf-8-sig")
            except (OSError, ValueError):
                text = ""
        else:
            text = QGuiApplication.clipboard().text()
        ids, problem = importer.found_points(text)
        new = set(ids) - self.db.claimed
        if problem or not new:
            return self.send_hoyolab(msg(problem) if problem else msg("hoyo.nothingNew", n=len(set(ids))))
        areas = Counter(m.get("area") or tr(f"map.{MAP_ID}") for m in self.db.markers if m["id"] in new)
        where = [f"{a} {n}" for a, n in areas.most_common()]
        if rest := len(new) - sum(areas.values()):  # another map's, or a kind of pin the app has no use for
            where.append(tr("hoyo.other", n=rest))
        self.hoyo_new = new
        self.send_hoyolab(msg("hoyo.found", n=len(new), where=("\u200f" if tr("_dir") == "rtl" else "") + ", ".join(where)), add=True)  # \u200f: read the list right to left

    def add_hoyolab(self):
        new = self.hoyo_new - self.db.claimed if self.db else set()
        if new:
            self.db.add_imported(new)
            self.undo_stack = (self.undo_stack + [sorted(new)])[-50:]
            self.send_markers()
            self.update_nearby()
        self.send_hoyolab(msg("hoyo.added", n=len(new)))

    def drop_hoyolab(self):
        if self.db:
            n = self.db.drop_imported()
            self.send_markers()
            self.update_nearby()
            self.send_hoyolab(msg("hoyo.takenOut", n=n))

    def read_appsample(self):
        """Look at the copied marker list of the AppSample map. Nothing changes before add_appsample()."""
        if not self.db:
            return
        self.aps_new = set()
        got = importer.finished_kinds(QGuiApplication.clipboard().text(), self.db.markers)
        if not got:
            return self.js("setAps", {"note": [msg("aps.notList")], "add": False})
        done, begun, ids = got
        self.aps_new = ids - self.db.claimed
        mark = "\u200f" if tr("_dir") == "rtl" else ""  # read the list right to left
        note = [msg("aps.found", n=len(self.aps_new), kinds=mark + ", ".join(done)) if self.aps_new else msg("aps.nothingNew" if done else "aps.none")]
        if begun:
            note.append(msg("aps.begun", kinds=mark + ", ".join(begun)))
        self.js("setAps", {"note": note, "add": bool(self.aps_new)})

    def add_appsample(self):
        new = self.aps_new - self.db.claimed if self.db else set()
        self.aps_new = set()
        if new:
            self.db.claimed |= new
            self.db.save()
            self.undo_stack = (self.undo_stack + [sorted(new)])[-50:]
            self.send_markers()
            self.update_nearby()
        self.js("setAps", {"note": [msg("hoyo.added", n=len(new))], "add": False})

    def import_claims(self, start=""):
        if not self.db:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, tr("qt.restoreDialog"), start, "JSON (*.json)")  # several: the backup folder has claimed and skipped apart
        if not paths:
            return
        try:
            files = [read_backup(p) for p in paths]
        except (OSError, ValueError):
            self.js("toast", msg("msg.badBackup"))
            return
        if whole := [f for f in files if f["profiles"]]:
            for f in whole:
                self.bring_back(f)
            return
        new = set().union(*(f["claimed"] for f in files)) - self.db.claimed  # merge: restoring never unclaims anything
        skip = set().union(*(f["skipped"] for f in files)) - self.db.skipped
        if new or skip:
            self.undo_stack = (self.undo_stack + [("import", sorted(new), sorted(skip))])[-50:]
        self.db.claimed |= new
        self.db.skipped |= skip
        self.db.save()
        self.send_markers()
        here = len((new | skip) & {m["id"] for m in self.db.markers})  # the rest belong to other maps
        self.js("toastUndo" if new or skip else "toast", msg("msg.restored", n=len(new), s=len(skip), m=here))
        self.update_nearby()

    def show_hotkeys(self, keys):
        HOTKEYS.update(keys)
        KEY.update({n: hotkeys.label(k, i18n.CURRENT) for n, k in keys.items()})

    def use_hotkeys(self, keys):
        self.show_hotkeys(keys)
        for n, k in keys.items():
            self.settings.setValue(f"hotkey/{n}", k)
        self.js("setKeys", KEY)

    def set_hotkey(self, name, combo):
        if name not in HOTKEYS or not hotkeys.valid(combo) or combo == HOTKEYS[name]:
            return
        other = next((n for n, k in HOTKEYS.items() if k == combo), None)
        self.use_hotkeys(hotkeys.rebind(HOTKEYS, name, combo))
        if other:
            self.js("toast", msg("msg.keySwapped", new=KEY[name], other=KEY[other], action=tr(f"key.{other}")))
        elif hotkeys.game_key(combo):
            self.js("toast", msg("msg.keyInGame", new=KEY[name]))

    def record_key(self, on):
        # off a little later: the press that set the new key also reaches on_hotkey
        QTimer.singleShot(0 if on else 300, lambda: setattr(self, "recording", on))

    def keys_on(self) -> bool:
        """When to listen to the keyboard: only with hotkeys switched on and this app or the game in front, so never while
        you type anywhere else. Not during setup either: hotkeys shouldn't change things behind it."""
        return self.opts["hotkeys"] and not self.setup_open and (
            QGuiApplication.applicationState() == Qt.ApplicationActive or bool(self.title) and is_foreground(self.title))

    def keys_reach_game(self) -> bool:
        """Genshin runs as administrator, and then Windows hides key presses in it from an app that doesn't (see is_admin)."""
        return self.opts["hotkeys"] and self.hotkeys_ok and self.admin

    def on_hotkey(self, name):
        if self.recording or not self.keys_on():
            return
        if name in CLAIM_KEYS:
            i = CLAIM_KEYS.index(name)
            if i < len(self.closest):
                self.claim_from_panel(self.closest[i]["id"])
        elif name == "skip":
            if self.closest:
                self.set_skipped([self.closest[0]["id"]], True)
            else:
                self.skip_stop()
        elif name in ("explore", "overlay"):
            if name in MODES[self.opts["mode"]]:
                self.set_option(name, "false" if self.shows(name) else "true")
            else:
                self.js("toast", msg("msg.modeOff"))
        elif name == "undo":
            self.undo_claim()
        elif name == "follow":
            self.js("recenter")

    def closeEvent(self, e):
        self.settings.setValue("geometry", self.saveGeometry())
        self.keep_copy()
        self.stop()
        self.phone.stop()
        if self.placer:
            self.placer.close()
        self.badge.close()
        self.overlay.close()
        self.popout.close()
        super().closeEvent(e)


def selftest(w, app):
    """--selftest, which the build runs on the packed app: exit code 0 once the page is up and drawn, 1 when it stayed
    blank, 2 when it never loaded. A library the build left out shows here, not on somebody's PC."""
    def check():
        n = colours(w.view)
        log.info("self-test: %d colours on the page", n)
        app.exit(n < 4)

    ready = w.on_page_ready
    w.on_page_ready = lambda: (ready(), QTimer.singleShot(3000, check))
    QTimer.singleShot(60000, lambda: app.exit(2))


class QtWords(QTranslator):
    """Qt's own word on a dialog of ours (New profile): the build leaves Qt's translations out."""
    def translate(self, context, text, *_):
        return tr("update.cancel") if text == "Cancel" else ""


def main():
    global DATA
    QCoreApplication.setApplicationName(FOLDER)
    settings = QSettings(*SETTINGS)
    if BETA:
        start_beta(settings, QSettings("ultimap", "ultimap"))
    draw_in_software(settings)
    if start_as_admin(settings):
        return
    app = QApplication(sys.argv)
    words = QtWords()
    app.installTranslator(words)
    app.setWindowIcon(QIcon(str(HERE / "web" / "icon.ico")))
    if sys.platform == "win32" and not getattr(sys, "frozen", False):  # from source the taskbar would show Python's icon
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Bu9abi-dev.UltimateMap")
    logfile = applog.setup(Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)) / "logs")
    log.info("start %s", applog.system_info())
    sys.excepthook = lambda *exc: log.critical("uncaught exception", exc_info=exc)
    log.debug("log file %s", logfile)
    if getattr(sys, "frozen", False):  # installed: Program Files is read-only, keep the map in AppData
        DATA = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)) / "data"
        later = threading.Timer(20, clean_up)  # by then the version before an update has closed
        later.daemon = True
        later.start()
    DATA.mkdir(parents=True, exist_ok=True)
    w = MainWindow()
    w.show()
    if "--selftest" in sys.argv:
        selftest(w, app)
    code = app.exec()
    # A download or the map index may still be running in a worker thread, and Qt aborts the process when a
    # running QThread is destroyed. Claims are saved on every change, so save settings and logs, then leave.
    w.settings.sync()
    logging.shutdown()
    os._exit(code)


if __name__ == "__main__":
    main()
