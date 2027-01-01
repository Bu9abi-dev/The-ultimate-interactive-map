"""UI languages: one JSON file per language in web/i18n (shared by the page and the Qt side).

Add a language by dropping <code>.json next to en.json with the same keys, plus "_name" (its own name)
and "_dir" ("ltr" or "rtl"). Missing keys fall back to English.

Python never sends finished English text to the page: it sends msg(key, **params) and the page
translates it (so switching language re-renders what is on screen). Qt widgets and dialogs use tr().
"""
from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).resolve().parent / "web" / "i18n"
DEFAULT = "en"
# HoYoLAB's data languages for pin names and hints; no Arabic there, so it falls back to English (hints: see hint()).
HOYOLAB = {"en": "en-us", "de": "de-de", "ru": "ru-ru"}
CURRENT = DEFAULT


def base(lang: str) -> str:
    """The language itself. "ar-ltr" is Arabic with the page laid out left to right like English (a switch in Settings)."""
    return lang.removesuffix("-ltr")


def layout(lang: str) -> str:
    """Which way the page is laid out, "ltr" or "rtl"."""
    return strings(lang).get("_dir", "ltr") if lang == base(lang) else "ltr"


@lru_cache(None)
def strings(lang: str) -> dict:
    try:
        return json.loads((DIR / f"{base(lang)}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def languages() -> list[tuple[str, str]]:
    """[(code, own name)], English first, then the rest by code."""
    codes = sorted((p.stem for p in DIR.glob("*.json")), key=lambda c: (c != DEFAULT, c))
    return [(c, strings(c).get("_name", c)) for c in codes]


def pick(saved: str | None, system: str = "") -> str:
    """Saved choice if we have it, else the system language when we have that, else English."""
    have = {c for c, _ in languages()}
    if saved and base(saved) in have:
        return saved
    sys_lang = (system or "").replace("-", "_").split("_")[0].lower()
    return sys_lang if sys_lang in have else DEFAULT


def hoyolab_lang(lang: str | None = None) -> str:
    return HOYOLAB.get(lang or CURRENT, "en-us")


def hint_key(english: str) -> str:
    return hashlib.sha1(" ".join(english.split()).lower().rstrip(" .!").encode()).hexdigest()[:10]


@lru_cache(None)
def hints(lang: str) -> dict:
    try:
        ours = json.loads((DIR.parent / "hints" / f"{lang}.json").read_text(encoding="utf-8"))
        ours.pop(hint_key(""), None)  # one pin's text is just ".", which has the key of no text at all
        return ours
    except (OSError, ValueError):
        return {}


def name(english: str, lang: str | None = None) -> str:
    """A kind of pin ("Common Chest") in the UI language, where HoYoLAB only has it in English: from the same file as hint()."""
    return hints(base(lang or CURRENT)).get(hint_key(english), english)


def hint(text: str, lang: str | None = None) -> str:
    """A pin's hint in the UI language, where HoYoLAB only has it in English: web/hints/<lang>.json is {hint_key(English text):
    translation}. By text, not by pin: one that HoYoLAB changes shows in English again, not with a translation that is wrong now."""
    ours = hints(base(lang or CURRENT)).get(hint_key(text))
    if not ours:
        return text
    return ("\u200f" if strings(lang or CURRENT).get("_dir") == "rtl" else "") + ours  # the mark: text that begins with an English name still reads right to left


def tr(key: str, lang: str | None = None, **params) -> str:
    text = strings(lang or CURRENT).get(key) or strings(DEFAULT).get(key) or key
    return re.sub(r"\{(\w+)\}", lambda m: str(params.get(m.group(1), m.group(0))), text)


def msg(key: str, **params) -> dict:
    """A message for the page to translate: {"k": key, "p": params}."""
    return {"k": key, "p": params}


# Progress stages come as English text from importer.py / tracker.py (which also print them on the
# command line); map them to keys here.
_STAGES = [(re.compile(p), k) for p, k in (
    (r"^Fetching map info from HoYoLAB$", "stage.mapInfo"),
    (r"^Downloading pins: (?P<name>.+)$", "stage.pins"),
    (r"^Downloading underground layers$", "stage.floors"),
    (r"^Downloading icons$", "stage.icons"),
    (r"^Downloading map art · tile (?P<i>\d+) of (?P<n>\d+)$", "stage.tiles"),
    (r"^Saving map$", "stage.saving"),
    (r"^Cutting map tiles$", "stage.cutting"),
    (r"^Sorting pins into regions$", "stage.regions"),
    (r"^Copying the map from Catlas$", "stage.copyMap"),
    (r"^Map ready: (?P<n>[\d,]+) markers$", "stage.mapReady"),
    (r"^Loading map image$", "stage.loadImage"),
    (r"^Building search index$", "stage.buildIndex"),
    (r"^Loading cached map index$", "stage.loadIndex"),
    (r"^Indexing map features · tile (?P<i>\d+) of (?P<n>\d+)$", "stage.indexTile"),
    (r"^Indexing underground layers · (?P<i>\d+) of (?P<n>\d+)$", "stage.indexFloor"),
    (r"^Ready$", "stage.ready"),
)]


def stage(text: str):
    """English progress text -> msg(); unknown text goes through as is."""
    for rx, key in _STAGES:
        m = rx.match(text)
        if m:
            return msg(key, **{k: int(v.replace(",", "")) if v.replace(",", "").isdigit() else v
                               for k, v in m.groupdict().items()})
    return text
