"""Terrain, as far as the map's picture shows it: water, cliff edges, roads, and a cave's halls. Bends route lines around it.

The map data has no walls or heights, so this is a reading of the art, not the truth. No Qt here: the app calls Terrain
from a thread of its own.
"""
from __future__ import annotations

import heapq
import json
import os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from math import ceil, hypot

import cv2
import numpy as np

from .routes import _d, through
from .tiles import TILE, read_image

CELL = 2  # map px per cost cell
BLOCK = 4  # tiles per side read at once
# what a step costs, in tenths of a step over open ground
OPEN, ROAD, EDGE, WATER, DIVE, WALL, VOID = 10, 7, 45, 35, 13, 60, 250
FONTAINE = (2, 5200, 3300, 6600, 5100)  # map id, x0, y0, x1, y1: you dive there, without stamina, as fast as you walk
USUAL = 1.3  # what a px of ordinary land costs, with its bumps: distances are measured in that, so only bad ground counts as longer
COARSE, REACH = 8, 192  # map px per cell and how far around a pin, when planning
BEYOND = 2  # farther than that: a guess, on the high side, so a route rather teleports than sets out over unseen ground
MARGIN = 60  # map px around a leg in which to look for a way round


def _disk(n: int):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n))


def read_water(hsv: np.ndarray, light: np.ndarray) -> np.ndarray:
    """Where the art has water: its teal, and smooth. Teal land has lines and shading."""
    teal = cv2.inRange(hsv, (89, 115, 55), (101, 200, 155))
    teal[cv2.morphologyEx(light, cv2.MORPH_GRADIENT, _disk(3)) >= 14] = 0
    return cv2.morphologyEx(cv2.morphologyEx(teal, cv2.MORPH_OPEN, _disk(5)), cv2.MORPH_CLOSE, _disk(5)) > 0


def read_art(img: np.ndarray, water: int = WATER) -> np.ndarray:
    """The map's picture (BGR, 1 px = 1 map px) as what a step costs there, one value per px."""
    hsv, lab = cv2.cvtColor(img, cv2.COLOR_BGR2HSV), cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    light = cv2.GaussianBlur(lab[..., 0], (3, 3), 0)
    ink = cv2.morphologyEx(light, cv2.MORPH_BLACKHAT, _disk(9)).astype(np.float32)  # cliffs are drawn with dark lines
    cost = OPEN + (EDGE - OPEN) * np.clip((ink - 10) / 25, 0, 1)
    # roads: long, thin and lighter than what's around them. Not the map's own border, which is salmon
    road = ((cv2.morphologyEx(light, cv2.MORPH_TOPHAT, _disk(15)) > 14) & (ink < 8) & (lab[..., 2] > 138) & (lab[..., 1] < 142)
            & (hsv[..., 1] < 150)).astype(np.uint8)
    _, label, stats, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(road, cv2.MORPH_OPEN, _disk(3)))
    w, h, area = stats[:, 2], stats[:, 3], stats[:, 4]
    long = np.maximum(w, h)
    keep = (long >= 30) & ((area < 9 * long) | (area < .3 * w * h))
    keep[0] = False
    cost[keep[label]] = ROAD
    cost[read_water(hsv, lab[..., 0])] = water
    cost[cv2.morphologyEx(cv2.inRange(img, (0, 0, 0), (45, 30, 26)), cv2.MORPH_OPEN, _disk(9)) > 0] = VOID  # past the edge of the world
    return cost.astype(np.uint8)


