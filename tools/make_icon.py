"""Draws ultimap/web/icon.ico, the logo from index.html on a dark disc, so it reads on light and dark title bars.

    python tools/make_icon.py
"""
import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QGradient, QImage, QLinearGradient, QPainter, QPen, QPolygonF

OUT = Path(__file__).resolve().parent.parent / "ultimap" / "web" / "icon.ico"
SIZES = (16, 20, 24, 32, 40, 48, 64, 256)  # title bar and taskbar at 100-250% scaling, then Explorer


def draw(size: int) -> bytes:
    """The icon at one size, as PNG."""
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    c = size / 2
    ring = max(size / 16, 1.5)  # small sizes get a heavier ring and a wider needle, or they blur away
    wide, tall = (0.19, 0.34) if size <= 24 else (0.135, 0.35)
    g = QLinearGradient(0, 0, 1, 1)
    g.setCoordinateMode(QGradient.ObjectMode)  # each shape runs gold to teal, as in the SVG
    g.setColorAt(0, QColor("#F7D58B"))
    g.setColorAt(1, QColor("#4FD1C5"))
    p.setPen(QPen(QBrush(g), ring))
    p.setBrush(QColor("#10121A"))
    p.drawEllipse(QPointF(c, c), c - ring / 2, c - ring / 2)
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawPolygon(QPolygonF([QPointF(c, c - tall * size), QPointF(c + wide * size, c),
                             QPointF(c, c + tall * size), QPointF(c - wide * size, c)]))
    p.end()
    buf = QBuffer()
    buf.open(QBuffer.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def main():
    pngs = [draw(s) for s in SIZES]  # Qt writes one size per .ico, so pack the file here
    head, at = struct.pack("<3H", 0, 1, len(SIZES)), 6 + 16 * len(SIZES)
    for s, png in zip(SIZES, pngs):
        head += struct.pack("<4B2H2I", s % 256, s % 256, 0, 0, 1, 32, len(png), at)
        at += len(png)
    OUT.write_bytes(head + b"".join(pngs))


if __name__ == "__main__":
    main()
