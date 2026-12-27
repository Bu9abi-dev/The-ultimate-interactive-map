"""Frame sources: a live game window (Windows Graphics Capture) or an image/video file for testing.

read() gives the minimap only, cut from the screen's top left corner(), as tracking needs nothing else: copying the whole game picture ten times a second cost
more than the tracking itself, most of all at 4K. full() gives a whole frame, for diagnostics; size is the game's."""
from __future__ import annotations

import sys
import threading
import time

import cv2
import numpy as np

from .log import get as _logger
from .tiles import read_image
from .tracker import CORNER_1080P, MINIMAP_RECT_1080P, crop_minimap, minimap_rect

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
    hwnd = find_window(title) if sys.platform == "win32" else 0
    return client_rect(hwnd) if hwnd else None


def client_rect(hwnd: int) -> tuple[int, int, int, int]:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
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

    hwnd = find_window(title)
    return bool(hwnd) and ctypes.windll.user32.GetForegroundWindow() == hwnd


def on_top(hwnd: int) -> bool:
    """Kept above all other windows, with a tool such as PowerToys."""
    import ctypes

    return bool(ctypes.windll.user32.GetWindowLongW(hwnd, -20) & 8)  # GWL_EXSTYLE, WS_EX_TOPMOST


def covers(title: str, hwnd: int) -> bool:
    """Is the game in front and over all of that window?"""
    game = window_rect(title)
    if not game or not is_foreground(title) or on_top(hwnd):
        return False
    (gx, gy, gw, gh), (x, y, w, h) = game, client_rect(hwnd)
    return gx <= x and gy <= y and x + w <= gx + gw and y + h <= gy + gh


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


class Source:
    rect = MINIMAP_RECT_1080P  # where the minimap is: TrackWorker changes it when the game uses another layout

    def corner(self) -> np.ndarray | None:
        """The newest picture of CORNER_1080P."""

    def read(self) -> np.ndarray | None:
        c = self.corner()
        if c is None:
            return None
        x, y, w, h = minimap_rect(3 * c.shape[0], self.rect)  # the corner is a third of the screen's height
        return c[y:y + h, x:x + w].copy()


class WindowSource(Source):
    """Windows Graphics Capture keeps delivering frames even when the game is behind
    other windows (not when minimised), which is what lets you alt-tab to the map."""
    mode = "window"

    def __init__(self, window_title: str, fps: int = 10):
        self._latest: np.ndarray | None = None
        self._full: np.ndarray | None = None
        self._n = 0
        self._lock = threading.Lock()
        self.closed, self.size = False, None
        hwnd = find_window(window_title)
        if not hwnd:
            raise RuntimeError("Game window not found. Open the game, then press Start.")
        # Asking for one thing this Windows lacks fails the whole start. No yellow frame needs Windows 11, a frame rate 24H2
        for extras in ({"draw_border": False, "minimum_update_interval": 1000 // fps}, {"draw_border": False}, {}):
            try:
                self._control = self._start(hwnd, 0 if "minimum_update_interval" in extras else .8 / fps, extras)
                break
            except Exception as e:
                if not extras:
                    raise
                log.info("Graphics Capture refused %s: %s", list(extras), e)
        log.info("Graphics Capture started: hwnd=%s rect=%s dpi=%s extras=%s", hwnd, window_rect(window_title),
                 window_dpi(window_title), list(extras))

    def _start(self, hwnd: int, hold: float, extras: dict):
        """hold: seconds to keep each frame. Windows sends no new one meanwhile, so the game's every frame isn't copied.
        Waiting for that next one takes a moment too, hence a bit less than 1 / fps."""
        from windows_capture import WindowsCapture

        cap = WindowsCapture(cursor_capture=False, window_hwnd=hwnd, **extras)

        @cap.event
        def on_frame_arrived(frame, control):
            buf = frame.frame_buffer
            with self._lock:
                self.size = (buf.shape[1], buf.shape[0])
                self._latest = crop_minimap(buf, CORNER_1080P)[:, :, :3].copy()  # BGRA -> BGR, own the memory
                if self._n % 20 == 0:  # a whole frame every 2 seconds or so is plenty for a diagnostics screenshot
                    self._full = buf[:, :, :3].copy()
                self._n += 1
            time.sleep(hold)

        @cap.event
        def on_closed():
            log.info("Graphics Capture session closed (game closed or minimised?)")
            self.closed = True

        return cap.start_free_threaded()

    def corner(self) -> np.ndarray | None:
        with self._lock:
            return self._latest

    def full(self) -> np.ndarray | None:
        with self._lock:
            return self._full

    def stop(self):
        try:
            self._control.stop()
        except Exception:  # already closed by Windows
            log.debug("capture stop", exc_info=True)


class ScreenSource(Source):
    """Fallback when Windows refuses Graphics Capture: copy the game's area off the screen
    with plain GDI. The game must stay visible on screen (no alt-tab) while tracking."""
    mode = "screen"

    def __init__(self, window_title: str):
        import ctypes
        from ctypes import c_void_p, c_int

        self.title, self.closed, self.size = window_title, False, None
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

    def corner(self) -> np.ndarray | None:
        r = window_rect(self.title)
        if not r or r[2] <= 0 or r[3] <= 0:
            return None
        self.size = r[2:]
        mx, my, mw, mh = minimap_rect(r[3], CORNER_1080P)
        return self._grab(r[0] + mx, r[1] + my, mw, mh)

    def full(self) -> np.ndarray | None:
        r = window_rect(self.title)
        return self._grab(*r) if r and r[2] > 0 and r[3] > 0 else None

    def _grab(self, x, y, w, h) -> np.ndarray:
        import ctypes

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


class FileSource(Source):
    """A screenshot (.png/.jpg) or recording (.mp4) of the game, looped. For testing without the game."""
    mode = "file"

    def __init__(self, path: str):
        self._img = read_image(path) if path.lower().endswith((".png", ".jpg")) else None
        self._vid = None if self._img is not None else cv2.VideoCapture(path)
        self._frame = self._img
        self.closed, self.size = False, None
        log.info("Test file opened: %s", "image" if self._img is not None else "video")

    def corner(self) -> np.ndarray | None:
        if self._img is None:
            ok, frame = self._vid.read()
            if not ok:
                self._vid.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, frame = self._vid.read()
            self._frame = frame if ok else None
        if self._frame is None:
            return None
        self.size = (self._frame.shape[1], self._frame.shape[0])
        return crop_minimap(self._frame, CORNER_1080P)

    def full(self) -> np.ndarray | None:
        return self._frame

    def stop(self):
        if self._vid is not None:
            self._vid.release()
