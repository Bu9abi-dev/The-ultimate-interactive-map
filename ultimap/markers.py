"""Map markers (chests, oculi, ...) and which ones the player has claimed or skipped for now."""
from __future__ import annotations

import json
import os
import time

import numpy as np

from .log import get as _logger

log = _logger("markers")


# HoYoLAB's puzzle group also holds one-time enemies, robots, barriers and other things only one region has. Only these kinds
# count as puzzles, the rest is "other" (so are kinds a game update adds):
PUZZLES = {f"icons/{i}.png" for i in (
    8, 9, 212, 411, 509, 577, 703, 835,  # Shrines of Depths, one kind per nation
    18, 148, 205,  # Seelies: plain, Warming, Electro
    64, 67, 70, 71, 77,  # time trials, pressure plates, elemental monuments, torches, mini puzzles
    69, 72, 73, 75)}  # buried chests, large and small rock piles, sealed chests


OCULI = {f"icons/{i}.png" for i in (5, 6, 194, 403, 508, 626, 694, 833)}


def category(marker: dict) -> str:
    """Coarse group used by the filters: chests, oculi, puzzles, or everything else."""
    if marker.get("cat"):
        return marker["cat"]
    if marker.get("icon") in OCULI:  # by picture, not name: in Russian an Anemoculus is "Анемокул"
        return "oculi"
    t = marker["type"].lower()
    return "chests" if "chest" in t else "oculi" if "culus" in t else "other"


LEVELS = ("all", "surface", "under")  # which pins the map shows: every one, those on the surface, those underground


def on_level(level: str, deep) -> bool:
    """Is a pin on this one of LEVELS? deep: it's on an underground / other floor."""
    return level == "all" or bool(deep) == (level == "under")


def wanted(marker: dict, cats=None, rarity=(), diff=(), ids=None, level="all") -> bool:
    """Do the panel's filters show this marker? cats: allowed categories. rarity: chest kinds (icon ids, the same in
    every language) and diff: difficulty ratings ("1" to "3", "0" = not rated) to narrow it to; empty = no limit.
    level: see LEVELS. ids: exactly these markers, whatever the filters say (a route's stops)."""
    if ids is not None:
        return marker["id"] in ids
    if not on_level(level, marker.get("floorId")):
        return False
    cat = category(marker)
    if cats is not None and cat not in cats:
        return False
    if rarity and cat == "chests" and (marker.get("icon") or "")[6:-4] not in rarity:  # "icons/46.png"
        return False
    return not diff or str(marker.get("diff", 0)) in diff


TOGETHER = 10  # map px: two pins this close are one spot (their icons overlap at any zoom), and you say which


def together(a: dict, b: dict) -> bool:
    return np.hypot(a["x"] - b["x"], a["y"] - b["y"]) <= TOGETHER


def claimable(shown: list[str], near: list[tuple[dict, float]], radius: float,
              first: str | None = None) -> list[dict]:
    """The marker next to you, and a second one only if the two are in one spot (anything further off is plainly not
    what you're at: asking about it was a question at 9 pins in 10), in the order of their claim keys. near: (marker, distance) pairs.

    Tracking jitters by a few px, so one already shown (ids) counts as 20% closer and keeps its key: two overlapping
    ones mustn't trade places just as you press. first: a guided route's stop (id), if you're at it, always gets the
    first key, as the directions say."""
    d = sorted((-1 if m["id"] == first else d * (0.8 if m["id"] in shown else 1), i) for i, (m, d) in enumerate(near))
    out = [near[i][0] for dist, i in d if dist <= radius]
    out = out[:1] + [m for m in out[1:] if together(out[0], m)][:1]
    ids = [m["id"] for m in out]
    return out[::-1] if len(out) == 2 and ids[0] != first and (ids[1] in shown[:1] or ids[0] in shown[1:]) else out


