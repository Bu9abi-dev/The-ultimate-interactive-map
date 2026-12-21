"""Desktop app: capture the game, track the minimap, follow you on the map, quick-claim nearby chests.

The whole UI is the web page in ultimap/web/index.html; this file wires it to capture, tracking and claims.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path

import cv2
from PySide6.QtCore import QObject, QPointF, QRectF, QSettings, QStandardPaths, Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QLabel, QMainWindow, QVBoxLayout, QWidget

from . import importer

from .capture import GAME_TITLES, FileSource, ScreenSource, WindowSource, find_window, is_foreground, list_windows, window_rect
from .markers import MarkerDB, category
from .tracker import MINIMAP_RECT_1080P, MinimapTracker, crop_minimap, heading

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"  # dev checkout; the installed app points this at AppData in main()
HOTKEYS = {"claim": "<f8>", "explore": "<f7>", "follow": "<f6>", "undo": "<f9>", "overlay": "<f10>"}
CATS = ("chests", "oculi", "other")
KEY = {n: k.strip("<>").upper() for n, k in HOTKEYS.items()}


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
    return str(Path(od) / "UltimateMap") if od else ""


def map_ready() -> bool:
    return (DATA / "markers.json").exists() and (DATA / "tiles" / "meta.json").exists()


class ImportWorker(QThread):
    """First launch (or 'Update map'): download map art + pins from HoYoLAB, with progress."""
    progress = Signal(str, float)
    failed = Signal(str)

    def run(self):
        from .importer import run_import
        try:
            run_import(str(DATA), progress=lambda s, f: self.progress.emit(s, f))
        except Exception as e:  # network down, API changed...: show it, keep the app usable for a retry
            self.failed.emit(str(e))


class IndexWorker(QThread):
    """Builds/loads the map feature index off the UI thread and reports progress."""
    progress = Signal(str, float)
    done = Signal(object)

    def run(self):
        self.progress.emit("Loading map image", 0.02)
        img = cv2.imread(str(DATA / "map.png"))
        t = MinimapTracker(img, str(DATA / "map_features.npz"), progress=lambda s, f: self.progress.emit(s, f))
        self.done.emit(t)


class IconWorker(QThread):
    """Fetches pin icons an earlier import missed, so pins stop showing letters, and underground layers
    (floor tags, overlay images) an older import never had. Silent on failure."""
    done = Signal(int)

    def run(self):
        n = 0
        try:
            n += importer.ensure_icons(str(DATA))
        except Exception as e:  # offline, host refused...: letters stay, try again next launch
            print("icon refresh failed:", e)
        try:
            n += importer.ensure_floors(str(DATA))
        except Exception as e:
            print("underground layers refresh failed:", e)
        self.done.emit(n)


class PointInfo(QObject):
    """Where-exactly hint + photo per HoYoLAB pin, fetched once off the UI thread and cached in DATA/photos."""
    ready = Signal(str, dict)  # marker id, {"content": str, "img": local path or ""}

    def __init__(self):
        super().__init__()
        self.cache: dict[str, dict] = {}
        self.busy: set[str] = set()

    def want(self, marker_id: str):
        if marker_id in self.cache:
            self.ready.emit(marker_id, self.cache[marker_id])
        elif marker_id.startswith("hoyolab-") and marker_id not in self.busy:
            self.busy.add(marker_id)
            threading.Thread(target=self._fetch, args=(marker_id,), daemon=True).start()

    def _fetch(self, marker_id):
        pid = marker_id.removeprefix("hoyolab-")
        d = DATA / "photos"
        try:
            d.mkdir(parents=True, exist_ok=True)
            meta = d / f"{pid}.json"
            if meta.exists():
                info = json.loads(meta.read_text(encoding="utf-8"))
            else:
                info = importer.point_info(int(pid))
                meta.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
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
                        print(f"photo {pid} skipped: {e}")
                img = str(path) if path.exists() else ""
            out = {"content": info.get("content") or "", "img": img}
            self.cache[marker_id] = out
            self.ready.emit(marker_id, out)
        except Exception as e:  # nice-to-have: never break tracking over it
            print(f"point info {pid} failed: {e}")
        finally:
            self.busy.discard(marker_id)


class TrackWorker(QThread):
    fix = Signal(float, float, float, int, bool, float)  # x, y, scale, inliers, is_global, heading (-1 = unknown)
    lost = Signal()
    preview = Signal(str)  # minimap crop as a JPEG data URL

    def __init__(self, source, tracker: MinimapTracker):
        super().__init__()
        self.source, self.tracker, self.running = source, tracker, True

    def run(self):
        n = 0
        while self.running and not self.source.closed:
            t0 = time.perf_counter()
            frame = self.source.read()
            if frame is not None:
                mm = crop_minimap(frame)
                f = self.tracker.locate(mm)
                if f:
                    hd = heading(mm)
                    self.fix.emit(f.x, f.y, f.scale, f.inliers, f.is_global, -1.0 if hd is None else hd)
                else:
                    self.lost.emit()
                n += 1
                if n % 3 == 1:  # preview at ~3 Hz is enough to see what the app sees
                    jpg = cv2.imencode(".jpg", mm, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
                    self.preview.emit("data:image/jpeg;base64," + base64.b64encode(jpg).decode())
            time.sleep(max(0.0, 0.1 - (time.perf_counter() - t0)))  # ~10 Hz is plenty for walking speed
        self.source.stop()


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
    def stop(self): self.w.stop()

    @Slot(str, str)
    def setOption(self, key, value): self.w.set_option(key, value)

    @Slot()
    def undo(self): self.w.undo_claim()

    @Slot()
    def updateMap(self): self.w.start_import()

    @Slot()
    def exportClaims(self): self.w.export_claims()

    @Slot()
    def importClaims(self): self.w.import_claims()

    @Slot(str)
    def setProfile(self, name): self.w.switch_profile(name)

    @Slot()
    def newProfile(self): self.w.new_profile()

    @Slot()
    def chooseBackup(self): self.w.choose_backup()

    @Slot(str)
    def pointInfo(self, marker_id): self.w.info.want(marker_id)


# Where the badge sits over the game, in 1920x1080 coords of its centre. Anchor says which edge
# the x is measured from, so the spot stays put on ultrawide screens.
BADGE_SPOTS = {
    "Right of minimap": ("left", 318, 124),
    "Below minimap": ("left", 168, 290),
    "Top centre": ("center", 960, 70),
    "Above health bar": ("center", 960, 940),
    "Right side": ("right", 1840, 640),
}


class ClaimBadge(QWidget):
    """Small round icon over the game when a claimable marker is near, plus its photo and hint once
    fetched. Never takes focus or clicks."""
    SIZE = 64
    PHOTO = (240, 135)
    BOX = "background: rgba(15,15,35,200); color: #E2E8F0; border-radius: 6px;"

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.icon = QLabel()
        self.icon.setFixedSize(self.SIZE, self.SIZE)
        self.icon.setAlignment(Qt.AlignCenter)
        self.key = QLabel(KEY["claim"])  # plus "▼ B1" when the marker is underground
        self.key.setAlignment(Qt.AlignCenter)
        self.key.setStyleSheet(self.BOX + "font: 600 12px 'Segoe UI'; padding: 1px 6px;")
        self.photo = QLabel()
        self.photo.setFixedSize(*self.PHOTO)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(self.BOX + "font: 12px 'Segoe UI'; padding: 4px 8px;")
        for w in (self.icon, self.key, self.photo, self.hint):
            lay.addWidget(w, 0, Qt.AlignHCenter)
        self.photo.hide()
        self.hint.hide()
        self._icons: dict[str, QPixmap] = {}
        self.marker_id = None
        self._at = (None, None)  # spot, game rect of the last show, to re-place after the photo arrives

    def set_info(self, info: dict):
        pm = QPixmap(info["img"]) if info.get("img") else QPixmap()
        if not pm.isNull():  # crop to fill, then round the corners
            w, h = self.PHOTO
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
        w = min(self.PHOTO[0], self.hint.sizeHint().width())
        self.hint.setFixedSize(w, self.hint.heightForWidth(w))
        self.hint.setVisible(bool(info.get("content")))
        self.adjustSize()
        self.move(*self._pos(*self._at))

    def _style(self, border: str):
        self.icon.setStyleSheet(f"background: rgba(15,15,35,190); border: 3px solid {border};"
                                f"border-radius: {self.SIZE // 2}px;")

    def show_marker(self, marker: dict, spot: str, game_rect, claimed=False) -> bool:
        """Returns True when this is a different marker than the one shown before."""
        new = marker.get("id") != self.marker_id
        if new:
            self.marker_id = marker.get("id")
            self.photo.hide()
            self.hint.hide()
        self._at = (spot, game_rect)
        path = marker.get("icon")
        if path not in self._icons:
            pm = QPixmap(str(DATA / path)) if path else QPixmap()
            self._icons[path] = pm.scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation) if not pm.isNull() else pm
        pm = self._icons[path]
        if pm.isNull():
            self.icon.setText(marker["type"][:1])  # no icon downloaded: first letter of the type
        else:
            self.icon.setPixmap(pm)
        self._style("#22C55E" if claimed else "#F59E0B")
        self.key.setText(("✓" if claimed else KEY["claim"]) + (f"  ▼ {marker.get('floorShort') or 'Underground'}"
                                                              if marker.get("floorId") else ""))
        self.adjustSize()
        self.move(*self._pos(spot, game_rect))
        self.show()
        return new

    def _pos(self, spot, game_rect):
        screen = QGuiApplication.primaryScreen()
        dpr = screen.devicePixelRatio()
        if game_rect:  # physical px from Windows -> Qt logical px
            gx, gy, gw, gh = (v / dpr for v in game_rect)
        else:
            g = screen.geometry()
            gx, gy, gw, gh = g.x(), g.y(), g.width(), g.height()
        anchor, x, y = BADGE_SPOTS.get(spot, next(iter(BADGE_SPOTS.values())))
        s = gh / 1080
        cx = {"left": x * s, "center": gw / 2 + (x - 960) * s, "right": gw - (1920 - x) * s}[anchor]
        # keep the whole badge (photo and hint included) on the game screen
        left = min(max(gx + cx - self.width() / 2, gx), gx + gw - self.width())
        top = min(max(gy + y * s - self.SIZE / 2, gy), gy + gh - self.height())
        return int(left), int(top)


CAT_COLORS = {"chests": QColor("#F2C46D"), "oculi": QColor("#4FD1C5"), "other": QColor("#A78BFA")}


def icon_pixmap(cache: dict, path: str | None, size: int) -> QPixmap:
    key = (path, size)
    if key not in cache:
        pm = QPixmap(str(DATA / path)) if path else QPixmap()
        cache[key] = pm.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation) if not pm.isNull() else pm
    return cache[key]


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
        self._icons = {}

    def update_view(self, items, scale, near_id, game_rect):
        screen = QGuiApplication.primaryScreen()
        self.dpr = screen.devicePixelRatio()
        if game_rect:
            gx, gy, gw, gh = game_rect
        else:  # testing from a file: pretend the game fills the primary screen
            g = screen.geometry()
            gx, gy, gw, gh = 0, 0, g.width() * self.dpr, g.height() * self.dpr
        s = gh / 1080
        x, y, w, h = MINIMAP_RECT_1080P
        self.setGeometry(*(int(v / self.dpr) for v in (gx + x * s, gy + y * s, w * s, h * s)))
        self.items, self.scale, self.near_id = items, scale, near_id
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
        ico = max(14, int(size * 0.09))
        arrows = 0
        for m, dx, dy in self.items:  # nearest first
            # map px -> minimap physical px -> our logical px
            px, py = dx / self.scale / self.dpr, dy / self.scale / self.dpr
            dist = (px * px + py * py) ** 0.5
            col = CAT_COLORS[category(m["type"])]
            if dist <= r - ico / 2:
                p.save()
                p.setClipPath(clip)
                pt = c + QPointF(px, py)
                ring = ico / 2 + (4 if m["id"] == self.near_id else 2)
                p.setPen(QPen(QColor("#F2C46D") if m["id"] == self.near_id else col, 2))
                p.setBrush(QColor(7, 8, 12, 150))
                p.drawEllipse(pt, ring, ring)
                pm = icon_pixmap(self._icons, m.get("icon"), ico)
                if not pm.isNull():
                    p.drawPixmap(int(pt.x() - pm.width() / 2), int(pt.y() - pm.height() / 2), pm)
                if m.get("floorId"):  # underground: small gold ▼ at the lower right, "go down to reach it"
                    t, k = pt + QPointF(ring * 0.75, ring * 0.75), max(4.0, ico * 0.28)
                    p.setPen(QPen(QColor(7, 8, 12, 230), 1.5))
                    p.setBrush(QColor("#F2C46D"))
                    p.drawPolygon(QPolygonF([t + QPointF(-k, -k * 0.6), t + QPointF(k, -k * 0.6), t + QPointF(0, k * 0.8)]))
                p.restore()
            elif arrows < 3 and dist > 0:  # off the minimap: small arrow on the rim pointing at it
                arrows += 1
                ux, uy = px / dist, py / dist
                tip = c + QPointF(ux * (r - 2), uy * (r - 2))
                back = c + QPointF(ux * (r - 13), uy * (r - 13))
                side = QPointF(-uy * 6, ux * 6)
                p.setPen(QPen(QColor(7, 8, 12, 200), 1.5))
                p.setBrush(col)
                p.drawPolygon(QPolygonF([tip, back + side, back - side]))
        p.end()


class HotkeyRelay(QObject):
    pressed = Signal(str)

    def start(self):
        try:
            from pynput import keyboard
        except ImportError:
            return False
        self._h = keyboard.GlobalHotKeys({k: (lambda n=n: self.pressed.emit(n)) for n, k in HOTKEYS.items()})
        self._h.daemon = True
        self._h.start()
        return True


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Ultimate Interactive Map")
        self.resize(1440, 900)
        self.settings = QSettings("ultimap", "ultimap")
        flag = lambda k, d="true": self.settings.value(k, d) == "true"
        self.opts = {"explore": flag("explore"), "overlay": flag("overlay"), "hideClaimed": flag("hideClaimed", "false"),
                     "gamePhoto": flag("gamePhoto", "false"),  # photo under the in-game badge (off: map panel only)
                     "floors": flag("floors", "false"),  # every underground layer in view, zoomed in
                     "radius": int(self.settings.value("radius", 40)),
                     "spot": self.settings.value("spot", next(iter(BADGE_SPOTS))),
                     **{c: flag(c) for c in CATS}}
        self.scale = 0.83
        self.undo_stack: list[str] = []
        self.worker: TrackWorker | None = None
        self.tracker: MinimapTracker | None = None
        self.pending_source = None
        self.title: str | None = None
        self.pos: tuple[float, float] | None = None
        self.nearby: list[tuple[dict, float]] = []
        self.profiles: list[str] = list(self.settings.value("profiles", ["Main"], type=list)) or ["Main"]
        self.profile: str = self.settings.value("profile", "Main")
        if self.profile not in self.profiles:
            self.profile = self.profiles[0]
        self.backup_dir: str = self.settings.value("backupDir", "")
        self.card_id: str | None = None  # nearest marker shown on the panel's photo card
        self.db: MarkerDB | None = None  # loaded once the map data is on disk
        self.badge = ClaimBadge()
        self.overlay = MinimapOverlay()
        self.info = PointInfo()
        self.info.ready.connect(self.on_point_info)

        self.view = QWebEngineView()
        self.view.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
        self.view.page().setBackgroundColor(Qt.black)
        self.bridge = Bridge(self)
        ch = QWebChannel(self.view.page())
        ch.registerObject("bridge", self.bridge)
        self.view.page().setWebChannel(ch)
        self.view.load(QUrl.fromLocalFile(str(HERE / "web" / "index.html")))
        self.setCentralWidget(self.view)

        self.hotkeys = HotkeyRelay()
        self.hotkeys.pressed.connect(self.on_hotkey)
        self.hotkeys_ok = self.hotkeys.start()

    def js(self, fn: str, *args):
        self.view.page().runJavaScript(f"{fn}({', '.join(json.dumps(a) for a in args)})")

    # ---------- page setup ----------
    def on_page_ready(self):
        self.js("setKeys", KEY)
        if map_ready():
            self.load_map()
        else:
            self.start_import()

    def start_import(self):
        self.stop()
        self.import_worker = ImportWorker()
        self.import_worker.progress.connect(lambda s, f: self.js("setProgress", s, f * 0.999))  # 100% = fully ready
        self.import_worker.failed.connect(lambda msg: self.js("importFailed", msg))
        self.import_worker.finished.connect(lambda: map_ready() and self.reload_page())
        self.import_worker.start()

    def reload_page(self):
        self.tracker = None  # map changed: re-index
        self.view.reload()  # page calls ready() again, which loads the new map

    def open_db(self):
        backup = str(Path(self.backup_dir) / profile_file(self.profile)) if self.backup_dir else None
        self.db = MarkerDB(str(DATA / "markers.json"), str(claims_dir() / profile_file(self.profile)), backup)
        self.undo_stack.clear()
        if self.db.restored:
            self.js("toast", f"Recovered {self.db.restored} claims from your backup folder")

    def send_profiles(self):
        self.js("setProfiles", {"list": self.profiles, "current": self.profile, "backup": self.backup_dir})

    def switch_profile(self, name):
        if name not in self.profiles or name == self.profile:
            return
        self.profile = name
        self.settings.setValue("profile", name)
        self.open_db()
        self.js("setMarkers", self.db.markers, sorted(self.db.claimed))
        self.send_profiles()
        self.update_nearby()

    def new_profile(self):
        name, ok = QInputDialog.getText(self, "New profile", "Profile name (e.g. your nickname or Genshin UID):")
        name = name.strip()[:40]
        if ok and name and name not in self.profiles:
            self.profiles.append(name)
            self.settings.setValue("profiles", self.profiles)
            self.switch_profile(name)

    def choose_backup(self):
        start = self.backup_dir or onedrive_dir()
        if start:
            Path(start).mkdir(parents=True, exist_ok=True)
        path = QFileDialog.getExistingDirectory(self, "Backup folder (a OneDrive folder is best)", start)
        if not path or not self.db:
            return
        self.backup_dir = path
        self.settings.setValue("backupDir", path)
        self.open_db()  # merges anything already in that folder
        self.db.save()  # and writes this profile's claims there now
        self.js("setMarkers", self.db.markers, sorted(self.db.claimed))
        self.send_profiles()
        self.js("toast", "Claims are now backed up to that folder on every change")

    def load_map(self):
        self.open_db()
        meta = json.loads((DATA / "tiles" / "meta.json").read_text())
        meta["tileUrl"] = QUrl.fromLocalFile(str(DATA / "tiles")).toString() + "/{z}/{x}_{y}.jpg"
        meta["dataUrl"] = QUrl.fromLocalFile(str(DATA)).toString() + "/"
        meta["keys"] = KEY
        meta["spots"] = list(BADGE_SPOTS)
        meta["opts"] = self.opts
        meta["hotkeysOk"] = self.hotkeys_ok
        self.js("init", meta)
        self.js("setMarkers", self.db.markers, sorted(self.db.claimed))
        self.send_floors()
        self.send_profiles()
        self.send_windows()
        self.start_index()
        self.icon_worker = IconWorker()
        self.icon_worker.done.connect(self.on_icons)
        self.icon_worker.start()

    def on_icons(self, fetched):
        if fetched and self.db:
            self.badge._icons.clear()
            self.overlay._icons.clear()
            self.reload_floor_tags()
            self.js("setMarkers", self.db.markers, sorted(self.db.claimed))
            self.send_floors()

    def reload_floor_tags(self):
        """ensure_floors may have tagged markers.json on disk: copy the tags onto the loaded markers."""
        try:
            disk = {m["id"]: m for m in json.loads((DATA / "markers.json").read_text(encoding="utf-8"))}
        except (OSError, ValueError):
            return
        for m in self.db.markers:
            d = disk.get(m["id"])
            if d and d.get("floorId"):
                m.update(floor=d["floor"], floorId=d["floorId"], floorShort=d.get("floorShort", ""))
                if "note" not in d:
                    m.pop("note", None)

    def send_floors(self):
        """Underground layers for the map: boxes in map px, and whether the overlay image is on disk."""
        try:
            floors = json.loads((DATA / "floors.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            floors = []
        self.js("setFloors", [{k: f.get(k) for k in ("id", "name", "short", "x0", "y0", "x1", "y1", "img")}
                              | {"has": (DATA / f["img"]).exists()} for f in floors if f.get("x0") is not None])

    def on_point_info(self, marker_id, info):
        if self.badge.marker_id == marker_id and self.opts["gamePhoto"]:  # still the marker it was fetched for
            self.badge.set_info(info)
        img = info["img"] and QUrl.fromLocalFile(info["img"]).toString()
        self.js("setPointInfo", marker_id, {"content": info["content"], "img": img})

    def send_windows(self):
        titles = list_windows()
        self.js("setWindows", titles, next((t for t in titles if t in GAME_TITLES), None))

    def start_index(self):
        self.index_worker = IndexWorker()
        self.index_worker.progress.connect(lambda s, f: self.js("setProgress", s, f))
        self.index_worker.done.connect(self.on_indexed)
        self.index_worker.start()

    def on_indexed(self, tracker):
        self.tracker = tracker
        self.js("setProgress", "Ready", 1.0)
        if self.pending_source:
            src, self.pending_source = self.pending_source, None
            self.start(src)

    # ---------- tracking ----------
    def pick_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Game screenshot or recording", "", "Media (*.png *.jpg *.mp4 *.mkv *.avi)")
        if path:
            self.title = None
            self.start(FileSource(path))

    def start_window(self, title):
        if not find_window(title):
            self.js("setStatus", "error", f"Can't find “{title}”. Open the game, then press Start.")
            return
        try:
            src = WindowSource(title)
        except Exception as e:  # Windows can refuse Graphics Capture; copy the screen instead
            print("Graphics Capture failed, using screen copy:", e)
            src = ScreenSource(title)
            self.js("toast", "Using screen copy: keep the game visible while tracking (no alt-tab).")
        self.title = title
        self.start(src)

    def start(self, source):
        self.stop()
        if self.tracker is None:  # still indexing: start as soon as it's done
            self.pending_source = source
            self.js("setStatus", "searching", "Waiting for the map index…")
            return
        self.tracker.reset()
        self.worker = TrackWorker(source, self.tracker)
        self.worker.fix.connect(self.on_fix)
        self.worker.lost.connect(lambda: self.js("setStatus", "searching", "Looking for you on the map…"))
        self.worker.preview.connect(lambda url: self.js("setPreview", url))
        self.worker.start()
        self.js("setStatus", "searching", "Looking for you on the map…")

    def stop(self):
        if self.worker:
            self.worker.running = False
            self.worker.wait(2000)
            self.worker = None
        self.pending_source = None
        self.badge.hide()
        self.overlay.hide()
        self.js("setStatus", "idle", "Not tracking")

    def on_fix(self, x, y, scale, inliers, is_global, hd):
        self.pos, self.scale = (x, y), scale
        self.js("setPlayer", x, y, hd)
        self.js("setStatus", "tracking", f"{inliers} matches" + (" · relocated" if is_global else ""))
        self.update_nearby()

    def cats(self):
        return {c for c in CATS if self.opts[c]}

    def update_nearby(self):
        if not self.pos:
            return
        around = self.db.nearby_unclaimed(*self.pos, 700, n=60, cats=self.cats())
        self.nearby = around[:4]
        self.js("setNearby", [{"id": m["id"], "type": m["type"], "icon": m.get("icon"), "d": d,
                               "floor": m.get("floorShort") or "▼" if m.get("floorId") else ""} for m, d in self.nearby])
        first = self.nearby[0][0]["id"] if self.nearby else None
        if first != self.card_id:  # photo + hint of the nearest thing, for the map panel's card
            self.card_id = first
            if first:
                self.info.want(first)
        close = self.nearby[0][0] if self.nearby and self.nearby[0][1] <= self.opts["radius"] else None
        rect = self.title and window_rect(self.title)
        in_game = not self.title or is_foreground(self.title)  # don't float over your browser after alt-tab
        if close and self.opts["explore"] and in_game:
            if self.badge.show_marker(close, self.opts["spot"], rect) and self.opts["gamePhoto"]:
                self.info.want(close["id"])
        else:
            self.badge.hide()
        if self.opts["overlay"] and self.worker and in_game:
            items = [(m, m["x"] - self.pos[0], m["y"] - self.pos[1]) for m, _ in around]
            self.overlay.update_view(items, self.scale, close and close["id"], rect)
        else:
            self.overlay.hide()

    def set_option(self, key, value):
        self.opts[key] = int(value) if key == "radius" else value if key == "spot" else value == "true"
        self.settings.setValue(key, value)
        self.js("setOpts", self.opts)
        if key == "gamePhoto":
            self.badge.marker_id = None  # treat as a new marker: hides or re-fetches the photo
        if key == "spot":  # flash a sample badge so you can see where the new spot is
            self.badge.show_marker({"type": "Chest", "icon": "icons/17.png"}, value, self.title and window_rect(self.title))
            QTimer.singleShot(1500, lambda: self.update_nearby() if self.pos else self.badge.hide())
        else:
            self.update_nearby()

    # ---------- claims / hotkeys ----------
    def set_claimed(self, marker_id, claimed):
        self.db.set_claimed(marker_id, claimed)
        if claimed:
            self.undo_stack = (self.undo_stack + [marker_id])[-50:]
        self.js("setClaimed", marker_id, claimed)
        self.update_nearby()

    def undo_claim(self):
        if self.undo_stack:
            mid = self.undo_stack.pop()
            self.db.set_claimed(mid, False)
            self.js("setClaimed", mid, False)
            self.js("toast", "Claim undone")
            self.update_nearby()

    def export_claims(self):
        if not self.db:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Back up claims", f"ultimap-claims-{time.strftime('%Y%m%d')}.json", "JSON (*.json)")
        if path:
            shutil.copyfile(self.db.claimed_path, path)
            self.js("toast", f"Backed up {len(self.db.claimed)} claims")

    def import_claims(self):
        if not self.db:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Restore claims", "", "JSON (*.json)")
        if not path:
            return
        try:
            ids = json.loads(Path(path).read_text(encoding="utf-8"))
            assert isinstance(ids, list) and all(isinstance(i, str) for i in ids)
        except (OSError, ValueError, AssertionError):
            self.js("toast", "That file isn't a claims backup")
            return
        new = set(ids) - self.db.claimed  # merge: restoring never unclaims anything
        self.db.claimed |= new
        self.db.save()
        self.js("setMarkers", self.db.markers, sorted(self.db.claimed))
        self.js("toast", f"Restored {len(new)} claims")
        self.update_nearby()

    def on_hotkey(self, name):
        close = self.nearby[0][0] if self.nearby and self.nearby[0][1] <= self.opts["radius"] else None
        if name == "claim" and close and self.opts["explore"]:
            self.set_claimed(close["id"], True)
            self.badge.show_marker(close, self.opts["spot"], self.title and window_rect(self.title), claimed=True)
            QTimer.singleShot(800, self.update_nearby)
        elif name in ("explore", "overlay"):
            self.set_option(name, "false" if self.opts[name] else "true")
        elif name == "undo":
            self.undo_claim()
        elif name == "follow":
            self.js("recenter")

    def closeEvent(self, e):
        self.stop()
        self.badge.close()
        self.overlay.close()
        super().closeEvent(e)


def main():
    global DATA
    app = QApplication(sys.argv)
    app.setApplicationName("UltimateMap")
    if getattr(sys, "frozen", False):  # installed: Program Files is read-only, keep the map in AppData
        DATA = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)) / "data"
    DATA.mkdir(parents=True, exist_ok=True)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
