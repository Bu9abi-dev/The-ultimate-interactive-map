"""Find the player's position on the big map from a minimap crop.

While you walk, the minimap is laid over the map around your last position and the best fitting place is taken (_see).
That compares all the art, so it also works where there is little to recognise. When it doesn't fit any more:
- SIFT features of the whole map are computed once and cached (the index). The minimap's are matched against the ones
  around the last known position, then against all of them (the first fix, or after teleporting).
- _look_around: laid over a wider area, and at the minimap's other zooms.

Underground the game draws that floor's own art over a dimmed surface. So the minimap is also laid over what each floor
nearby would look like, which tells the floor you are on as well. _anywhere finds you on a floor from nothing.
"""
from __future__ import annotations

import glob
import os
import time
import zipfile
from dataclasses import dataclass, replace

import cv2
import numpy as np

from .gate import DRAWN_N, N_BOX
from .tiles import read_image

MIN_INLIERS = 10


@dataclass
class Fix:
    x: float  # map pixel coords
    y: float
    scale: float  # map px per minimap px
    inliers: int
    is_global: bool
    floor: int = 0  # id of the underground / other floor you are on, 0: the surface
    turn: float = 0.0  # radians the minimap is turned by: 0 unless it's set to turn with the camera


_CLAHE = cv2.createCLAHE(2.0, (8, 8))


def prep(img: np.ndarray) -> np.ndarray:
    """Gray + local contrast boost: the minimap is tinted/darker than the map art, CLAHE evens that out."""
    return _CLAHE.apply(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img)


def minimap_mask(size: int) -> np.ndarray:
    """Ring mask: drop the frame edge and the player arrow/view cone in the centre."""
    m = np.zeros((size, size), np.uint8)
    c = size // 2
    cv2.circle(m, (c, c), int(size * 0.46), 255, -1)
    cv2.circle(m, (c, c), int(size * 0.12), 0, -1)
    return m


_SIFT = cv2.SIFT_create()
_seen = None, None


def features(minimap_bgr: np.ndarray):
    """The minimap's SIFT features (points, descriptors, its size), or None: the costly part of a frame. The last
    picture's are kept, so trying it on several maps finds them once."""
    global _seen
    if _seen[0] is not minimap_bgr:
        mm = prep(minimap_bgr)
        kp, desc = _SIFT.detectAndCompute(mm, minimap_mask(mm.shape[0]))
        _seen = minimap_bgr, None if desc is None or len(kp) < MIN_INLIERS else (cv2.KeyPoint_convert(kp), desc, mm.shape[0])
    return _seen[1]


