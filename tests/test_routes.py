import random

from ultimap.routes import TELEPORT, door, nearest_neighbour, next_stop, path_length, plan_route, region_route


def pts(n, seed=1, size=1000):
    r = random.Random(seed)
    return [{"x": r.uniform(0, size), "y": r.uniform(0, size), "i": i} for i in range(n)]


def test_visits_every_point_once():
    p = pts(30)
    route = plan_route(p, {"x": 500, "y": 500}, max_dist=None)
    assert sorted(q["i"] for q in route) == list(range(30))


def test_two_opt_not_worse_than_nearest_neighbour():
    for seed in range(20):
        p, start = pts(35, seed), {"x": 0, "y": 0}
        assert path_length(plan_route(p, start, max_dist=None), start) <= path_length(nearest_neighbour(p, start), start) + 1e-6


def test_two_opt_untangles_a_crossing():
    start = {"x": 0, "y": 0}
    p = [{"x": 10, "y": 0}, {"x": 20, "y": 10}, {"x": 20, "y": 0}, {"x": 30, "y": 10}]
    assert path_length(plan_route(p, start), start) < path_length(p, start)


def test_deterministic_and_local():
    p, start = pts(200, 7, 5000), {"x": 2500, "y": 2500}
    a, b = plan_route(p, start, max_points=40, max_dist=1200), plan_route(list(p), start, max_points=40, max_dist=1200)
    assert a == b and 0 < len(a) <= 40
    assert all(((q["x"] - 2500) ** 2 + (q["y"] - 2500) ** 2) ** 0.5 <= 1200 for q in a)


def test_empty():
    assert plan_route([], {"x": 0, "y": 0}) == []


def test_nothing_near_starts_at_the_closest_spot():
    p = [{"x": x, "y": 0} for x in (5000, 5100, 5200, 9000)]
    assert [q["x"] for q in plan_route(p, {"x": 0, "y": 0}, max_dist=1000)] == [5000, 5100, 5200]


def test_region_route_teleports_where_that_beats_walking():
    left = [{"id": str(x), "x": x, "y": 0, "place": "Dragonspine"} for x in (5000, 1000, 5050, 1050)]
    ways = [{"x": 990, "y": 0}, {"x": 4990, "y": 0}, {"x": 9000, "y": 0}]
    at = lambda r: [("tp" if s.get("waypoint") else "go", s["x"]) for s in r]
    r = region_route(left, ways, {"x": 9000, "y": 9000})
    assert at(r) == [("tp", 4990), ("go", 5000), ("go", 5050), ("tp", 990), ("go", 1000), ("go", 1050)]
    assert r[0]["place"] == "Dragonspine"
    assert at(region_route(left, ways, {"x": 1060, "y": 0}))[:3] == [("go", 1050), ("go", 1000), ("tp", 4990)]  # already there
    assert at(region_route(left, ways))[0][0] == "tp"  # position unknown: a waypoint is a sure start
    assert not any(s.get("waypoint") for s in region_route(left, [], None))  # offline, waypoints unknown
    assert region_route([], ways) == []


def test_region_route_visits_all_and_never_walks_further_than_teleporting():
    left = [{**p, "id": str(p["i"])} for p in pts(120, 3, 4000)]
    ways = pts(25, 4, 4000)
    for start in (None, {"x": 2000, "y": 2000}):
        here, seen = start, []
        for s in region_route(left, ways, start):
            if not s.get("waypoint"):
                seen.append(s["id"])
                near = min(path_length([s], w) for w in ways)
                assert path_length([s], here) <= TELEPORT + near + 1e-6
            here = s
        assert sorted(seen) == sorted(p["id"] for p in left)


def test_underground_waypoints_only_lead_to_underground_pins():
    ways = [{"x": 0, "y": 0, "ug": True}, {"x": 50, "y": 0, "ug": False}]
    assert region_route([{"id": "a", "x": 5, "y": 0, "ug": False}], ways)[0]["x"] == 50
    assert region_route([{"id": "a", "x": 5, "y": 0, "ug": True}], ways)[0]["x"] == 0


def test_next_stop_follows_what_is_left_and_where_you_are():
    way = {"x": 0, "y": 0}
    stops = [{**way, "waypoint": True}] + [{"id": i, "x": x, "y": 0, "way": way} for i, x in (("a", 50), ("b", 100), ("c", 150))]
    done = set()
    at = lambda now, x=None: next_stop(stops, lambda s: s["id"] not in done, None if x is None else {"x": x, "y": 0}, now)
    assert at(0) == (1, True)  # not tracking: teleport first
    assert at(0, 2000) == (1, True) and at(0, 3) == (1, False)  # teleported: now walk
    done |= {"b"}  # got one out of order
    assert at(1, 100) == (1, False)
    done |= {"a"}
    assert at(1, 100) == (3, False)
    assert at(3, 340) == (3, False)  # a detour: keep walking
    assert at(3, 900) == (3, True)  # far off (died, teleported away): go back by waypoint
    done -= {"a"}  # undo goes back
    assert at(3, 100) == (1, False)
    done |= {"a", "c"}
    assert at(3, 100) == (4, False)


MOUTH = {"x": 300, "y": 0, "floor": 1, "group": 9, "out": True}
DOWN = {"x": 320, "y": 40, "floor": 2, "group": 9, "out": False}


def test_door_leads_in_down_and_out():
    doors = [MOUTH, DOWN, {"x": 5, "y": 5, "floor": 7, "group": 8, "out": True}]
    at = lambda floor, x=0: {"x": x, "y": 0, "floor": floor}
    assert door(at(0), at(1), doors) is MOUTH
    assert door(at(0), at(2), doors) is MOUTH  # a deep floor: in through the cave's own mouth...
    assert door(at(1), at(2), doors) is DOWN  # ...then down
    assert door(at(2), at(0), doors) is MOUTH and door(at(1), at(7), doors) is MOUTH  # out first
    assert door(at(1), at(1), doors) is None and door(at(0), at(0), doors) is None and door(at(0), at(4), doors) is None


def test_a_waypoint_above_the_cave_is_not_the_closest():
    above, by_mouth = {"x": 0, "y": 5}, {"x": 310, "y": 0}
    pin = {"id": "a", "x": 0, "y": 0, "ug": True, "floor": 1}
    r = region_route([pin], [above, by_mouth], None, [MOUTH])
    assert r[0]["x"] == 310
    assert next_stop(r, lambda s: True, {**above, "floor": 0}, 0, [MOUTH]) == (1, True)  # standing on top of it is far away
    assert next_stop(r, lambda s: True, {**by_mouth, "floor": 0}, 0, [MOUTH]) == (1, False)


def test_a_route_finishes_the_cave_before_it_leaves():
    left = [{"id": f"{f}-{x}", "x": x, "y": 0, "ug": bool(f), "floor": f} for x in range(0, 200, 20) for f in (0, 1)]
    floors = [s["floor"] for s in region_route(left, [{"x": -10, "y": 0}], {"x": -10, "y": 0}) if "id" in s]
    assert "0" not in "".join(map(str, floors)).strip("0")  # in once, out once
