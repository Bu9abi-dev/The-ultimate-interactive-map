"""Routes: order spots (every one of an item, or what's left in a region) into short walks with teleports in between.

Pure functions, no Qt: the app calls region_route() with the pins you still need, or with an item's spots.
"""
from __future__ import annotations

from math import hypot

import numpy as np

TELEPORT = 100  # map px: opening the map, picking a waypoint and loading takes about as long as walking this far


def _d(a, b) -> float:
    """How far it is to walk. Getting to another floor (into a cave, out of it) counts like a teleport, so a route
    finishes a cave before it leaves."""
    return hypot(a["x"] - b["x"], a["y"] - b["y"]) + TELEPORT * (a.get("floor", 0) != b.get("floor", 0))


def door(here: dict, to: dict, doors: list[dict]) -> dict | None:
    """The cave mouth or passage to take first when `to` is on another floor than you ("floor", 0: the surface). doors:
    see importer.doors. None on the same floor, or when no way in is known."""
    a, b = here.get("floor", 0), to.get("floor", 0)
    if a == b:
        return None
    group = {d["floor"]: d["group"] for d in doors}
    if a and b and group.get(a, a) == group.get(b, b):  # up or down inside one cave
        tiers = [d for d in doors if d["floor"] in (a, b) and not d["out"]], [d for d in doors if d["floor"] == b]
    else:  # out of the cave you're in first, else into the pin's; a deep floor's mouth is on a floor above it
        f = a or b
        tiers = ([d for d in doors if d["floor"] == f and d["out"]], [d for d in doors if d["group"] == group.get(f) and d["out"]],
                 [d for d in doors if d["floor"] == f])
    ways = next(filter(None, tiers), None)
    return ways and min(ways, key=lambda d: hypot(d["x"] - here["x"], d["y"] - here["y"]) + hypot(d["x"] - to["x"], d["y"] - to["y"]))


def walk_to(here: dict, to: dict, doors: list[dict] = ()) -> float:
    """Like _d, but by way of the door between the two."""
    d = door(here, to, doors) if doors else None
    return _d(here, to) if not d else TELEPORT + hypot(d["x"] - here["x"], d["y"] - here["y"]) + hypot(d["x"] - to["x"], d["y"] - to["y"])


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


def plan_route(points: list[dict], start: dict) -> list[dict]:
    """Points ({"x", "y", ...}) ordered into an open path from start: nearest-neighbour first, then 2-opt until no swap
    helps. Each point is visited once; ties break by input order, so the same input gives the same route."""
    path = [start] + nearest_neighbour(points, start)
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


def teleport_to(pin: dict) -> dict:
    """The step before a pin: teleport to the waypoint nearest to it ("way", see region_route)."""
    return {**pin["way"], "waypoint": True, "place": pin.get("place", "")}


def located(spots: list[dict], pins: list[dict]) -> list[dict]:
    """Item spots with their nation ("area") and "place", from the pin closest to each (the item lists don't have them)."""
    xy = np.array([(m["x"], m["y"]) for m in pins], np.float64)
    near = [pins[int(np.hypot(*(xy - (s["x"], s["y"])).T).argmin())] if pins else {} for s in spots]
    return [{**s, "area": m.get("area", ""), "place": m.get("region") or m.get("area", "")} for s, m in zip(spots, near)]


