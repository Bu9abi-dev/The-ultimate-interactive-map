"""Not Qt. The Android app runs the PC app's own logic (ultimap/app.py), which is written against PySide6. This package
gives it the few parts of Qt that logic lives on: signals, threads, timers, settings and one thread that runs everything
in turn. Windows and drawing do nothing here: the page is an Android WebView and the overlays are Android views, see
ultimap/droid.py and the Kotlin code. Only in the APK, never on the PC."""
from __future__ import annotations

import heapq
import itertools
import json
import logging
import os
import queue
import threading
import time
from pathlib import Path
from urllib.parse import quote

__version__ = "android"
log = logging.getLogger("ultimap.qt")


# ---------- the loop: what Qt's GUI thread is on the PC ----------
_calls: queue.Queue = queue.Queue()  # (fn, args), or None to wake the loop for a new timer
_timers: list = []  # heap of (when, n, fn, args)
_lock = threading.Lock()
_n = itertools.count()
_thread = threading.current_thread()  # the thread that runs the loop: whoever imports this first, until run() says otherwise


def on_loop() -> bool:
    return threading.current_thread() is _thread


def post(fn, *args):
    """Run fn on the loop's thread, after what is already waiting."""
    _calls.put((fn, args))


def later(ms, fn, *args):
    with _lock:
        heapq.heappush(_timers, (time.monotonic() + max(0, ms) / 1000, next(_n), fn, args))
    if not on_loop():
        _calls.put(None)


def _call(fn, *args):
    try:
        fn(*args)
    except Exception:  # as in Qt: a slot that raises is logged, the app goes on
        log.exception("%s failed", getattr(fn, "__qualname__", fn))


def run(until=None):
    """Calls and timers, one at a time, for ever. until: stop once it returns true (tests)."""
    global _thread
    _thread = threading.current_thread()
    while not (until and until()):
        while True:
            with _lock:
                due = heapq.heappop(_timers) if _timers and _timers[0][0] <= time.monotonic() else None
            if not due:
                break
            _call(due[2], *due[3])
        with _lock:
            wait = _timers[0][0] - time.monotonic() if _timers else 1.0
        try:
            item = _calls.get(timeout=max(0.0, min(wait, 0.05 if until else 1.0)))
        except queue.Empty:
            continue
        if item:
            _call(item[0], *item[1])


# ---------- objects, signals, threads, timers ----------
def _nothing(*args, **kwargs):
    return None


class _Bound:
    """A signal of one object."""

    def __init__(self):
        self.slots = []

    def connect(self, fn):
        self.slots.append(fn)

    def disconnect(self, fn=None):
        self.slots = [s for s in self.slots if fn is not None and s != fn]

    def emit(self, *args):
        for fn in list(self.slots):  # from another thread: over to the loop, as Qt queues it
            _call(fn, *args) if on_loop() else post(fn, *args)


class Signal:
    def __init__(self, *types, **kwargs):
        self.name = ""

    def __set_name__(self, owner, name):
        self.name = "_signal_" + name

    def __get__(self, obj, owner=None):
        if obj is None:
            return self
        return obj.__dict__.setdefault(self.name, _Bound())


def Slot(*types, **kwargs):
    return lambda fn: fn


class QObject:
    def __init__(self, parent=None, **kwargs):
        pass

    def __getattr__(self, name):
        if name[:1] != "_" and any(c.isupper() for c in name):  # Qt's own: setParent, deleteLater, setWindowTitle...
            return _nothing
        raise AttributeError(f"{type(self).__name__} has no {name}")


class QThread(QObject):
    started = Signal()
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._thread, self._running, self._interrupt = None, False, False

    def start(self, *args):
        self._running, self._interrupt = True, False
        self._thread = threading.Thread(target=self._main, name=type(self).__name__, daemon=True)
        self._thread.start()

    def _main(self):
        try:
            self.run()
        except Exception:
            log.exception("%s stopped", type(self).__name__)
        finally:
            self._running = False
            self.finished.emit()

    def run(self):
        pass

    def isRunning(self) -> bool:
        return self._running

    def isFinished(self) -> bool:
        return self._thread is not None and not self._running

    def wait(self, ms=None) -> bool:
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(None if ms is None else ms / 1000)
        return not (self._thread and self._thread.is_alive())

    def requestInterruption(self):
        self._interrupt = True

    def isInterruptionRequested(self) -> bool:
        return self._interrupt

    def quit(self):
        pass


