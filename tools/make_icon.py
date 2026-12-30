"""Draws the app's icons from the logo: tools/logo.svg, and below 40 px tools/logo-small.svg (the head alone, with a
heavier outline, or it blurs away). Writes ultimap/web/icon.ico, the violet one of Catlas Beta (installer/beta.ico), the phone's home screen icon, the Android app's icon, the pictures on the
installer's pages (installer/*.png) and the Microsoft Store icons (installer/store).

    python tools/make_icon.py
"""
import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parent.parent
PAPER = QColor("#FAF8F3")  # the app's own light surface
SIZES = (16, 20, 24, 32, 40, 48, 64, 256)  # title bar and taskbar at 100-250% scaling, then Explorer

STORE = {"Assets/StoreLogo": 50, "Assets/Square150x150Logo": 150, "Assets/Square44x44Logo": 44,
         "Assets/Square44x44Logo.targetsize-256_altform-unplated": 256, "listing-logo": 300}

# Catlas Beta's cat is folded from violet paper, so the two apps look different in the taskbar
BETA = {"#FFF6E0": "#B9A3FF", "#F3E3BC": "#A088F2", "#C9B27A": "#6F55CC", "#12897D": "#4A3A8C"}


def draw(size: int, recolour: dict = {}) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    svg = (ROOT / "tools" / ("logo-small.svg" if size < 40 else "logo.svg")).read_text(encoding="utf-8")
    for old, new in recolour.items():
        svg = svg.replace(old, new)
    QSvgRenderer(svg.encode()).render(p, QRectF(0, 0, size, size))
    p.end()
    return img


def to_png(img: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QBuffer.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def framed(w: int, h: int, size: int, back, recolour: dict = {}) -> QImage:
    """The logo in the middle of a bigger picture."""
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(back)
    p = QPainter(img)
    p.drawImage((w - size) // 2, (h - size) // 2, draw(size, recolour))
    p.end()
    return img


def ico(recolour: dict = {}) -> bytes:
    pngs = [to_png(draw(s, recolour)) for s in SIZES]  # Qt writes one size per .ico, so pack the file here
    head, at = struct.pack("<3H", 0, 1, len(SIZES)), 6 + 16 * len(SIZES)
    for s, png in zip(SIZES, pngs):
        head += struct.pack("<4B2H2I", s % 256, s % 256, 0, 0, 1, 32, len(png), at)
        at += len(png)
    return head + b"".join(pngs)


def main():
    (ROOT / "ultimap" / "web" / "icon.ico").write_bytes(ico())
    (ROOT / "installer" / "beta.ico").write_bytes(ico(BETA))
    framed(180, 180, 150, PAPER).save(str(ROOT / "ultimap" / "web" / "img" / "icon.png"))  # phones round its corners themselves

    # Inno Setup's sizes at 250% scaling; it shrinks them for the rest
    framed(159, 159, 115, Qt.transparent).save(str(ROOT / "installer" / "wizard-small.png"))  # corner of every page; it touches the edge
    framed(534, 1022, 320, PAPER).save(str(ROOT / "installer" / "wizard-side.png"))  # left side of the last page
    for name, s in STORE.items():
        (ROOT / "installer" / "store" / f"{name}.png").write_bytes(to_png(draw(s)))

    # Android's launcher cuts its own shape out of 108 dp and shows the middle 72: the cat stays inside 66. Violet: beta only for now
    framed(324, 324, 190, Qt.transparent, BETA).save(str(ROOT / "android" / "app" / "src" / "main" / "res" / "drawable-xxhdpi" / "ic_logo.png"))


if __name__ == "__main__":
    main()
