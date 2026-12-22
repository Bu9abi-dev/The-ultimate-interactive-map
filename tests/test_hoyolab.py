import json
import re
from pathlib import Path

from ultimap.importer import found_points
from ultimap.markers import MarkerDB

WEB = Path(__file__).parent.parent / "ultimap" / "web"
LIST = {"retcode": 0, "message": "OK", "data": {"list": [  # what HoYoLAB really sends; "id" is the mark's own number
    {"point_id": 12175, "map_id": 2, "id": 10493760, "fresh_end_time": 2288912640, "label_id": 17},
    {"point_id": 12185, "map_id": 2, "id": 10493974, "fresh_end_time": 2288912640, "label_id": 17}]}}


def test_reads_the_copied_list():
    want = (["hoyolab-12175", "hoyolab-12185"], "")
    assert found_points(json.dumps(LIST)) == want
    assert found_points("Pretty-print\n" + json.dumps(LIST, indent=2) + "\n") == want
    assert found_points('["hoyolab-12175", "hoyolab-12185"]') == want  # a file from the old bookmark


def test_says_what_is_wrong():
    assert found_points('{"data":null,"message":"Please log in first","retcode":-2004}') == ([], "hoyo.signIn")
    assert found_points('{"retcode":0,"message":"OK","data":{"list":[]}}') == ([], "hoyo.empty")
    assert found_points('\t\nretcode\t0\nmessage\t"OK"\ndata\t\nlist\t\n[0…99]\t\n') == ([], "hoyo.useCopy")  # Ctrl+A in Firefox
    assert found_points(json.dumps(LIST)[:-40]) == ([], "hoyo.useCopy")  # cut off
    for junk in ("", "hello", "[1, 2]", '["a"]', '{"a": 1}', '{"retcode": 0, "data": {"list": [{"point_id": "x"}]}}'):
        assert found_points(junk)[0] == [] and found_points(junk)[1]


def test_import_can_be_taken_out_again(tmp_path):
    (tmp_path / "markers.json").write_text("[]")
    paths = str(tmp_path / "markers.json"), str(tmp_path / "claimed.json"), str(tmp_path / "backup" / "claimed.json")
    db = MarkerDB(*paths)
    db.set_claimed("mine")
    db.add_imported({"mine", "a", "b", "c"})
    db.set_claimed("b", False)
    db.set_claimed("b")  # claimed by hand after all
    db = MarkerDB(*paths)  # after a restart
    assert db.claimed == {"mine", "a", "b", "c"} and db.imported == {"a", "c"}
    assert db.drop_imported() == 2
    assert MarkerDB(*paths).claimed == {"mine", "b"} and not MarkerDB(*paths).imported


def test_guide_pictures_ship():
    pics = re.findall(r'src="(img/hoyo[^"]+)"', (WEB / "index.html").read_text(encoding="utf-8"))
    assert len(pics) == 3 and all((WEB / p).is_file() for p in pics)
