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
    "start": ("min:start_date:qk", "date", "measure"), "bin": ("none:bin:qk", "integer", "dimension"),
}


def field_of(name):
    return COLS[name][0]


def ref(name):
    return {"datasource": "d", "name": COLS[name][0]}


def pane(mark, **on):
    return {"mark": mark, "encodings": [{"channel": c.replace("_", "-"), "field": ref(n)}
                                        for c, names in on.items() for n in names.split()]}


def spec(rows, cols, *panes, constants=(), more=None, also=""):
    used = dict.fromkeys(rows.split() + cols.split() + also.split())
    for p in panes:
        used |= dict.fromkeys(n for n in COLS for e in p["encodings"] if e["field"] == ref(n))
    inv = {"name": "W", "title": None, "rows": {"fields": [ref(n) for n in rows.split()]},
           "cols": {"fields": [ref(n) for n in cols.split()]}, "panes": list(panes)} | (more or {})
    columns = [{"field": COLS[n][0], "alias": n, "label": n.title(), "type": COLS[n][1], "role": COLS[n][2]}
               for n in used]
    return build.chart_spec(inv, {"columns": columns}, "src", frozenset(COLS[n][0] for n in constants))


def names(cats):
    return [c["name"] for c in cats]


def layers(s, *keys):
    return [tuple(x.get(k) for k in keys) for x in s["layers"]]


@pytest.mark.parametrize("rows, cols, mark, drawn", [
    ("region", "sales", "Automatic", "Bar"),
    ("sales", "region", "Bar", "Bar"),
    ("sales", "month", "Bar", "Bar"),
    ("sales", "month", "Automatic", "Line"),
    ("sales", "month_no", "Automatic", "Line"),         # one part of a date is a line too
    ("sales", "region", "Line", "Line"),
])
def test_a_dimension_on_colour_stacks_bars_or_splits_lines(rows, cols, mark, drawn):
    s = spec(rows, cols, pane(mark, color="segment"))
    assert s["kind"] == "viz" and layers(s, "mark", "split") == [(drawn, ["segment"])]
    assert s["layers"][0]["color"]["name"] == "segment"
    # The measure's axis runs the way of its shelf.
    assert [a["col"]["name"] for b in s["ys" if rows == "sales" else "xs"] for a in b] == ["sales"]


@pytest.mark.parametrize("measures", ["sales", "sales profit"])
def test_numbers_on_no_axis_are_a_table(measures):
    """Tableau's Automatic writes them out: a table of Measure Values."""
    assert spec("region", "", pane("Automatic", text=measures))["kind"] == "table"
    assert spec("region", measures, pane("Automatic", text=measures))["kind"] == "viz"


def test_two_fields_on_a_shelf_are_groups_the_outer_first():
    s = spec("sales", "region segment", pane("Automatic"))
    assert (names(s["across"]), layers(s, "mark", "color")) == (["region", "segment"], [("Bar", None)])
    s = spec("sales", "region segment", pane("Automatic", color="segment"))
    assert s["layers"][0]["color"]["name"] == "segment" and s["layers"][0]["split"] == []
    s = spec("sales", "year month_no", pane("Automatic"))
    assert (names(s["across"]), layers(s, "mark")) == (["year", "month_no"], [("Line",)])


def test_labels_and_tooltips_are_carried():
    s = spec("sales", "region", pane("Bar", color="segment", text="sales", tooltip="profit"))
    assert s["layers"][0]["labels"] and names(s["layers"][0]["tips"]) == ["region", "segment", "sales", "profit"]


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


@pytest.mark.parametrize("on", [{"wedge_size": "sales", "text": "share"},
                                {"size": "sales"}])      # as older workbooks keep it
def test_a_pie(on):
    s = spec("", "", pane("Pie", color="region", **on))
    x = s["layers"][0]
    assert (x["mark"], x["color"]["name"], x["angle"]["name"], x.get("size")) == ("Pie", "region", "sales", None)


def test_a_donut_is_pies_on_a_constant_axis():
    panes = (pane("Pie"), pane("Pie", color="region", wedge_size="sales") | {"axis": COLS["zero"][0], "index": 0},
             pane("Pie", text="profit") | {"axis": COLS["zero"][0], "index": 1})
    ws = {"axes": [{"field": COLS["zero"][0], "index": 1, "fold": True}]}
    s = spec("zero zero", "", *panes, constants=["zero"], more=ws)
    # Its hole is a circle, with the author's number in it added up.
    assert layers(s, "mark", "whole", "merge") == [("Pie", None, None), ("Circle", None, [["profit", "sum"]])]
    # On an axis of data, a pie stands at its slices' total.
    s = spec("profit", "", pane("Pie", color="region", wedge_size="sales"))
    assert layers(s, "mark", "whole") == [("Pie", ["y"])]


@pytest.mark.parametrize("p, split", [
    (pane("Pie", color="region segment", wedge_size="sales"), ["region", "segment"]),
    (pane("Pie", lod="region", wedge_size="sales"), ["region"]),
])
def test_a_pie_that_is_not_plain_is_drawn_from_its_marks(p, split):
    s = spec("", "", p)
    assert s["kind"] == "viz" and layers(s, "mark", "split") == [("Pie", split)]


