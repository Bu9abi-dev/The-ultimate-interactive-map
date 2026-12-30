from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest

from ultimap.routes import region_route
from ultimap.terrain import Terrain, ahead, curve
from ultimap.tiles import make_tiles


@pytest.fixture(scope="module")
def land(tmp_path_factory):
    """Grassland with a lake in the middle (400-600), and a cave whose hall is an L."""
    d = tmp_path_factory.mktemp("map")
    img = np.full((1000, 1000, 3), (60, 140, 130), np.uint8)
    img[300:700, 400:600] = (118, 110, 43)
    cv2.imwrite(str(d / "map.png"), img)
    make_tiles(str(d / "map.png"), str(d / "tiles"))
    hall = np.zeros((200, 200, 4), np.uint8)
    hall[:, :40] = hall[160:, :] = 255
    cv2.imwrite(str(d / "1.png"), hall)
    return Terrain(str(d), 7, [{"id": 1, "path": str(d / "1.png"), "x0": 0, "y0": 0, "x1": 200, "y1": 200}])


def at(x, y, **k):
    return {"x": x, "y": y, "floor": 0, **k}


def test_goes_round_a_lake_and_straight_over_open_ground(land):
    (leg,) = land.line([at(380, 330), at(620, 330)])
    assert leg[0] == (380, 330) and leg[-1] == (620, 330)
    assert sum(410 < x < 590 and y > 305 for x, y in leg) == 0  # over the north shore
    (leg,) = land.line([at(100, 100), at(250, 160)])
    assert max(abs((y - 100) - (x - 100) * .4) for x, y in leg) < 1
    assert land.walk(at(380, 500), at(620, 500)) > 300 and land.walk(at(100, 100), at(200, 100)) == 100


def test_stays_in_a_caves_halls(land):
    (leg,) = land.line([at(20, 20, floor=1), at(180, 180, floor=1)])
    assert all(x < 48 or y > 152 for x, y in leg)


def test_the_curve_passes_every_stop_softly():
    pts = [(0, 0), (100, 0), (100, 100), (100, 100), (30, 90)]
    legs = curve(pts)
    assert [(leg[0], leg[-1]) for leg in legs] == list(zip(pts, pts[1:]))
    line = np.array([p for leg in legs[:2] for p in leg[bool(leg[0] != pts[0]):]])
    turn = np.diff(np.unwrap(np.arctan2(*np.diff(line, axis=0).T[::-1])))
    assert np.abs(turn).max() < .6  # no corner, though the stops make a right angle


def test_what_is_left_of_the_line():
    line = [[(0, 0), (20, 0), (40, 0)], [(40, 0), (40, 50)]]
    assert ahead(line, (18, 3)) == [[(40, 0)], line[1]]
    assert ahead(line, (39, 0)) == [[(40, 0)], line[1]]


def test_a_route_teleports_instead_of_swimming(land):
    ways, left = [at(390, 600), at(610, 640)], [at(395, 500, id="near", ug=False), at(605, 500, id="over", ug=False)]
    names = lambda **k: [s.get("id", "teleport") for s in region_route(left, ways, at(390, 500), **k)]
    assert names() == ["near", "over"]  # as the crow flies
    assert names(terrain=land) == ["near", "teleport", "over"]


def test_a_new_line_is_only_asked_for_when_you_leave_it_or_go_elsewhere():
    from ultimap.app import MainWindow as W
    stops = [at(x, 0, id=str(x)) for x in (100, 200, 300)]
    w = MagicMock(pos=(0, 0), floor=0, stale=False, nearby=[], line=[], line_for=None, line_n=0, line_busy=False,
                  route={"stops": stops, "next": 0, "farm": False})
    w.here, w.to_get, w.on_line = lambda: W.here(w), lambda s: True, lambda n, legs: W.on_line(w, n, legs)
    asked = w.routes.plan_line

    def go(x, y=0):
        w.pos = (x, y)
        W.update_line(w)
        return asked.call_count
    assert go(0) == 1 and go(5) == 1  # once, also while it's being worked out
    legs = curve([(0, 0), (100, 0), (200, 0), (300, 0)])
    W.on_line(w, 0, [])  # an old one that comes late
    assert w.line == []
    W.on_line(w, 1, legs)
    assert go(50, 10) == 1
    w.route["next"] = 1
    assert go(98) == 1 and w.line == legs[1:]  # got it: the rest of the same line
    assert go(120, 60) == 2  # walked off
