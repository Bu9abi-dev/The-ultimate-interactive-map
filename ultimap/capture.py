"""Frame sources: a live game window (Windows Graphics Capture) or an image/video file for testing."""
from __future__ import annotations

import sys
import threading

import cv2
import numpy as np

GAME_TITLES = ("Genshin Impact", "原神", "원신")


def list_windows() -> list[str]:
    """Titles of visible top-level windows (Windows only)."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    titles = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        n = user32.GetWindowTextLengthW(hwnd)
        if n and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            titles.append(buf.value)
        return True

    user32.EnumWindows(cb, 0)
    return sorted(set(titles))


def window_rect(title: str) -> tuple[int, int, int, int] | None:
    """Game client area on screen in physical pixels (x, y, w, h), or None if not found / not Windows."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    hwnd = find_window(title)
    if not hwnd:
        return None
    r, pt = wintypes.RECT(), wintypes.POINT(0, 0)
    user32.GetClientRect(hwnd, ctypes.byref(r))
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, r.right, r.bottom


def is_foreground(title: str) -> bool:
    """True when the game is the active window (overlays hide while you're in another app)."""
    if sys.platform != "win32":
        return True
    import ctypes

    user32 = ctypes.windll.user32
    return user32.GetForegroundWindow() == find_window(title)


def find_window(title: str) -> int:
    """HWND of the game. Prefer Genshin's Unity window class so a browser tab or Discord
    window with the same title can't be picked by mistake."""
    import ctypes

    user32 = ctypes.windll.user32
    return user32.FindWindowW("UnityWndClass", title) or user32.FindWindowW(None, title)


class WindowSource:
    """Windows Graphics Capture keeps delivering frames even when the game is behind
    other windows (not when minimised), which is what lets you alt-tab to the map.
    If Windows refuses to capture the window, falls back to capturing the screen and
    cropping the game out of it (then the game must stay visible)."""

    def __init__(self, window_title: str, fps: int = 10):
        from windows_capture import WindowsCapture

        self._latest: np.ndarray | None = None
        self._lock = threading.Lock()
        self.closed = False
        self.screen_mode = False
        hwnd = find_window(window_title)
        if not hwnd:
            raise RuntimeError("Game window not found. Open the game, then press Start.")
        opts = dict(cursor_capture=False, draw_border=False, minimum_update_interval=1000 // fps)
        try:
            cap = WindowsCapture(window_hwnd=hwnd, **opts)
            self._control = self._run(cap, None)
        except Exception:
            self.screen_mode = True
            cap = WindowsCapture(monitor_index=None, **opts)  # shortcut: primary monitor at (0,0) only; pick the game's monitor if multi-screen users hit this
            self._control = self._run(cap, window_title)

    def _run(self, cap, crop_title):
        @cap.event
        def on_frame_arrived(frame, control):
            img = frame.frame_buffer
            if crop_title:
                r = window_rect(crop_title)
                if not r or r[2] <= 0 or r[3] <= 0:
                    return
                x, y, w, h = r
                img = img[max(y, 0):y + h, max(x, 0):x + w]
            with self._lock:
                self._latest = img[:, :, :3].copy()  # BGRA -> BGR, own the memory

        @cap.event
        def on_closed():
            self.closed = True

        return cap.start_free_threaded()

    def read(self) -> np.ndarray | None:
        with self._lock:
            return self._latest

    def stop(self):
        self._control.stop()


class FileSource:
    """A screenshot (.png/.jpg) or recording (.mp4) of the game, looped. For testing without the game."""

    def __init__(self, path: str):
        self._img = cv2.imread(path)
        self._vid = None if self._img is not None else cv2.VideoCapture(path)
        self.closed = False

    def read(self) -> np.ndarray | None:
        if self._img is not None:
            return self._img
        ok, frame = self._vid.read()
        if not ok:
            self._vid.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = self._vid.read()
        return frame if ok else None

    def stop(self):
        if self._vid is not None:
            self._vid.release()
