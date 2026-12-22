"""Find the player's position on the big map from a minimap crop.

Two stages:
- local: SIFT-match the minimap against the map's features around the last known
  position (fast, used every frame once we have a fix).
- global: match against precomputed features of the whole map (slow, used to get
  the first fix or after teleporting).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import cv2
import numpy as np

MIN_INLIERS = 10
SURE_INLIERS = 25  # fewer from the index than this: scan the map image itself too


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


class MinimapTracker:
    def __init__(self, map_bgr: np.ndarray, cache_path: str | None = None, global_scale: float = 1.0, progress=None):
        """progress(stage: str, fraction: float) is called while building, for a UI progress bar."""
        self._progress = progress or (lambda stage, frac: None)
        # global_scale 1.0: at 0.5 the real map lost too many features (2/8 real screenshots found vs 8/8)
        self.map_gray = prep(map_bgr)
        self.sift = cv2.SIFT_create()
        self.global_scale = global_scale
        self.last: Fix | None = None
        self._kp_xy, self._desc = self._load_or_build_global(cache_path)
        self._progress("Building search index", 0.97)
        self._flann = cv2.FlannBasedMatcher(dict(algorithm=1, trees=4), dict(checks=64))
        self._flann.add([self._desc])
        self._flann.train()
        self._progress("Ready", 1.0)

    # ---------- global features (cached, they take a while on the real map) ----------
    def _load_or_build_global(self, cache_path):
        if cache_path and os.path.exists(cache_path):
            self._progress("Loading cached map index", 0.5)
            d = np.load(cache_path)
            if d["shape"].tolist() == list(self.map_gray.shape) and float(d["gscale"]) == self.global_scale and "clahe" in d:
                return d["xy"], d["desc"]
        small = self.map_gray if self.global_scale == 1 else cv2.resize(
            self.map_gray, None, fx=self.global_scale, fy=self.global_scale, interpolation=cv2.INTER_AREA)
        xy_all, desc_all = [], []
        tile = 1024  # SIFT on tiles keeps memory sane and gives the UI fine-grained progress
        starts = [(x0, y0) for y0 in range(0, small.shape[0], tile) for x0 in range(0, small.shape[1], tile)]
        for i, (x0, y0) in enumerate(starts):
            self._progress(f"Indexing map features · tile {i + 1} of {len(starts)}", 0.95 * i / len(starts))
            kp, desc = self.sift.detectAndCompute(small[y0:y0 + tile + 32, x0:x0 + tile + 32], None)
            if not kp:  # flat ocean tiles have no features
                continue
            xy_all.append(np.array([(k.pt[0] + x0, k.pt[1] + y0) for k in kp], np.float32))
            desc_all.append(desc)
        xy = np.concatenate(xy_all) / self.global_scale
        desc = np.concatenate(desc_all)
        if cache_path:
            tmp = cache_path + ".tmp.npz"  # closing the app mid-write must not leave a broken index behind
            np.savez_compressed(tmp, xy=xy, desc=desc, shape=np.array(self.map_gray.shape), gscale=self.global_scale, clahe=1)
            os.replace(tmp, cache_path)
        return xy, desc

    # ---------- matching ----------
    def locate(self, minimap_bgr: np.ndarray) -> Fix | None:
        mm = prep(minimap_bgr)
        if self.last is not None:
            fix = self._local(mm, self.last)
            if fix:
                self.last = fix
                return fix
        fix = self._global(mm)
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

    def _local(self, mm, last: Fix) -> Fix | None:
        r = int(mm.shape[0] * last.scale * 1.5)
        H, W = self.map_gray.shape
        x0, y0 = max(0, int(last.x) - r), max(0, int(last.y) - r)
        x1, y1 = min(W, int(last.x) + r), min(H, int(last.y) + r)
        if x1 - x0 < 16 or y1 - y0 < 16:
            return None
        kp1, d1 = self.sift.detectAndCompute(mm, minimap_mask(mm.shape[0]))
        if d1 is None:
            return None
        # the index already has this area's features: finding them again every frame took over half of tracking's CPU
        near = np.flatnonzero(((self._kp_xy >= (x0, y0)) & (self._kp_xy < (x1, y1))).all(axis=1))
        res = self._match(kp1, d1, self._kp_xy[near], self._desc[near], mm.shape[0])
        if not res or res[3] < SURE_INLIERS:  # the index has gaps along its tile seams
            kp2, d2 = self.sift.detectAndCompute(self.map_gray[y0:y1, x0:x1], None)
            xy = np.float32([(k.pt[0] + x0, k.pt[1] + y0) for k in kp2]).reshape(-1, 2)
            res = max(res, self._match(kp1, d1, xy, d2, mm.shape[0]), key=lambda m: m[3] if m else 0)
        return Fix(*res, False) if res else None

    def _match(self, kp1, d1, xy2, d2, mm_size):
        if d2 is None or len(d2) < 2:
            return None
        good = _ratio_matches(cv2.BFMatcher().knnMatch(d1, d2, k=2))
        return self._solve(np.float32([kp1[m.queryIdx].pt for m in good]), xy2[[m.trainIdx for m in good]] if good else xy2[:0], mm_size)

    def _global(self, mm) -> Fix | None:
        kp1, d1 = self.sift.detectAndCompute(mm, minimap_mask(mm.shape[0]))
        if d1 is None or len(kp1) < MIN_INLIERS:
            return None
        good = _ratio_matches(self._flann.knnMatch(d1, k=2))
        src = np.float32([kp1[m.queryIdx].pt for m in good])
        dst = self._kp_xy[[m.trainIdx for m in good]] if good else np.empty((0, 2), np.float32)
        res = self._solve(src, dst, mm.shape[0])
        return Fix(res[0], res[1], res[2], res[3], True) if res else None


def _ratio_matches(knn, ratio=0.75):
    return [p[0] for p in knn if len(p) == 2 and p[0].distance < ratio * p[1].distance]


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


def crop_minimap(frame_bgr: np.ndarray, rect_1080p=MINIMAP_RECT_1080P) -> np.ndarray:
    """Crop the minimap from a game frame. Rect is in 1920x1080 client coords, scaled by height.

    Default rect is the keyboard/mouse UI layout (same numbers cvAutoTrack uses)."""
    h = frame_bgr.shape[0]
    s = h / 1080
    x, y, w, hh = (int(round(v * s)) for v in rect_1080p)
    return frame_bgr[y:y + hh, x:x + w]