VIEW = 109  # the minimap is laid over the map at this size
VIEW_MASK = np.zeros((VIEW, VIEW), np.float32)  # without the arrow, and the rim, where the scene behind shows through
cv2.circle(VIEW_MASK, (VIEW // 2, VIEW // 2), int(VIEW * 0.40), 1, -1)
cv2.circle(VIEW_MASK, (VIEW // 2, VIEW // 2), int(VIEW * 0.12), 0, -1)
STEP, NEAR = 8, 20  # map px: more than you walk between two frames, and more than you glide or fall
WIDE = 182  # map px across the minimap, usually
ZOOMS = 1, 1 / 2, 1 / 3  # the game shows less of the map in some places: half in a palace, a third in Mondstadt's city
SMALL = 54  # the minimap is this wide in the small pictures of the floors
ROUGH = 40  # and this wide when it is laid over the whole map (see search)
DARK = 0.52  # brightness next to the map's own (see _by_light): 0.25 to 0.45 around a cave, 0.6 to 1.2 on the surface


def even(img: np.ndarray, s: float = 6) -> np.ndarray:
    """Local contrast brought to the same level everywhere: tint, dimming and the view cone no longer matter."""
    d = img.astype(np.float32)
    d -= cv2.GaussianBlur(d, (0, 0), s)
    return d / (np.sqrt(cv2.GaussianBlur(d * d, (0, 0), s)) + 3)


def icons(minimap_bgr: np.ndarray) -> np.ndarray:
    """255 where an icon or a pin covers the minimap: white lines, the dark next to them and whatever they enclose.
    Hardly anything on the map is that white (0.3% of Teyvat). Always 218 px wide, which is what the sizes here are for."""
    mm = cv2.resize(minimap_bgr, (218, 218), interpolation=cv2.INTER_AREA)
    b, g, r = cv2.split(mm)  # OpenCV's minimum: numpy's took half of all the time tracking needs
    lo, hi = cv2.min(cv2.min(b, g), r), cv2.max(cv2.max(b, g), r)
    white = (lo > 200).astype(np.uint8)
    dark = ((hi < 100) & (hi - lo < 40)).astype(np.uint8)
    box = lambda n: np.ones((n, n), np.uint8)
    m = cv2.morphologyEx(white | dark & cv2.dilate(white, box(9)), cv2.MORPH_CLOSE, box(5))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, box(3))
    outlines, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(m, [o for o in outlines if max(cv2.boundingRect(o)[2:]) < 60], -1, 1, -1)
    return cv2.dilate(m, box(5)) * 255


def lay_over(view: np.ndarray, seen: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """How alike `seen` looks at every place in `view` (both from even()): 1 is the same, -1 where the map is empty."""
    # TM_CCOEFF_NORMED with a mask of zeros and ones, spelled out: OpenCV takes twice as long for the same numbers
    n = float(mask.sum())
    t = (seen - float((seen * mask).sum()) / n) * mask
    fit, mean, spread = (cv2.matchTemplate(a, b, cv2.TM_CCORR) for a, b in ((view, t), (view, mask), (view * view, mask)))
    spread -= mean * mean / n
    empty = spread < 0.01 * n  # nothing drawn there: that would divide by almost 0. Calm sea has 0.02
    return np.where(empty, np.float32(-1), fit / np.sqrt(np.where(empty, 1, spread) * max(float((t * t).sum()), 1e-9)))


def _peak(v) -> float:
    """Where between three samples their top is, -0.5 to 0.5."""
    if len(v) != 3:
        return 0.0
    a, b, c = (float(t) for t in v)
    return 0.5 * (a - c) / (a - 2 * b + c) if a - 2 * b + c < 0 else 0.0


def dimmed(surface: np.ndarray) -> np.ndarray:
    """The surface around an underground floor, as dark as the game draws it (measured on a game screenshot)."""
    return cv2.convertScaleAbs(surface, alpha=0.23, beta=16)


def blend(floor: np.ndarray, alpha: np.ndarray, under: np.ndarray) -> np.ndarray:
    a = alpha.astype(np.float32) / 255
    return (floor * a + under * (1 - a)).astype(np.uint8)


def _best(parts, seen, mask, k: float) -> list:
    """Where `seen` fits best in each part (x0, y0, picture), two places each: [(score, x, y, map px across)], best first.
    k: map px per px of the pictures."""
    spots, half = [], seen.shape[0] / 2
    for x0, y0, img in parts:
        r = lay_over(img, seen, mask)
        for _ in range(2):
            _, top, _, (px, py) = cv2.minMaxLoc(r)
            spots.append((top, x0 + (px + half) * k, y0 + (py + half) * k, 2 * half * k))
            cv2.circle(r, (px, py), 4, -1, -1)
    return sorted(spots, reverse=True)


CELL = 256  # map px: the index is sorted into a grid of these, so the features around a spot are a few slices away
WORDS = 256  # and its descriptors by likeness into this many groups, so only the likely ones are compared (see _global)
BLOCK = 512  # map px: the gray map is kept in squares, so a place is read from one or two spots on the disk
RATIO = 0.75  # Lowe's test: a match counts when it is this much closer than the runner-up


def _read(path) -> dict:
    """What a .npz file holds; nothing when there is none or it's broken."""
    try:
        with np.load(path) as d:
            return dict(d)
    except (OSError, TypeError, ValueError, EOFError, zipfile.BadZipFile):
        return {}


def _apart(a: np.ndarray, b: np.ndarray, norm=None) -> np.ndarray:
    """Squared distance of every row of a to every row of b, less a's own length: enough to compare the b's by. norm: b's squared lengths."""
    d = a @ b.T
    d *= -2
    d += (b * b).sum(1) if norm is None else norm
    return d


class MinimapTracker:
    def __init__(self, map_bgr, cache_path: str | None = None, shape: tuple[int, int] | None = None, progress=None, floors=()):
        """map_bgr: the map image, or a function that loads it. With shape (height, width) it is
        only read when there's no saved index yet: reading it takes as long as everything else at startup.
        progress(stage: str, fraction: float) is called while building, for a UI progress bar.
        floors: underground layers [{id, x0, y0, x1, y1 (map px), path (image with alpha)}]."""
        self._progress = progress or (lambda stage, frac: None)
        self.sift = cv2.SIFT_create()
        self.last: Fix | None = None
        self._cover = None, None  # a minimap and its icons(), so they are looked for once a frame
        self.floor_seen, self._held = 0, 0  # what the last frames looked like, and how many: a new floor has to stay
        self._dark = False  # the floor in the last frame is a guess: nothing of it to be seen, only that it's dark
        self._missed = 0  # frames in a row without a match
        self._rest = 0  # frames until _anywhere may run again
        self._tries, self._wait, self._found = 0, 0, None  # for search(): how often it ran, frames until it may again, what it found
        self.floors = {f["id"]: f for f in floors}
        self._art = {}  # floor id -> (gray, alpha) in map px, only for floors you've been near
        self._small = None  # every floor as a small picture: [(x0, y0, picture)], made when first needed
        self.shape = tuple(shape or map_bgr.shape[:2])
        d, raw = self._open(cache_path) or self._save(cache_path, *self._build(map_bgr, cache_path))
        self._gw = self.shape[1] // CELL + 1
        self._kp_xy, self._starts = d["xy"], d["starts"]  # the features, by place
        self._at, self._word, self._word_starts, self._norm = d["at"], d["word"], d["word_starts"], d["norm"]  # _at: feature -> its row in _desc; the rest is for _global
        self._of = d["of"]  # and back
        n = len(raw) - 128 * len(self._kp_xy)
        self._blocks = raw[:n].reshape(-1, BLOCK, BLOCK)  # the whole map as prep() gives it, for looking at a place directly
        self._desc = raw[n:].reshape(-1, 128)
        self._progress("Ready", 1.0)

    @staticmethod
    def _gray(map_bgr):
        img = map_bgr() if callable(map_bgr) else map_bgr
        return cv2.createCLAHE(2.0, (8, 8)).apply(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))  # its own CLAHE: one keeps its last image's buffers

    # ---------- the index (cached, it takes a while on the real map) ----------
    def _open(self, cache_path):
        """The saved index: its small parts, and the big one (the gray map and the descriptors) as a file that Windows reads
        a piece of when it's needed. In memory it took 300 MB, and seconds at every start."""
        d = _read(cache_path)
        if "words" not in d or d["shape"].tolist() != list(self.shape):  # none, an older version's, or another map size
            return None
        self._progress("Loading cached map index", 0.5)
        big = cache_path + "." + str(d["words"])
        try:
            raw = np.memmap(big, np.uint8, "r")
        except (OSError, ValueError):
            return None
        for old in set(glob.glob(glob.escape(cache_path) + ".*")) - {big}:  # Windows keeps one in use from being deleted
            try:
                os.remove(old)
            except OSError:
                pass
        return (d, np.asarray(raw)) if len(raw) == int(d["size"]) else None

    def _save(self, cache_path, gray, xy, desc):
        """Sorts the index, and writes it if there's a place for it. Gives what _open() does."""
        self._progress("Building search index", 0.97)
        cell = (xy[:, 1] // CELL).astype(np.int64) * (self.shape[1] // CELL + 1) + (xy[:, 0] // CELL).astype(np.int64)
        order = np.argsort(cell, kind="stable")
        xy, desc = xy[order], desc[order]
        some = desc[np.random.default_rng(0).permutation(len(desc))[:30000]].astype(np.float32)
        k = min(WORDS, len(some))
        word = cv2.kmeans(some, k, None, (3, 8, 0), 1, cv2.KMEANS_RANDOM_CENTERS)[2] if k else np.empty((0, 128), np.float32)
        likest = np.concatenate([_apart(desc[i:i + 4096].astype(np.float32), word).argmin(1) for i in range(0, len(desc), 4096)]) if k else np.empty(0, np.int64)
        order = np.argsort(likest, kind="stable")
        at = np.empty(len(desc), np.int32)
        at[order] = np.arange(len(desc))
        blocks = np.zeros((*(-(-n // BLOCK) for n in gray.shape), BLOCK, BLOCK), np.uint8)
        for y in range(blocks.shape[0]):
            for x in range(blocks.shape[1]):
                part = gray[y * BLOCK:(y + 1) * BLOCK, x * BLOCK:(x + 1) * BLOCK]
                blocks[y, x, :part.shape[0], :part.shape[1]] = part
        raw = np.concatenate([blocks.ravel(), desc[order].ravel()])
        d = dict(xy=xy, starts=np.searchsorted(np.sort(cell), np.arange((self.shape[0] // CELL + 1) * (self.shape[1] // CELL + 1) + 1)), at=at, of=order.astype(np.int32), word=word,
                 word_starts=np.searchsorted(likest[order], np.arange(k + 1)), norm=(desc[order].astype(np.float32) ** 2).sum(1),
                 shape=np.array(self.shape), size=len(raw), words=f"{time.time_ns():x}")
        if not cache_path:
            return d, raw
        try:
            raw.tofile(cache_path + "." + d["words"])  # a new name each time: an open file can't be written over
            tmp = cache_path + ".tmp.npz"  # last, and in one step: closing the app mid-write must not leave a broken index behind
            np.savez(tmp, **d)
            os.replace(tmp, cache_path)
        except OSError:  # the disk is full: it works from memory, and tries again at the next start
            return d, raw
        return self._open(cache_path) or (d, raw)

    def _build(self, map_bgr, cache_path):
        """(the map in gray, its features' places, their descriptors)"""
        old = _read(cache_path)
        gray = self._gray(map_bgr)
        if "seamless" in old and old["shape"].tolist() == list(gray.shape):  # an older version's: the same features, saved another way
            self.shape = gray.shape
            return gray, old["xy"], old["desc"]
        self.shape = gray.shape
        xy_all, desc_all = [], []
        # SIFT on tiles keeps memory sane and gives the UI fine-grained progress. Each is read with a margin and gives
        # only the features inside it: without that the index was thin along the tile edges, and every frame near one
        # had to find the map's features again.
        tile, margin = 1024, 96
        starts = [(x0, y0) for y0 in range(0, gray.shape[0], tile) for x0 in range(0, gray.shape[1], tile)]
        for i, (x0, y0) in enumerate(starts):
            self._progress(f"Indexing map features · tile {i + 1} of {len(starts)}", 0.95 * i / len(starts))
            ax, ay = max(0, x0 - margin), max(0, y0 - margin)
            kp, desc = self.sift.detectAndCompute(gray[ay:y0 + tile + margin, ax:x0 + tile + margin], None)
            if not kp:  # flat ocean tiles have no features
                continue
            pts = cv2.KeyPoint_convert(kp) + np.float32((ax, ay))
            own = (pts[:, 0] >= x0) & (pts[:, 0] < x0 + tile) & (pts[:, 1] >= y0) & (pts[:, 1] < y0 + tile)
            xy_all.append(pts[own])
            desc_all.append(desc[own].astype(np.uint8))  # SIFT gives whole numbers up to 255
        return gray, np.concatenate(xy_all) if xy_all else np.empty((0, 2), np.float32), np.concatenate(desc_all) if desc_all else np.empty((0, 128), np.uint8)

    # ---------- laying the minimap over the map ----------
    def floor_art(self, fid: int):
        """(gray, alpha) of a floor's image, scaled to map pixels. None if the file is missing or broken."""
        if fid not in self._art:
            f = self.floors[fid]
            try:
                img = read_image(f["path"], cv2.IMREAD_UNCHANGED)
            except OSError:
                img = None
            if img is not None and img.ndim == 3 and img.shape[2] == 4:
                img = cv2.resize(img, (max(1, round(f["x1"] - f["x0"])), max(1, round(f["y1"] - f["y0"]))), interpolation=cv2.INTER_AREA)
                img = cv2.cvtColor(img[..., :3], cv2.COLOR_BGR2GRAY), img[..., 3]
            else:
                img = None
            self._art[fid] = img
        return self._art[fid]

    def _piece(self, x0: int, y0: int, w: int, h: int) -> np.ndarray:
        """A part of the map in gray, black where the map ends."""
        out, wide = np.zeros((h, w), np.uint8), -(-self.shape[1] // BLOCK)
        for by in range(max(y0, 0) // BLOCK, -(-min(y0 + h, self.shape[0]) // BLOCK)):
            for bx in range(max(x0, 0) // BLOCK, -(-min(x0 + w, self.shape[1]) // BLOCK)):
                x, y = bx * BLOCK - x0, by * BLOCK - y0  # the block's corner in out
                ax, ay, ex, ey = max(x, 0), max(y, 0), min(x + BLOCK, w), min(y + BLOCK, h)
                out[ay:ey, ax:ex] = self._blocks[by * wide + bx, ay - y:ey - y, ax - x:ex - x]
        return out

    def _floors_near(self, x: float, y: float, r: float) -> list[int]:
        return [i for i, f in self.floors.items() if f["x0"] < x + r and f["x1"] > x - r and f["y0"] < y + r and f["y1"] > y - r]

    def _small_floors(self) -> list:
        """Every floor over the dimmed surface, small. Takes 2 to 3 seconds, once."""
        out, pad = [], int(WIDE * 0.6)  # so the minimap still fits with you at the floor's edge
        for i, f in self.floors.items():
            known = i in self._art
            art = self.floor_art(i)
            if art:
                h, w = art[0].shape
                x0, y0 = round(f["x0"]) - pad, round(f["y0"]) - pad
                img = dimmed(self._piece(x0, y0, w + 2 * pad, h + 2 * pad))
                img[pad:pad + h, pad:pad + w] = blend(*art, img[pad:pad + h, pad:pad + w])
                out.append((x0, y0, even(cv2.resize(img, None, fx=SMALL / WIDE, fy=SMALL / WIDE, interpolation=cv2.INTER_AREA), 3)))
            if not known:
                del self._art[i]
        return out

    def _bare(self, mm_bgr: np.ndarray, size: int) -> tuple[np.ndarray, np.ndarray]:
        """The minimap in gray, `size` px wide, with icons and pins painted over, and the mask of what to compare."""
        if self._cover[0] is not mm_bgr:
            self._cover = mm_bgr, icons(mm_bgr)
        gray = cv2.resize(cv2.cvtColor(mm_bgr, cv2.COLOR_BGR2GRAY), (size, size), interpolation=cv2.INTER_AREA)
        cover = cv2.resize(self._cover[1], (size, size), interpolation=cv2.INTER_AREA)
        ring = VIEW_MASK if size == VIEW else cv2.resize(VIEW_MASK, (size, size), interpolation=cv2.INTER_NEAREST)
        mask = np.where(cover, np.float32(0), ring)
        if mask.sum() < 0.2 * ring.sum():  # too little left to tell a place by
            return gray, ring
        return cv2.inpaint(gray, cover, 2, cv2.INPAINT_TELEA), mask

    def _see(self, mm_bgr: np.ndarray, at: Fix, reach: float) -> tuple[Fix, float, float] | None:
        """Lays the minimap over the map around `at`, up to `reach` map px each way, once for the surface and once for
        each floor there. Returns the best place as a Fix, how alike it looks there (1: the same) and how alike the
        best other place looks. Compares all the art, so it also works where there is little to recognise."""
        n = mm_bgr.shape[0]
        k = at.scale * n / VIEW  # map px per px here
        m = max(1, int(np.ceil(reach / k)))
        w, mid = VIEW + 2 * m, (n / 2 + 0.5) * VIEW / n - 0.5
        turn = np.array([[np.cos(at.turn), -np.sin(at.turn)], [np.sin(at.turn), np.cos(at.turn)]]) * k
        corner = np.array([at.x, at.y]) - turn @ (mid + m, mid + m)

        def cut(img, x0=0.0, y0=0.0):  # that part of a map-px image, as the minimap would show it
            return cv2.warpAffine(img, np.column_stack([turn, corner - (x0, y0)]), (w, w), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)

        small, mask = self._bare(mm_bgr, VIEW)
        r = int(np.hypot(w, w) / 2 * k) + 2  # the piece of the map it can show, however it is turned
        x0, y0 = int(at.x) - r, int(at.y) - r
        seen, surface = even(small), cut(self._piece(x0, y0, 2 * r, 2 * r), x0, y0)
        views = {0: (surface, None)}
        for i in self._floors_near(at.x, at.y, n / 2 * at.scale + reach):
            art, f = self.floor_art(i), self.floors[i]
            if art is not None:
                alpha = cut(art[1], f["x0"], f["y0"])
                views[i] = blend(cut(art[0], f["x0"], f["y0"]), alpha, dimmed(surface)), alpha
        best = None
        for i, (view, alpha) in views.items():
            r = lay_over(even(view), seen, mask)
            _, top, _, (px, py) = cv2.minMaxLoc(r)
            score = top + 0.03 * (i == at.floor)  # don't flicker between two that look alike
            c = py + VIEW // 2, px + VIEW // 2
            if i and not alpha[c[0] - 6:c[0] + 7, c[1] - 6:c[1] + 7].any():  # a floor next to you, not the one under your feet
                score -= 0.1
            if best is None or score > best[0]:
                best = score, top, i, px, py, r
        _, top, floor, px, py, r = best
        d = np.array([px - m + _peak(r[py, max(px - 1, 0):px + 2]), py - m + _peak(r[max(py - 1, 0):py + 2, px])])
        x, y = turn @ d + (at.x, at.y)
        cv2.circle(r, (px, py), 5, -1, -1)
        if self.floors:
            floor = self._by_light(small, views, floor, at.floor, px, py)
        return Fix(float(x), float(y), at.scale, int(top * 50), False, floor, at.turn), top, float(r.max())

    def _by_light(self, small, views, floor, last, px, py) -> int:
        """Some floors are a small room, hidden under the player arrow. But the surface around it is dark all the same.
        Of any other floor there would be something to see: then it's only the game's screen that went dark."""
        here = lambda img: img[py:py + VIEW, px:px + VIEW]
        ring = VIEW_MASK > 0
        shown = {i: here(a) > 127 for i, (_, a) in views.items() if i}
        if not shown or (floor and (shown[floor] & ring).mean() > 0.01):
            return floor
        surface = here(views[0][0])
        use = ring & (surface > 50)
        if use.sum() < 200:  # the map itself is dark here: nothing to tell by
            return last if last in views else floor
        if np.median(small[use] / surface[use]) > DARK:
            return 0
        if last in shown:
            return last
        yy, xx = np.mgrid[:VIEW, :VIEW] - VIEW / 2
        far = {i: np.where(a, np.hypot(xx, yy), 1e9).min() for i, a in shown.items() if (a & ring).mean() <= 0.01}
        room = min(far, key=far.get, default=0)
        if not room or far[room] > VIEW * 0.12:
            return 0
        self._dark = True
        return room

    def _step(self, mm_bgr, last: Fix) -> Fix | None:
        """You a step further. So close by there is no rival to compare with, but the best spot must not be on the edge."""
        fix, score, _ = self._see(mm_bgr, last, STEP)
        return fix if score >= 0.4 and np.hypot(fix.x - last.x, fix.y - last.y) < STEP - 1 else None

    def _look(self, mm_bgr, at: Fix, reach: float, least: float) -> Fix | None:
        """None unless it is sure: over 948 wrong places none came to both of these, the right one nearly always does."""
        fix, score, other = self._see(mm_bgr, at, reach)
        return fix if score >= least and score - other >= 0.12 else None

    def _look_around(self, mm_bgr, last: Fix, reach: float) -> Fix | None:
        """Further from where you were, and also in case the game just switched the minimap to another zoom."""
        zooms = [z for z in (WIDE * z / mm_bgr.shape[0] for z in ZOOMS) if abs(z / last.scale - 1) > 0.1]
        found = [self._look(mm_bgr, last, reach, 0.25)] + [self._look(mm_bgr, replace(last, scale=z), reach, 0.35) for z in zooms]
        return max(filter(None, found), key=lambda f: f.inliers, default=None)

    def _anywhere(self, mm_bgr) -> Fix | None:
        """You from nothing, in the small pictures of all floors: for caves with too little in them for features.
        Takes about 0.5 s, so while it finds nothing it only runs every tenth time."""
        self._rest -= 1
        if not self.floors or self._rest > 0:
            return None
        if self._small is None:
            self._small = self._small_floors()
        spots = []
        for size, best in (SMALL, 6), (SMALL // 2, 16):  # shortcut: no third zoom, too few pixels; add it if a cave turns out to use it
            gray, mask = self._bare(mm_bgr, size)
            spots += _best(self._small, even(gray, 3), mask, WIDE / SMALL)[:best]
        fix = self._pick(mm_bgr, spots, 6)
        self._rest = 0 if fix else 10
        return fix

    def search(self, mm_bgr) -> Fix | None:
        """You from nothing, on the whole surface, by how it looks: for when locate() finds nothing. Cities are drawn
        up to 3x closer than our map's art, with other details, and pins can hide most of the rest, so no features match.
        Takes 1 to 3 s for one zoom, so it tries one per call and then waits longer and longer."""
        if heading(mm_bgr) is None:  # no player arrow: a menu or a loading screen. The place after it may well be on the map
            self._tries = self._wait = 0
            return None
        fix = self._found and self._look(mm_bgr, self._found, NEAR, 0.35)  # it has to repeat (TeleportGuard): no need to look everywhere again
        self._found = None
        if not fix:
            self._wait -= 1
            if self._wait > 0:
                return None
            zoom = ZOOMS[(2, 0, 1)[self._tries % 3]]  # cities first: the usual zoom had its chance with features
            self._tries += 1
            self._wait = min(self._tries // 3 * 10, 60)
            fix = self._pick(mm_bgr, self._rough(mm_bgr, zoom), 2 * WIDE * zoom / ROUGH, 0.6, 0.15)
        if fix:
            self.last = self._found = fix = replace(fix, is_global=True)
            self._missed = 0
        return fix

    def _rough(self, mm_bgr, zoom: float) -> list:
        """The six spots (score, x, y, scale) on the surface that look most like the minimap does at that zoom."""
        k = WIDE * zoom / ROUGH  # map px per px here
        gray, mask = self._bare(mm_bgr, ROUGH)
        s, step = 6 * ROUGH / VIEW, int(1024 * k)
        size = step + int((ROUGH + 8) * k)  # so that a spot on a seam is whole in one of the parts

        def parts():
            for y0 in range(-ROUGH, self.shape[0], step):
                for x0 in range(-ROUGH, self.shape[1], step):
                    img = self._piece(x0, y0, size, size)
                    if img[::8, ::8].std() > 3:  # else open sea
                        yield x0, y0, even(cv2.resize(img, None, fx=1 / k, fy=1 / k, interpolation=cv2.INTER_AREA), s)
        return _best(parts(), even(gray, s), mask, k)[:6]

    def _pick(self, mm_bgr, spots, reach: float, least: float = 0.4, lead: float = 0.12) -> Fix | None:
        """The spot that looks like the minimap up close too, if no other comes near it."""
        found = []
        for _, x, y, wide in spots:
            fix, score, _ = self._see(mm_bgr, Fix(x, y, wide / mm_bgr.shape[0], 0, True), reach)
            found.append((score, replace(fix, is_global=True)))
        score, fix = max(found, key=lambda f: f[0], default=(0, None))
        other = max((s for s, f in found if np.hypot(f.x - fix.x, f.y - fix.y) > 12), default=0)
        return fix if score >= least and score - other >= lead else None

    def _sure(self, mm_bgr, fix: Fix | None) -> Fix | None:
        """A match of a few points can be chance: it must look like the place too. Also tells the floor."""
        if fix is None:
            return None
        fix.floor = self.last.floor if self.last else 0
        seen, score, _ = self._see(mm_bgr, fix, 2)
        fix.floor = seen.floor
        return fix if score >= 0.25 else None

    # ---------- matching features ----------
    def locate(self, minimap_bgr: np.ndarray, quick: bool = False) -> Fix | None:
        """Where you were a moment ago first, then further and further away. quick: only near the last position, for when
        a menu is probably in the way."""
        self._cover, self._dark = (None, None), False
        last = self.last
        fix = None if last is None or self._missed else self._step(minimap_bgr, last)
        if not fix and quick:  # no features: finding those took more time in a menu than walking does
            fix = last and self._look(minimap_bgr, last, NEAR, 0.5)
        elif not fix:
            feats = features(minimap_bgr)
            fix = last and feats and self._sure(minimap_bgr, self._local(feats, last))
            if not fix:
                fix = last and self._look_around(minimap_bgr, last, min(NEAR + 8 * self._missed, 100)) \
                    or feats and self._sure(minimap_bgr, self._global(feats)) or self._anywhere(minimap_bgr)
        self._missed = 0 if fix else self._missed + 1
        if fix:
            self._tries = self._wait = 0
            new = last and last.inliers and fix.floor != last.floor and np.hypot(fix.x - last.x, fix.y - last.y) < 60
            self._held = self._held + 1 if new and fix.floor == self.floor_seen else 1
            self.floor_seen = fix.floor
            # The game shows the surface for a moment after a menu, wherever you are. And it fades to black and back for a
            # menu, a door or a cutscene, which looks like going underground: that takes longer to believe
            if new and self._held < (15 if self._dark else 4):
                fix.floor = last.floor
            self.last = fix
        return fix or None

    def reset(self):
        self.last, self._missed, self._found = None, 0, None
        self._tries = self._wait = 0

    def relocate(self, x: float, y: float, scale: float | None = None):
        """Search around (x, y) next frame, e.g. a spot the user clicked on the map. Falls back to the
        whole map by itself when nothing matches there."""
        s = scale or (self.last.scale if self.last else 0.83)  # 0.83: usual map px per 1080p minimap px
        self.last = Fix(float(x), float(y), s, 0, False)
        self._missed, self._rest, self._tries, self._wait = 10, 0, 0, 0  # a click is not that exact: look further around it

    def _solve(self, src_pts, dst_pts, mm_size) -> tuple[float, float, float, int, float] | None:
        if len(src_pts) < MIN_INLIERS:
            return None
        M, inl = cv2.estimateAffinePartial2D(src_pts, dst_pts, method=cv2.RANSAC, ransacReprojThreshold=4.0)
        if M is None or int(inl.sum()) < MIN_INLIERS:
            return None
        scale = float(np.hypot(M[0, 0], M[1, 0]))
        if not 0.1 < scale < 4:  # 4K to 540p is 0.14 to 1.7 with every zoom: this is a chance match
            return None
        c = mm_size / 2
        x, y = M @ np.array([c, c, 1.0])
        return float(x), float(y), scale, int(inl.sum()), float(np.arctan2(M[1, 0], M[0, 0]))

    def _near(self, x0, y0, x1, y1) -> np.ndarray:
        """Rows of the index inside a box of map px. A grid row's cells follow each other in the index: one slice each."""
        gx0, gx1 = max(0, x0 // CELL), min(self._gw - 1, (x1 - 1) // CELL)
        rows = range(max(0, y0 // CELL), min(len(self._starts) // self._gw, (y1 - 1) // CELL + 1))
        idx = np.concatenate([np.arange(self._starts[gy * self._gw + gx0], self._starts[gy * self._gw + gx1 + 1]) for gy in rows] or [np.empty(0, np.int64)])
        p = self._kp_xy[idx]
        return idx[(p[:, 0] >= x0) & (p[:, 0] < x1) & (p[:, 1] >= y0) & (p[:, 1] < y1)]

    def _local(self, feats, last: Fix) -> Fix | None:
        pts, d1, size = feats
        # the minimap's own footprint and half as much again: you can't walk out of that in a frame. A spot picked by
        # hand (relocate: no inliers yet) may be well off, so that looks three times as far
        r = int(size * last.scale * (0.75 if last.inliers else 1.5))
        near = self._near(int(last.x) - r, int(last.y) - r, int(last.x) + r, int(last.y) + r)
        if len(near) < 2:
            return None
        d2 = self._desc[self._at[near]].astype(np.float32)
        dist = _apart(d1, d2)
        dist += (d1 * d1).sum(1)[:, None]
        rows = np.arange(len(d1))
        best = dist.argmin(1)
        a = dist[rows, best]
        dist[rows, best] = np.inf  # then the minimum is the runner-up
        good = a < RATIO ** 2 * dist.min(1)
        res = self._solve(pts[good], self._kp_xy[near[best[good]]], size)
        return Fix(*res[:4], False, turn=res[4]) if res else None

    def _global(self, feats) -> Fix | None:
        pts, d1, size = feats
        if len(self._desc) < 2:
            return None
        # Only the two groups each one is likest to: finds as much as FLANN did, as fast, without its 160 MB and the second it took to start
        apart = _apart(d1, self._word)
        likest = np.argpartition(apart, 1, axis=1)[:, :2] if apart.shape[1] > 2 else np.tile(np.arange(apart.shape[1]), (len(d1), 1))
        best, second, row = np.full(len(d1), np.inf, np.float32), np.full(len(d1), np.inf, np.float32), np.zeros(len(d1), np.int64)
        for g in np.unique(likest):
            mine, a, b = np.flatnonzero((likest == g).any(1)), self._word_starts[g], self._word_starts[g + 1]
            if a == b:
                continue
            dist = _apart(d1[mine], self._desc[a:b].astype(np.float32), self._norm[a:b]) + (d1[mine] ** 2).sum(1)[:, None]
            i = np.arange(len(mine))
            k = dist.argmin(1)
            top = dist[i, k]
            dist[i, k] = np.inf  # then the minimum is the runner-up
            was = best[mine]
            second[mine] = np.where(top < was, np.minimum(was, dist.min(1)), np.minimum(second[mine], top))
            row[mine] = np.where(top < was, a + k, row[mine])
            best[mine] = np.minimum(was, top)
        good = best < RATIO ** 2 * second
        res = self._solve(pts[good], self._kp_xy[self._of[row[good]]], size)
        return Fix(*res[:4], True, turn=res[4]) if res else None


# The player arrow at 1080p, pointing north, around its centre: tip, right wing, tail plug, left wing. Measured on game footage.
_ARROW = np.array([[0, -13], [11, 7], [4.5, 6], [2.5, 9], [-2.5, 9], [-4.5, 6], [-11, 7]])
_ARROW_STEP = 10  # degrees between templates; the angle in between is interpolated
_ARROW_MIN = 0.7  # match score: the arrow gets 0.9 or more


def _arrow_template(deg: float) -> np.ndarray:
    a = np.radians(deg)
    pts = _ARROW @ np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]]) + 16
    return cv2.fillPoly(np.zeros((33, 33), np.uint8), [(pts * 16).round().astype(np.int32)], 255, cv2.LINE_AA, 4)


_ARROWS = [_arrow_template(d) for d in range(0, 360, _ARROW_STEP)]
_ARROW_FITS = np.float32(_ARROWS).reshape(len(_ARROWS), -1)
_ARROW_FITS -= _ARROW_FITS.mean(1, keepdims=True)
_ARROW_FITS = (_ARROW_FITS / np.linalg.norm(_ARROW_FITS, axis=1, keepdims=True)).T  # one column each, even and of length 1


def heading(minimap_bgr: np.ndarray) -> float | None:
    """Direction the player arrow points, degrees clockwise from north (map up), or None.

    Fits the whole arrow at every angle: its three corners are nearly alike and the tail plug fills the
    notch, so picking out single corners or dents flips to a wrong side."""
    h = minimap_bgr.shape[0]
    c, r = h / 2, h * 22 / 218  # room for the arrow to sit a few pixels off the centre
    lo, hi = int(c - r), int(c + r) + 1
    roi = cv2.resize(minimap_bgr[lo:hi, lo:hi], (45, 45), interpolation=cv2.INTER_AREA if h > 218 else cv2.INTER_LINEAR)
    blue, green, red = cv2.split(roi)
    cyan = cv2.subtract(cv2.min(blue, green), red)
    if cyan.max() < 60:
        return None
    # TM_CCOEFF_NORMED of every template at every place, in one product: a quarter of the time of 36 matchTemplate calls
    here = np.lib.stride_tricks.sliding_window_view(cyan.astype(np.float32), (33, 33)).reshape(-1, 33 * 33)
    fits = here @ _ARROW_FITS
    spread = (here * here).sum(1) - here.sum(1) ** 2 / here.shape[1]
    s = (fits / np.sqrt(np.maximum(spread, 1))[:, None]).max(0)
    i = int(np.argmax(s))
    if s[i] < _ARROW_MIN:
        return None
    a, b, d = (float(v) for v in (s[i - 1], s[i], s[(i + 1) % len(s)]))
    return (i + 0.5 * (a - d) / (a - 2 * b + d or 1)) * _ARROW_STEP % 360


MINIMAP_RECT_1080P = (59, 15, 218, 218)


def minimap_rect(height: int, rect_1080p=MINIMAP_RECT_1080P) -> tuple[int, int, int, int]:
    """Where the minimap is in a game frame this high: (x, y, w, h). Rect is in 1920x1080 client coords, scaled by height.

    Default rect is the keyboard/mouse UI layout (same numbers cvAutoTrack uses). find_minimap() finds it in any other."""
    return tuple(int(round(v * height / 1080)) for v in rect_1080p)


def crop_minimap(frame: np.ndarray, rect_1080p=MINIMAP_RECT_1080P) -> np.ndarray:
    """Crop the minimap from a game frame."""
    x, y, w, h = minimap_rect(frame.shape[0], rect_1080p)
    return frame[y:y + h, x:x + w]


CORNER_1080P = (0, 0, 460, 360)  # the part of the screen the minimap is in, whatever the layout
SIZES = range(140, 241, 4)  # the widths find_minimap() tries. A phone draws it larger: droid.py has its own


def find_minimap(corner: np.ndarray) -> tuple[float, float, float] | None:
    """Where the minimap is in this CORNER_1080P of a game frame, as (centre x, centre y, width) at 1080p, or None.

    The controller layout draws it smaller and somewhere else. The player arrow is in its centre and the N at its top, so
    the two of them give its place and size. On game footage, shrunk to 70 to 100%: the centre is at most 2.3 px off, the
    width 8.5, in every frame that shows the minimap."""
    w, h = CORNER_1080P[2:]
    img = corner if corner.shape[:2] == (h, w) else cv2.resize(corner, (w, h), interpolation=cv2.INTER_AREA)
    blue, green, red = cv2.split(img)
    cyan = cv2.subtract(cv2.min(blue, green), red)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    fine = np.maximum(gray - cv2.GaussianBlur(gray, (0, 0), 1.5), 0)  # like n_signature()
    best = 0.45, None  # without an N, chance gets this far
    most = SIZES[-1] // 7  # the player arrow, at the largest of them: 34 px in a minimap 240 wide
    for x, y, bw, bh, area in cv2.connectedComponentsWithStats((cyan > 90).astype(np.uint8))[2][1:]:
        if not (10 <= bw <= most and 10 <= bh <= most and area >= 60):
            continue
        cx, cy = x + bw / 2, y + bh / 2
        for size in SIZES:
            nw, nh = round((N_BOX[2] - N_BOX[0]) * size), round((N_BOX[3] - N_BOX[1]) * size)
            x0, y0 = round(cx - nw / 2) - 5, max(round(cy - (0.5 - N_BOX[1]) * size) - 5, 0)
            part = fine[y0:y0 + nh + 10, max(x0, 0):x0 + nw + 10]
            if x0 < 0 or part.shape[0] < nh or part.shape[1] < nw:
                continue
            _, score, _, at = cv2.minMaxLoc(cv2.matchTemplate(part, cv2.resize(DRAWN_N, (nw, nh), interpolation=cv2.INTER_AREA), cv2.TM_CCOEFF_NORMED))
            if score > best[0]:
                best = score, (cx, cy, size, x0 + at[0] + nw / 2, y0 + at[1])
    if best[1] is None:
        return None
    cx, cy, size, n_x, n_top = best[1]
    r, zoom = 26 * size / 218, 45 / 44 * 218 / size  # the arrow's templates are for this zoom, see heading()
    left, top = max(int(cx - r), 0), max(int(cy - r), 0)
    roi = cv2.resize(cyan[top:int(cy + r) + 1, left:int(cx + r) + 1], None, fx=zoom, fy=zoom, interpolation=cv2.INTER_AREA)
    if min(roi.shape) < 33:
        return None
    score, y = max((m[1], m[3][1]) for m in (cv2.minMaxLoc(cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED)) for t in _ARROWS))
    if score < 0.85:
        return None
    y = top + (y + 16.5) / zoom
    return n_x, y, (y - n_top) / (0.5 - N_BOX[1])