LISTS = ("claimed", "skipped", "imported", "undone")  # MarkerDB's sets of pin ids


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
        for m in self.markers:
            if m.get("cat") == "puzzles" and m.get("icon") not in PUZZLES:  # here, not in the importer: maps downloaded earlier have them as puzzles
                m["cat"] = "other"
            m["cat"] = category(m)  # the page asks for it too, and can only go by the name
        self._xy = np.array([(m["x"], m["y"]) for m in self.markers], np.float32).reshape(-1, 2)
        self.claimed, self.restored = self._load(claimed_path, backup_path)  # restored: claims that only the backup had
        self.skipped = self._load(*self._skips())[0]  # "skip for now": not a target. Claiming one wins, and undoing that brings the skip back
        self.imported = self._load(self._side("imported"), None)[0]  # claims that came from HoYoLAB, so they can be taken out again
        self.undone = self._load(self._side("undone"), None)[0]  # pins you unclaimed one by one: auto-collect never claims these again, only you do
        try:  # farmed spots that are still growing back: {"map/item/x/y": when they're back}
            with open(self._side("farmed"), encoding="utf-8") as f:
                self.farmed = {k: t for k, t in json.load(f).items() if t > time.time()}
        except (OSError, ValueError, AttributeError, TypeError):  # none yet, or unreadable
            self.farmed = {}
        if self.restored:
            self.save()

    @staticmethod
    def _load(path: str, backup: str | None) -> tuple[set[str], int]:
        ids, restored = set(), 0
        for p in (path, backup):
            got = _ids(p)
            if got is None and p == path:  # missing or damaged (a power cut mid-save can empty it): the list from before the last change
                got = _ids(path + ".bak")
                if got is not None:
                    log.warning("unreadable, went back one change: %s", path)
            if got is None:  # no backup set, file missing or unreadable
                continue
            if p == backup:
                restored = len(got - ids)
            ids |= got
        return ids, restored

    def _skips(self) -> tuple[str, str | None]:
        """Skipped pins live next to the claims, in the backup folder too."""
        return self._side("skipped"), self.backup_path and skip_file(self.backup_path)

    def _side(self, kind: str) -> str:
        return skip_file(self.claimed_path, kind)

    def add_imported(self, ids):
        """Claims from HoYoLAB. Only the ones you didn't have count as imported."""
        self.imported |= set(ids) - self.claimed
        self.claimed |= set(ids)
        self.save()

    def drop_imported(self) -> int:
        """Take every imported claim back out; your own stay."""
        n = len(self.imported)
        self.claimed -= self.imported
        self.save()
        return n

    def lists(self) -> dict[str, list[str]]:
        """What a Catlas file keeps of a profile."""
        return {k: sorted(getattr(self, k)) for k in LISTS}

    def merge(self, lists: dict[str, set[str]]) -> dict[str, set[str]]:
        """Add a saved profile's lists to this one: nothing is ever unclaimed. Returns what was new, for take_out()."""
        new = {k: lists.get(k, set()) - getattr(self, k) for k in LISTS}
        new["imported"] &= new["claimed"]  # what you had claimed yourself stays your own
        self._change({k: getattr(self, k) | new[k] for k in LISTS})
        return new

    def take_out(self, new: dict[str, set[str]]):
        self._change({k: getattr(self, k) - new[k] for k in LISTS})

    def _change(self, lists: dict[str, set[str]]):
        self.__dict__.update(lists)
        if self.undone or os.path.exists(self._side("undone")):
            _write(self._side("undone"), sorted(self.undone))
        self.save()

    def left(self, marker: dict) -> bool:
        """Still to get: not claimed, not skipped for now."""
        return marker["id"] not in self.claimed and marker["id"] not in self.skipped

    def nearby_unclaimed(self, x: float, y: float, radius: float, n: int = 5, deep: bool = False, **only) -> list[tuple[dict, float]]:
        """Up to n markers still to get within radius, nearest first, with their distance. deep: you're underground, so
        not the ones on the surface. only: see wanted()."""
        if not len(self._xy):
            return []
        d = np.hypot(self._xy[:, 0] - x, self._xy[:, 1] - y)
        out = []
        for i in np.argsort(d):
            if d[i] > radius or len(out) == n:
                break
            m = self.markers[i]
            if self.left(m) and (m.get("floorId") or not deep) and wanted(m, **only):
                out.append((m, float(d[i])))
        return out

    def set_claimed(self, marker_id: str, claimed: bool = True):
        (self.claimed.add if claimed else self.claimed.discard)(marker_id)
        if not claimed and marker_id not in self.undone:
            self.undone.add(marker_id)
            _write(self._side("undone"), sorted(self.undone))
        self.save()

    def set_skipped(self, ids, skipped: bool = True):
        self.skipped = self.skipped | set(ids) if skipped else self.skipped - set(ids)
        self.save()

    def set_farmed(self, spots: dict[str, float]):
        self.farmed = spots
        _write(self._side("farmed"), spots)

    def save(self):
        if _ids(self.claimed_path) is not None:  # only a list that reads: a damaged one must not replace the good spare
            try:
                os.replace(self.claimed_path, self.claimed_path + ".bak")
            except OSError as e:  # held open by another program: the older spare stays
                log.warning("no spare copy of the claims: %s", e)
        _write(self.claimed_path, sorted(self.claimed))
        self.imported &= self.claimed  # one you unclaim and claim again is your own
        if self.imported or os.path.exists(self._side("imported")):
            _write(self._side("imported"), sorted(self.imported))
        local, backup = self._skips()
        if self.skipped or os.path.exists(local):
            _write(local, sorted(self.skipped))
        if self.backup_path:
            try:
                os.makedirs(os.path.dirname(self.backup_path), exist_ok=True)
                _write(self.backup_path, sorted(self.claimed))
                if self.skipped or os.path.exists(backup):
                    _write(backup, sorted(self.skipped))
            except OSError as e:  # backup drive/OneDrive unavailable: local copy is already safe
                log.warning("backup skipped: %s", e)


