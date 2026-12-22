"""Is the minimap on screen, and is a new position believable?

MinimapGate: when the game's map, inventory or another menu covers the minimap, the crop shows
something else and the tracker can "find" you in a wrong place. The minimap always draws a white "N"
at the top (minimap direction locked, the game's default). Its bright edges are the same whatever
terrain is behind them, so we learn that patch from frames that tracked well and compare each new
frame to it. On 8 real 1080p screenshots the minimap scores >= 0.41 (snow is the hardest) and
crops of anything else on screen <= 0.3.
If the N moves around (minimap set to rotate with the camera) the learned patch never settles and
the gate stays off: the teleport guard alone protects then.

TeleportGuard: a global (whole-map) match far from where you were is only taken once it repeats at
the same spot, so one chance match never throws you across the map.

Both are pure (numpy in, decision out) so they are unit tested with synthetic images.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

N_BOX = (0.43, 0.05, 0.57, 0.18)  # x0, y0, x1, y1 of the "N" in the minimap crop, as fractions
SIG_SIZE = (40, 36)  # patch resized to this, so every resolution compares alike


def n_signature(mm_bgr: np.ndarray) -> np.ndarray:
    """Bright fine detail (the N's strokes) of the top-centre patch, zero-mean, unit length."""
    h, w = mm_bgr.shape[:2]
    x0, y0, x1, y1 = N_BOX
    p = mm_bgr[int(h * y0):int(h * y1), int(w * x0):int(w * x1)]
    g = cv2.cvtColor(p, cv2.COLOR_BGR2GRAY) if p.ndim == 3 else p
    g = cv2.resize(g.astype(np.float32), SIG_SIZE, interpolation=cv2.INTER_AREA)
    s = np.maximum(g - cv2.GaussianBlur(g, (0, 0), 2), 0)  # white-on-anything: keep only what is brighter than around it
    s -= s.mean()
    n = float(np.linalg.norm(s))
    return s / n if n > 1e-6 else s


def _drawn_n() -> np.ndarray:
    """What n_signature() gives for the game's N: real minimaps are 0.29 (snow) to 0.8 alike, anything else at most 0.2."""
    k = 8
    img = np.zeros((SIG_SIZE[1] * k, SIG_SIZE[0] * k), np.uint8)
    cv2.polylines(img, [np.array([(14, 23), (14, 7), (27, 23), (27, 7)]) * k], False, 255, 3 * k, cv2.LINE_AA)
    s = cv2.resize(img, SIG_SIZE, interpolation=cv2.INTER_AREA).astype(np.float32)
    s = np.maximum(s - cv2.GaussianBlur(s, (0, 0), 2), 0)
    s -= s.mean()
    return s / np.linalg.norm(s)


DRAWN_N = _drawn_n()


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float((a * b).sum())


@dataclass
class MinimapGate:
    """learn() with crops that tracked well; visible() says True / False, or None while not sure yet."""
    threshold: float = 0.35  # below: not the minimap
    like_n: float = 0.25  # only learns from frames with something like an N there: the game's map can match too
    need: int = 6  # good frames before the gate switches on
    settle: float = 0.55  # median score of learned frames needed (a rotating minimap never gets there)
    hidden_frames: int = 2  # in a row before we call it hidden (a quest icon can cover the N for a frame)
    base: np.ndarray | None = None
    scores: list = field(default_factory=list)
    n: int = 0
    _miss: int = 0

    @property
    def armed(self) -> bool:
        return self.n >= self.need and bool(self.scores) and float(np.median(self.scores)) >= self.settle

    def learn(self, mm_bgr: np.ndarray):
        sig = n_signature(mm_bgr)
        if similarity(sig, DRAWN_N) < self.like_n:
            return
        if self.base is None:
            self.base = sig
        else:
            self.scores = (self.scores + [similarity(sig, self.base)])[-20:]
            w = max(1 / (self.n + 1), 0.02)  # plain mean at first, then slowly follows
            self.base = self.base * (1 - w) + sig * w
            self.base /= max(float(np.linalg.norm(self.base)), 1e-6)
        self.n += 1

    def score(self, mm_bgr: np.ndarray) -> float | None:
        return None if self.base is None else similarity(n_signature(mm_bgr), self.base)

    def visible(self, mm_bgr: np.ndarray) -> bool | None:
        if not self.armed:
            return None
        if self.score(mm_bgr) >= self.threshold:
            self._miss = 0
            return True
        self._miss += 1
        return False if self._miss >= self.hidden_frames else True

    def reset(self):
        self.base, self.scores, self.n, self._miss = None, [], 0, 0


@dataclass
class TeleportGuard:
    """accept(x, y, is_global, scale) -> bool. Local matches search around the last position, so they
    are taken as they come. A global match within `near` px of the last accepted position is just a
    re-find; one farther away must repeat `confirm` times in a row within `near` px of each other (and
    at a plausible minimap scale) before it is believed."""
    near: float = 60.0
    confirm: int = 2
    scale_tol: float = 0.3  # global fix scale off by more than 30% from the known one: not the minimap
    last: tuple[float, float] | None = None
    scale: float | None = None
    pending: list = field(default_factory=list)
    _odd_scale: int = 0

    def accept(self, x: float, y: float, is_global: bool, scale: float | None = None) -> bool:
        if not is_global:
            self.pending.clear()
            self._take(x, y, scale)
            return True
        zoomed = scale and self.scale and next((z for z in (1 / 3, 1 / 2, 2 / 3, 3 / 2, 2, 3) if abs(scale / self.scale / z - 1) < 0.1), None)
        if zoomed:  # the minimap's own zooms (ZOOMS in tracker.py), not some other map
            self.scale *= zoomed
        if scale and self.scale and abs(scale / self.scale - 1) > self.scale_tol:
            self.pending.clear()
            self._odd_scale += 1
            if self._odd_scale >= 20:  # resolution changed? forget the scale rather than reject forever
                self.scale = None
            return False
        self._odd_scale = 0
        if self.last and np.hypot(x - self.last[0], y - self.last[1]) <= self.near:
            self.pending.clear()
            self._take(x, y, scale)
            return True
        if self.pending and np.hypot(x - self.pending[-1][0], y - self.pending[-1][1]) > self.near:
            self.pending.clear()  # a different spot: start counting again
        self.pending.append((x, y))
        if len(self.pending) >= self.confirm:
            self.pending.clear()
            self._take(x, y, scale)
            return True
        return False

    def _take(self, x, y, scale):
        self.last = (x, y)
        if scale:
            jumped = self.scale is None or abs(scale / self.scale - 1) > self.scale_tol
            self.scale = scale if jumped else self.scale * 0.8 + scale * 0.2

    def reset(self, x: float | None = None, y: float | None = None):
        """Forget the position (Find me), or set it (picked on the map)."""
        self.last = None if x is None else (x, y)
        self.scale, self._odd_scale = None, 0
        self.pending.clear()
