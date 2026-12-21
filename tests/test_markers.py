import json

from ultimap.markers import MarkerDB, category


def test_nearest_unclaimed_and_persistence(tmp_path):
    mp, cp = tmp_path / "m.json", tmp_path / "c.json"
    mp.write_text(json.dumps([
        {"id": "a", "type": "Common Chest", "x": 10, "y": 10},
        {"id": "b", "type": "Anemoculus", "x": 30, "y": 10},
        {"id": "c", "type": "Common Chest", "x": 500, "y": 500},
    ]))
    db = MarkerDB(str(mp), str(cp))
    assert [m["id"] for m, _ in db.nearby_unclaimed(12, 10, 50)] == ["a", "b"]
    db.set_claimed("a")
    assert [m["id"] for m, _ in db.nearby_unclaimed(12, 10, 50)] == ["b"]
    assert db.nearby_unclaimed(12, 10, 5) == []
    assert db.nearby_unclaimed(12, 10, 50, cats={"chests"}) == []
    assert category("Anemoculus") == "oculi" and category("Precious Chest") == "chests" and category("Shrine") == "other"
    assert MarkerDB(str(mp), str(cp)).claimed == {"a"}