def skip_file(claimed_path: str, kind: str = "skipped") -> str:
    """claimed.json -> skipped.json, claimed-alt.json -> skipped-alt.json, in the same folder."""
    folder, name = os.path.split(claimed_path)
    return os.path.join(folder, kind + name.removeprefix("claimed"))


def _ids(path: str | None) -> set[str] | None:
    """The ids saved in a file. None: there is none, or it can't be read."""
    try:
        with open(path, encoding="utf-8") as f:
            return set(json.load(f))
    except (TypeError, OSError, ValueError):
        return None


def _write(path: str, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)  # atomic: a crash mid-write can't lose progress


def write_backup(path: str, db: MarkerDB, **more):
    """One file with everything "From a Catlas file" brings back. claimed and skipped are the open profile's once more:
    all that versions up to 0.1.273 read. more: see MainWindow.everything()."""
    _write(path, {"claimed": sorted(db.claimed), "skipped": sorted(db.skipped), **more})


def read_backup(path: str) -> dict:
    """A Catlas file: {claimed, skipped} as sets, and since 0.1.274 also profiles {name: {list: set}}, profile, device and
    settings. Files saved up to v0.1.209 and the ones in the backup folder are plain lists, so only the name tells
    skipped*.json from claims. ValueError: not such a file."""
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    if isinstance(data, list):
        data = {"skipped" if os.path.basename(path).lower().startswith("skipped") else "claimed": data}
    if not isinstance(data, dict) or not data.keys() & {"claimed", "skipped"}:
        raise ValueError("not a backup")
    profiles, settings = data.get("profiles", {}), data.get("settings", {})
    if not isinstance(profiles, dict) or not isinstance(settings, dict) or not all(isinstance(p, dict) for p in profiles.values()):
        raise ValueError("not a backup")
    return {"claimed": _pins(data, "claimed"), "skipped": _pins(data, "skipped"), "settings": settings,
            "device": data.get("device"), "profile": data.get("profile"),
            "profiles": {n: {k: _pins(p, k) for k in LISTS} for n, p in profiles.items() if n.strip()}}


def _pins(data: dict, kind: str) -> set[str]:
    ids = data.get(kind, [])
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise ValueError("not a backup")
    return set(ids)


class AutoCollect:
    """Decides when you've picked something up, for the optional auto-collect mode. Only ever the marker you're nearest to,
    within `at` of it: once you've stood there `dwell` seconds, or when you walk on (`away` from it) after you had stopped
    there. An oculus is yours without stopping. Running past a chest, or looking around for it, claims nothing.

    The numbers come from 100 simulated play sessions on the real map, for each of some 200 settings. Under 5 seconds it
    claims chests you're still fighting for; over 6 it catches no more."""

    def __init__(self, dwell: float = 6, at: float = 7, away: float = 15, stop: float = 1, still: float = 2):
        # at, away, still: map px. In a recording of the game, running is 3 to 8 px a second and standing wobbles under 1
        self.dwell, self.at, self.away, self.stop, self.still = dwell, at, away, stop, still
        self.seen: dict[str, list] = {}  # marker id -> [marker, have you stopped at it]
        self.stood = None  # (where, since when, nearest marker) you've been standing: moving more than `still`, or another being nearest, starts it again
        self.spared: set[str] = set()  # a whole region's or import's claims you undid: left alone until you walk away. For single ones see MarkerDB.undone

    def pause(self):
        """A menu or the big map is open, or you changed floors: that isn't standing at a spot. What you had stopped at still
        counts once you go on from somewhere else, as many teleport away from a chest."""
        self.stood = None

    def reset(self):
        self.seen.clear()
        self.pause()

    def update(self, near: list[tuple[dict, float]], now: float, pos: tuple[float, float]) -> list[dict]:
        """near: the unclaimed (marker, distance) pairs within `away` of this fix, nearest first, on the floor you're on. pos:
        where you are. Returns the markers to claim now."""
        out = []
        for mid, (m, stopped) in list(self.seen.items()):
            if np.hypot(m["x"] - pos[0], m["y"] - pos[1]) > self.away:
                del self.seen[mid]
                if stopped:
                    out.append(m)
        self.spared &= {m["id"] for m, _ in near}
        m, d = next((n for n in near if n[0]["id"] not in self.spared), ({"id": None}, np.inf))
        if not self.stood or self.stood[2] != m["id"] or np.hypot(pos[0] - self.stood[0][0], pos[1] - self.stood[0][1]) > self.still:
            self.stood = pos, now, m["id"]
        if d <= self.at:
            s, standing = self.seen.get(m["id"]), now - self.stood[1]
            if not s:
                s = self.seen[m["id"]] = [m, False]
            elif category(m) == "oculi":  # the second fix here: one alone may be a jump
                s[1] = True
            s[1] |= standing >= self.stop
            if standing >= self.dwell:
                del self.seen[m["id"]]
                out.append(m)
        return out
