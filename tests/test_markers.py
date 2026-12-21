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
    assert category({"type": "Anemoculus"}) == "oculi" and category({"type": "Precious Chest"}) == "chests" \
        and category({"type": "Shrine"}) == "other" and category({"type": "Sealed Chest", "cat": "puzzles"}) == "puzzles"
    assert MarkerDB(str(mp), str(cp)).claimed == {"a"}


def test_backup_mirror_and_restore(tmp_path):
    import json
    from ultimap.markers import MarkerDB

    mk = tmp_path / "markers.json"
    mk.write_text(json.dumps([{"id": "a", "type": "Common Chest", "x": 0, "y": 0},
                              {"id": "b", "type": "Geoculus", "x": 5, "y": 5}]))
    local, backup = tmp_path / "claimed.json", tmp_path / "OneDrive" / "UltimateMap" / "claimed.json"
    db = MarkerDB(str(mk), str(local), str(backup))
    db.set_claimed("a")
    assert json.loads(backup.read_text()) == ["a"]  # mirrored, folder created
    local.unlink()  # PC lost / reinstalled
    db2 = MarkerDB(str(mk), str(local), str(backup))
    assert db2.claimed == {"a"} and db2.restored == 1 and local.exists()
    db3 = MarkerDB(str(mk), str(tmp_path / "other.json"), None)  # no backup set
    assert db3.claimed == set()