def curve(points: list[tuple[float, float]], step: float = 6) -> list[list[tuple[float, float]]]:
    """A soft line through the points (centripetal Catmull-Rom: no loops, hardly any overshoot), a piece per pair."""
    pts = [p for k, p in enumerate(points) if not k or p != points[k - 1]]
    pieces = {}
    if len(pts) > 1:
        ends = [(2 * pts[0][0] - pts[1][0], 2 * pts[0][1] - pts[1][1]), *pts, (2 * pts[-1][0] - pts[-2][0], 2 * pts[-1][1] - pts[-2][1])]
        for k in range(len(pts) - 1):
            p = np.array(ends[k:k + 4], np.float64)
            t = np.concatenate([[0], np.cumsum(np.sqrt(np.hypot(*np.diff(p, axis=0).T)))])
            n = max(1, ceil((t[2] - t[1]) ** 2 / step))
            s = np.linspace(t[1], t[2], n + 1)[:, None]
            a = [((t[i + 1] - s) * p[i] + (s - t[i]) * p[i + 1]) / (t[i + 1] - t[i]) for i in range(3)]
            b = [((t[i + 2] - s) * a[i] + (s - t[i]) * a[i + 1]) / (t[i + 2] - t[i]) for i in range(2)]
            c = ((t[2] - s) * b[0] + (s - t[1]) * b[1]) / (t[2] - t[1])
            pieces[pts[k], pts[k + 1]] = [tuple(q) for q in c.round(1).tolist()]
    return [pieces.get((a, b), [a, b]) for a, b in zip(points, points[1:])]


def ahead(line: list[list[tuple[float, float]]], at: tuple[float, float], skip: float = 10) -> list[list[tuple[float, float]]]:
    """What's left of a line once you're at `at`, somewhere along its first leg. It goes on skip px away: that way it joins you gently."""
    first = line[0]
    far = [hypot(x - at[0], y - at[1]) for x, y in first]
    k = far.index(min(far))
    while k < len(first) - 1 and far[k] < skip:
        k += 1
    return [first[k:], *line[1:]]


