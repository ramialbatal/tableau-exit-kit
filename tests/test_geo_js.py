"""The page's charts.js and the skill's geo.py must find the same place for a
name: stage 5 checks the names with geo.py, and the page draws with
charts.js. This runs the page's own functions in Node (skipped without it)."""

import json
import re
import shutil
import subprocess

import pytest

from conftest import ROOT
from exitkit import geo

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node is not installed")
CHARTS = (ROOT / "skill" / "scripts" / "exitkit" / "charts.js").read_text(encoding="utf-8")


def js_functions() -> str:
    """normalize, DOMINANT and cityKey, as the page has them."""
    norm = re.search(r"  const normalize = \(t\) => \{.*?\n  \};\n", CHARTS, re.S).group(0)
    city = re.search(r"  const DOMINANT = 10;\n  function cityKey.*?\n  \}\n", CHARTS, re.S).group(0)
    return norm + city


def run_js(body: str, data) -> list:
    script = ("const window = {TEK_GEO: " + json.dumps(data) + "};\n" + js_functions()
              + body + "\n")
    out = subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, timeout=60, check=True)
    return json.loads(out.stdout)


NAMES = ["London", "Springfield", "Paris", "New York", "Portland", "São Paulo", "SAINT LOUIS",
         "St. Louis", "Mexico", "Zürich", "the Hague", "Köln", "Cologne", "nowhere at all", "", "Ōsaka"]
CONTEXT = [(None, None), ("USA", None), ("USA", "ME"), ("CAN", None), ("FRA", None), ("GBR", None)]


def test_normalize_is_the_same():
    texts = NAMES + ["Côte d'Ivoire", "Bosnia & Herzegovina", "The Gambia", "  x--y  "]
    got = run_js(f"console.log(JSON.stringify({json.dumps(texts)}.map(normalize)));", {})
    assert got == [geo.normalize(t) for t in texts]


def test_a_city_is_found_the_same_way():
    cases = [(n, c, s) for n in NAMES for c, s in CONTEXT]
    countries = {"USA", "CAN", "FRA", "GBR", "BRA", "MEX", "CHE", "NLD", "DEU", "JPN", "SEN", "PHL"}
    data = {"city": geo.city_subset(countries)}
    got = run_js(f"console.log(JSON.stringify({json.dumps(cases)}.map(([n, c, s]) => cityKey(n, c, s))));",
                 data)
    want = [geo.city(n, c, s) for n, c, s in cases]
    assert got == want
    assert want[NAMES.index("London") * len(CONTEXT)] is not None      # London, England
    assert want[NAMES.index("Springfield") * len(CONTEXT)] is None      # ambiguous
