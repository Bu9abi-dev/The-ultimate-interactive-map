"""Find the player's position on the big map from a minimap crop.

SIFT features of the whole map are computed once and cached (the index). Each frame matches the minimap's features:
- local: against the index's features around the last known position (fast, used every frame once we have a fix).
- global: against all of them (slower, used to get the first fix or after teleporting).
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import cv2
import numpy as np

MIN_INLIERS = 10


@dataclass
class Fix:
    x: float  # map pixel coords
    y: float
    scale: float  # map px per minimap px
    inliers: int
    is_global: bool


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


CELL = 256  # map px: the index is sorted into a grid of these, so the features around a spot are a few slices away
RATIO = 0.75  # Lowe's test: a match counts when it is this much closer than the runner-up


class MinimapTracker:
    def __init__(self, map_bgr, cache_path: str | None = None, shape: tuple[int, int] | None = None, progress=None):
        """map_bgr: the map image, or a function that loads it. With shape (height, width) it is read beside the cached
        index, not before it: reading the image took as long as everything else at startup.
        progress(stage: str, fraction: float) is called while building, for a UI progress bar."""
        self._progress = progress or (lambda stage, frac: None)
        self.sift = cv2.SIFT_create()
        self.last: Fix | None = None
        self.shape = tuple(shape or map_bgr.shape[:2])
        with ThreadPoolExecutor(1) as pool:
            gray = pool.submit(self._gray, map_bgr)
            xy, desc = self._load(cache_path) or self._build(gray.result(), cache_path)
            self._progress("Building search index", 0.97)
            gw = self.shape[1] // CELL + 1
            cell = (xy[:, 1] // CELL).astype(np.int64) * gw + (xy[:, 0] // CELL).astype(np.int64)
            order = np.argsort(cell, kind="stable")
            self._kp_xy, self._desc, self._gw = xy[order], desc[order], gw  # desc stays uint8: a quarter of float32's memory
            self._starts = np.searchsorted(cell[order], np.arange((self.shape[0] // CELL + 1) * gw + 1))
            # FLANN copies what it is given, so the float32 version is not kept. Not FlannBasedMatcher: that holds a third copy
            self._flann = cv2.flann_Index(self._desc.astype(np.float32), dict(algorithm=1, trees=4))
            self.map_gray = gray.result()  # the whole map as prep() gives it, for looking at a place directly
        self._progress("Ready", 1.0)

    @staticmethod
    def _gray(map_bgr):
        img = map_bgr() if callable(map_bgr) else map_bgr
        return cv2.createCLAHE(2.0, (8, 8)).apply(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))  # its own CLAHE: one keeps its last image's buffers

    # ---------- the index (cached, it takes a while on the real map) ----------
    def _load(self, cache_path):
        if not cache_path or not os.path.exists(cache_path):
            return None
        self._progress("Loading cached map index", 0.5)
        d = np.load(cache_path)
        if "seamless" not in d or d["shape"].tolist() != list(self.shape):  # an older version's index, or another map size
            return None
        return d["xy"], d["desc"]

    def _build(self, gray, cache_path):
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
        xy = np.concatenate(xy_all) if xy_all else np.empty((0, 2), np.float32)
        desc = np.concatenate(desc_all) if desc_all else np.empty((0, 128), np.uint8)
        if cache_path:
            tmp = cache_path + ".tmp.npz"  # closing the app mid-write must not leave a broken index behind
            np.savez_compressed(tmp, xy=xy, desc=desc, shape=np.array(self.shape), seamless=1)
            os.replace(tmp, cache_path)
        return xy, desc

    # ---------- matching ----------
    def locate(self, minimap_bgr: np.ndarray) -> Fix | None:
        feats = features(minimap_bgr)
        if not feats:
            return None
        fix = self.last and self._local(feats, self.last) or self._global(feats)
        if fix:
            self.last = fix
        return fix

    def reset(self):
        self.last = None

    def relocate(self, x: float, y: float, scale: float | None = None):
        """Search around (x, y) next frame, e.g. a spot the user clicked on the map. Falls back to the
        whole map by itself when nothing matches there."""
        s = scale or (self.last.scale if self.last else 0.83)  # 0.83: usual map px per 1080p minimap px
        self.last = Fix(float(x), float(y), s, 0, False)

    def _solve(self, src_pts, dst_pts, mm_size) -> tuple[float, float, float, int] | None:
        if len(src_pts) < MIN_INLIERS:
            return None
        M, inl = cv2.estimateAffinePartial2D(src_pts, dst_pts, method=cv2.RANSAC, ransacReprojThreshold=4.0)
        if M is None or int(inl.sum()) < MIN_INLIERS:
            return None
        c = mm_size / 2
        x, y = M @ np.array([c, c, 1.0])
        return float(x), float(y), float(np.hypot(M[0, 0], M[1, 0])), int(inl.sum())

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
        d2 = self._desc[near].astype(np.float32)
        dist = d1 @ d2.T  # squared distance of every pair at once, built in place
        dist *= -2
        dist += (d1 * d1).sum(1)[:, None]
        dist += (d2 * d2).sum(1)[None, :]
        rows = np.arange(len(d1))
        best = dist.argmin(1)
        a = dist[rows, best]
        dist[rows, best] = np.inf  # then the minimum is the runner-up
        good = a < RATIO ** 2 * dist.min(1)
        res = self._solve(pts[good], self._kp_xy[near[best[good]]], size)
        return Fix(*res, False) if res else None

    def _global(self, feats) -> Fix | None:
        pts, d1, size = feats
        if len(self._desc) < 2:
            return None
        idx, dist = self._flann.knnSearch(d1, 2, params=dict(checks=64))  # squared distances, nearest first
        good = dist[:, 0] < RATIO ** 2 * dist[:, 1]
        res = self._solve(pts[good], self._kp_xy[idx[good, 0]], size)
        return Fix(*res, True) if res else None


# The player arrow at 1080p, pointing north, around its centre: tip, right wing, tail plug, left wing. Measured on game footage.
_ARROW = np.array([[0, -13], [11, 7], [4.5, 6], [2.5, 9], [-2.5, 9], [-4.5, 6], [-11, 7]])
_ARROW_STEP = 10  # degrees between templates; the angle in between is interpolated
_ARROW_MIN = 0.7  # match score: the arrow gets 0.9 or more


def _arrow_template(deg: float) -> np.ndarray:
    a = np.radians(deg)
    pts = _ARROW @ np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]]) + 16
    return cv2.fillPoly(np.zeros((33, 33), np.uint8), [(pts * 16).round().astype(np.int32)], 255, cv2.LINE_AA, 4)


_ARROWS = [_arrow_template(d) for d in range(0, 360, _ARROW_STEP)]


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
    s = [float(cv2.matchTemplate(cyan, t, cv2.TM_CCOEFF_NORMED).max()) for t in _ARROWS]
    i = int(np.argmax(s))
    if s[i] < _ARROW_MIN:
        return None
    a, b, d = s[i - 1], s[i], s[(i + 1) % len(s)]
    return (i + 0.5 * (a - d) / (a - 2 * b + d or 1)) * _ARROW_STEP % 360


MINIMAP_RECT_1080P = (59, 15, 218, 218)


def minimap_rect(height: int, rect_1080p=MINIMAP_RECT_1080P) -> tuple[int, int, int, int]:
    """Where the minimap is in a game frame this high: (x, y, w, h). Rect is in 1920x1080 client coords, scaled by height.

    Default rect is the keyboard/mouse UI layout (same numbers cvAutoTrack uses)."""
    return tuple(int(round(v * height / 1080)) for v in rect_1080p)


def crop_minimap(frame: np.ndarray, rect_1080p=MINIMAP_RECT_1080P) -> np.ndarray:
    """Crop the minimap from a game frame."""
    x, y, w, h = minimap_rect(frame.shape[0], rect_1080p)
    return frame[y:y + h, x:x + w]
