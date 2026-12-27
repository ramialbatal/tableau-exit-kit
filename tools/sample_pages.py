#!/usr/bin/env python3
"""The page of each workbook with invented rows, to open in a browser with no
BigQuery: what a change to the drawing does to every sample, seen at once.
tests/test_sample_pages.py draws them all and fails on a page that breaks.

The rows are made up from the query's columns alone, so the numbers mean
nothing; the shapes, titles, headers and layout are the page's own.

Usage: sample_pages.py OUT_DIR WORKBOOK.twb..."""

import json
import random
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from coverage_compiled import compiled  # noqa: E402  (puts the skill's scripts on the path)

from exitkit import build, looks  # noqa: E402
from exitkit.errors import StopError  # noqa: E402

NUMBERS = ("integer", "real", "decimal")
DATES = ("date", "datetime", "timestamp")
PLACES = {
    "us_state": ["Texas", "California", "Ohio", "Florida", "New York", "Colorado", "Georgia"],
    "country": ["France", "Brazil", "India", "Kenya", "United States", "China"],
    "country_usa": ["United States"],
    "city": ["Paris", "Austin", "Denver", "Boston", "Seattle", "Lyon", "Chicago"],
    "county": ["Los Angeles", "Harris County", "Cook", "Kings", "Orange"],
    "zip": ["2139", "10001", "90210", "94110", "98101"],
    "lat": [34.1, 40.7, 45.2, 51.5],
    "lon": [-118.2, -74.0, 2.3, -100.5],
}
MOST_ROWS = 150
# The page's own tokens and helper, as the dashboard gives them.
TOKENS = (":root{" + "".join(f"--s{i}:{c};" for i, c in enumerate(
    "#257de0 #f47230 #00b894 #f2a600 #ee7fac #008a17 #6a4ce2 #ec4647".split())) +
    "--color-fg:#191919;--color-fg-muted:#666;--color-bg:#f7f6f3;--color-panel:#fff;--color-border-line:#e4e2dc;"
    "--cds-chart-grid:#eceae5;--cds-chart-axis:#b9b7b0;--cds-chart-reference:#666;--cds-chart-muted:#b4b2ab;"
    "--cds-text-secondary:#666;--cds-surface-popover:#fff;--cds-border:#e4e2dc;"
    "--cds-shadow-popover:0 4px 14px rgba(0,0,0,.14);--font-anthropic-sans:sans-serif;--font-anthropic-serif:serif;"
    "--cds-font-size-caption:12px;--cds-font-size-body:14px;--cds-font-size-heading:18px;--cds-font-weight-medium:500;"
    "--cds-radius:8px;--cds-gap-xs:4px;--cds-gap-sm:8px;--cds-gap-md:16px;--cds-gap-lg:24px;"
    "--cds-pad-xs:4px;--cds-pad-sm:8px;--cds-pad-lg:16px}"
    "body{margin:16px;background:var(--color-bg);color:var(--color-fg);font:14px var(--font-anthropic-sans)}")
DASH = """(() => {
  let now = %s; const rows = %s, all = [];
  const go = ([n, f]) => document.querySelectorAll('[data-draw="' + n + '"]').forEach(f);
  window.dash = { colors: [0, 1, 2, 3, 4, 5, 6, 7].map((i) => 'var(--s' + i + ')'), loader() {},
    params: () => now, setParams(x) { now = { ...now, ...x }; all.forEach(go); }, resetParams() {}, onParams() {},
    data: (k) => ({ status: 'ok', data: rows[k] }), draw(n, f) { all.push([n, f]); go([n, f]); } };
})();"""


def _places(q: dict) -> dict:
    """Column alias -> the kind of place a map reads from it."""
    out = {}
    for layer in ([q["map"], *q["map"].get("over", [])] if q.get("map") else []):
        for g in layer["geo"]:
            if g["alias"] is not None and not layer.get("members"):
                out.setdefault(g["alias"], g["level"])
        if layer.get("lat"):
            out[layer["lat"]], out[layer["lon"]] = "lat", "lon"
    return out


def _values(c: dict, place: str | None) -> list:
    """A few values a dimension could hold."""
    if place:
        return PLACES[place]
    if c["type"] in DATES or c.get("unit") in ("year", "quarter", "month"):
        if c.get("unit") == "year":
            return [f"{y}-01-01" for y in range(2019, 2025)]
        if c.get("unit") == "quarter":
            return [f"{y}-{m:02d}-01" for y in (2023, 2024) for m in (1, 4, 7, 10)]
        return [f"2024-{m:02d}-01" for m in range(1, 13)]
    if c["type"] == "boolean":
        return [True, False]
    named = [k for k, _ in c.get("inks") or [] if k != "\0"][:6]       # the values the workbook colours
    if c["type"] in NUMBERS:
        size = c["bin"] if isinstance(c.get("bin"), int | float) else 1
        return [float(k) for k in named if re.fullmatch(r"-?\d+(\.\d+)?", k)] or [size * k for k in range(1, 5)]
    return named or [f"{c['label'][:12]} {x}" for x in "ABCD"]


