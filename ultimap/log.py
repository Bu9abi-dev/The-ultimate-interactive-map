"""Rotating log file in the app data folder (logs/ultimap.log), so a capture problem on someone's PC
can be read back: "Save diagnostics" in the capture screen zips it up. Nothing is ever uploaded."""
from __future__ import annotations

import logging
import platform
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .version import VERSION

LOG = logging.getLogger("ultimap")
_file: Path | None = None


def setup(folder: str | Path, max_bytes: int = 1_000_000, backups: int = 3) -> Path:
    """Log to <folder>/ultimap.log (~1 MB x 3 old files) and to the console. Safe to call twice."""
    global _file
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "ultimap.log"
    if _file == path:
        return path
    for h in list(LOG.handlers):
        LOG.removeHandler(h)
        h.close()
    fh = RotatingFileHandler(path, maxBytes=max_bytes, backupCount=backups, encoding="utf-8", delay=True)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    LOG.addHandler(fh)
    if sys.stderr:  # windowed .exe has no console
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        LOG.addHandler(sh)
    LOG.setLevel(logging.INFO)
    LOG.propagate = False
    _file = path
    return path


def files() -> list[Path]:
    """The log and its rotated copies, newest first."""
    if not _file:
        return []
    return [p for p in [_file] + [_file.with_name(f"{_file.name}.{i}") for i in range(1, 10)] if p.exists()]


def scrub(text: str) -> str:
    """Without the Windows user name in folder paths: people attach diagnostics to public reports."""
    return re.sub(r"(?i)([\\/]users[\\/]+)[^\\/\r\n]+", r"\1you", text)


def get(name: str) -> logging.Logger:
    return LOG.getChild(name)


def graphics_cards() -> list[str]:
    """Names of the graphics cards Windows has drivers for: a window that stays black is about those."""
    if sys.platform != "win32":
        return []
    import winreg
    names = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}") as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    with winreg.OpenKey(k, winreg.EnumKey(k, i)) as card:
                        names.append(f"{winreg.QueryValueEx(card, 'DriverDesc')[0]} {winreg.QueryValueEx(card, 'DriverVersion')[0]}")
                except OSError:  # "Properties" is closed to normal users
                    pass
    except OSError:
        pass
    return names


def system_info() -> dict:
    """Machine facts that matter for capture problems. No user names, paths or IDs."""
    info = {"version": VERSION, "os": platform.platform(), "python": platform.python_version(), "frozen": bool(getattr(sys, "frozen", False)),
            "graphics": graphics_cards()}
    try:
        from PySide6 import __version__ as pyside
        from PySide6.QtCore import qVersion
        info |= {"pyside": pyside, "qt": qVersion()}
    except ImportError:
        pass
    try:
        import cv2
        info["opencv"] = cv2.__version__
    except ImportError:
        pass
    return info
