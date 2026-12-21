"""Command-line map import. The app does this itself on first launch; use this to refresh by hand.

Usage: python tools/import_hoyolab.py [--labels 13,4] [--lang en-us] [--out data]
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ultimap.importer import run_import  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", default="13,4", help="top-level label ids: 13 Chests, 4 Special Items (oculi...), 1 Waypoints")
    ap.add_argument("--lang", default="en-us")
    ap.add_argument("--out", default="data")
    a = ap.parse_args()
    run_import(a.out, a.labels, a.lang)
