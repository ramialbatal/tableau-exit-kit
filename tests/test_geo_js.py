"""The page's charts.js and the skill's geo.py must find the same place for a
name: stage 5 checks the names with geo.py, and the page draws with
charts.js. This runs the page's own functions in Node (skipped without it)."""

import json
import re
import shutil
import subprocess

import pytest

from conftest import ROOT
from exitkit import geo, maps

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node is not installed")
CHARTS = (ROOT / "skill" / "scripts" / "exitkit" / "charts.js").read_text(encoding="utf-8")


def js_functions() -> str:
    """normalize and cityKey, as the page has them."""
    norm = re.search(r"  const normalize = \(t\) => \{.*?\n  \};\n", CHARTS, re.S).group(0)
    city = re.search(r"  function cityKey.*?\n  \}\n", CHARTS, re.S).group(0)
    county = re.search(r"  function countyKey.*?\n  \}\n", CHARTS, re.S).group(0)
    zips = re.search(r"  const zipKey = .*?\n", CHARTS).group(0)
    return norm + city + county + zips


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


def test_a_city_is_found_the_same_way(monkeypatch):
    cases = [(n, c, s) for n in NAMES for c, s in CONTEXT]
    countries = {"USA", "CAN", "FRA", "GBR", "BRA", "MEX", "CHE", "NLD", "DEU", "JPN", "SEN", "PHL"}
    data = {"city": geo.city_subset(countries)}
    got = run_js(f"console.log(JSON.stringify({json.dumps(cases)}.map(([n, c, s]) => cityKey(n, c, s))));",
                 data)
    # Python too, on the page's cities only: with no country, a name is
    # ambiguous by the places the page knows.
    monkeypatch.setattr(geo, "load", lambda level: data["city"])
    assert got == [geo.city(n, c, s) for n, c, s in cases]
    monkeypatch.undo()
    want = [geo.city(n, c, s) for n, c, s in cases]
    at = lambda name, ctx: want[NAMES.index(name) * len(CONTEXT) + CONTEXT.index(ctx)]
    assert at("London", ("GBR", None)) is not None      # London, England
    assert at("London", (None, None)) is None           # London, Ontario too: ambiguous
    assert at("Springfield", ("USA", None)) is None     # ambiguous
    assert at("Portland", ("USA", "ME")) is not None    # the state says which


def test_a_county_and_a_zip_code_are_found_the_same_way():
    cases = [(n, s) for n in ("Washington", "Orange County", "Baltimore City", "Baltimore", "St. Louis", "Orleans Parish",
                              "6037", "Mohave", "nowhere") for s in (None, "CA", "MD", "MO", "LA", "OR")]
    got = run_js(f"console.log(JSON.stringify({json.dumps(cases)}.map(([n, s]) => countyKey(n, s))));", {"county": geo.load("county")})
    assert got == [geo.county(n, s) for n, s in cases]
    codes = [2139, "02139-4307", "90210.0", "abc", "", 501]
    assert run_js(f"console.log(JSON.stringify({json.dumps(codes)}.map(zipKey)));", {}) == [geo.zip_code(z) for z in codes]


def test_a_map_file_in_parts_is_the_whole():
    files = maps.geo_files("county")
    assert len(files) > 1
    out = subprocess.run([NODE, "-"], input="const window = {};\n" + "".join(files.values())
                         + "console.log(JSON.stringify(window.TEK_GEO.county));", capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == geo.load("county")
