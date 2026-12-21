"""Slice a map image into Leaflet tiles. Usage: python tools/make_tiles.py [data/map.png]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ultimap.tiles import make_tiles  # noqa: E402

if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "data/map.png"
    make_tiles(src, os.path.join(os.path.dirname(src) or ".", "tiles"))
