"""Desktop app: capture the game, track the minimap, follow you on the map, quick-claim nearby chests."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2
from PySide6.QtCore import QObject, QSettings, Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QImage, QPixmap
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMainWindow,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)

from .capture import GAME_TITLES, FileSource, WindowSource, list_windows
from .markers import MarkerDB
from .tracker import MinimapTracker, crop_minimap

HERE = Path(__file__).resolve().parent
DATA = (Path(sys.executable).parent if getattr(sys, "frozen", False) else HERE.parent) / "data"
HOTKEYS = {"claim": "<f8>", "explore": "<f7>", "follow": "<f6>"}


class TrackWorker(QThread):
    fix = Signal(float, float, int, bool)  # x, y, inliers, is_global
    lost = Signal()
    preview = Signal(QImage)

    def __init__(self, source, tracker: MinimapTracker):
        super().__init__()
        self.source, self.tracker, self.running = source, tracker, True

    def run(self):
        while self.running and not self.source.closed:
            t0 = time.perf_counter()
            frame = self.source.read()
            if frame is not None:
                mm = crop_minimap(frame)
                f = self.tracker.locate(mm)
                if f:
                    self.fix.emit(f.x, f.y, f.inliers, f.is_global)
                else:
                    self.lost.emit()
                rgb = cv2.cvtColor(mm, cv2.COLOR_BGR2RGB)
                self.preview.emit(QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888).copy())
            time.sleep(max(0.0, 0.1 - (time.perf_counter() - t0)))  # ~10 Hz is plenty for walking speed
        self.source.stop()


class Bridge(QObject):
    """Called from the map page (JS) through QWebChannel."""
    claimToggled = Signal(str)
    pageReady = Signal()

    @Slot(str)
    def toggleClaim(self, marker_id):
        self.claimToggled.emit(marker_id)

    @Slot()
    def ready(self):
        self.pageReady.emit()


class ClaimPopup(QWidget):
    """Small always-on-top toast over the game. Never takes focus, so the game keeps your input."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.label = QLabel(self)
        self.label.setStyleSheet("background: rgba(30,28,53,235); color: #E2E8F0; border: 2px solid #7C3AED;"
                                 "border-radius: 10px; padding: 12px 18px; font: 600 16px 'Segoe UI';")
        QVBoxLayout(self).addWidget(self.label)
        self.layout().setContentsMargins(0, 0, 0, 0)

    def show_text(self, text: str):
        self.label.setText(text)
        self.adjustSize()
        g = QGuiApplication.primaryScreen().geometry()
        self.move(g.center().x() - self.width() // 2, int(g.height() * 0.72))
        self.show()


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
        self.resize(1400, 860)
        self.settings = QSettings("ultimap", "ultimap")
        self.worker: TrackWorker | None = None
        self.tracker: MinimapTracker | None = None
        self.pos: tuple[float, float] | None = None
        self.nearby: dict | None = None
        self.db = MarkerDB(str(DATA / "markers.json"), str(DATA / "claimed.json"))
        self.popup = ClaimPopup()

        # --- sidebar ---
        side = QVBoxLayout()
        side.addWidget(QLabel("<b>Game window</b>"))
        self.win_box = QComboBox()
        self.win_box.setAccessibleName("Game window")
        side.addWidget(self.win_box)
        row = QHBoxLayout()
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_windows)
        test = QPushButton("Test with file…")
        test.setToolTip("Use a screenshot or recording of the game instead of the live window")
        test.clicked.connect(self.pick_file)
        row.addWidget(refresh)
        row.addWidget(test)
        side.addLayout(row)
        self.start_btn = QPushButton("Start tracking")
        self.start_btn.setMinimumHeight(40)
        self.start_btn.clicked.connect(self.toggle_tracking)
        side.addWidget(self.start_btn)
        side.addWidget(QLabel("<b>Minimap the app sees</b>"))
        self.preview = QLabel("—")
        self.preview.setFixedSize(220, 220)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background:#1E1C35; border-radius:8px;")
        side.addWidget(self.preview)
        self.status = QLabel("Not tracking")
        self.status.setWordWrap(True)
        side.addWidget(self.status)
        self.explore = QCheckBox(f"Exploration mode ({HOTKEYS['explore'].strip('<>').upper()})")
        self.explore.setChecked(self.settings.value("explore", True, bool))
        self.explore.toggled.connect(lambda _: self.update_nearby())
        side.addWidget(self.explore)
        r = QHBoxLayout()
        r.addWidget(QLabel("Popup radius (map px)"))
        self.radius = QSpinBox()
        self.radius.setRange(5, 500)
        self.radius.setValue(int(self.settings.value("radius", 40)))
        self.radius.setAccessibleName("Popup radius in map pixels")
        r.addWidget(self.radius)
        side.addLayout(r)
        self.hk_label = QLabel()
        self.hk_label.setWordWrap(True)
        side.addWidget(self.hk_label)
        side.addStretch()
        sidebar = QWidget()
        sidebar.setLayout(side)
        sidebar.setFixedWidth(260)

        # --- map ---
        self.view = QWebEngineView()
        self.view.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
        self.bridge = Bridge()
        self.bridge.pageReady.connect(self.on_page_ready)
        self.bridge.claimToggled.connect(lambda i: self.set_claimed(i, i not in self.db.claimed))
        ch = QWebChannel(self.view.page())
        ch.registerObject("bridge", self.bridge)
        self.view.page().setWebChannel(ch)
        self.view.load(QUrl.fromLocalFile(str(HERE / "web" / "index.html")))

        body = QWidget()
        lay = QHBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(sidebar)
        lay.addWidget(self.view, 1)
        self.setCentralWidget(body)
        self.setStyleSheet("QMainWindow, QWidget { background:#0F0F23; color:#E2E8F0; font: 14px 'Segoe UI'; }"
                           "QPushButton { background:#7C3AED; border:0; border-radius:6px; padding:8px; min-height:24px; }"
                           "QPushButton:hover { background:#6D28D9; } QPushButton:focus { outline: 2px solid #fff; }"
                           "QComboBox, QSpinBox { background:#1E1C35; border:1px solid #4C1D95; border-radius:6px; padding:6px; }")

        self.hotkeys = HotkeyRelay()
        self.hotkeys.pressed.connect(self.on_hotkey)
        ok = self.hotkeys.start()
        self.hk_label.setText(
            f"Hotkeys: {HOTKEYS['claim'].strip('<>').upper()} claim nearby · {HOTKEYS['follow'].strip('<>').upper()} re-centre"
            if ok else "Global hotkeys unavailable (install pynput).")
        self.refresh_windows()

    # ---------- setup ----------
    def js(self, code: str):
        self.view.page().runJavaScript(code)

    def on_page_ready(self):
        meta = json.loads((DATA / "tiles" / "meta.json").read_text())
        meta["tileUrl"] = QUrl.fromLocalFile(str(DATA / "tiles")).toString() + "/{z}/{x}_{y}.jpg"
        self.js(f"init({json.dumps(meta)}); setMarkers({json.dumps(self.db.markers)}, {json.dumps(sorted(self.db.claimed))});")

    def refresh_windows(self):
        self.win_box.clear()
        titles = list_windows()
        self.win_box.addItems(titles)
        for i, t in enumerate(titles):
            if t in GAME_TITLES:
                self.win_box.setCurrentIndex(i)

    def get_tracker(self) -> MinimapTracker:
        if self.tracker is None:
            self.status.setText("Indexing map (first run can take a minute)…")
            QApplication.processEvents()
            self.tracker = MinimapTracker(cv2.imread(str(DATA / "map.png")), str(DATA / "map_features.npz"))
        return self.tracker

    # ---------- tracking ----------
    def pick_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Game screenshot or recording", "", "Media (*.png *.jpg *.mp4 *.mkv *.avi)")
        if path:
            self.start(FileSource(path))

    def toggle_tracking(self):
        if self.worker:
            self.stop()
            return
        title = self.win_box.currentText()
        if not title:
            self.status.setText("Pick the game window first (Genshin must be running, borderless fullscreen).")
            return
        try:
            self.start(WindowSource(title))
        except Exception as e:  # capture can fail if the window closed or WGC is unsupported
            self.status.setText(f"Could not capture '{title}': {e}")

    def start(self, source):
        self.stop()
        tracker = self.get_tracker()
        tracker.reset()
        self.worker = TrackWorker(source, tracker)
        self.worker.fix.connect(self.on_fix)
        self.worker.lost.connect(lambda: self.status.setText("Searching… (open world only, minimap set to Lock Direction)"))
        self.worker.preview.connect(lambda img: self.preview.setPixmap(QPixmap.fromImage(img).scaled(220, 220, Qt.KeepAspectRatio)))
        self.worker.start()
        self.start_btn.setText("Stop tracking")
        self.status.setText("Searching…")

    def stop(self):
        if self.worker:
            self.worker.running = False
            self.worker.wait(2000)
            self.worker = None
        self.start_btn.setText("Start tracking")
        self.popup.hide()

    def on_fix(self, x, y, inliers, is_global):
        self.pos = (x, y)
        self.status.setText(f"Tracking  x={x:.0f}  y={y:.0f}  ({inliers} matches{', relocated' if is_global else ''})")
        self.js(f"setPlayer({x}, {y})")
        self.update_nearby()

    def update_nearby(self):
        self.nearby = self.db.nearest_unclaimed(*self.pos, self.radius.value()) if self.explore.isChecked() and self.pos else None
        if self.nearby:
            self.popup.show_text(f"{self.nearby['type']} nearby — press {HOTKEYS['claim'].strip('<>').upper()} to claim")
        else:
            self.popup.hide()

    # ---------- claims / hotkeys ----------
    def set_claimed(self, marker_id, claimed):
        self.db.set_claimed(marker_id, claimed)
        self.js(f"setClaimed({json.dumps(marker_id)}, {'true' if claimed else 'false'})")

    def on_hotkey(self, name):
        if name == "claim" and self.nearby:
            self.set_claimed(self.nearby["id"], True)
            self.popup.show_text(f"✓ {self.nearby['type']} claimed")
            QTimer.singleShot(900, self.update_nearby)
        elif name == "explore":
            self.explore.toggle()
        elif name == "follow":
            self.js("recenter()")

    def closeEvent(self, e):
        self.settings.setValue("explore", self.explore.isChecked())
        self.settings.setValue("radius", self.radius.value())
        self.stop()
        self.popup.close()
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    if not (DATA / "tiles" / "meta.json").exists():
        sys.exit(f"No map data in {DATA}. Run: python tools/make_demo.py  (or add map.png + markers.json, then tools/make_tiles.py)")
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
