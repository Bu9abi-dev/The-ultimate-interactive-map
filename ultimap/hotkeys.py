"""Global hotkeys: which key does what, and matching what is pressed to it. No Qt or pynput here; app.py listens.

A combo is text like "f8" or "ctrl+shift+k": modifiers first, in MODS order, then one key."""
from __future__ import annotations

import re

DEFAULTS = {"claim": "f8", "skip": "f11", "explore": "f7", "follow": "f6", "undo": "f9", "overlay": "f10"}
MODS = ("ctrl", "alt", "shift")
NAMED = {"insert": "Ins", "delete": "Del", "home": "Home", "end": "End", "page_up": "PgUp", "page_down": "PgDn"}
_KEY = re.compile(r"f([1-9]|1\d|2[0-4])|[a-z0-9]|num\d|" + "|".join(NAMED))


def valid(combo: str) -> bool:
    *mods, key = combo.split("+")
    return bool(_KEY.fullmatch(key)) and mods == [m for m in MODS if m in mods]


def label(combo: str) -> str:
    """How the key looks on screen: "Ctrl+Shift+K", "F8", "Num 1"."""
    *mods, key = combo.split("+")
    key = NAMED.get(key) or (f"Num {key[3:]}" if key.startswith("num") else key.upper())
    return "+".join([m.capitalize() for m in mods] + [key])


def game_key(combo: str) -> bool:
    """A key Genshin itself uses by default, or may: letters, digits and F1-F5. The game would react to it too."""
    return re.fullmatch(r"[a-z0-9]|f[1-5]", combo) is not None


def load(saved: dict[str, str | None]) -> dict[str, str]:
    """Saved keys over the defaults. Unreadable ones, and any that would leave two actions on one key, are dropped."""
    keys = {n: s if (s := saved.get(n)) and valid(s) else d for n, d in DEFAULTS.items()}
    return keys if len(set(keys.values())) == len(keys) else dict(DEFAULTS)


def rebind(keys: dict[str, str], name: str, combo: str) -> dict[str, str]:
    """keys with name on combo. If another action had that key, the two swap."""
    return {n: combo if n == name else keys[name] if k == combo else k for n, k in keys.items()}


def key_name(name: str | None, vk: int | None) -> str | None:
    """Our name for a key as pynput reports it: name for special keys (f8, shift_l, page_up), else the Windows
    virtual-key code, which stays the same whatever the keyboard language (Arabic has no "k", but VK 75 is there)."""
    if name:
        base = name.split("_")[0]
        return base if base in MODS else name  # shift_l, shift_r, alt_gr
    if vk is None:
        return None
    if 48 <= vk <= 57 or 65 <= vk <= 90:
        return chr(vk).lower()
    return f"num{vk - 96}" if 96 <= vk <= 105 else None


def match(keys: dict[str, str], key: str, held: set[str]) -> str | None:
    """Action for key while held modifiers are down. Extra ones are ignored (you may be sprinting with Shift), but
    a combo that uses them wins over the bare key."""
    hits = [(len(mods), n) for n, combo in keys.items() for *mods, k in [combo.split("+")] if k == key and held.issuperset(mods)]
    return max(hits)[1] if hits else None
