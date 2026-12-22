"""Frame sources: a live game window (Windows Graphics Capture) or an image/video file for testing."""
from __future__ import annotations

import sys
import threading

import cv2
import numpy as np

from .log import get as _logger

log = _logger("capture")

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


def window_dpi(title: str) -> int | None:
    """DPI Windows uses for the game window (96 = 100% scaling), or None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        hwnd = find_window(title)
        return int(ctypes.windll.user32.GetDpiForWindow(hwnd)) if hwnd else None
    except (OSError, AttributeError):  # GetDpiForWindow needs Windows 10 1607+
        return None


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


def open_game() -> str | None:
    """Title of the running game's window, if it's there and not minimised. Only Genshin's own window class counts, as
    nobody confirms this one: a folder can be called "Genshin Impact" too."""
    if sys.platform != "win32":
        return None
    import ctypes

    user32 = ctypes.windll.user32
    for title in GAME_TITLES:
        hwnd = user32.FindWindowW("UnityWndClass", title)
        if hwnd and user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            return title
    return None


class WindowSource:
    """Windows Graphics Capture keeps delivering frames even when the game is behind
    other windows (not when minimised), which is what lets you alt-tab to the map."""
    mode = "window"

    def __init__(self, window_title: str, fps: int = 10):
        from windows_capture import WindowsCapture

        self._latest: np.ndarray | None = None
        self._lock = threading.Lock()
        self.closed = False
        hwnd = find_window(window_title)
        if not hwnd:
            raise RuntimeError("Game window not found. Open the game, then press Start.")
        cap = WindowsCapture(cursor_capture=False, draw_border=False, window_hwnd=hwnd,
                             minimum_update_interval=1000 // fps)

        @cap.event
        def on_frame_arrived(frame, control):
            with self._lock:
                self._latest = frame.frame_buffer[:, :, :3].copy()  # BGRA -> BGR, own the memory

        @cap.event
        def on_closed():
            log.info("Graphics Capture session closed (game closed or minimised?)")
            self.closed = True

        self._control = cap.start_free_threaded()
        log.info("Graphics Capture started: hwnd=%s rect=%s dpi=%s", hwnd, window_rect(window_title), window_dpi(window_title))

    def read(self) -> np.ndarray | None:
        with self._lock:
            return self._latest

    def stop(self):
        try:
            self._control.stop()
        except Exception:  # already closed by Windows
            log.debug("capture stop", exc_info=True)


class ScreenSource:
    """Fallback when Windows refuses Graphics Capture: copy the game's area off the screen
    with plain GDI. The game must stay visible on screen (no alt-tab) while tracking."""
    mode = "screen"

    def __init__(self, window_title: str):
        import ctypes
        from ctypes import c_void_p, c_int

        self.title, self.closed = window_title, False
        self.u, self.g = ctypes.windll.user32, ctypes.windll.gdi32
        for f in ("GetDC",):
            getattr(self.u, f).restype = c_void_p
        self.u.GetDC.argtypes = [c_void_p]
        self.u.ReleaseDC.argtypes = [c_void_p, c_void_p]
        for f in ("CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject"):
            getattr(self.g, f).restype = c_void_p
        self.g.CreateCompatibleDC.argtypes = [c_void_p]
        self.g.CreateCompatibleBitmap.argtypes = [c_void_p, c_int, c_int]
        self.g.SelectObject.argtypes = [c_void_p, c_void_p]
        self.g.BitBlt.argtypes = [c_void_p, c_int, c_int, c_int, c_int, c_void_p, c_int, c_int, ctypes.c_uint32]
        self.g.GetDIBits.argtypes = [c_void_p, c_void_p, ctypes.c_uint, ctypes.c_uint, c_void_p, c_void_p, ctypes.c_uint]
        self.g.DeleteObject.argtypes = [c_void_p]
        self.g.DeleteDC.argtypes = [c_void_p]
        log.info("Screen copy started: rect=%s dpi=%s", window_rect(window_title), window_dpi(window_title))

    def read(self) -> np.ndarray | None:
        import ctypes

        r = window_rect(self.title)
        if not r or r[2] <= 0 or r[3] <= 0:
            return None
        x, y, w, h = r
        u, g = self.u, self.g
        screen = u.GetDC(None)
        mem = g.CreateCompatibleDC(screen)
        bmp = g.CreateCompatibleBitmap(screen, w, h)
        old = g.SelectObject(mem, bmp)
        g.BitBlt(mem, 0, 0, w, h, screen, x, y, 0x00CC0020)  # SRCCOPY
        g.SelectObject(mem, old)  # GetDIBits needs the bitmap deselected
        bmi = (ctypes.c_int32 * 11)(40, w, -h, 1 | (32 << 16), 0, 0, 0, 0, 0, 0, 0)  # BITMAPINFO, top-down 32bpp
        buf = np.empty((h, w, 4), np.uint8)
        g.GetDIBits(mem, bmp, 0, h, buf.ctypes.data, bmi, 0)
        g.DeleteObject(bmp)
        g.DeleteDC(mem)
        u.ReleaseDC(None, screen)
        return np.ascontiguousarray(buf[:, :, :3])

    def stop(self):
        pass


class FileSource:
    """A screenshot (.png/.jpg) or recording (.mp4) of the game, looped. For testing without the game."""
    mode = "file"

    def __init__(self, path: str):
        self._img = cv2.imread(path)
        self._vid = None if self._img is not None else cv2.VideoCapture(path)
        self.closed = False
        log.info("Test file opened: %s", "image" if self._img is not None else "video")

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
