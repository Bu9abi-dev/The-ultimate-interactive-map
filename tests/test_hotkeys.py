from ultimap import hotkeys as hk


def test_valid_and_label():
    for combo in ("f8", "f24", "k", "1", "num1", "page_up", "ctrl+k", "ctrl+alt+shift+f1"):
        assert hk.valid(combo), combo
    for combo in ("", "f25", "f0", "ctrl", "shift+ctrl+k", "escape", "win+k", "ctrl+", "k+ctrl"):
        assert not hk.valid(combo), combo
    assert [hk.label(c) for c in ("f8", "ctrl+shift+k", "num1", "page_up")] == ["F8", "Ctrl+Shift+K", "Num 1", "PgUp"]
    assert all(hk.valid(c) and not hk.game_key(c) for c in hk.DEFAULTS.values())
    assert hk.game_key("e") and hk.game_key("f1") and not hk.game_key("ctrl+e")


def test_load_keeps_good_keys_and_never_doubles_up():
    assert hk.load({}) == hk.DEFAULTS
    assert hk.load({"claim": "k", "undo": "nonsense"}) == hk.DEFAULTS | {"claim": "k"}
    assert hk.load({"claim": "f9"}) == hk.DEFAULTS | {"claim": "f9", "claim2": "f8"}  # a new action takes a free default
    assert hk.load({"claim": "k", "undo": "k"}) == hk.DEFAULTS


def test_keys_saved_before_the_second_claim_key():
    old = {"claim": "f8", "skip": "f11", "explore": "f7", "follow": "f6", "undo": "f9", "overlay": "f10"}
    assert hk.load(old | {"claim": "k"}) == hk.DEFAULTS | {"claim": "k"}  # undo moves off F9, your own key stays
    swapped = hk.load(old | {"claim": "f9", "undo": "f8"})
    assert swapped["claim"] == "f9" and swapped["undo"] == "f8" and len(set(swapped.values())) == len(hk.DEFAULTS)


def test_keys_you_type_with_elsewhere():
    assert all(map(hk.typed, ("grave", "k", "shift+k", "num1"))) and not any(map(hk.typed, ("f8", "ctrl+k", "page_up")))


def test_rebind_swaps_when_the_key_is_taken():
    keys = hk.rebind(hk.DEFAULTS, "claim", "f9")
    assert keys["claim"] == "f9" and keys["claim2"] == "f8" and len(set(keys.values())) == len(keys)
    assert hk.rebind(hk.DEFAULTS, "claim", "f8") == hk.DEFAULTS


def test_match_ignores_extra_modifiers_but_prefers_the_exact_combo():
    keys = {"claim": "f8", "skip": "shift+f8", "undo": "ctrl+k"}
    assert hk.match(keys, "f8", set()) == "claim"
    assert hk.match(keys, "f8", {"shift"}) == "skip"
    assert hk.match(keys, "f8", {"ctrl"}) == "claim"
    assert hk.match(keys, "k", set()) is None and hk.match(keys, "k", {"ctrl", "shift"}) == "undo"


def test_key_names_from_pynput():
    assert [hk.key_name(n, v) for n, v in (("f8", 119), ("shift_l", 160), ("alt_gr", 165), ("page_up", 33), (None, 75), (None, 49), (None, 97), (None, 192), (None, 186))] \
        == ["f8", "shift", "alt", "page_up", "k", "1", "num1", "grave", None]
