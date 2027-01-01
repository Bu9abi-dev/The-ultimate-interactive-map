import json
from types import SimpleNamespace

from ultimap.markers import LEVELS, MarkerDB, category, claimable, wanted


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


def test_a_damaged_claims_file_goes_back_one_change(tmp_path):
    """A power cut mid-save can leave claimed.json full of zeros: that read as "nothing claimed", and the next save made it so."""
    import json
    from ultimap.markers import MarkerDB

    mk, local = tmp_path / "markers.json", tmp_path / "claimed.json"
    mk.write_text(json.dumps([{"id": i, "type": "Common Chest", "x": 0, "y": 0} for i in "abc"]))
    db = MarkerDB(str(mk), str(local))
    db.set_claimed("a"), db.set_claimed("b")
    local.write_bytes(b"\0" * 9)
    db = MarkerDB(str(mk), str(local))
    assert db.claimed == {"a"}  # the list from before the last change
    db.set_claimed("c")
    assert json.loads(local.read_text()) == ["a", "c"] and MarkerDB(str(mk), str(local)).claimed == {"a", "c"}
    local.write_bytes(b"")  # damaged again: the damaged file had not replaced the spare
    assert MarkerDB(str(mk), str(local)).claimed == {"a"}
    local.unlink()  # closed between the two steps of a save
    assert MarkerDB(str(mk), str(local)).claimed == {"a"}


def walk(ac, pins, *steps):
    """steps: (seconds, x). Ten fixes a second, from one x to the next along y = 0. Returns what was claimed, in order."""
    got, t, x = [], getattr(ac, "t", 0.0), steps[0][1]
    for secs, to in steps:
        n = max(1, round(secs * 10))
        for k in range(1, n + 1):
            at, t = x + (to - x) * k / n, t + .1
            near = sorted(((m, abs(m["x"] - at)) for m in pins if m["id"] not in got and abs(m["x"] - at) <= ac.away), key=lambda n: n[1])
            got += [m["id"] for m in ac.update(near, t, (at, 0))]
        x = to
    ac.t = t
    return got


def test_auto_collect_takes_what_you_stood_at_or_stopped_at_and_left():
    from ultimap.markers import AutoCollect

    chest, next_one, oculus = ({"id": i, "type": t, "x": x, "y": 0} for i, t, x in (("a", "Chest", 0), ("b", "Chest", 40), ("o", "Anemoculus", 0)))
    assert walk(AutoCollect(), [chest], (0, -40), (20, 40)) == []  # running past it, right over it
    assert walk(AutoCollect(), [chest], (0, 4), (5.5, 4)) == [] and walk(AutoCollect(), [chest], (0, 4), (6.5, 4)) == ["a"]  # six seconds there
    assert walk(AutoCollect(), [chest], (0, 9), (60, 9), (10, 40)) == []  # too far from it
    ac = AutoCollect()
    assert walk(ac, [chest, next_one], (0, -20), (5, 0), (1.5, 0), (4, 14)) == []  # opened it, still near
    assert walk(ac, [chest, next_one], (0, 14), (1, 17)) == ["a"]  # on the way to the next one
    assert walk(AutoCollect(), [chest], (0, 0), *[(2, x) for x in (6, 0) * 10]) == []  # a fight around it: moving isn't standing
    assert walk(AutoCollect(), [oculus], (0, -40), (20, 40)) == ["o"]  # you needn't stop for an oculus
    ac = AutoCollect()
    assert ac.update([(oculus, 0)], 0, (0, 0)) == [] and ac.update([], .1, (40, 0)) == []  # a single jittery fix never claims

    ac = AutoCollect()
    walk(ac, [chest], (0, 0), (2, 0))
    ac.pause()  # the big map, from the chest...
    assert ac.update([], ac.t + 9, (500, 0)) == [chest]  # ...and teleported away
    walk(ac, [chest], (0, 0), (5, 0))
    ac.pause()
    ac.t += 9
    assert walk(ac, [chest], (0, 0), (5, 0)) == []  # time in a menu isn't time at it


