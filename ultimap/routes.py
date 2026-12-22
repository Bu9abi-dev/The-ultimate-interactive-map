"""Routes: order spots (flowers, ores, enemies, or what's left in a region) into a short walkable path.

Pure functions, no Qt: the app calls plan_route() with the spots of one item and where you stand, or
region_route() with the pins left in a region.
"""
from __future__ import annotations

from math import hypot

REACH = 1500  # map px: a route stays this close to where it starts


def _d(a, b) -> float:
    return hypot(a["x"] - b["x"], a["y"] - b["y"])


def path_length(points: list[dict], start: dict | None = None) -> float:
    """Walking length of points in order, from start if given."""
    seq = ([start] if start else []) + list(points)
    return sum(_d(a, b) for a, b in zip(seq, seq[1:]))


def nearest_neighbour(points: list[dict], start: dict) -> list[dict]:
    """Greedy order: always walk to the closest spot not visited yet (ties: input order)."""
    todo, order, here = list(range(len(points))), [], start
    while todo:
        i = min(todo, key=lambda k: (_d(here, points[k]), k))
        todo.remove(i)
        order.append(points[i])
        here = points[i]
    return order


def plan_route(points: list[dict], start: dict, max_points: int = 40, max_dist: float | None = REACH) -> list[dict]:
    """Points ({"x", "y", ...}) ordered into an open path from start: the max_points nearest within
    max_dist map px (so the route stays local), nearest-neighbour first, then 2-opt until no swap helps.
    Nothing within max_dist: the route starts at the closest spot instead (teleport there).
    Each point is visited once; ties break by input order, so the same input gives the same route."""
    if points and max_dist is not None and _d(start, first := min(points, key=lambda p: _d(start, p))) > max_dist:
        start = first
    near = sorted(range(len(points)), key=lambda i: (_d(start, points[i]), i))
    near = [i for i in near if max_dist is None or _d(start, points[i]) <= max_dist][:max_points]
    path = [start] + nearest_neighbour([points[i] for i in near], start)
    improved, rounds = True, 0
    while improved and rounds < 50:  # 2-opt on an open path with a fixed start: reverse path[i..j]
        improved, rounds = False, rounds + 1
        for i in range(1, len(path) - 1):
            for j in range(i + 1, len(path)):
                a, b, c = path[i - 1], path[i], path[j]
                gain = _d(a, b) - _d(a, c)
                if j + 1 < len(path):
                    gain += _d(c, path[j + 1]) - _d(b, path[j + 1])
                if gain > 1e-9:
                    path[i:j + 1] = path[i:j + 1][::-1]
                    improved = True
    return path[1:]


WALK = 300  # map px, a short run: within this of the first pin you start on foot, further away you teleport


def region_route(left: list[dict], waypoints: list[dict], start: dict | None = None) -> list[dict]:
    """Every pin left in a region in walking order. From start (you) if that is close to one; otherwise the first
    stop is the waypoint closest to a pin, marked {"waypoint": True}, to teleport to."""
    def gap(p):
        return min(_d(p, m) for m in left)

    if not left:
        return []
    first = []
    if not (start and gap(start) <= WALK) and waypoints:
        start = min(waypoints, key=gap)
        first = [{**start, "waypoint": True}]
    return first + plan_route(left, start or left[0], max_points=len(left), max_dist=None)


def next_stop(stops: list[dict], reached: int, left) -> int:
    """Index of the stop to go to now on a region route. A pin is done once it's claimed or skipped, in any order
    (left(pin) says if it isn't); the waypoint once you've been there (reached > 0) or got any pin after it."""
    todo = [i for i, s in enumerate(stops) if not s.get("waypoint") and left(s)]
    if stops[0].get("waypoint") and not reached and len(todo) == len(stops) - 1:
        return 0
    return todo[0] if todo else len(stops)