def region_route(left: list[dict], waypoints: list[dict], start: dict | None = None, doors: list[dict] = (),
                 best_first: bool = False) -> list[dict]:
    """Every pin to get (a region's, a nation's...) in an order with little walking, from start (you). Where teleporting
    beats walking on, there's a stop {"waypoint": True} first. Pins get "way": the waypoint nearest to them (none when
    the waypoints are unknown: then it's one long walk). doors: ways into caves, see door(). best_first: the walks
    with the most pins for the time come first, for when you'll stop once you have enough."""
    if not left:
        return []
    if not waypoints:
        return shorter(left, start or left[0])
    xy = lambda ps: np.array([(p["x"], p["y"]) for p in ps], np.float64)
    at, ways = xy(left), xy(waypoints)
    level = lambda ps: np.array([p.get("floor", 0) for p in ps])
    on, floors = level(left), level(waypoints)
    deep = np.array([bool(w.get("ug")) for w in waypoints])  # an underground waypoint is no way to a pin on the surface
    pins, hop = [], np.empty(len(left))  # hop: what teleporting to a pin costs
    for i, p in enumerate(left):
        d = np.hypot(*(ways - at[i]).T)
        if not p.get("ug") and not deep.all():
            d[deep] = np.inf
        elif on[i]:
            near = np.argsort(d + TELEPORT * (floors != on[i]))[:12]  # shortcut: only the 12 nearest are measured by their door
            d[:] = np.inf
            d[near] = [walk_to(waypoints[k], p, doors) for k in near]
        pins.append({**p, "way": waypoints[int(d.argmin())]})
        hop[i] = TELEPORT + d.min()
    # Join pins into walks, the biggest saving over teleporting first (Clarke-Wright). -1 is you: only ever a beginning
    joins = []
    for a, p, f in [*zip(range(len(at)), at, on), *([(-1, (start["x"], start["y"]), start.get("floor", 0))] if start else [])]:
        save = hop - np.hypot(*(at - p).T) - TELEPORT * (on != f)
        joins += [(-save[b], a, b) for b in np.flatnonzero(save > 0).tolist() if a != b]
    walk = {a: [a] for a in range(-1 if start else 0, len(pins))}
    for _, a, b in sorted(joins):
        if walk[a] is not walk[b] and walk[a][-1] == a and walk[b][0] == b:
            walk[a] += walk[b]
            walk.update(dict.fromkeys(walk[b], walk[a]))
    mine = walk.get(-1, [-1])[1:]
    walks = [w for w in {id(w): w for w in walk.values()}.values() if w[0] >= 0]
    walks = [shorter([pins[i] for i in w], pins[w[0]]["way"]) for w in walks]
    if best_first:
        walks.sort(key=lambda w: (TELEPORT + path_length(w, w[0]["way"])) / len(w))
    order, here = shorter([pins[i] for i in mine], start), start or left[0]
    while walks:  # then the walk whose waypoint is closest to where the last one ended
        here = order[-1] if order else here
        walks.remove(w := walks[0] if best_first else min(walks, key=lambda w: _d(here, w[0]["way"])))
        order += w
    out, here = [], start
    for p in order:
        if here is None or walk_to(here, p, doors) > TELEPORT + walk_to(p["way"], p, doors):
            out.append(teleport_to(p))
        out.append(p)
        here = p
    return out


def shorter(walk: list[dict], begin: dict | None) -> list[dict]:
    """The walk as it is or replanned from begin, whichever is shorter."""
    if len(walk) > 150:  # shortcut: replanning takes seconds beyond this, so a very long walk stays as it was joined
        return nearest_neighbour(walk, begin) if "way" not in walk[0] else walk
    return min(walk, plan_route(walk, begin), key=lambda w: path_length(w, begin))


def next_stop(stops: list[dict], left, at: dict | None = None, now: int = 0, doors: list[dict] = ()) -> tuple[int, bool]:
    """The pin to go to on a region route (its index), and whether to teleport first. A pin is done once it's claimed or
    skipped, in any order (left(pin) says if it isn't). at: where you are, so it also notices when you've strayed far
    from the route; now: the stop you were going to."""
    i = next((k for k, s in enumerate(stops) if not s.get("waypoint") and left(s)), len(stops))
    way = i < len(stops) and stops[i].get("way")
    if not way:
        return i, False
    if not at:
        return i, now < i and bool(i and stops[i - 1].get("waypoint"))
    # already walking there: only change our mind when it's clearly worse, not on every step across the line
    return i, walk_to(at, stops[i], doors) - walk_to(way, stops[i], doors) > TELEPORT * (2 if now == i else 1)
