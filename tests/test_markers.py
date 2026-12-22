import json

from ultimap.markers import MarkerDB, category, wanted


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
    assert json.loads(backup.read_text(encoding="utf-8")) == ["a"]  # mirrored, folder created
    local.unlink()  # PC lost / reinstalled
    db2 = MarkerDB(str(mk), str(local), str(backup))
    assert db2.claimed == {"a"} and db2.restored == 1 and local.exists()
    db3 = MarkerDB(str(mk), str(tmp_path / "other.json"), None)  # no backup set
    assert db3.claimed == set()


def test_auto_collect_needs_two_fixes_then_leave_or_dwell():
    from ultimap.markers import AutoCollect

    a, b, ug = {"id": "a", "type": "Chest"}, {"id": "b", "type": "Chest"}, {"id": "u", "type": "Chest", "floorId": 3}
    ac = AutoCollect(hits=2, dwell=2.0)
    assert ac.update([(a, 5)], 20, 0.0) == []        # one fix in range: not yet
    assert ac.update([(a, 50)], 20, 0.1) == []       # a single jittery fix never claims
    assert ac.update([(a, 5)], 20, 0.2) == []
    assert ac.update([(a, 6)], 20, 0.3) == []        # two in a row, still standing there
    assert ac.update([(a, 40)], 20, 0.4) == [a]      # ...then walked away: claimed
    assert ac.update([], 20, 0.5) == []              # only once
    assert ac.update([(b, 3)], 20, 1.0) == []
    assert ac.update([(b, 3)], 20, 2.0) == []
    assert ac.update([(b, 3)], 20, 3.1) == [b]       # stood there 2 s: claimed without leaving
    for t in range(10):                              # underground: never, however long
        assert ac.update([(ug, 1)], 20, 10.0 + t) == []
    assert ac.update([], 20, 30.0) == []


def test_skipped_for_now_stays_unclaimed_but_is_no_target(tmp_path):
    mk, local, backup = tmp_path / "m.json", tmp_path / "claimed-alt.json", tmp_path / "cloud" / "claimed-alt.json"
    mk.write_text(json.dumps([{"id": i, "type": "Common Chest", "x": x, "y": 0} for i, x in (("a", 1), ("b", 9))]))
    db = MarkerDB(str(mk), str(local), str(backup))
    db.set_skipped(["a"])
    assert [m["id"] for m, _ in db.nearby_unclaimed(0, 0, 50)] == ["b"] and db.claimed == set()
    local.unlink()
    (tmp_path / "skipped-alt.json").unlink()  # PC lost: both come back from the backup folder
    db = MarkerDB(str(mk), str(local), str(backup))
    assert db.skipped == {"a"} and not db.left(db.markers[0])
    db.set_claimed("a")
    db.set_claimed("a", False)  # undoing a claim brings the skip back
    assert db.skipped == {"a"}
    db.set_skipped(["a"], False)
    assert MarkerDB(str(mk), str(local), str(backup)).skipped == set()


def test_filters():
    rich = {"type": "Luxurious Chest", "icon": "icons/46.png", "diff": 3}
    plain = {"type": "Common Chest", "icon": "icons/17.png"}  # nobody rated it
    oculus = {"type": "Anemoculus", "icon": "icons/5.png", "diff": 1}
    assert all(wanted(m) for m in (rich, plain, oculus))
    assert [wanted(m, rarity=["46"]) for m in (rich, plain, oculus)] == [True, False, True]  # rarity is about chests only
    assert [wanted(m, diff=["0", "1"]) for m in (rich, plain, oculus)] == [False, True, True]
    assert not wanted(rich, cats={"oculi"}, rarity=["46"])
