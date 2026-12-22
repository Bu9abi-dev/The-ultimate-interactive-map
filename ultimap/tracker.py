"""Find the player's position on the big map from a minimap crop.

Two stages:
- local: SIFT-match the minimap against the map's features around the last known
  position (fast, used every frame once we have a fix).
- global: match against precomputed features of the whole map (slow, used to get
  the first fix or after teleporting).

Underground the game draws that floor's own art over a dimmed surface, so the index holds the art of every
floor too. Which floor you are on is read by drawing the minimap as each floor there would show it, and
taking the one that looks most like the real one.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, replace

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


VIEW = 109  # the minimap is laid over the map at this size
VIEW_MASK = np.zeros((VIEW, VIEW), np.float32)  # without the arrow, and the rim, where the scene behind shows through
cv2.circle(VIEW_MASK, (VIEW // 2, VIEW // 2), int(VIEW * 0.40), 1, -1)
cv2.circle(VIEW_MASK, (VIEW // 2, VIEW // 2), int(VIEW * 0.12), 0, -1)
STEP, NEAR = 8, 20  # map px: more than you walk between two frames, and more than you glide or fall
WIDE = 182  # map px across the minimap, usually
ZOOMS = 1, 1 / 2, 1 / 3  # the game shows less of the map in some places: half in a palace, a third in Mondstadt's city
SMALL = 54  # the minimap is this wide in the small pictures of the floors
DARK = 0.52  # brightness next to the map's own (see _by_light): 0.25 to 0.45 around a cave, 0.6 to 1.2 on the surface


def even(img: np.ndarray, s: float = 6) -> np.ndarray:
    """Local contrast brought to the same level everywhere: tint, dimming and the view cone no longer matter."""
    d = img.astype(np.float32)
    d -= cv2.GaussianBlur(d, (0, 0), s)
    return d / (np.sqrt(cv2.GaussianBlur(d * d, (0, 0), s)) + 3)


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


class MinimapTracker:
    def __init__(self, map_bgr: np.ndarray, cache_path: str | None = None, global_scale: float = 1.0, progress=None, floors=()):
        """progress(stage: str, fraction: float) is called while building, for a UI progress bar.
        floors: underground layers [{id, x0, y0, x1, y1 (map px), path (image with alpha)}]."""
        self._progress = progress or (lambda stage, frac: None)
        # global_scale 1.0: at 0.5 the real map lost too many features (2/8 real screenshots found vs 8/8)
        self.map_gray = prep(map_bgr)
        self.sift = cv2.SIFT_create()
        self.global_scale = global_scale
        self.last: Fix | None = None
        self._missed = 0  # frames in a row without a match
        self._floor = 0  # what the last frame looked like
        self._rest = 0  # frames until _anywhere may run again
        self._small = []  # every floor as a small picture: [(x0, y0, picture)]
        self.floors = {f["id"]: f for f in floors}
        self._art = {}  # floor id -> (gray, alpha) in map px, only for floors you've been near
        self._kp_xy, self._desc = self._load_or_build_global(cache_path)
        self._n_surface = len(self._kp_xy)  # features past these are the floors'
        if self.floors:
            xy, desc = self._floor_features(cache_path and cache_path.replace("map_", "floor_"))
            self._kp_xy, self._desc = np.concatenate([self._kp_xy, xy]), np.concatenate([self._desc, desc])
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

    def floor_art(self, fid: int):
        """(gray, alpha) of a floor's image, scaled to map pixels. None if the file is missing or broken."""
        if fid not in self._art:
            f = self.floors[fid]
            img = cv2.imread(f["path"], cv2.IMREAD_UNCHANGED)
            if img is not None and img.ndim == 3 and img.shape[2] == 4:
                img = cv2.resize(img, (max(1, round(f["x1"] - f["x0"])), max(1, round(f["y1"] - f["y0"]))), interpolation=cv2.INTER_AREA)
                img = cv2.cvtColor(img[..., :3], cv2.COLOR_BGR2GRAY), img[..., 3]
            else:
                img = None
            self._art[fid] = img
        return self._art[fid]

    def _floor_features(self, cache_path):
        """Features of every floor's art, over the dimmed surface like the game draws it. Fills _small on the way."""
        ids = sorted(self.floors)
        boxes = np.array([[i, *(self.floors[i][k] for k in ("x0", "y0", "x1", "y1"))] for i in ids], float)
        if cache_path and os.path.exists(cache_path):
            d = np.load(cache_path)
            if "small" in d and np.array_equal(d["boxes"], boxes):
                self._unpack(d["small"], d["spots"])
                return d["xy"], d["desc"]
        xy_all, desc_all = [np.empty((0, 2), np.float32)], [np.empty((0, 128), np.float32)]
        small, spots, pad = [np.empty(0, np.uint8)], [], int(WIDE * 0.6)
        for i, fid in enumerate(ids):
            self._progress(f"Indexing underground layers · {i + 1} of {len(ids)}", 0.95 + 0.02 * i / len(ids))
            art, f = self.floor_art(fid), self.floors[fid]
            self._art.clear()
            if art is None:
                continue
            gray, alpha = art
            h, w = gray.shape
            around = dimmed(cv2.getRectSubPix(self.map_gray, (w + 2 * pad, h + 2 * pad), (round(f["x0"]) + (w - 1) / 2, round(f["y0"]) + (h - 1) / 2)))
            floor = around[pad:pad + h, pad:pad + w] = blend(gray, alpha, around[pad:pad + h, pad:pad + w])
            tiny = cv2.resize(around, None, fx=SMALL / WIDE, fy=SMALL / WIDE, interpolation=cv2.INTER_AREA)
            small.append(tiny.ravel())
            spots.append((f["x0"] - pad, f["y0"] - pad, *tiny.shape))
            kp, desc = self.sift.detectAndCompute(prep(floor), cv2.dilate(alpha, np.ones((5, 5), np.uint8)))
            if kp:
                xy_all.append(np.float32([k.pt for k in kp]) + np.float32([f["x0"], f["y0"]]))
                desc_all.append(desc)
        xy, desc, small, spots = np.concatenate(xy_all), np.concatenate(desc_all), np.concatenate(small), np.array(spots).reshape(-1, 4)
        self._unpack(small, spots)
        if cache_path:
            tmp = cache_path + ".tmp.npz"
            np.savez_compressed(tmp, xy=xy, desc=desc, boxes=boxes, small=small, spots=spots)
            os.replace(tmp, cache_path)
        return xy, desc

    def _unpack(self, small, spots):
        at = 0
        for x0, y0, h, w in spots:
            n = int(h * w)
            self._small.append((x0, y0, even(small[at:at + n].reshape(int(h), int(w)), 3)))
            at += n

    def _near(self, x: float, y: float, r: float) -> list[int]:
        return [i for i, f in self.floors.items() if f["x0"] < x + r and f["x1"] > x - r and f["y0"] < y + r and f["y1"] > y - r]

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

        small = cv2.resize(cv2.cvtColor(mm_bgr, cv2.COLOR_BGR2GRAY), (VIEW, VIEW), interpolation=cv2.INTER_AREA)
        seen, surface = even(small), cut(self.map_gray)
        views = {0: (surface, None)}
        for i in self._near(at.x, at.y, n / 2 * at.scale + reach):
            art, f = self.floor_art(i), self.floors[i]
            if art is not None:
                alpha = cut(art[1], f["x0"], f["y0"])
                views[i] = blend(cut(art[0], f["x0"], f["y0"]), alpha, dimmed(surface)), alpha
        best = None
        for i, (view, alpha) in views.items():
            r = np.nan_to_num(cv2.matchTemplate(even(view), seen, cv2.TM_CCOEFF_NORMED, mask=VIEW_MASK), nan=-1, posinf=-1, neginf=-1)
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
        """Some floors are a small room, hidden under the player arrow. But the surface around it is dark all the same."""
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
        return min(shown, key=lambda i: np.where(shown[i], np.hypot(xx, yy), 1e9).min())

    # ---------- matching ----------
    def locate(self, minimap_bgr: np.ndarray, quick: bool = False) -> Fix | None:
        """Where you were a moment ago first, then further and further away. quick: only there, for when a menu is
        probably in the way."""
        last = self.last
        fix = None if last is None or self._missed else self._step(minimap_bgr, last)
        if not fix:
            mm = prep(minimap_bgr)
            fix = last and self._sure(minimap_bgr, self._local(mm, last))
            if not fix and not quick:
                fix = last and self._look_around(minimap_bgr, last, min(NEAR + 8 * self._missed, 100)) \
                    or self._sure(minimap_bgr, self._global(mm)) or self._anywhere(minimap_bgr)
        self._missed = 0 if fix else self._missed + 1
        if fix:
            if last and fix.floor not in (last.floor, self._floor) and np.hypot(fix.x - last.x, fix.y - last.y) < 60:
                self._floor, fix.floor = fix.floor, last.floor  # while a menu fades out the light is off: wait for a second frame
            else:
                self._floor = fix.floor
            self.last = fix
        return fix

    def _step(self, mm_bgr, last: Fix) -> Fix | None:
        """You a step further. So close by there is no rival to compare with, but the best spot must not be on the edge."""
        fix, score, _ = self._see(mm_bgr, last, STEP)
        return fix if score >= 0.4 and np.hypot(fix.x - last.x, fix.y - last.y) < STEP - 1 else None

    def _look(self, mm_bgr, at: Fix, reach: float) -> Fix | None:
        """None unless it is sure: over 948 wrong places none came to both of these, the right one nearly always does."""
        fix, score, other = self._see(mm_bgr, at, reach)
        return fix if score >= 0.25 and score - other >= 0.12 else None

    def _look_around(self, mm_bgr, last: Fix, reach: float) -> Fix | None:
        """Further from where you were, and also in case the game just switched the minimap to another zoom."""
        zooms = [z for z in (WIDE * z / mm_bgr.shape[0] for z in ZOOMS) if abs(z / last.scale - 1) > 0.1]
        found = [self._look(mm_bgr, replace(last, scale=z), reach) for z in (last.scale, *zooms)]
        return max(filter(None, found), key=lambda f: f.inliers, default=None)

    def _anywhere(self, mm_bgr) -> Fix | None:
        """You from nothing, in the small pictures of all floors: for caves with too little in them for features.
        Takes about 0.3 s, so while it finds nothing it only runs every tenth time."""
        self._rest -= 1
        if not self._small or self._rest > 0:
            return None
        n, gray = mm_bgr.shape[0], cv2.cvtColor(mm_bgr, cv2.COLOR_BGR2GRAY)
        found = []
        for size in (SMALL, SMALL // 2):  # shortcut: no third zoom, too few pixels; add it if a cave turns out to use it
            seen = even(cv2.resize(gray, (size, size), interpolation=cv2.INTER_AREA), 3)
            mask, k, spots = cv2.resize(VIEW_MASK, (size, size), interpolation=cv2.INTER_NEAREST), WIDE / SMALL, []
            for x0, y0, img in self._small:
                r = np.nan_to_num(cv2.matchTemplate(img, seen, cv2.TM_CCOEFF_NORMED, mask=mask), nan=-1, posinf=-1, neginf=-1)
                for _ in range(2):
                    _, top, _, (px, py) = cv2.minMaxLoc(r)
                    spots.append((top, x0 + (px + size / 2) * k, y0 + (py + size / 2) * k))
                    cv2.circle(r, (px, py), 4, -1, -1)
            for _, x, y in sorted(spots, reverse=True)[:16 if size < SMALL else 6]:
                fix, score, _ = self._see(mm_bgr, Fix(x, y, k * size / n, 0, True), 6)
                found.append((score, replace(fix, is_global=True)))
        score, fix = max(found, key=lambda f: f[0])
        other = max((s for s, f in found if np.hypot(f.x - fix.x, f.y - fix.y) > 12), default=0)
        ok = score >= 0.4 and score - other >= 0.12
        self._rest = 0 if ok else 10
        return fix if ok else None

    def _sure(self, mm_bgr, fix: Fix | None) -> Fix | None:
        """A match of a few points can be chance: it must look like the place too. Also tells the floor."""
        if fix is None:
            return None
        fix.floor = self.last.floor if self.last else 0
        seen, score, _ = self._see(mm_bgr, fix, 2)
        fix.floor = seen.floor
        return fix if score >= 0.2 else None

    def reset(self):
        self.last, self._missed = None, 0

    def relocate(self, x: float, y: float, scale: float | None = None):
        """Search around (x, y) next frame, e.g. a spot the user clicked on the map. Falls back to the
        whole map by itself when nothing matches there."""
        s = scale or (self.last.scale if self.last else 0.83)  # 0.83: usual map px per 1080p minimap px
        self.last = Fix(float(x), float(y), s, 0, False)
        self._missed, self._rest = 10, 0  # a click is not that exact: look further around it

    def _solve(self, src_pts, dst_pts, mm_size) -> tuple[float, float, float, int, float] | None:
        if len(src_pts) < MIN_INLIERS:
            return None
        M, inl = cv2.estimateAffinePartial2D(src_pts, dst_pts, method=cv2.RANSAC, ransacReprojThreshold=4.0)
        if M is None or int(inl.sum()) < MIN_INLIERS:
            return None
        scale = float(np.hypot(M[0, 0], M[1, 0]))
        if not 0.2 < scale < 4:  # 4K to 540p is 0.4 to 1.7: a chance match, and the next search window would be the whole map
            return None
        c = mm_size / 2
        x, y = M @ np.array([c, c, 1.0])
        return float(x), float(y), scale, int(inl.sum()), float(np.arctan2(M[1, 0], M[0, 0]))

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
            deep = near[near >= self._n_surface]
            xy, d2 = np.concatenate([xy, self._kp_xy[deep]]), self._desc[deep] if d2 is None else np.concatenate([d2, self._desc[deep]])
            res = max(res, self._match(kp1, d1, xy, d2, mm.shape[0]), key=lambda m: m[3] if m else 0)
        return Fix(*res[:4], False, turn=res[4]) if res else None

    def _match(self, kp1, d1, xy2, d2, mm_size):
        if d2 is None or len(d2) < 2:
            return None
        good = _ratio_matches(cv2.BFMatcher().knnMatch(d1, d2, k=4), xy2)
        return self._solve(np.float32([kp1[m.queryIdx].pt for m in good]), xy2[[m.trainIdx for m in good]] if good else xy2[:0], mm_size)

    def _global(self, mm) -> Fix | None:
        kp1, d1 = self.sift.detectAndCompute(mm, minimap_mask(mm.shape[0]))
        if d1 is None or len(kp1) < MIN_INLIERS:
            return None
        good = _ratio_matches(self._flann.knnMatch(d1, k=4), self._kp_xy)
        src = np.float32([kp1[m.queryIdx].pt for m in good])
        dst = self._kp_xy[[m.trainIdx for m in good]] if good else np.empty((0, 2), np.float32)
        res = self._solve(src, dst, mm.shape[0])
        return Fix(*res[:4], True, turn=res[4]) if res else None


def _ratio_matches(knn, xy, ratio=0.75):
    """Best matches clearly better than the runner-up somewhere else. The same spot drawn on two floors is no rival."""
    out = []
    for p in knn:
        rival = next((m for m in p[1:] if np.abs(xy[m.trainIdx] - xy[p[0].trainIdx]).max() > 6), None)
        if len(p) > 1 and (rival is None or p[0].distance < ratio * rival.distance):
            out.append(p[0])
    return out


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
