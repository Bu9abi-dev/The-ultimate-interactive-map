"""Rebuild ultimap/web/characters.json: which HoYoLAB map labels each playable character needs. Run after a game update.

Usage: python tools/make_characters.py
Materials come from the genshin-db npm package (MIT, https://github.com/theBowja/genshin-db). Only what you gather or fight
in the open world counts: local specialties, enemies and world bosses (not talent books, gems or weekly bosses in domains).
"""
import io
import json
import os
import re
import sys
import tarfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ultimap.importer import ROUTE_GROUPS, UNNAMED, api  # noqa: E402

OUT = os.path.join(ROOT, "ultimap", "web", "characters.json")
LANGS = {"en": "English", "de": "German", "ru": "Russian"}
GEMS_AND_BOOKS = range(104000, 105000)  # element gems (every boss drops them) and talent books
ALIASES = {"fungi": "fungu", "fatui oprichniki": "fatui oprichnik", "fatui mirror maiden": "mirror maiden"}  # norm(HoYoLAB) -> norm(game)


def norm(name: str) -> str:
    """"Hilichurls", "The Eremites" -> "hilichurl", "eremite", so HoYoLAB's and the game's names meet."""
    words = re.sub(r"[^a-z ]", "", name.lower().replace("\xa0", " ")).split()
    return " ".join(w.rstrip("s") for w in words if w != "the")


def fetch_db() -> dict:
    with urllib.request.urlopen("https://registry.npmjs.org/genshin-db/latest", timeout=60) as r:
        info = json.load(r)
    with urllib.request.urlopen(info["dist"]["tarball"], timeout=300) as r:
        with tarfile.open(fileobj=io.BytesIO(r.read())) as tar:
            print("genshin-db", info["version"], "-", info["description"][:26])
            return json.load(tar.extractfile("package/src/min/data.min.json"))["data"]


def label_sources(db: dict, tree: list) -> dict[int, list[int]]:
    """{material id: [label ids that give it]}: gathered items by item id, enemy drops by enemy name."""
    drops = {}  # normalised enemy name -> material ids
    for e in db["enemies"].values():
        for n in {e["name"], (e.get("investigation") or {}).get("name"), *(e.get("specialNames") or [])} - {None}:
            drops.setdefault(norm(n), set()).update(r["id"] for r in e.get("rewardPreview") or [])
    gives = {}
    for top in tree:
        for c in (top.get("children") or []) if top["id"] in ROUTE_GROUPS else []:
            name = norm(c["name"] or UNNAMED.get(c["id"], ""))
            mats = {c["item_id"]} if c.get("item_id") else drops.get(ALIASES.get(name, name), set())
            for m in mats:
                gives.setdefault(m, []).append(c["id"])
    return gives


def build(dbs: dict, tree: list) -> list[dict]:
    db, gives = dbs["en"], label_sources(dbs["en"], tree)

    def entry(key, folder, costs):
        mats = {m["id"]: m["name"] for c in costs for lvl in (c or {}).values() for m in lvl}
        mats = {i: n for i, n in mats.items() if i > 1000 and i not in GEMS_AND_BOOKS}  # i <= 1000: Mora
        for i, n in mats.items():
            if i not in gives:
                missing.setdefault(n, []).append(key)
        # gathered items (100xxx, 101xxx) first, then world bosses (113xxx), then common enemies (112xxx)
        order = sorted(mats, key=lambda i: (i // 1000 not in (100, 101), i // 1000 != 113, i))
        return {"id": key, "name": {lang: d[folder][key]["name"] for lang, d in dbs.items()},
                "needs": list(dict.fromkeys(label for i in order for label in gives.get(i, [])))}

    missing, out = {}, []
    for key, c in db["characters"].items():
        if key not in ("aether", "lumine"):  # the Traveler: one entry per element, below
            out.append(entry(key, "characters", [c.get("costs"), (db["talents"].get(key) or {}).get("costs")]))
    for key, t in db["talents"].items():
        if key.startswith("traveler"):
            out.append(entry(key, "talents", [db["characters"]["aether"]["costs"], t.get("costs")]))
    for n, who in missing.items():
        print(f"not on the map: {n} ({', '.join(who)})")
    return sorted((c for c in out if c["needs"]), key=lambda c: c["name"]["en"])


if __name__ == "__main__":
    data = fetch_db()
    chars = build({k: data[v] for k, v in LANGS.items()}, api("/v2/map/label/tree", map_id=2, app_sn="ys_obc", lang="en-us")["tree"])
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write("[\n" + ",\n".join(json.dumps(c, ensure_ascii=False) for c in chars) + "\n]\n")
    print(len(chars), "characters ->", OUT)
