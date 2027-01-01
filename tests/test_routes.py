import random

from ultimap.routes import TELEPORT, detour, door, located, nearest_neighbour, next_stop, path_length, plan_route, region_route, through, walk_to


def pts(n, seed=1, size=1000):
    r = random.Random(seed)
    return [{"x": r.uniform(0, size), "y": r.uniform(0, size), "i": i} for i in range(n)]


def test_visits_every_point_once():
    p = pts(30)
    route = plan_route(p, {"x": 500, "y": 500})
    assert sorted(q["i"] for q in route) == list(range(30))


def test_two_opt_not_worse_than_nearest_neighbour():
    for seed in range(20):
        p, start = pts(35, seed), {"x": 0, "y": 0}
        assert path_length(plan_route(p, start), start) <= path_length(nearest_neighbour(p, start), start) + 1e-6


def test_two_opt_untangles_a_crossing():
    start = {"x": 0, "y": 0}
    p = [{"x": 10, "y": 0}, {"x": 20, "y": 10}, {"x": 20, "y": 0}, {"x": 30, "y": 10}]
    assert path_length(plan_route(p, start), start) < path_length(p, start)


def test_deterministic():
    p, start = pts(40, 7), {"x": 500, "y": 500}
    assert plan_route(p, start) == plan_route(list(p), start)


def test_empty():
    assert plan_route([], {"x": 0, "y": 0}) == []


def test_farming_goes_where_the_most_is_first():
    spots = [{"id": str(x), "x": x, "y": 0} for x in (1000, 5000, 5020, 5040, 9000, 9020)]
    ways = [{"x": x, "y": 0} for x in (990, 4990, 8990)]
    walks = lambda start: [s["x"] for s in region_route(spots, ways, start, best_first=True) if s.get("waypoint")]
    assert walks(None) == [4990, 8990, 990]
    assert walks({"x": 1010, "y": 0}) == [4990, 8990]  # what's next to you still comes before any teleport


def test_item_spots_take_the_place_of_the_closest_pin():
    pins = [{"x": 0, "y": 0, "area": "Liyue", "region": "Lisha"}, {"x": 100, "y": 0, "area": "Mondstadt", "region": ""}]
    assert [(s["area"], s["place"]) for s in located([{"x": 10, "y": 0}, {"x": 90, "y": 5}], pins)] == [("Liyue", "Lisha"), ("Mondstadt", "Mondstadt")]
    assert located([{"x": 1, "y": 1}], [])[0]["area"] == "" and located([], pins) == []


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


def test_a_mirror_inside_a_palace_with_no_known_way_in():
    """Old Krezhgrad, 2026-12-29: standing on the cliff right above the mirror, the route called it a cave entrance."""
    mirror = {"x": 100, "y": 0, "floor": 5, "group": 7, "out": False, "on": 4, "apart": True}  # stands in the palace (4), leads to 5, drawn 400 px north
    second = {**mirror, "x": 130, "floor": 6}
    at = lambda floor, x=0, y=0: {"x": x, "y": y, "floor": floor}
    doors, cliff, seelie = [MOUTH, mirror, second], at(0, 100, 3), {"id": "s", **at(5, 100, -400), "ug": True}
    assert door(cliff, seelie, doors) is None and walk_to(cliff, seelie, doors) == float("inf")
    assert door(at(1, 90), seelie, doors) is None  # nor by leaving the cave you're in
    assert door(at(4), seelie, doors) is mirror and walk_to(at(4), seelie, doors) == TELEPORT + 100
    assert through(at(5, 100, -390), at(6, 130, -400), doors) == [mirror, second]  # out of one mirror, into the other
    assert door(at(5, 100, -390), at(6), doors)["leave"] and "leave" not in mirror
    near, palace = {**at(0, 100, 10), "ug": False}, {**at(4), "ug": True}
    r = region_route([seelie], [near, palace], cliff, doors)
    assert [s["floor"] for s in r] == [4, 5] and next_stop(r, lambda s: True, cliff, 1, doors) == (1, True)
    assert next_stop(r, lambda s: True, at(4, 5), 1, doors) == (1, False)


def test_a_cave_entered_from_another_cave():
    inner = {"x": 340, "y": 0, "floor": 3, "group": 8, "out": False, "on": 1, "apart": False}
    at = lambda floor: {"x": 0, "y": 0, "floor": floor}
    assert through(at(0), at(3), [MOUTH, inner]) == [MOUTH, inner] and through(at(3), at(0), [MOUTH, inner]) == [inner, MOUTH]
    assert through(at(0), at(78), [MOUTH]) == []  # open water


def test_a_floor_without_doors_is_not_another_caves():
    """Araumi Ruins B2 is floor 18 and HoYoLAB has no door for it; cave group 18 is Old Vanarana, 1,700 px away."""
    at = lambda floor: {"x": 0, "y": 0, "floor": floor}
    assert through(at(0), at(9), [MOUTH]) is None and through(at(9), at(0), [MOUTH]) is None  # 9 is MOUTH's group, no floor of it