def test_underground_only_what_is_down_there_is_nearby(tmp_path):
    ms = [{"id": "hill", "type": "Common Chest", "x": 0, "y": 0}, {"id": "cave", "type": "Common Chest", "x": 9, "y": 0, "floorId": 3}]
    (tmp_path / "m.json").write_text(json.dumps(ms))
    db = MarkerDB(str(tmp_path / "m.json"), str(tmp_path / "c.json"))
    near = lambda **k: [m["id"] for m, _ in db.nearby_unclaimed(0, 0, 50, **k)]
    assert near() == ["hill", "cave"] and near(deep=True) == ["cave"]


def test_auto_collect_takes_the_nearest_first():
    from ultimap.markers import AutoCollect

    a, b = ({"id": i, "type": "Chest", "x": x, "y": 0} for i, x in (("a", 0), ("b", 4)))
    assert walk(AutoCollect(), [a, b], (0, 1), (2, 1), (5, 30)) == ["a"]  # the other one is for you to claim
    assert walk(AutoCollect(), [a, b], (0, 1), (11.5, 1)) == ["a"] and walk(AutoCollect(), [a, b], (0, 1), (13, 1)) == ["a", "b"]  # as long again for the second
    ac = AutoCollect()
    ac.spared.add("a")  # claimed with its region, which you undid: not again until you've walked away
    assert walk(ac, [a], (0, 1), (9, 1), (4, 30)) == [] and walk(ac, [a], (0, 30), (5, 1), (7, 1)) == ["a"]


def test_auto_collect_leaves_what_you_undid_or_skipped(tmp_path):
    from unittest.mock import MagicMock
    from ultimap.app import CATS, MainWindow as W
    from ultimap.markers import AutoCollect
    mk = tmp_path / "m.json"
    mk.write_text(json.dumps([{"id": i, "type": "Anemoculus", "area": "Mondstadt", "x": x, "y": 0} for i, x in (("a", 0), ("b", 300), ("c", 600))]))

    def start():
        w = MagicMock(floor=0, route=None, setup_open=False, undo_stack=[], db=MarkerDB(str(mk), str(tmp_path / "claimed-alt.json")), auto=AutoCollect(),
                      opts={**dict.fromkeys(CATS, True), "rarity": "", "diff": "", "radius": 40, "autoCollect": True, "hold": False})
        for name in ("only", "offered", "holding", "set_claimed", "set_skipped"):
            setattr(w, name, getattr(W, name).__get__(w))
        return w

    def visit(w, *xs):
        for x in xs:
            for at in (x, x, x + 100):  # up to it and away
                W.on_fix(w, at, 0, 1, 9, False, None)
        return w.db.claimed

    w = start()
    for x in (-18, -9, 0, 9, 18, 100):  # past it, 8 px off: only seen, not taken
        W.on_fix(w, x, 8, 1, 9, False, None)
    assert w.db.claimed == set()
    assert visit(w, 0) == {"a"}
    W.undo_claim(w)
    assert visit(w, 0, 0) == set() and w.db.left(w.db.markers[0])  # still to get, however often you pass by
    assert visit(w, 300) == {"b"}
    w.set_claimed("b", False)  # the pin's own button does the same as Undo
    w = start()  # the app was closed
    assert visit(w, 0, 300, 600) == {"c"}
    w.set_claimed("a", True)
    assert w.db.claimed == {"a", "c"}  # you can still claim it yourself

    w = start()
    w.db.claimed.clear()
    w.db.undone.clear()
    W.mark_regions(w, ["Mondstadt|*"], True)
    W.undo_claim(w)  # the wrong nation: that says nothing about each of its pins
    assert visit(w, 900, 0, 300) == {"a", "b"}
    for _ in range(2):
        W.on_fix(w, 600, 0, 1, 9, False, None)
    w.set_skipped(["c"], True)  # skipped while standing at it: gone from the list, but not because you walked away
    assert visit(w, 900) == {"a", "b"}


