"""Map markers (chests, oculi, ...) and which ones the player has claimed."""
from __future__ import annotations

import json
import os

import numpy as np


def category(marker_type: str) -> str:
    """Coarse group used by the filters: chests, oculi, or everything else."""
    t = marker_type.lower()
    return "chests" if "chest" in t else "oculi" if "culus" in t else "other"


class MarkerDB:
    """markers.json: [{"id": "...", "type": "Common Chest", "x": 123.0, "y": 456.0, "note": "..."}]
    x/y are pixel coords on data/map.png. Claimed ids live in a separate file so
    re-importing markers never wipes progress."""

    def __init__(self, markers_path: str, claimed_path: str):
        self.claimed_path = claimed_path
        with open(markers_path, encoding="utf-8") as f:
            self.markers: list[dict] = json.load(f)
        self._xy = np.array([(m["x"], m["y"]) for m in self.markers], np.float32).reshape(-1, 2)
        self.claimed: set[str] = set()
        if os.path.exists(claimed_path):
            with open(claimed_path, encoding="utf-8") as f:
                self.claimed = set(json.load(f))

    def nearby_unclaimed(self, x: float, y: float, radius: float, n: int = 5, cats=None) -> list[tuple[dict, float]]:
        """Up to n unclaimed markers within radius, nearest first, with their distance. cats: allowed categories."""
        if not len(self._xy):
            return []
        d = np.hypot(self._xy[:, 0] - x, self._xy[:, 1] - y)
        out = []
        for i in np.argsort(d):
            if d[i] > radius or len(out) == n:
                break
            m = self.markers[i]
            if m["id"] not in self.claimed and (cats is None or category(m["type"]) in cats):
                out.append((m, float(d[i])))
        return out

    def set_claimed(self, marker_id: str, claimed: bool = True):
        (self.claimed.add if claimed else self.claimed.discard)(marker_id)
        self.save()

    def save(self):
        tmp = self.claimed_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(sorted(self.claimed), f)
        os.replace(tmp, self.claimed_path)  # atomic: a crash mid-write can't lose progress
