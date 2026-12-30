"""Routes: order spots (every one of an item, or what's left in a region) into short walks with teleports in between.

Pure functions, no Qt: the app calls region_route() with the pins you still need, or with an item's spots.
"""
from __future__ import annotations

from math import hypot, inf

import numpy as np

TELEPORT = 100  # map px: opening the map, picking a waypoint and loading takes about as long as walking this far


def _d(a, b) -> float:
    """How far it is to walk. Getting to another floor (into a cave, out of it) counts like a teleport, so a route
    finishes a cave before it leaves."""
    return hypot(a["x"] - b["x"], a["y"] - b["y"]) + TELEPORT * (a.get("floor", 0) != b.get("floor", 0))


SEA = {78}  # floors that are open water: you dive in anywhere, so they need no door (the Great Fontaine Lake)


def through(here: dict, to: dict, doors: list[dict]) -> list[dict] | None:
    """The cave mouths and passages between you and `to`, in order ("floor", 0: the surface). doors: see importer.doors.
    [] on the same floor, None when no way is known: then only a teleport gets you there."""
    a, b = (0 if p.get("floor", 0) in SEA else p.get("floor", 0) for p in (here, to))
    if a == b:
        return []
    group = {d["floor"]: d["group"] for d in doors}
    ga, gb = group.get(a, -a), group.get(b, -b)  # a floor without doors is a cave of its own: its id is no cave's group id

    def pick(*tiers):
        ways = next(filter(None, tiers), None)
        return ways and min(ways, key=lambda d: hypot(d["x"] - here["x"], d["y"] - here["y"]) + hypot(d["x"] - to["x"], d["y"] - to["y"]))
    own = lambda f, out: [d for d in doors if d["floor"] == f and d["out"] == out]
    mouths = lambda f, g: (own(f, True), [d for d in doors if d["group"] == g and d["out"]])  # a deep floor's mouth is on a floor above it
    inside = lambda f, g: ([d for d in doors if d["floor"] == f and d.get("on")], [d for d in doors if d["group"] == g and d.get("on")])
    apart = lambda f: any(d.get("apart") for d in own(f, False))
    if a and b and ga == gb and not apart(a) and not apart(b):  # up or down inside one cave
        # a passage that stands on a third floor is the cave's way in, not a way between these two
        d = pick([d for d in doors if d["floor"] in (a, b) and not d["out"] and d.get("on") in (None, 0, a, b)], own(b, False))
        return d and [d]
    if a and not any(d.get("on") == a and d["group"] == gb for d in doors):  # out of the cave you're in first
        d = pick(*mouths(a, ga), *inside(a, ga), own(a, False))
        rest = d and through({"x": d["x"], "y": d["y"], "floor": d.get("on") or 0}, to, doors)
        return rest if rest is None else [d, *rest]
    d = pick(*mouths(b, gb)) if not a else None  # then into the pin's
    if d:
        return [d, *(through({"x": d["x"], "y": d["y"], "floor": d["floor"]}, to, doors) or [])]
    d = pick(*inside(b, gb), own(b, False))  # its way in is inside another cave: first get there
    first = d and through(here, {"x": d["x"], "y": d["y"], "floor": d.get("on") or 0}, doors)
    return first if first is None else [*first, d, *(through({"x": d["x"], "y": d["y"], "floor": d["floor"]}, to, doors) or [])]


def door(here: dict, to: dict, doors: list[dict]) -> dict | None:
    """The door to take first when `to` is on another floor than you. None on the same floor, or when no way in is known.
    "leave": you're behind it, on a floor drawn elsewhere on the map, so its place there says nothing about where you are."""
    d = next(iter(through(here, to, doors) or []), None)
    return {**d, "leave": True} if d and d.get("apart") and d["floor"] == here.get("floor") else d


def walk_to(here: dict, to: dict, doors: list[dict] = (), far=_d) -> float:
    """Like far (see terrain.py; without it _d), but by way of the doors between the two. Infinite when there's no known way on foot."""
    ways = through(here, to, doors) if doors else []
    if not ways:
        return far(here, to) if ways is not None else inf
    path = [here, *ways, to]
    if ways[-1].get("apart") and ways[-1]["floor"] == to.get("floor"):  # drawn elsewhere on the map: how far it is behind the door isn't known
        path.pop()
    if ways[0].get("apart") and ways[0]["floor"] == here.get("floor"):
        path.pop(0)
    return TELEPORT + sum(hypot(p["x"] - q["x"], p["y"] - q["y"]) for p, q in zip(path, path[1:]))


def path_length(points: list[dict], start: dict | None = None, far=_d) -> float:
    """Walking length of points in order, from start if given."""
    seq = ([start] if start else []) + list(points)
    return sum(far(a, b) for a, b in zip(seq, seq[1:]))


