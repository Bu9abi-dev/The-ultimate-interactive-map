import json
from pathlib import Path

CHARS = json.loads((Path(__file__).resolve().parents[1] / "ultimap" / "web" / "characters.json").read_text(encoding="utf-8"))


def test_every_character_has_names_and_items():
    assert len(CHARS) > 120 and len({c["id"] for c in CHARS}) == len(CHARS)
    for c in CHARS:
        assert all(c["name"][lang] for lang in ("en", "de", "ru")), c
        assert c["needs"] and len(set(c["needs"])) == len(c["needs"]), c


def test_known_characters():
    needs = {c["id"]: c["needs"] for c in CHARS}
    assert needs["amber"] == [33, 137, 56]  # Small Lamp Grass, Pyro Regisvine, Hilichurl Shooter
    assert needs["zhongli"] == [40, 138, 59]  # Cor Lapis, Geo Hypostasis, Slime
    assert needs["mitya"][1] == 878  # Wavebinder, which HoYoLAB left unnamed
