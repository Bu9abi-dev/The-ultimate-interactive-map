import random

from ultimap.routes import nearest_neighbour, path_length, plan_route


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