def test_claim_keys_stay_put_while_tracking_jitters():
    a, b, c, far = ({"id": i, "x": x, "y": 0} for i, x in (("a", 0), ("b", 4), ("c", 8), ("far", 30)))  # a, b, c: one spot
    ids = lambda *args: [m["id"] for m in claimable(*args)]
    assert ids([], [(a, 5), (far, 25)], 40) == ["a"] and ids(["a"], [(far, 5), (a, 25)], 40) == ["far"]  # apart: the one you're at, no question
    assert ids(["a"], [(a, 12), (far, 18), (b, 16)], 40) == ["a", "b"]  # the second key is for what shares the spot, not for what is next nearest
    assert ids([], [(a, 41)], 40) == [] and ids([], [(a, 5), (b, 6), (c, 7)], 40) == ["a", "b"]
    assert ids(["a", "b"], [(b, 5), (a, 6)], 40) == ["a", "b"]  # b is nearer now: same keys
    assert ids(["a"], [(a, 45)], 40) == ["a"] and ids(["a"], [(a, 51)], 40) == []  # a little past the edge: still there
    assert ids(["a", "b"], [(b, 5)], 40) == ["b"]  # a claimed: b is the only one
    assert ids(["a", "b"], [(b, 5), (c, 9)], 40) == ["c", "b"]
    assert ids(["a"], [(b, 3), (a, 9)], 40) == ["a", "b"]
    assert ids(["a", "b"], [(c, 2), (b, 20), (a, 30)], 40) == ["c", "b"]  # walked over to c
    assert ids(["a", "b"], [(b, 30), (a, 2), (c, 3)], 40, "b") == ["b", "a"]  # b is the route's stop: first key, whatever is closer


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
    cave = {**plain, "id": "c", "floorId": 7}
    assert [[wanted(m, level=v) for m in (rich, cave)] for v in LEVELS] == [[True, True], [True, False], [False, True]]
    assert wanted(cave, ids={"c"}, level="surface")  # a running route keeps its stops


def test_a_map_without_floors_shows_its_pins_whatever_the_level():
    from ultimap.app import CATS, MainWindow

    win = SimpleNamespace(opts={**dict.fromkeys(CATS, True), "rarity": "", "diff": "", "level": "under"}, floors={}, pos=(0, 0),
                          spots=[{"x": 1, "y": 0, "floorId": 0}, {"x": 2, "y": 0, "floorId": -1}])
    win.level = lambda: MainWindow.level(win)
    chest = {"id": "a", "type": "Common Chest", "icon": "icons/17.png"}
    assert wanted(chest, **MainWindow.only(win)) and len(MainWindow.spots_around(win)) == 2  # all of Enkanomiya is one level
    win.floors = {7: {}}
    assert not wanted(chest, **MainWindow.only(win)) and [s["x"] for s in MainWindow.spots_around(win)] == [2]