class Terrain:
    """One map's terrain, read from its tiles where it's needed and kept."""

    def __init__(self, map_dir: str, map_id: int, floors: list[dict] = ()):
        self.dir, self.map_id = str(map_dir), map_id
        self.floors = {f["id"]: f for f in floors if f.get("path")}
        with open(os.path.join(self.dir, "tiles", "meta.json"), encoding="utf-8") as f:
            self.meta = json.load(f)
        self.block = lru_cache(160)(self._block)  # 0.25 MB each; Teyvat has 110
        self.floor = lru_cache(8)(self._floor)
        self.way = lru_cache(20000)(self._way)

    def tiles(self, z: int, x0: int, y0: int, x1: int, y1: int) -> np.ndarray:
        """The map's picture from tile (x0, y0) up to (x1, y1); void where there's none."""
        out = np.full(((y1 - y0) * TILE, (x1 - x0) * TILE, 3), (22, 16, 15), np.uint8)
        for x in range(max(0, x0), x1):
            for y in range(max(0, y0), y1):
                path = os.path.join(self.dir, "tiles", str(z), f"{x}_{y}.jpg")
                img = read_image(path) if os.path.exists(path) else None
                if img is not None:
                    out[(y - y0) * TILE:(y - y0 + 1) * TILE, (x - x0) * TILE:(x - x0 + 1) * TILE] = img
        return out

    def _block(self, bx: int, by: int) -> np.ndarray:
        x, y, size = bx * BLOCK, by * BLOCK, BLOCK * TILE
        img = self.tiles(self.meta["maxZoom"], x - 1, y - 1, x + BLOCK + 1, y + BLOCK + 1)[TILE - 64:-TILE + 64, TILE - 64:-TILE + 64]  # with an edge, so lines go on over it
        m, x0, y0, x1, y1 = FONTAINE
        dive = m == self.map_id and x0 <= bx * size + size / 2 < x1 and y0 <= by * size + size / 2 < y1
        cost = read_art(img, DIVE if dive else WATER)[64:-64, 64:-64]
        return cv2.resize(cost, None, fx=1 / CELL, fy=1 / CELL, interpolation=cv2.INTER_AREA)

    def _floor(self, floor: int) -> tuple[int, int, np.ndarray]:
        """A cave's halls: where its picture is drawn. Its corner in cells, and the cost."""
        f = self.floors[floor]
        x0, y0 = round(f["x0"] / CELL), round(f["y0"] / CELL)
        img = read_image(f["path"], cv2.IMREAD_UNCHANGED)
        size = max(1, round(f["x1"] / CELL) - x0), max(1, round(f["y1"] / CELL) - y0)
        halls = cv2.resize(img[..., 3], size, interpolation=cv2.INTER_AREA) if img is not None and img.ndim == 3 and img.shape[2] == 4 else np.full(size[::-1], 255, np.uint8)
        return x0, y0, np.where(halls > 60, OPEN, WALL).astype(np.uint8)

    def area(self, floor: int, x0: int, y0: int, x1: int, y1: int) -> np.ndarray:
        """The cost of the cells from (x0, y0) up to (x1, y1)."""
        out = np.full((y1 - y0, x1 - x0), WALL if floor else VOID, np.uint8)
        if floor:
            parts = [self.floor(floor)] if floor in self.floors else []
        else:
            n = BLOCK * TILE // CELL
            parts = [(bx * n, by * n, self.block(bx, by)) for bx in range(max(0, x0 // n), (x1 - 1) // n + 1) for by in range(max(0, y0 // n), (y1 - 1) // n + 1)]
        for px, py, part in parts:
            ax, ay, bx, by = max(x0, px), max(y0, py), min(x1, px + part.shape[1]), min(y1, py + part.shape[0])
            if ax < bx and ay < by:
                out[ay - y0:by - y0, ax - x0:bx - x0] = part[ay - py:by - py, ax - px:bx - px]
        return out

    def walk(self, a: dict, b: dict) -> float:
        """How far it is to walk, like routes._d, for where you are now."""
        straight = _d(a, b)
        if a.get("floor", 0) or b.get("floor", 0) or not straight:
            return straight
        if straight > 1.5 * REACH:
            return straight * BEYOND
        near = lambda p: (p["x"] // COARSE * COARSE, p["y"] // COARSE * COARSE)  # not anew with every step you take
        return max(straight, self.way(near(a), near(b), 0)[1] / USUAL)

    def around(self, points: list[dict]) -> Around | None:
        """How far it is from each of these points to what's around it."""
        points = [p for p in points if not p.get("floor", 0)]
        return Around(self, points) if 0 < len(points) <= 3000 else None  # shortcut: beyond that it takes half a minute, so the whole map's biggest routes are planned as the crow flies

    def _way(self, a: tuple[float, float], b: tuple[float, float], floor: int) -> tuple[list[tuple[float, float]], float]:
        """The easiest way from a to b on one floor as its corners, and how far that is in map px of open ground."""
        if floor and floor not in self.floors:
            return [a, b], hypot(b[0] - a[0], b[1] - a[1])
        pad = MARGIN + hypot(b[0] - a[0], b[1] - a[1]) / 3
        x0, y0 = (int((min(p, q) - pad) // CELL) for p, q in zip(a, b))
        x1, y1 = (int((max(p, q) + pad) // CELL) + 1 for p, q in zip(a, b))
        cost = self.area(floor, x0, y0, x1, y1)
        k = ceil(max(cost.shape) / 200)  # a long way is measured in bigger steps, or it takes seconds
        if k > 1:
            cost = cv2.resize(cost, (ceil(cost.shape[1] / k), ceil(cost.shape[0] / k)), interpolation=cv2.INTER_AREA)
        size = CELL * k
        h, w = cost.shape
        cell = lambda p: (min(h - 1, max(0, int((p[1] / CELL - y0) / k))), min(w - 1, max(0, int((p[0] / CELL - x0) / k))))
        steps = _astar(cost, cell(a), cell(b))
        grid = [cell(a), *steps[1:-1], cell(b)]
        corners = _pull(cost, grid)
        out = [a, *(((x + .5) * size + x0 * CELL, (y + .5) * size + y0 * CELL) for y, x in corners[1:-1]), b]
        return out, sum(_line(cost, p, q) for p, q in zip(corners, corners[1:])) * size / OPEN

    def leg(self, a: dict, b: dict, doors: list[dict] = ()) -> list[tuple[float, float]]:
        """From one stop to the next, by way of the doors between them. Straight where no way is known."""
        ways = through(a, b, doors) if doors else None if a.get("floor", 0) != b.get("floor", 0) else []
        at, floor, out = (a["x"], a["y"]), a.get("floor", 0), [(a["x"], a["y"])]
        if ways is None or any(d.get("apart") for d in ways):  # behind a mirror the map is drawn elsewhere
            return [at, (b["x"], b["y"])]
        for d in ways:
            to = d["x"], d["y"]
            out += self.way(at, to, floor)[0][1:]
            at, floor = to, (d.get("on") or 0) if d["floor"] == floor else d["floor"]
        return out + self.way(at, (b["x"], b["y"]), b.get("floor", 0))[0][1:]

    def line(self, stops: list[dict], doors: list[dict] = ()) -> list[list[tuple[float, float]]]:
        """A soft line through the stops around what's in the way: a list of points per leg."""
        legs = [self.leg(a, b, doors) for a, b in zip(stops, stops[1:])]
        pieces = iter(curve([legs[0][0], *(p for leg in legs for p in leg[1:])]) if legs else [])
        return [[leg[0], *(p for _ in leg[1:] for p in next(pieces)[1:])] for leg in legs]


class Around:
    """Walking distances on the surface from many points at once: a flood from each, over coarse cells."""

    def __init__(self, terrain: Terrain, points: list[dict]):
        self.at = {c: k for k, c in enumerate(dict.fromkeys(map(self.cell, points)))}  # neighbours in one cell share a flood
        xy = np.array(list(self.at))
        r, size = REACH // COARSE, BLOCK * TILE // COARSE
        x0, y0 = xy.min(0) // size * size - size
        x1, y1 = (xy.max(0) // size + 2) * size
        grid = np.full((y1 - y0, x1 - x0), VOID, np.uint8)
        blocks = sorted({(bx, by) for x, y in {tuple(c) for c in (xy // r).tolist()} for bx in ((x * r - r) // size, (x * r + 2 * r) // size)
                         for by in ((y * r - r) // size, (y * r + 2 * r) // size)})
        with ThreadPoolExecutor(3) as pool:
            for (bx, by), cost in zip(blocks, pool.map(lambda b: terrain.block(*b), blocks)):
                x, y = bx * size - x0, by * size - y0
                if x >= 0 and y >= 0 and x < grid.shape[1] and y < grid.shape[0]:
                    grid[y:y + size, x:x + size] = cv2.resize(cost, (size, size), interpolation=cv2.INTER_AREA)
        self.corner, self.table = xy - r, np.empty((len(xy), 2 * r + 1, 2 * r + 1), np.float16)
        o = np.arange(-r, r + 1)
        for k in range(0, len(xy), 256):  # in batches: a whole map has 10,000 pins
            part = xy[k:k + 256] - (x0, y0)
            self.table[k:k + 256] = _flood(grid[part[:, 1, None, None] + o[:, None], part[:, 0, None, None] + o].astype(np.float32)) * (COARSE / OPEN / USUAL)

    def cell(self, p: dict) -> tuple[int, int]:
        return int(p["x"] // COARSE), int(p["y"] // COARSE)

    def many(self, a: dict, xy: np.ndarray, straight: np.ndarray) -> np.ndarray:
        """From a (one of the points) to each of xy on the surface; straight: as the crow flies."""
        k = self.at[self.cell(a)]
        x, y = (xy // COARSE).astype(int).T - self.corner[k][:, None]
        n = self.table.shape[1]
        near = (x >= 0) & (y >= 0) & (x < n) & (y < n)
        out = straight * BEYOND
        out[near] = np.maximum(straight[near], self.table[k, y[near], x[near]])
        return out

    def far(self, a: dict, b: dict) -> float:
        """routes._d, but round water and cliffs."""
        straight = _d(a, b)
        if a.get("floor", 0) or b.get("floor", 0):
            return straight
        k = self.at.get(self.cell(a))
        if k is None:
            a, b, k = b, a, self.at.get(self.cell(b))
        if k is None:
            return straight * BEYOND
        x, y = (p - int(q) for p, q in zip(self.cell(b), self.corner[k]))
        return max(straight, float(self.table[k, y, x])) if 0 <= x < self.table.shape[1] and 0 <= y < self.table.shape[1] else straight * BEYOND


def _flood(cost: np.ndarray) -> np.ndarray:
    """What it costs to get from the middle of each (n, h, w) grid to its every cell."""
    n, h, w = cost.shape
    far = np.full((n, h + 2, w + 2), np.inf, np.float32)  # an edge around it, so every cell has 8 neighbours
    far[:, h // 2 + 1, w // 2 + 1] = 0
    here, ground = far[:, 1:-1, 1:-1], np.pad(cost, ((0, 0), (1, 1), (1, 1)), constant_values=VOID)
    steps = [((ground[:, 1 + dy:h + 1 + dy, 1 + dx:w + 1 + dx] + cost) * (.5 * hypot(dx, dy)), far[:, 1 + dy:h + 1 + dy, 1 + dx:w + 1 + dx])
             for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]
    for _ in range(2 * h):
        was = here.copy()
        for step, there in steps:
            np.minimum(here, there + step, out=here)
        if np.array_equal(was, here):
            break
    return here


def _astar(cost: np.ndarray, a: tuple[int, int], b: tuple[int, int]) -> list[tuple[int, int]]:
    """Cheapest way over a grid from a to b, 8 directions."""
    h, w = cost.shape
    wide = w + 2  # a wall around it saves asking whether a step leaves the grid
    grid = np.zeros((h + 2, wide), np.int32)
    grid[1:-1, 1:-1] = cost
    grid = grid.ravel().tolist()
    start, goal = ((p[0] + 1) * wide + p[1] + 1 for p in (a, b))
    gy, gx = b[0] + 1, b[1] + 1
    moves = [(1, 1.0), (-1, 1.0), (wide, 1.0), (-wide, 1.0), (wide + 1, 1.4142), (wide - 1, 1.4142), (1 - wide, 1.4142), (-wide - 1, 1.4142)]
    best, came, heap = {start: 0.0}, {start: start}, [(0.0, start)]
    done = set()
    while heap:
        _, n = heapq.heappop(heap)
        if n == goal:
            break
        if n in done:
            continue
        done.add(n)
        far, here = best[n], grid[n]
        for step, length in moves:
            m = n + step
            c = grid[m]
            if not c:
                continue
            new = far + (here + c) * .5 * length
            if new < best.get(m, 1e18):
                best[m], came[m] = new, n
                dy, dx = abs(m // wide - gy), abs(m % wide - gx)
                heapq.heappush(heap, (new + ROAD * (max(dx, dy) + .4142 * min(dx, dy)), m))
    way = [goal]
    while way[-1] != start:
        way.append(came[way[-1]])
    return [(n // wide - 1, n % wide - 1) for n in reversed(way)]


def _line(cost: np.ndarray, p: tuple[int, int], q: tuple[int, int]) -> float:
    """What going straight from cell to cell costs."""
    n = max(abs(q[0] - p[0]), abs(q[1] - p[1]), 1) + 1
    ys, xs = np.linspace(p[0], q[0], n).round().astype(int), np.linspace(p[1], q[1], n).round().astype(int)
    c = cost[ys, xs].astype(np.float64)
    return float((c.sum() - (c[0] + c[-1]) / 2) / (n - 1) * hypot(q[0] - p[0], q[1] - p[1]))


def _pull(cost: np.ndarray, way: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The way with only the corners it needs: straight wherever that's as easy (the grid only knows 8 directions)."""
    far = [0.0]
    for p, q in zip(way, way[1:]):
        far.append(far[-1] + _line(cost, p, q))
    out, i = [way[0]], 0
    while i < len(way) - 1:
        step = 1
        while i + 2 * step < len(way) and _line(cost, way[i], way[i + 2 * step]) <= 1.03 * (far[i + 2 * step] - far[i]) + 5:
            step *= 2
        j = i + step
        while step > 1:  # then back in halves, to the farthest one
            step //= 2
            if j + step < len(way) and _line(cost, way[i], way[j + step]) <= 1.03 * (far[j + step] - far[i]) + 5:
                j += step
        out.append(way[j])
        i = j
    return out
