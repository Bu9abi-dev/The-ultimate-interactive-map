"""Desktop app: capture the game, track the minimap, follow you on the map, quick-claim nearby chests.

The whole UI is the web page in ultimap/web/index.html; this file wires it to capture, tracking and claims.
"""
from __future__ import annotations

import base64
import json
import shutil
import sys
import time
from pathlib import Path

import cv2
from PySide6.QtCore import QObject, QPointF, QRectF, QSettings, QStandardPaths, Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QMainWindow, QVBoxLayout, QWidget

from .capture import GAME_TITLES, FileSource, ScreenSource, WindowSource, find_window, is_foreground, list_windows, window_rect
from .markers import MarkerDB, category
from .tracker import MINIMAP_RECT_1080P, MinimapTracker, crop_minimap, heading

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"  # dev checkout; the installed app points this at AppData in main()
HOTKEYS = {"claim": "<f8>", "explore": "<f7>", "follow": "<f6>", "undo": "<f9>", "overlay": "<f10>"}
CATS = ("chests", "oculi", "other")
KEY = {n: k.strip("<>").upper() for n, k in HOTKEYS.items()}


def claims_path() -> Path:
    """Claims live in the user's AppData, so re-cloning the repo or re-importing the map keeps them."""
    d = Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
    d.mkdir(parents=True, exist_ok=True)
    old = DATA / "claimed.json"  # where the first prototype kept them
    if old.exists() and not (d / "claimed.json").exists():
        shutil.move(old, d / "claimed.json")
    return d / "claimed.json"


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
    """Small round icon over the game when a claimable marker is near. Never takes focus or clicks."""
    SIZE = 64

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
        self.key = QLabel(KEY["claim"])
        self.key.setAlignment(Qt.AlignCenter)
        self.key.setStyleSheet("background: rgba(15,15,35,200); color: #E2E8F0; border-radius: 6px;"
                               "font: 600 12px 'Segoe UI'; padding: 1px 6px;")
        lay.addWidget(self.icon, 0, Qt.AlignHCenter)
        lay.addWidget(self.key, 0, Qt.AlignHCenter)
        self._icons: dict[str, QPixmap] = {}

    def _style(self, border: str):
        self.icon.setStyleSheet(f"background: rgba(15,15,35,190); border: 3px solid {border};"
                                f"border-radius: {self.SIZE // 2}px;")

    def show_marker(self, marker: dict, spot: str, game_rect, claimed=False):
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
        self.key.setText("✓" if claimed else KEY["claim"])
        self.adjustSize()
        self.move(*self._pos(spot, game_rect))
        self.show()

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
        return int(gx + cx - self.width() / 2), int(gy + y * s - self.SIZE / 2)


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
        self.db: MarkerDB | None = None  # loaded once the map data is on disk
        self.badge = ClaimBadge()
        self.overlay = MinimapOverlay()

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

    def load_map(self):
        self.db = MarkerDB(str(DATA / "markers.json"), str(claims_path()))
        meta = json.loads((DATA / "tiles" / "meta.json").read_text())
        meta["tileUrl"] = QUrl.fromLocalFile(str(DATA / "tiles")).toString() + "/{z}/{x}_{y}.jpg"
        meta["dataUrl"] = QUrl.fromLocalFile(str(DATA)).toString() + "/"
        meta["keys"] = KEY
        meta["spots"] = list(BADGE_SPOTS)
        meta["opts"] = self.opts
        meta["hotkeysOk"] = self.hotkeys_ok
        self.js("init", meta)
        self.js("setMarkers", self.db.markers, sorted(self.db.claimed))
        self.send_windows()
        self.start_index()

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
        self.js("setNearby", [{"id": m["id"], "type": m["type"], "icon": m.get("icon"), "d": d} for m, d in self.nearby])
        close = self.nearby[0][0] if self.nearby and self.nearby[0][1] <= self.opts["radius"] else None
        rect = self.title and window_rect(self.title)
        in_game = not self.title or is_foreground(self.title)  # don't float over your browser after alt-tab
        if close and self.opts["explore"] and in_game:
            self.badge.show_marker(close, self.opts["spot"], rect)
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