class QTimer(QObject):
    timeout = Signal()

    def __init__(self, parent=None, singleShot=False, interval=0, **kwargs):
        super().__init__(parent)
        self._single, self._ms, self._run = singleShot, interval, None

    def setSingleShot(self, on):
        self._single = on

    def setInterval(self, ms):
        self._ms = ms

    def start(self, ms=None):
        if ms is not None:
            self._ms = ms
        self._run = run = object()  # a new one each start: what an earlier start left in the queue is out of date
        later(self._ms, self._fire, run)

    def _fire(self, run):
        if run is not self._run:
            return
        if self._single:
            self._run = None
        else:
            later(self._ms, self._fire, run)
        self.timeout.emit()

    def stop(self):
        self._run = None

    def isActive(self) -> bool:
        return self._run is not None

    @staticmethod
    def singleShot(ms, fn):
        later(ms, fn)


# ---------- settings and folders ----------
FOLDERS = {"data": ".", "cache": "."}  # the app's private folders; droid.main() sets them
LOCALE = "en"  # the phone's language, likewise


class QSettings:
    """One JSON file in the app's private folder, written at every change."""
    IniFormat = "ini"

    def __init__(self, *names):
        self._file = Path(FOLDERS["data"]) / ("settings-" + "-".join(str(n) for n in names) + ".json")
        try:
            self._all = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._all = {}

    def value(self, key, default=None, type=None):
        v = self._all.get(key, default)
        return [v] if type is list and isinstance(v, str) else v

    def setValue(self, key, value):
        if self._all.get(key, self) != value:
            self._all[key] = value
            self.sync()

    def contains(self, key) -> bool:
        return key in self._all

    def remove(self, key):
        if self._all.pop(key, self) is not self:
            self.sync()

    def allKeys(self) -> list:
        return list(self._all)

    def sync(self):
        tmp = self._file.with_name(self._file.name + ".tmp")
        try:
            tmp.write_text(json.dumps(self._all, ensure_ascii=False, default=str), encoding="utf-8")
            os.replace(tmp, self._file)
        except OSError:
            log.exception("settings not saved")


class QStandardPaths:
    AppDataLocation, AppLocalDataLocation, DesktopLocation, DownloadLocation = "data", "data", "cache", "cache"

    @staticmethod
    def writableLocation(kind) -> str:
        return FOLDERS[kind]


class QLocale:
    @staticmethod
    def system():
        return QLocale()

    def name(self) -> str:
        return LOCALE


class QUrl:
    FILES = "file://"  # what a file's address starts with in the page; droid.py sets the WebView's

    def __init__(self, url=""):
        self._url = str(url)

    @staticmethod
    def fromLocalFile(path):
        return QUrl(QUrl.FILES + quote(str(path).replace(os.sep, "/")))

    def setQuery(self, query):
        self._url = self._url.partition("?")[0] + "?" + query

    def toString(self) -> str:
        return self._url


class QCoreApplication:
    setApplicationName = staticmethod(_nothing)


def qVersion() -> str:
    return "none"


# ---------- everything that draws: there, and does nothing ----------
class _Meta(type):
    def __getattr__(cls, name):  # Qt.AlignCenter, QColor.fromRgb, QWebEngineSettings.LocalContentCanAccessFileUrls...
        if name.startswith("__"):
            raise AttributeError(name)
        return NULL


class Null(metaclass=_Meta):
    """Stands for any Qt class or value the Android app has no use for: calls, attributes and sums of it are it again."""

    def __init__(self, *args, **kwargs):
        pass

    def __call__(self, *args, **kwargs):
        return NULL

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return NULL

    def __bool__(self):
        return False

    def __iter__(self):
        return iter(())

    def __len__(self):
        return 0

    def __int__(self):
        return 0

    __index__ = __int__

    def __float__(self):
        return 0.0

    def _same(self, *args):
        return NULL

    __or__ = __ror__ = __and__ = __rand__ = __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = _same
    __truediv__ = __rtruediv__ = __neg__ = __invert__ = __getitem__ = _same


NULL = Null()


def null_classes(names: dict):
    """A module's __getattr__: any Qt class it is asked for and doesn't have is a Null of that name."""
    def find(name):
        if not name.startswith("Q"):
            raise AttributeError(name)
        return names.setdefault(name, _Meta(name, (Null,), {}))
    return find