def test_a_whole_nation_at_once_and_undo_puts_back_what_was_there(tmp_path):
    from unittest.mock import MagicMock
    from ultimap.app import MainWindow

    mk, cl = tmp_path / "markers.json", tmp_path / "claimed.json"
    pins = [("a", "Mondstadt", "Dragonspine"), ("b", "Mondstadt", "Windrise"), ("c", "Mondstadt", ""), ("d", "Liyue", "Lisha")]
    mk.write_text(json.dumps([{"id": i, "type": "Common Chest", "x": 0, "y": 0, "area": a, "region": r} for i, a, r in pins]))
    w = MagicMock(db=MarkerDB(str(mk), str(cl)), undo_stack=[])
    w.db.claimed, w.db.imported = {"a", "d"}, {"a"}
    saved = lambda: MarkerDB(str(mk), str(cl))
    mark = lambda *keys, explored=True: MainWindow.mark_regions(w, keys, explored)
    says = lambda: next(c.args for c in reversed(w.js.call_args_list) if c.args[0].startswith("toast"))

    mark("Mondstadt|*")
    assert saved().claimed == {"a", "b", "c", "d"} and says()[0] == "toastUndo"
    assert says()[1]["p"] == {"n": 2, "name": "Mondstadt"}
    mark("Mondstadt|*")  # nothing left to claim: no Undo button, it would take back something else
    assert says()[0] == "toast" and len(w.undo_stack) == 1
    MainWindow.undo_claim(w)
    assert saved().claimed == {"a", "d"} and saved().imported == {"a"}  # claimed before: still there

    mark("Mondstadt|*", explored=False)
    assert saved().claimed == {"d"} and saved().imported == set()
    MainWindow.undo_claim(w)
    assert saved().claimed == {"a", "d"} and saved().imported == {"a"} and not w.undo_stack

    mark("Mondstadt|", "Liyue|*")  # setup sends several; "" is only what's outside every region
    assert saved().claimed == {"a", "c", "d"}


def test_all_of_one_kind_at_once(tmp_path):
    from unittest.mock import MagicMock
    from ultimap.app import MainWindow

    mk = tmp_path / "markers.json"
    kinds = {"o": ("Anemoculus", "icons/5.png", "Mondstadt"), "c": ("Common Chest", "icons/17.png", "Mondstadt"), "l": ("Luxurious Chest", "icons/46.png", "Mondstadt"), "g": ("Geoculus", "icons/6.png", "Liyue")}
    mk.write_text(json.dumps([{"id": i, "type": t, "icon": p, "x": 0, "y": 0, "area": a, "region": "r"} for i, (t, p, a) in kinds.items()]))
    w = MagicMock(db=MarkerDB(str(mk), str(tmp_path / "claimed.json")), undo_stack=[])
    def mark(key, kind, explored=True):
        MainWindow.mark_regions(w, [key], explored, kind)
        return w.db.claimed, next(c.args[1] for c in reversed(w.js.call_args_list) if c.args[0].startswith("toast"))
    assert mark("*|*", "oculi") == ({"o", "g"}, {"k": "msg.kindClaimed", "p": {"n": 2, "name": "Whole map", "what": "Oculi"}})
    assert mark("Mondstadt|*", "icons/46.png") == ({"o", "g", "l"}, {"k": "msg.kindClaimed", "p": {"n": 1, "name": "Mondstadt", "what": "Luxurious Chest"}})
    assert mark("Mondstadt|r", "oculi", False) == ({"g", "l"}, {"k": "msg.kindReset", "p": {"n": 1, "name": "r", "what": "Oculi"}})
    for _ in range(3):
        MainWindow.undo_claim(w)
    assert w.db.claimed == set()
    assert mark("*|*", "")[0] == set(kinds)


def test_only_main_puzzles_count_as_puzzles(tmp_path):
    mk = tmp_path / "markers.json"  # as an earlier version saved them
    mk.write_text(json.dumps([{"id": "a", "type": "Enemies (First-Time Victory)", "icon": "icons/79.png", "cat": "puzzles", "x": 0, "y": 0},
                              {"id": "b", "type": "Seelie", "icon": "icons/18.png", "cat": "puzzles", "x": 5, "y": 5},
                              {"id": "c", "type": "Robot", "icon": "icons/714.png", "cat": "puzzles", "x": 6, "y": 6}]))
    db = MarkerDB(str(mk), str(tmp_path / "claimed.json"))
    assert [m["id"] for m, _ in db.nearby_unclaimed(0, 0, 50, cats={"chests", "oculi", "puzzles"})] == ["b"]
    assert [category(m) for m in db.markers] == ["other", "puzzles", "other"]


