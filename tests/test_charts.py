"""Which chart a sheet becomes (build.chart_spec), and the page's own rule for
series colours (palette in charts.js), run in Node."""

import json
import re
import shutil
import subprocess

import pytest

from conftest import ROOT
from exitkit import build, inks

NODE = shutil.which("node")
COLS = {
    "region": ("none:region:nk", "string", "dimension"), "segment": ("none:segment:nk", "string", "dimension"),
    "month": ("tmn:order_date:qk", "date", "dimension"), "month_no": ("mn:order_date:ok", "integer", "dimension"),
    "year": ("yr:order_date:ok", "integer", "dimension"),
    "sales": ("sum:sales:qk", "real", "measure"), "profit": ("sum:profit:qk", "real", "measure"),
    "price": ("avg:price:qk", "real", "measure"), "share": ("pcto:sum:sales:qk", "real", "measure"),
    "zero": ("sum:Calculation_1:qk", "integer", "measure"),
}


def ref(name):
    return {"datasource": "d", "name": COLS[name][0]}


def pane(mark, **on):
    return {"mark": mark, "encodings": [{"channel": c.replace("_", "-"), "field": ref(n)}
                                        for c, names in on.items() for n in names.split()]}


def spec(rows, cols, *panes, constants=()):
    used = dict.fromkeys(rows.split() + cols.split())
    for p in panes:
        used |= dict.fromkeys(n for n in COLS for e in p["encodings"] if e["field"] == ref(n))
    inv = {"name": "W", "title": None, "rows": {"fields": [ref(n) for n in rows.split()]},
           "cols": {"fields": [ref(n) for n in cols.split()]}, "panes": list(panes)}
    columns = [{"field": COLS[n][0], "alias": n, "label": n.title(), "type": COLS[n][1], "role": COLS[n][2]}
               for n in used]
    return build.chart_spec(inv, {"columns": columns}, "src", frozenset(COLS[n][0] for n in constants))


def names(cats):
    return [c["name"] for c in cats]


@pytest.mark.parametrize("rows, cols, mark, kind", [
    ("region", "sales", "Automatic", "hbar"),
    ("sales", "region", "Bar", "bar"),
    ("sales", "month", "Bar", "bar"),
    ("sales", "month", "Automatic", "line"),
    ("sales", "month_no", "Automatic", "line"),         # one part of a date is a line too
    ("sales", "region", "Line", "line"),
])
def test_a_dimension_on_colour_stacks_bars_or_splits_lines(rows, cols, mark, kind):
    s = spec(rows, cols, pane(mark, color="segment"))
    assert (s["kind"], s["series"]["name"], s["val"]["name"]) == (kind, "segment", "sales")
    assert len(s["cats"]) == 1 and s["additive"]


@pytest.mark.parametrize("measures", ["sales", "sales profit"])
def test_numbers_on_no_axis_are_a_table(measures):
    """Tableau's Automatic writes them out: a table of Measure Values."""
    assert spec("region", "", pane("Automatic", text=measures))["kind"] == "table"
    assert spec("region", measures, pane("Automatic", text=measures))["kind"] in ("hbar", "viz")


def test_two_fields_on_a_shelf_are_groups_the_outer_first():
    s = spec("sales", "region segment", pane("Automatic"))
    assert (s["kind"], names(s["cats"]), s["series"]) == ("bar", ["region", "segment"], None)
    s = spec("sales", "region segment", pane("Automatic", color="segment"))
    assert s["series"]["name"] == "segment"
    s = spec("sales", "year month_no", pane("Automatic"))
    assert (s["kind"], names(s["cats"])) == ("line", ["year", "month_no"])


def test_an_average_has_no_total():
    assert not spec("price", "region", pane("Bar", color="segment"))["additive"]


def test_labels_and_tooltips_are_carried():
    s = spec("sales", "region", pane("Bar", color="segment", text="sales", tooltip="profit"))
    assert s["labels"] and names(s["tips"]) == ["profit"]


def layers(s, *keys):
    return [tuple(x.get(k) for k in keys) for x in s["layers"]]


@pytest.mark.parametrize("rows, cols, p, mark, split", [
    ("region sales", "month", pane("Automatic"), "Line", []),                   # a chart per region
    ("region sales", "segment", pane("Automatic", color="year"), "Bar", ["year"]),
    ("region", "segment sales", pane("Bar"), "Bar", []),
    ("sales", "region", pane("Automatic", lod="segment"), "Bar", ["segment"]),  # split, but not by colour
    ("sales", "region", pane("Bar", color="segment", size="profit"), "Bar", ["segment"]),
    ("region", "sales", pane("Line", color="segment"), "Line", ["segment"]),
])
def test_other_sheets_are_a_grid_of_panes(rows, cols, p, mark, split):
    s = spec(rows, cols, p)
    assert s["kind"] == "viz" and layers(s, "mark", "split") == [(mark, split)]
    heads = [n for n in rows.split() + cols.split() if n not in ("sales", "month")]
    assert names(s["down"] + s["across"]) == heads
    assert [a["col"]["name"] for b in s["ys"] + s["xs"] for a in b] \
        == [n for n in rows.split() + cols.split() if n in ("sales", "month")]


