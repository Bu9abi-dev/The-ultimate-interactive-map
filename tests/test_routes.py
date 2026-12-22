import random

from ultimap.routes import nearest_neighbour, next_stop, path_length, plan_route, region_route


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


def test_region_route_starts_at_the_nearest_waypoint_unless_you_are_there():
    left = [{"id": str(x), "x": x, "y": 0} for x in (3000, 1000, 2000)]
    ways = [{"x": 0, "y": 5000}, {"x": 900, "y": 0}]
    r = region_route(left, ways, {"x": 9000, "y": 0})
    assert r[0] == {"x": 900, "y": 0, "waypoint": True} and [s["x"] for s in r[1:]] == [1000, 2000, 3000]
    assert [s["x"] for s in region_route(left, ways, {"x": 3100, "y": 0})] == [3000, 2000, 1000]  # close by: no teleport
    assert len(region_route(left, [], None)) == 3  # offline, waypoints unknown
    assert region_route([], ways) == []


def test_next_stop_follows_what_is_left():
    stops = [{"waypoint": True}] + [{"id": i} for i in "abc"]
    done = set()
    at = lambda reached: next_stop(stops, reached, lambda s: s["id"] not in done)
    assert (at(0), at(1)) == (0, 1)
    done |= {"b"}  # got one out of order, so you're past the waypoint
    assert at(0) == 1
    done |= {"a"}
    assert at(1) == 3
    done -= {"a"}  # undo goes back
    assert at(3) == 1
    done |= {"a", "c"}
    assert at(3) == 4