def nearest_neighbour(points: list[dict], start: dict, far=_d) -> list[dict]:
    """Greedy order: always walk to the closest spot not visited yet (ties: input order)."""
    todo, order, here = list(range(len(points))), [], start
    while todo:
        i = min(todo, key=lambda k: (far(here, points[k]), k))
        todo.remove(i)
        order.append(points[i])
        here = points[i]
    return order


def plan_route(points: list[dict], start: dict, far=_d) -> list[dict]:
    """Points ({"x", "y", ...}) ordered into an open path from start: nearest-neighbour first, then 2-opt until no swap
    helps. Each point is visited once; ties break by input order, so the same input gives the same route."""
    path = [start] + nearest_neighbour(points, start, far)
    improved, rounds = True, 0
    while improved and rounds < 50:  # 2-opt on an open path with a fixed start: reverse path[i..j]
        improved, rounds = False, rounds + 1
        for i in range(1, len(path) - 1):
            for j in range(i + 1, len(path)):
                a, b, c = path[i - 1], path[i], path[j]
                gain = far(a, b) - far(a, c)
                if j + 1 < len(path):
                    gain += far(c, path[j + 1]) - far(b, path[j + 1])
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
                 best_first: bool = False, terrain=None) -> list[dict]:
    """Every pin to get (a region's, a nation's...) in an order with little walking, from start (you). Where teleporting
    beats walking on, there's a stop {"waypoint": True} first. Pins get "way": the waypoint nearest to them (none when
    the waypoints are unknown: then it's one long walk). doors: ways into caves, see door(). best_first: the walks
    with the most pins for the time come first, for when you'll stop once you have enough. terrain: a terrain.Terrain, to
    go round water and cliffs instead of as the crow flies."""
    if not left:
        return []
    if not waypoints:
        return shorter(left, start or left[0])
    xy = lambda ps: np.array([(p["x"], p["y"]) for p in ps], np.float64)
    behind = {d["floor"]: {"x": d["x"], "y": d["y"], "floor": d["on"]} for d in doors if d.get("apart")}
    placed = [behind.get(p.get("floor"), p) for p in left]  # drawn elsewhere on the map: for planning they're at their door
    at, ways = xy(placed), xy(waypoints)
    ground = terrain and terrain.around([*placed, *([start] if start else [])])
    far = ground.far if ground else _d
    level = lambda ps: np.array([p.get("floor", 0) for p in ps])
    on, floors = level(placed), level(waypoints)
    deep = np.array([bool(w.get("ug")) for w in waypoints])  # an underground waypoint is no way to a pin on the surface
    pins, hop = [], np.empty(len(left))  # hop: what teleporting to a pin costs
    for i, p in enumerate(left):
        d = np.hypot(*(ways - at[i]).T)
        if ground and not on[i]:
            d = ground.many(placed[i], ways, d)
        if not p.get("ug") and not deep.all():
            d[deep] = np.inf
        elif on[i]:
            near = np.argsort(d + TELEPORT * (floors != on[i]))[:12]  # shortcut: only the 12 nearest are measured by their door
            d[:] = np.inf
            d[near] = [walk_to(waypoints[k], p, doors, far) for k in near]
            if np.isinf(d).all():  # no waypoint has a known way to it: the closest, as the crow flies
                d[near] = [_d(waypoints[k], p) for k in near]
        pins.append({**p, "way": waypoints[int(d.argmin())]})
        hop[i] = TELEPORT + d.min()
    # Join pins into walks, the biggest saving over teleporting first (Clarke-Wright). -1 is you: only ever a beginning
    joins, apart = [], np.empty((len(at), len(at)), np.float32) if len(at) <= 4000 else None  # shortcut: more would take 100s of MB, so a whole map's biggest routes go without tidy()
    for a, p, f in [*zip(range(len(at)), at, on), *([(-1, (start["x"], start["y"]), start.get("floor", 0))] if start else [])]:
        d = np.hypot(*(at - p).T)
        if ground and not f:
            d = np.where(on == 0, ground.many(placed[a] if a >= 0 else start, at, d), d)
        d = d + TELEPORT * (on != f)
        if a < 0:
            begin = d
        elif apart is not None:
            apart[a] = d
        save = hop - d
        joins += [(-save[b], a, b) for b in np.flatnonzero(save > 0).tolist() if a != b]
    walk = {a: [a] for a in range(-1 if start else 0, len(pins))}
    for _, a, b in sorted(joins):
        if walk[a] is not walk[b] and walk[a][-1] == a and walk[b][0] == b:
            walk[a] += walk[b]
            walk.update(dict.fromkeys(walk[b], walk[a]))
    mine = walk.get(-1, [-1])[1:]
    walks = [w for w in {id(w): w for w in walk.values()}.values() if w[0] >= 0]
    if apart is not None:
        mine, *walks = tidy([mine, *walks], [begin if start else np.full(len(at), inf), *[hop] * len(walks)], apart)
    walks = [shorter([pins[i] for i in w], pins[w[0]]["way"], far) for w in walks]
    if best_first:
        walks.sort(key=lambda w: (TELEPORT + path_length(w, w[0]["way"], far)) / len(w))
    order, here = shorter([pins[i] for i in mine], start, far), start or left[0]
    while walks:  # then the walk whose waypoint is closest to where the last one ended
        here = order[-1] if order else here
        walks.remove(w := walks[0] if best_first else min(walks, key=lambda w: _d(here, w[0]["way"])))
        order += w
    out, here = [], start
    for p in order:
        if here is None or walk_to(here, p, doors, far) > TELEPORT + walk_to(p["way"], p, doors, far):
            out.append(teleport_to(p))
        out.append(p)
        here = p
    return out