def test_measures_side_by_side_are_axes_of_their_own():
    s = spec("sales profit", "region", pane("Bar", color="segment"))
    assert layers(s, "mark", "y", "x") == [("Bar", [0, 0], None), ("Bar", [1, 0], None)]


@pytest.mark.parametrize("rows, cols, p", [
    ("sales region", "month", pane("Automatic")),                       # a name inside an axis
    ("region sales", "month", pane("Bar", color="segment profit")),     # a name's and a number's colour at once
    ("region sales", "month", pane("Multipolygon")),
])
def test_what_would_be_drawn_wrong_stays_a_table(rows, cols, p):
    assert spec(rows, cols, p)["kind"] == "table"


def test_a_pie():
    s = spec("", "", pane("Pie", color="region", wedge_size="sales", text="share profit"))
    assert (s["kind"], s["series"]["name"], s["val"]["name"], s["donut"]) == ("pie", "region", "sales", False)
    assert names(s["tips"]) == ["profit"]       # the share is what the pie prints itself


def test_a_pie_with_its_measure_on_size_alone():
    """Tableau's own pictures of such sheets show each slice's share."""
    s = spec("", "", pane("Pie", color="region", size="sales"))
    assert (s["kind"], s["series"]["name"], s["val"]["name"]) == ("pie", "region", "sales")


def test_a_donut_is_pies_on_a_constant_axis():
    panes = (pane("Pie"), pane("Pie", color="region", wedge_size="sales"), pane("Pie"))
    s = spec("zero", "", *panes, constants=["zero"])
    assert s["kind"] == "pie" and s["donut"]
    # The same on an axis of data is a pie at each place on it.
    assert spec("profit", "", *panes)["kind"] == "viz"


@pytest.mark.parametrize("p, split", [
    (pane("Pie", color="region segment", wedge_size="sales"), ["region", "segment"]),
    (pane("Pie", lod="region", wedge_size="sales"), ["region"]),
])
def test_a_pie_that_is_not_plain_is_drawn_from_its_marks(p, split):
    s = spec("", "", p)
    assert s["kind"] == "viz" and layers(s, "mark", "split") == [("Pie", split)]


def test_a_pie_with_no_angle_stays_a_table():
    assert spec("", "", pane("Pie", color="region", text="sales"))["kind"] == "table"


@pytest.mark.parametrize("formula, constant", [
    ("0", True), ("MIN(0)", True), ("avg( 1.0 )", True), ("SUM([Sales])", False), ("MIN(0) + [x]", False), (None, False)])
def test_constant_fields(formula, constant):
    inv = {"datasources": [{"columns": [{"name": "Calculation_1", "formula": formula}]}],
           "worksheets": [{"rows": {"fields": [ref("zero"), ref("sales")]}, "cols": {"fields": [None]}}]}
    assert build.constant_fields(inv) == ({COLS["zero"][0]} if constant else set())


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_a_series_keeps_its_colour_and_none_is_used_twice():
    js = build.charts_js()
    palette = re.search(r"  const TEN = .*?const inked = .*?\n", js, re.S).group(0) \
        + re.search(r"  function palette\(.*?\n  \}\n", js, re.S).group(0)
    ordered = re.search(r"  const idOf = .*?\n(?=\n)", js, re.S).group(0) + re.search(r"  const byRank = .*\n", js).group(0)
    script = ("const keyOf = (v) => String(v); const word = (v) => String(v);\n" + ordered + palette + """
      const c = {name: 's'}, rows = (...n) => n.map((s, i) => ({s, v: 100 - i}));
      const of = (id, r) => Object.fromEntries(palette(id, c, r, 'v').list.map((x) => [x.name, x.color]));
      const many = rows(...'ABCDEFGHIJ');
      console.log(JSON.stringify([of('x', rows('A', 'B', 'C')), of('x', rows('B', 'C')), of('x', rows('B', 'C', 'D')),
        of('x', rows('A', 'B', 'C')), of('y', many)]));""")
    out = subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, timeout=60, check=True)
    first, fewer, new, back, many = json.loads(out.stdout)
    a, b, c, d = inks.TABLEAU10[:4]
    assert first == {"A": a, "B": b, "C": c} == back
    assert fewer == {"B": b, "C": c} and new == {"B": b, "C": c, "D": d}
    assert len(set(many.values())) == len(many) == 10       # Tableau's ten, then its twenty