def test_a_pie_with_no_angle_has_slices_of_one_size():
    s = spec("", "", pane("Pie", color="region", text="sales"))
    assert s["kind"] == "viz" and s["layers"][0]["mark"] == "Pie" and "angle" not in s["layers"][0]


@pytest.mark.parametrize("formula, constant", [
    ("0", True), ("1", False), ("MIN(0)", True), ("avg( 1.0 )", True), ("SUM([Sales])", False), ("MIN(0) + [x]", False), (None, False)])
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


def test_a_number_alone_on_an_axis_is_a_bar_and_on_text_a_number():
    assert layers(spec("", "sales", pane("Automatic")), "mark") == [("Bar",)]
    assert spec("", "", pane("Automatic", text="sales"))["kind"] == "kpi"


def test_rows_of_the_data_are_lines_and_open_circles_not_bars():
    """Aggregate Measures off: Tableau's Automatic, a mark for each row."""
    def raw(rows, cols):
        inv = {"name": "W", "title": None, "rows": {"fields": [ref(rows)]}, "cols": {"fields": [ref(cols)]},
               "panes": [pane("Automatic")]}
        columns = [{"field": COLS[n][0], "alias": n, "label": n, "type": COLS[n][1], "role": COLS[n][2]} for n in (rows, cols)]
        return build.chart_spec(inv, {"columns": columns, "rows_only": True}, "src")["layers"][0]
    assert raw("sales", "month")["mark"] == "Line"
    assert (raw("sales", "profit")["mark"], raw("sales", "profit")["symbol"]) == ("Shape", "circle-open")
    assert raw("sales", "region")["mark"] == "Circle"


def test_a_line_s_own_name_is_written_once_at_its_end():
    assert spec("sales", "month", pane("Automatic", color="region", text="region"))["layers"][0]["only"] == {"first": False, "last": True}
    assert "only" not in spec("sales", "month", pane("Automatic", color="region", text="sales"))["layers"][0]


def test_squares_with_a_size_keep_their_cells():
    """A tree map only where Tableau chose the mark, or there is no grid."""
    square = pane("Square", color="segment", size="sales")
    assert "layout" not in spec("region", "month_no", square)["layers"][0]
    assert spec("", "", square)["layers"][0]["layout"] == "tree"


def test_words_alone_and_names_alone_are_written_as_tableau_does():
    s = spec("", "", pane("Automatic", text="region sales"))
    assert (s["kind"], s["down"], s["across"]) == ("cross", [], [])
    s = spec("region", "year", pane("Automatic"))
    assert s["kind"] == "cross" and s["abc"] and not s["blank"]
    s = spec("region", "year", pane("Automatic", text="sales", color="segment"))
    assert s["kind"] == "cross" and s["tint"]["name"] == "segment" and names(s["tips"]) == ["segment"]


def test_a_crosstab_s_hidden_names_stay_hidden():
    s = spec("region", "year", pane("Text", text="sales"), more={"unheaded": [COLS["year"][0]], "unlabelled": ["rows"]})
    assert s["across"][0]["dark"] and "dark" not in s["down"][0] and s["unlabelled"] == ["rows"]


@pytest.mark.parametrize("ground, card", [
    ("#19222D", "--color-panel:#19222d;--tek-ink:#ffffff"), ("#f5eddc", "--color-panel:#f5eddc;--tek-ink:#1a1a1a"),
    ("#00000000", None), ("red;x", None), (None, None)])
def test_a_card_has_its_sheet_s_background_and_words_that_read_on_it(ground, card):
    from exitkit import looks
    out = build._card({"kind": "kpi", "source": "s", "y": "a"}, "c1", "T", ground=looks.ground_of({"ground": ground}))
    assert ("tek-ground" in out) == bool(card) and (card or "tek-card") in out


@pytest.mark.parametrize("cols, own", [("price", "sales"), ("region", "sales")])
def test_measure_names_on_colour_is_the_measure_of_the_marks_own_axis(cols, own):
    """Also where the other shelf has a measure: never by chance."""
    from exitkit import looks
    named = pane("Circle") | {"encodings": [{"channel": "color", "field": {"datasource": "d", "name": looks.NAMES}}]}
    s = spec("sales profit", cols, named, named | {"axis": COLS["profit"][0]})
    assert layers(s, "named") == [(own,), ("profit",)]


def test_two_layers_each_coloured_by_two_fields_of_their_own():
    s = spec("sales profit", "month", pane("Circle", color="region segment"),
             pane("Circle", color="segment region") | {"axis": COLS["profit"][0]})
    assert len({x["color"]["name"] for x in s["layers"]}) == 2


def test_a_shape_only_where_the_mark_has_one():
    assert "shape" not in spec("sales", "region", pane("Bar", shape="segment"))["layers"][0]
    assert spec("sales", "region", pane("Shape", shape="segment"))["layers"][0]["shape"]["name"] == "segment"


def test_a_fixed_end_that_is_not_of_the_axis_s_kind_is_left_out():
    def end(f, x):
        a = spec("sales", "month", pane("Line"), more={"axes": [{"field": COLS[f][0], "index": 0, "max": x}]})
        return a["ys" if f == "sales" else "xs"][0][0].get("max")
    assert end("sales", 5.0) == 5.0 and end("month", "2024-01-01") == "2024-01-01"
    assert end("sales", "2024-01-01") is None and end("month", 5.0) is None
