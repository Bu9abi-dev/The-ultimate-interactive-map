"""Map markers (chests, oculi, ...) and which ones the player has claimed."""
from __future__ import annotations

import json
import os

import numpy as np


def category(marker: dict) -> str:
    """Coarse group used by the filters: chests, oculi, puzzles, or everything else."""
    if marker.get("cat"):
        return marker["cat"]
    t = marker["type"].lower()
    return "chests" if "chest" in t else "oculi" if "culus" in t else "other"


class MarkerDB:
    """markers.json: [{"id": "...", "type": "Common Chest", "x": 123.0, "y": 456.0, "note": "..."}]
    x/y are pixel coords on data/map.png. Claimed ids live in a separate file so
    re-importing markers never wipes progress."""

    def __init__(self, markers_path: str, claimed_path: str, backup_path: str | None = None):
        """backup_path: optional mirror (e.g. in a OneDrive folder). Every save also writes it, and
        on load its claims are merged in, so a lost or reinstalled PC gets its progress back."""
        self.claimed_path, self.backup_path = claimed_path, backup_path
        with open(markers_path, encoding="utf-8") as f:
            self.markers: list[dict] = json.load(f)
        self._xy = np.array([(m["x"], m["y"]) for m in self.markers], np.float32).reshape(-1, 2)
        self.claimed: set[str] = set()
        self.restored = 0  # claims that only the backup had
        for path in (claimed_path, backup_path):
            try:
                with open(path, encoding="utf-8") as f:
                    ids = set(json.load(f))
            except (TypeError, OSError, ValueError):  # no backup set, file missing or unreadable
                continue
            if path == backup_path:
                self.restored = len(ids - self.claimed)
            self.claimed |= ids
        if self.restored:
            self.save()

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
            if m["id"] not in self.claimed and (cats is None or category(m) in cats):
                out.append((m, float(d[i])))
        return out

    def set_claimed(self, marker_id: str, claimed: bool = True):
        (self.claimed.add if claimed else self.claimed.discard)(marker_id)
        self.save()

    def save(self):
        _write(self.claimed_path, sorted(self.claimed))
        if self.backup_path:
            try:
                os.makedirs(os.path.dirname(self.backup_path), exist_ok=True)
                _write(self.backup_path, sorted(self.claimed))
            except OSError as e:  # backup drive/OneDrive unavailable: local copy is already safe
                print("backup skipped:", e)


def _write(path: str, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)  # atomic: a crash mid-write can't lose progress
