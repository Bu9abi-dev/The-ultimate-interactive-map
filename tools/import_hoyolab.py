"""Command-line map import. The app does this itself on first launch; use this to refresh by hand.

Usage: python tools/import_hoyolab.py [--labels 13,4] [--lang en-us] [--map 2] [--out data]
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ultimap.importer import MAPS, run_import  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", default="13,4", help="top-level label ids: 13 Chests, 4 Special Items (oculi...), 1 Waypoints")
    ap.add_argument("--lang", default="en-us")
    ap.add_argument("--map", type=int, default=2, choices=sorted(MAPS),
                    help=", ".join(f"{i} {n}" for i, n in MAPS.items()))
    ap.add_argument("--out", help="default: data for Teyvat, data/maps/<id> for the others (where the app looks)")
    a = ap.parse_args()
    run_import(a.out or ("data" if a.map == 2 else f"data/maps/{a.map}"), a.labels, a.lang, a.map)
