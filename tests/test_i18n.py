import json
import re
from pathlib import Path

from ultimap import i18n
from ultimap.importer import MAPS

ROOT = Path(__file__).resolve().parents[1] / "ultimap"
LANGS = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "web" / "i18n").glob("*.json")}
PH = re.compile(r"\{(\w+)\}")


def test_languages_have_the_same_keys_and_placeholders():
    assert {"en", "ar", "de", "ru"} <= set(LANGS)
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert all(f'<symbol id="f-{c}"' in html for c in LANGS)  # its flag
    en = LANGS["en"]
    for code, d in LANGS.items():
        assert set(d) == set(en), (code, set(en) ^ set(d))
        assert d["_dir"] in ("ltr", "rtl") and d["_name"]
        for k, v in d.items():
            assert isinstance(v, str) and v.strip(), (code, k)
            assert sorted(PH.findall(v)) == sorted(PH.findall(en[k])), (code, k)
    assert LANGS["ar"]["_dir"] == "rtl"


def test_every_key_the_code_uses_exists():
    en = LANGS["en"]
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    used = set(re.findall(r'data-i18n(?:-\w+)?="([\w.]+)"', html)) | set(re.findall(r'data-title="([\w.]+)"', html))
    used |= set(re.findall(r'\bt\("([\w.]+)"', html))
    used |= set(re.findall(r'"([\w.]+)"', " ".join(re.findall(r"\bt\(([^()]*\?[^()]*)\)", html))))  # t(a ? "x" : "y")
    used |= {f"status.{s}" for s in ("idle", "searching", "tracking", "error")}
    used |= {f"route.group.{g}" for g in re.search(r"ITEM_GROUPS = \[([^\]]+)\]", html).group(1).replace('"', "").split(", ")}
    py = (ROOT / "app.py").read_text(encoding="utf-8")
    spaces = {k.split(".")[0] for k in en if "." in k}
    used |= {k for k in re.findall(r'"(\w+\.[\w.]+)"', py) if k.split(".")[0] in spaces and not re.search(r"\.(json|png|jpg|npz)$", k)}  # msg("a.b" if x else "a.c")
    from ultimap.app import BADGE_SPOTS
    used |= {"spot." + re.sub(r"\W+", "_", s.lower()) for s in BADGE_SPOTS}
    used |= {f"dir.{d}" for d in re.search(r"DIRS = \[([^\]]+)\]", html).group(1).replace('"', "").split(", ")}
    used |= {f"tour.{s}.{k}" for s in re.findall(r'\["(\w+)"', re.search(r"const TOUR = (.+?);", html, re.S).group(1)) for k in ("title", "text")}
    used |= {f"guide.{s}" for s in re.findall(r"\.gps\[data-s=(\w+)\]", html)}
    used |= {f"map.{i}" for i in MAPS}
    used = {k for k in used if not k.endswith(".")}  # t("status." + state): covered above
    assert not used - set(en), sorted(used - set(en))


def test_progress_text_becomes_keys():
    assert i18n.stage("Downloading map art · tile 20 of 300") == i18n.msg("stage.tiles", i=20, n=300)
    assert i18n.stage("Map ready: 10,047 markers") == i18n.msg("stage.mapReady", n=10047)
    assert i18n.stage("Downloading pins: Chests") == i18n.msg("stage.pins", name="Chests")
    assert i18n.stage("Indexing map features · tile 3 of 9") == i18n.msg("stage.indexTile", i=3, n=9)
    assert i18n.stage("something new") == "something new"
    # the English the importer and tracker actually print, so a reworded stage gets noticed here
    src = (ROOT / "importer.py").read_text(encoding="utf-8") + (ROOT / "tracker.py").read_text(encoding="utf-8")
    for text in re.findall(r'(?:say|_progress)\(f?"([^"]+)"', src):
        sample = re.sub(r"\{[^}]+\}", "7", text)
        assert isinstance(i18n.stage(sample), dict), text


def test_language_pick_and_lookup():
    assert i18n.pick("de", "ar_EG") == "de"
    assert i18n.pick(None, "ar_EG") == "ar"
    assert i18n.pick("xx", "fr_FR") == "en"
    assert i18n.pick("ar-ltr") == "ar-ltr" and i18n.pick("xx-ltr", "fr_FR") == "en"
    assert i18n.strings("ar-ltr") == LANGS["ar"] and i18n.base("ar-ltr") == "ar"  # Arabic text, English layout
    assert [i18n.layout(c) for c in ("en", "ar", "ar-ltr")] == ["ltr", "rtl", "ltr"]
    assert i18n.hoyolab_lang("de") == "de-de" and i18n.hoyolab_lang("ru") == "ru-ru" and i18n.hoyolab_lang("ar") == "en-us"
    assert i18n.tr("msg.restored", "de", n=3, s=2, m=1) == "3 abgehakte und 2 übersprungene Pins hinzugefügt (1 auf dieser Karte)"
    assert i18n.tr("no.such.key", "ar") == "no.such.key"
    assert [c for c, _ in i18n.languages()][0] == "en"


def test_hints_come_from_our_file_when_hoyolab_only_has_english(monkeypatch):
    monkeypatch.setattr(i18n, "hints", lambda lang: {i18n.hint_key("Dig here."): "احفر هنا"} if lang == "ar" else {})
    assert i18n.hint(" dig  here", "ar") == i18n.hint("Dig here.", "ar-ltr") == "\u200fاحفر هنا"
    assert i18n.hint("Dig there", "ar") == "Dig there"  # changed on HoYoLAB since, or new: English
    assert i18n.hint("Dig here.", "de") == "Dig here." and i18n.hint("", "ar") == ""


def test_hint_files_are_whole():
    for p in (ROOT / "web" / "hints").glob("*.json"):
        assert p.stem in LANGS and i18n.hint("", p.stem) == ""  # a pin without a text shows none
        for k, v in json.loads(p.read_text(encoding="utf-8")).items():
            assert re.fullmatch(r"[0-9a-f]{10}", k) and v.strip() == v != "" and not re.search(r"[¶¦$]|#\d(?!\d)", v), (p.name, k, v)