def test_oculi_are_oculi_in_every_language(tmp_path):
    (tmp_path / "m.json").write_text(json.dumps([
        {"id": "a", "type": "Анемокул", "icon": "icons/5.png", "x": 0, "y": 0},
        {"id": "b", "type": "Алый агат", "icon": "icons/141.png", "x": 9, "y": 0}]))
    assert [m["cat"] for m in MarkerDB(str(tmp_path / "m.json"), str(tmp_path / "c.json")).markers] == ["oculi", "other"]


def test_pin_names_follow_the_language_and_keep_their_group(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from ultimap import i18n
    from ultimap.app import MainWindow
    mk = tmp_path / "markers.json"
    mk.write_text(json.dumps([{"id": str(i), "type": t, "x": i, "y": 0} for i, t in enumerate(["Common Chest", "Anemoculus", "Common Chest"])]))
    db = MarkerDB(str(mk), str(tmp_path / "claimed.json"))
    w = SimpleNamespace(db=db, kinds=[m["type"] for m in db.markers])
    monkeypatch.setattr(i18n, "CURRENT", "ar")
    MainWindow.name_pins(w)
    assert [m["type"] for m in db.markers] == ["صندوق عادي", "Anemoculus", "صندوق عادي"]
    assert [category(m) for m in db.markers] == ["chests", "oculi", "chests"]
    monkeypatch.setattr(i18n, "CURRENT", "en")
    MainWindow.name_pins(w)
    assert [m["type"] for m in db.markers] == w.kinds


def test_farmed_spots_are_kept_until_they_are_back(tmp_path):
    (tmp_path / "m.json").write_text("[]")
    load = lambda: MarkerDB(str(tmp_path / "m.json"), str(tmp_path / "claimed-alt.json"))
    load().set_farmed({"2/90/1.5/2.0": 5e9, "2/90/9.0/9.0": 1.0})
    assert load().farmed == {"2/90/1.5/2.0": 5e9}
    (tmp_path / "farmed-alt.json").write_text("{broken")
    assert load().farmed == {}


def test_backup_file_brings_back_claimed_and_skipped(tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    from ultimap import app
    mk = tmp_path / "m.json"
    mk.write_text(json.dumps([{"id": i, "type": "Common Chest", "x": 1, "y": 1} for i in "abc"]))
    old = MarkerDB(str(mk), str(tmp_path / "old" / "claimed.json"))
    old.claimed, old.skipped = {"a"}, {"b"}
    one, bad = tmp_path / "ultimap-claims.json", tmp_path / "farmed.json"
    app.write_backup(str(one), old)
    bad.write_text('{"a": 1}')
    claimed, skipped = tmp_path / "claimed-alt.json", tmp_path / "skipped-alt.json"  # the backup folder's two lists
    claimed.write_text('["a"]')
    skipped.write_text('["b"]')

    def restore(*paths):
        db = MarkerDB(str(mk), str(tmp_path / "new-claimed.json"))
        db.claimed, db.skipped = {"c"}, set()
        w = MagicMock(db=db, undo_stack=[])
        monkeypatch.setattr(app.QFileDialog, "getOpenFileNames", lambda *a: ([str(p) for p in paths], ""))
        app.MainWindow.import_claims(w)
        got = db.claimed.copy(), db.skipped.copy()
        app.MainWindow.undo_claim(w)
        assert (db.claimed, db.skipped) == ({"c"}, set())
        return got

    assert restore(one) == restore(claimed, skipped) == ({"a", "c"}, {"b"})
    assert restore(skipped) == ({"c"}, {"b"})  # skipped pins never turn into claims
    assert restore(claimed, bad) == ({"c"}, set())  # one bad file: nothing changes


def test_one_file_brings_back_everything(tmp_path, monkeypatch):
    """Every profile, the settings and the hotkeys, onto a new PC and onto a phone; and one undo takes it all out again."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from ultimap import app, hotkeys
    mk = tmp_path / "markers.json"
    mk.write_text(json.dumps([{"id": i, "type": "Common Chest", "x": 1, "y": 1} for i in "abcd"]))
    monkeypatch.setattr(app, "map_dir", lambda *a: tmp_path)
    monkeypatch.setattr(app, "HOTKEYS", dict(hotkeys.DEFAULTS))

    class Window(app.MainWindow):
        def __init__(self, folder, device="pc", **opts):
            self.__dict__.update(DEVICE=device, folder=tmp_path / folder, profiles=["Main"], profile="Main", backup_dir="", undo_stack=[], character="",
                                 settings=MagicMock(), auto=SimpleNamespace(spared=set()), said=[], route=None, badge=MagicMock(),
                                 popout=SimpleNamespace(saved=lambda: {"popoutZoom": "1.0"}, restore=lambda new: None),
                                 opts={"mode": "safe", "radius": 40, "dark": False, "spot": "Top centre", "hideClaimed": False, "explore": True, **opts})
            self.folder.mkdir()
            here[0] = self.folder
            self.open_db()

        js = lambda self, *a: self.said.append(a)
        send_markers = send_profiles = update_nearby = maybe_setup = lambda self: None

        def set_option(self, k, v):
            self.opts[k] = int(v) if k == "radius" else v == "true" if isinstance(self.opts[k], bool) else v

        def use_hotkeys(self, keys):
            app.HOTKEYS.update(keys)

        def state(self):
            return {n: {k: v for k, v in self.profile_db(n).lists().items() if v} for n in self.profiles}, dict(self.opts), dict(app.HOTKEYS)

        def load(self, path):
            monkeypatch.setattr(app.QFileDialog, "getOpenFileNames", lambda *a: ([str(path)], ""))
            self.import_claims()

    monkeypatch.setattr(app, "claims_dir", lambda: here[0])
    here = [None]  # the folder of the PC or phone in use
    old = Window("old", mode="full", radius=60, hideClaimed=True)
    old.db.claimed = {"a"}
    old.db.save()
    old.profiles.append("Alt")
    old.switch_profile("Alt")
    old.db.set_skipped(["b"])
    old.db.set_claimed("c")
    old.db.set_claimed("c", False)  # undone by hand: stays yours to claim
    old.use_hotkeys({"claim": "f12"})
    want = old.state()
    file = tmp_path / "catlas.json"
    app.write_backup(str(file), old.db, **old.everything())
    assert json.loads(file.read_text())["skipped"] == ["b"]  # where versions up to 0.1.273 look

    app.HOTKEYS.update(hotkeys.DEFAULTS)
    new = Window("new")
    new.db.set_claimed("d")
    before = new.state()
    new.load(file)
    assert new.state() == ({**want[0], "Main": {"claimed": ["a", "d"]}}, want[1], want[2])
    assert new.said[-1][0] == "toastUndo" and new.said[-1][1]["p"]["n"] == 1
    new.undo_claim()
    assert new.state() == before

    data = json.loads(file.read_text())  # from a PC to a phone: no keys, and what shows over the game stays the phone's own
    data["settings"] |= {"radius": "9999999", "nonsense": "1", "spot": 5}
    data["profile"], data["profiles"] = "Alt", {"Alt": data["profiles"]["Alt"]}
    file.write_text(json.dumps(data))
    phone = Window("phone", device="phone")
    phone.load(file)
    assert (phone.profile, phone.profiles, phone.opts["mode"], phone.opts["radius"], phone.opts["hideClaimed"]) == ("Alt", ["Main", "Alt"], "safe", 40, True)
    assert app.HOTKEYS == hotkeys.DEFAULTS
    for bad in ({"claimed": [], "profiles": []}, {"claimed": [], "profiles": {"x": {"claimed": [1]}}}, {"claimed": "a"}):
        file.write_text(json.dumps(bad))
        was = phone.state()
        phone.load(file)
        assert phone.state() == was and phone.said[-1][1]["k"] == "msg.badBackup"