def test_the_way_into_a_cave_is_not_the_way_down_in_it():
    """Hangeh Afrasiyab: right after you came in, the route sent you back through the passage you had just taken."""
    way_in = {"x": 340, "y": 0, "floor": 3, "group": 8, "out": False, "on": 1, "apart": False}  # stands in cave 9, leads into 8
    down = {"x": 500, "y": 100, "floor": 4, "group": 8, "out": False, "on": 0, "apart": False}
    doors, top, deep = [MOUTH, way_in, down], {"x": 340, "y": 0, "floor": 3}, {"x": 520, "y": 0, "floor": 4}
    assert through(top, deep, doors) == [down] and through(deep, top, doors) == [down]
    assert through({"x": 0, "y": 0, "floor": 0}, deep, doors) == [MOUTH, way_in, down]


def test_what_is_next_to_you_comes_before_a_stop_far_away():
    way = lambda x: {"x": x, "y": 0}
    pin = lambda i, x, w: {"id": i, "x": x, "y": 0, "way": way(w)}
    stops = [{**way(0), "waypoint": True}, pin("a", 10, 0), {**way(900), "waypoint": True}, pin("b", 900, 900), pin("c", 940, 900), pin("d", 860, 900)]
    done = set()
    left, at = lambda s: s["id"] not in done, {"x": 942, "y": 0}
    r = detour(stops, 1, left, at)
    assert [s.get("id", "tp") for s in r] == ["c", "b", "d", "tp", "a"]  # the whole walk, without its teleport
    assert detour(r, 0, left, at) is None and next_stop(r, left, at) == (0, False)
    assert detour(stops, 1, left, {"x": 500, "y": 0}) is None  # nothing around you
    assert detour(stops, 1, left, {**at, "floor": 2}) is None  # it's above you
    done |= {"b", "c", "d"}
    assert detour(stops, 1, left, at) is None and detour(stops, 6, left, at) is None


def test_a_route_finishes_the_cave_before_it_leaves():
    left = [{"id": f"{f}-{x}", "x": x, "y": 0, "ug": bool(f), "floor": f} for x in range(0, 200, 20) for f in (0, 1)]
    floors = [s["floor"] for s in region_route(left, [{"x": -10, "y": 0}], {"x": -10, "y": 0}) if "id" in s]
    assert "0" not in "".join(map(str, floors)).strip("0")  # in once, out once


def test_farming_ticks_off_where_you_have_been_and_skips_a_walk_you_cant_teleport_to(tmp_path):
    from types import SimpleNamespace
    from ultimap.app import MainWindow as W
    from ultimap.markers import MarkerDB
    (tmp_path / "m.json").write_text("[]")
    ways = [{"x": 0, "y": 0}, {"x": 5000, "y": 0}]
    stops = region_route([{"id": f"stop-{x}", "x": x, "y": 0} for x in (50, 100, 150, 5050, 5100)], ways, best_first=True)
    calls, w = [], SimpleNamespace(pos=None, floor=0, routes=SimpleNamespace(doors={}, far=lambda m: walk_to), opts={"radius": 40, "hold": True}, db=MarkerDB(str(tmp_path / "m.json"), str(tmp_path / "claimed.json")), js=lambda *a: calls.append(a))
    w.route_items = {90: {"id": 90, "group": "Materials", "count": 5}}
    w.route = {"id": 90, "name": "Crystal Core", "stops": stops, "next": 0, "farm": True}
    w.send_farmed = lambda: None
    w.here, w.holding = lambda: W.here(w), lambda: W.holding(w)
    w.to_get, w.update_nearby = lambda s: W.to_get(w, s), lambda: W.advance_route(w)
    go = lambda x: (setattr(w, "pos", (x, 0)), W.advance_route(w), w.route["next"])[-1]
    assert go(2000) == 0 and go(5) == 1  # teleport, then the first spot
    assert go(100) == 1 and go(75) == 1 and calls[-1] == ("setRouteNext", 1, [2])  # the second one first: it counts too
    assert go(50) == 1 and go(75) == 3  # still there, then walking on
    W.skip_stop(w)
    assert stops[w.route["next"]].get("waypoint")  # the third skipped: on to the next walk
    W.skip_stop(w)
    assert w.route["next"] == len(stops) and all(s.get("done") for s in stops if "id" in s)
    W.skip_stop(w)  # nothing left: nothing happens
    assert {k.split("/")[2] for k in w.db.farmed} == {"50", "100"}  # what you got is remembered, what you skipped isn't