def tidy(walks: list[list[int]], begins: list[np.ndarray], apart: np.ndarray) -> list[list[int]]:
    """Move stops to where they fit better, also into another walk: what the joining left for later though you pass by it.
    walks: numbers of pins, the first walk is yours. begins: per walk, what starting it at each pin costs. apart: pin to pin."""
    home = {p: w for w, walk in enumerate(walks) for p in walk}
    near = np.argpartition(apart, min(8, len(apart) - 1), axis=1)[:, :9].tolist()  # it only ever fits next to one of these

    def extra(p, w, k):  # what p costs as number k of walk w
        walk = walks[w]
        to = (lambda q: begins[w][q]) if not k else (lambda q: apart[walk[k - 1], q])
        return to(p) + (apart[p, walk[k]] - to(walk[k]) if k < len(walk) else 0)
    for _ in range(5):
        moved = 0
        for p, w in list(home.items()):
            k = walks[w].index(p)
            del walks[w][k]
            now = extra(p, w, k)
            cost, v, i = min(((extra(p, home[q], i), home[q], i) for q in near[p] if q != p for i in range(walks[home[q]].index(q), walks[home[q]].index(q) + 2)),
                             default=(inf, w, k))
            if cost > now - 3:  # px: not worth the change for less
                v, i = w, k
            moved += (v, i) != (w, k)
            walks[v].insert(i, p)
            home[p] = v
        if not moved:
            break
    return [walks[0], *filter(None, walks[1:])]


def shorter(walk: list[dict], begin: dict | None, far=_d) -> list[dict]:
    """The walk as it is or replanned from begin, whichever is shorter."""
    if len(walk) > 150:  # shortcut: replanning takes seconds beyond this, so a very long walk stays as it was joined
        return nearest_neighbour(walk, begin, far) if "way" not in walk[0] else walk
    return min(walk, plan_route(walk, begin, far), key=lambda w: path_length(w, begin, far))


def next_stop(stops: list[dict], left, at: dict | None = None, now: int = 0, doors: list[dict] = (),
              far=_d) -> tuple[int, bool]:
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
    return i, walk_to(at, stops[i], doors, far) - walk_to(way, stops[i], doors, far) > TELEPORT * (2 if now == i else 1)


def detour(stops: list[dict], i: int, left, at: dict, doors: list[dict] = (), far=_d) -> list[dict] | None:
    """The route with what's around you first, when stop i is far (a teleport's worth or more) and something later on it is
    less than half as far. Coming back for that would cost a teleport of its own. None: go on as planned."""
    if i >= len(stops):
        return None
    way = stops[i].get("way")
    cost = min(walk_to(at, stops[i], doors, far), TELEPORT + walk_to(way, stops[i], doors, far) if way else inf)
    reach = min(TELEPORT, cost / 2) if cost >= TELEPORT else 0
    near = [(d, k) for k, s in enumerate(stops) if k != i and not s.get("waypoint") and s.get("floor", 0) == at.get("floor", 0)
            and abs(s["x"] - at["x"]) < reach and (d := hypot(s["x"] - at["x"], s["y"] - at["y"])) < reach and left(s) and (d := far(at, s)) < reach]
    if not near:
        return None
    a = b = min(near)[1]
    first = stops[a]
    while a and not stops[a - 1].get("waypoint"):  # the whole walk it's in
        a -= 1
    while b < len(stops) and not stops[b].get("waypoint"):
        b += 1
    walk = [s for s in stops[a:b] if left(s) and s is not first]
    a -= a > 0  # with its teleport: you're there already
    gone = {id(s) for s in (first, *walk)}
    rest = [s for s in stops[:a] + stops[a:b] + stops[b:] if id(s) not in gone and not (s.get("waypoint") and s is stops[a])]
    i = next((k for k, s in enumerate(rest) if not s.get("waypoint") and left(s)), len(rest))
    i -= bool(i and rest[i - 1].get("waypoint"))
    return [*rest[:i], first, *(shorter(walk, first, far) if walk else []), *rest[i:]]