def rows_for(q: dict, cols: list, rng: random.Random) -> list:
    """Invented rows for one sheet's query: each combination of a few values
    of its dimensions, a number for each measure."""
    places = _places(q)
    rows = [{}]
    for c in cols:
        if c["role"] == "dimension":
            rows = [r | {c["alias"]: v} for r in rows for v in _values(c, places.get(c["alias"]))]
            rows = rng.sample(rows, MOST_ROWS) if len(rows) > MOST_ROWS else rows
    for r in rows:
        for c in cols:
            if c["role"] != "dimension":
                r[c["alias"]] = (places and c["alias"] in places and rng.choice(PLACES[places[c["alias"]]])
                                 or "2024-05-01" if c["type"] in DATES else "text" if c["type"] == "string"
                                 else c["type"] != "boolean" and (
                                     round(rng.uniform(0, 1), 3) if "%" in str(c.get("fmt")) else rng.randint(50, 90000)))
        for s in q.get("sorters") or []:
            r[s["alias"]] = rng.randint(1, 9999) if s.get("sorts") else "\n".join(PLACES["us_state"][:3])
        if q.get("totals"):
            r[q["totals"]["name"]] = 0              # a row of the data, not a total
    return rows


def _checks(q: dict) -> dict:
    """Every compiled sheet as if BigQuery had run it, and each filter card
    as if its values had been read: the saved picks and two more."""
    cards = {c["blank"]: {"values": sorted({*([c["default"]] if c["one"] else c["default"]), "A", "B"} - {""})}
             for w in q["worksheets"] for c in w.get("controls") or [] if c["kind"] == "list"}
    return {"controls": cards, "worksheets": [
        {"name": w["name"], "status": "passed" if w["status"] == "compiled" else "skipped", "billing_project": "p",
         "bytes": 10 ** 9, "run_sql": re.sub(r"\{\{\w+\}\}", "1", w["sql"] or ""), "columns": [], "tables": [],
         "reason": w.get("reason"), "map_zips": ["0", "1", "9"], "map_countries": ["USA", "FRA", "GBR"]}
        for w in q["worksheets"]]}


def page(path, d3: str) -> str | None:
    """One workbook's page as a file that stands alone, or None where the
    workbook stops or no sheet of it compiles."""
    try:
        inv, cat, q = compiled(path)
    except StopError:
        return None
    if not any(w["status"] == "compiled" for w in q["worksheets"]):
        return None
    plan = build.build(inv, q, _checks(q), cat=cat)
    docs, sheets, rng = plan["documents"], {w["name"]: w for w in inv["worksheets"]}, random.Random(1)
    data = {plan["datasets"][w["name"]]: rows_for(w, looks.dress(sheets[w["name"]], w["columns"], inv["datasources"]), rng)
            for w in q["worksheets"] if w["name"] in plan["datasets"]}
    scripts = "".join(f"<script>{d['text']}</script>" for k, d in docs.items()
                      if k.startswith("files/") and k.endswith(".js") and k != "files/charts.js")
    body = re.sub(r'<script src="[^"]*"></script>', "", docs["files/index.html"]["text"])
    body = body.replace("<script>", scripts + f"<script>{docs['files/charts.js']['text']}</script><script>", 1)
    return (f"<!DOCTYPE html><meta charset=utf-8><style>{TOKENS}</style><script>{d3}</script>"
            f"<script>{DASH % (_inline(docs.get('dash/params', {})), _inline(data))}</script>{body}")


def _inline(value) -> str:
    """JSON to stand in a script of the page: a text in it cannot end the script."""
    return json.dumps(value).replace("</", "<\\/")


def d3_source() -> str:
    where = subprocess.run(["node", "-p", "require.resolve('d3').replace(/(src|dist).[^/\\\\]*$/, 'dist/d3.min.js')"],
                           capture_output=True, text=True, check=True).stdout.strip()
    return Path(where).read_text()


def main():
    out, d3 = Path(sys.argv[1]), d3_source()
    out.mkdir(parents=True, exist_ok=True)
    for f in sys.argv[2:]:
        if html := page(f, d3):
            (out / (Path(f).stem + ".html")).write_text(html)
            print(out / (Path(f).stem + ".html"))


if __name__ == "__main__":
    main()