def test_the_next_farming_route_leaves_out_what_is_not_back_yet(tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    from ultimap import app
    spots = [{"x": x, "y": 0, "ug": False, "floor": 0} for x in (50, 100)]
    monkeypatch.setattr(app.importer, "waypoints", lambda *a, **k: [])
    r = app.RouteData()
    r.doors, r._run = {2: []}, lambda *a: spots
    sent = []
    r.guide.connect(lambda map_id, name, stops, item: sent.append([s["x"] for s in stops]))
    item, key = {"id": 90, "name": "Crystal Core"}, lambda x: app.farm_key(2, 90, {"x": x, "y": 0})
    for farmed in ((), {key(50)}, {key(50), key(100)}, {key(50).replace("/90/", "/9/")}):
        r._farm(2, item, "", [], None, "en-us", farmed)
    assert sent == [[50, 100], [100], [], [50, 100]]

    (tmp_path / "m.json").write_text("[]")
    w = MagicMock(db=app.MarkerDB(str(tmp_path / "m.json"), str(tmp_path / "claimed.json")))
    w.db.set_farmed({key(50): 5e9, app.farm_key(2, 9, spots[0]): 5e9, app.farm_key(7, 90, spots[0]): 5e9})
    app.MainWindow.forget_farmed(w, 90)  # "bring back": this item on this map, nothing else
    app.MainWindow.send_farmed(w)
    w.js.assert_called_with("setFarmed", {"9": [5e9]})
    assert len(w.db.farmed) == 2


def test_while_a_route_runs_only_its_stops_are_offered(tmp_path):
    import json
    from unittest.mock import MagicMock
    from ultimap.app import CATS, MainWindow as W
    from ultimap.markers import AutoCollect, MarkerDB
    pins = [{"id": i, "type": t, "cat": c, "x": x, "y": 0} for i, t, c, x in (
        ("ice", "Prime Ice Construct", "puzzles", 1), ("o1", "Cryoculus", "oculi", 20), ("chest", "Common Chest", "chests", 30), ("o2", "Cryoculus", "oculi", 300))]
    (tmp_path / "m.json").write_text(json.dumps(pins))
    w = MagicMock(title="", pos=(0, 0), floor=0, nearby=[], closest=[], asked=set(), stale=False, character="", scale=1, heading=None, route=None, line=[],
                  opts={**dict.fromkeys(CATS, True), "rarity": "", "diff": "", "radius": 40, "spot": "", "iconSize": 100, "autoCollect": True, "hold": False, "mode": "full"},
                  setup_open=False, placer=None, db=MarkerDB(str(tmp_path / "m.json"), str(tmp_path / "c.json")))
    w.routes.doors, w.routes.far, w.shows, w.spots_around = {}, lambda m: walk_to, lambda key: True, lambda: [{"id": "farm-0", "type": "Hilichurl", "x": 5, "y": 5}]
    for name in ("only", "offered", "here", "to_get", "route_pin", "holding", "advance_route", "update_nearby"):
        setattr(w, name, getattr(W, name).__get__(w))

    def seen():
        w.update_nearby()
        ids = lambda view, k: [i[0]["id"] for i in view.update_view.call_args.args[k]]
        return [m["id"] for m in w.closest], [m["id"] for m, _ in w.nearby], ids(w.overlay, 0), ids(w.popout, 2)
    everything = ["ice", "o1", "chest", "o2", "farm-0"]
    assert seen() == (["ice"], everything[:4], everything, everything)
    stop = lambda i, x: {"id": i, "x": x, "y": 0, "ug": False}
    w.route = {"name": "Snezhnaya", "icon": None, "farm": False, "next": 0, "stops": [stop("o1", 20), stop("o2", 300)]}
    big = ["o1", "o2", "ice", "chest", "farm-0"]
    assert seen() == (["o1"], ["o1", "o2"], ["o1", "o2"], big)  # not the puzzle you're standing on
    w.opts["oculi"] = False  # hidden on the map: still what the route is for
    assert seen()[:3] == (["o1"], ["o1", "o2"], ["o1", "o2"])
    w.opts["oculi"] = True
    w.auto, w.just, w.flash.isActive.return_value = AutoCollect(dwell=0), [], False
    w.badge.reset_mock()
    stand = lambda x: [W.on_fix(w, x, 0, 1, 9, False, None) for _ in range(3)] and w.db.claimed
    assert stand(2) == set() and stand(31) == set()  # auto-collect: at the puzzle, then at the chest
    w.auto.reset()
    w.opts["hold"] = True  # the stop stays until you claim or skip it
    assert stand(19) == set() and w.route["next"] == 0
    w.opts["hold"] = False
    assert stand(19) == {"o1"}
    assert [[m["id"] for m in c.args[0]] for c in w.badge.show_markers.call_args_list[-4:]] == [["o1"], [], [], []]  # back on the badge...
    w.badge.claimed.assert_called_once_with({"o1"})  # ...to blink
    w.pos, w.closest = (0, 0), []
    w.db.set_claimed("o2")
    assert seen()[0] == ["ice"]  # finished: back to everything
    w.route = {"name": "Crystal Core", "icon": None, "farm": True, "next": 0, "stops": [stop("stop-0", 60)]}
    assert seen() == ([], [], ["stop-0"], ["stop-0", "ice", "chest", "farm-0"])  # farming: nothing to claim
