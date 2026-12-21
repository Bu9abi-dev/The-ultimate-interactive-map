import json

from ultimap.markers import MarkerDB


def test_nearest_unclaimed_and_persistence(tmp_path):
    mp, cp = tmp_path / "m.json", tmp_path / "c.json"
    mp.write_text(json.dumps([
        {"id": "a", "type": "Common Chest", "x": 10, "y": 10},
        {"id": "b", "type": "Anemoculus", "x": 30, "y": 10},
        {"id": "c", "type": "Common Chest", "x": 500, "y": 500},
    ]))
    db = MarkerDB(str(mp), str(cp))
    assert db.nearest_unclaimed(12, 10, 50)["id"] == "a"
    db.set_claimed("a")
    assert db.nearest_unclaimed(12, 10, 50)["id"] == "b"
    assert db.nearest_unclaimed(12, 10, 50, types={"Common Chest"}) is None
    assert MarkerDB(str(mp), str(cp)).claimed == {"a"}
