import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).parent.parent / "ultimap" / "web" / "bookmarklet.js"

HARNESS = r"""
const replies = %s;
globalThis.location = { hostname: "act.hoyolab.com" };
const out = { alerts: [], file: null };
globalThis.alert = m => out.alerts.push(m);
globalThis.fetch = async url => ({ json: async () => replies[url.includes("-static") ? "static" : "api"] });
globalThis.URL.createObjectURL = b => b;
globalThis.document = { body: { appendChild() {} }, createElement: () => ({ click() { out.file = this.href; }, remove() {} }) };
eval(require("fs").readFileSync(%s, "utf8"));
setTimeout(async () => { out.file = out.file && JSON.parse(await out.file.text()); console.log(JSON.stringify(out)); }, 50);
"""


def run(replies):
    js = HARNESS % (json.dumps(replies), json.dumps(str(SRC)))
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_bookmarklet_collects_point_ids():
    data = {"list": [{"point_id": 12, "map_id": 2, "id": 501, "label_id": 13, "fresh_end_time": 0},  # HoYoLAB's real shape
                     {"id": 99, "x_pos": 1.5, "y_pos": 2}, {"id": 5, "label_id": 3}],
            "point_ids": [7, "8"], "label_ids": [3, 4]}
    out = run({"static": {"retcode": 0, "data": data}})
    assert out["file"] == ["hoyolab-12", "hoyolab-7", "hoyolab-8", "hoyolab-99"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_bookmarklet_takes_plain_id_list():
    out = run({"static": {"retcode": 0, "data": {"list": [101, 102]}}})
    assert out["file"] == ["hoyolab-101", "hoyolab-102"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_bookmarklet_says_sign_in():
    out = run({"static": {"retcode": -2004, "data": None}, "api": {"retcode": -100, "data": None}})
    assert out["file"] is None and "sign in" in out["alerts"][0]


def test_guide_pictures_ship():
    pics = re.findall(r'src="(img/[^"]+)"', (SRC.parent / "index.html").read_text(encoding="utf-8"))
    assert pics and all((SRC.parent / p).is_file() for p in pics)
