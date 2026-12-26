"""Sheets drawn as grids of panes, each mark as Tableau draws it."""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from exitkit import build, parse, viz
from test_charts import COLS, layers, pane, ref, spec


def field(n):
    return COLS[n][0]


def axis(xml):
    return parse._axis_of(ET.fromstring(f'<encoding attr="space" field="[ds].[sum:sales:qk]" {xml}/>'))


@pytest.mark.parametrize("xml, want", [
    ('class="0"', {}),
    ('class="0" fold="true" synchronized="true"', {"fold": True, "sync": True}),
    ('class="1" reverse="true" scale="log"', {"index": 1, "reverse": True, "log": True}),
    ('range-type="fixed" min="0" max="5"', {"min": 0.0, "max": 5.0}),
    ('major-show="false"', {"quiet": True}),
    ('range-type="fixedmin" min="2" max="5"', {"min": 2.0}),
    ('range-type="fixed" min="#2016-09-26#" max="#2018-10-01 12:00:00#"', {"min": "2016-09-26", "max": "2018-10-01 12:00:00"}),
    ('range-type="fixed" min="#x#" max="#2018-10-01#;"', {}),
    ('range-type="fixed" min="nan" max="1e999"', {}),            # no numbers
    ('range-type="fixed" min="&lt;script&gt;" max="5"', {"max": 5.0}),
])
def test_how_an_axis_is_set(xml, want):
    assert axis(xml) == {"field": "sum:sales:qk", "index": 0} | want


def test_what_is_no_axis_setting():
    assert axis('projection="mercator"') is None
    assert parse._axis_of(ET.fromstring('<encoding attr="color" field="[ds].[sum:sales:qk]"/>')) is None


def test_a_field_twice_with_two_marks_is_a_dual_axis():
    """The second axis stands over the first only when the workbook folds it."""
    ws = {"name": "W", "title": None, "rows": {"fields": [ref("sales"), ref("profit")]}, "cols": {"fields": [ref("region")]},
          "panes": [pane("Bar"), pane("Bar") | {"axis": field("sales")}, pane("Circle") | {"axis": field("profit")}]}
    cols = [{"field": COLS[n][0], "alias": n, "label": n.title(), "type": COLS[n][1], "role": COLS[n][2]}
            for n in ("sales", "profit", "region")]
    apart = build.chart_spec(ws, {"columns": cols}, "src")
    over = build.chart_spec(ws | {"axes": [{"field": field("profit"), "index": 0, "fold": True}]}, {"columns": cols}, "src")
    assert [len(b) for b in apart["ys"]] == [1, 1] and [len(b) for b in over["ys"]] == [2]
    assert [x["y"] for x in over["layers"]] == [[0, 0], [0, 1]]
    assert layers(over, "mark") == [("Bar",), ("Circle",)]


@pytest.mark.parametrize("mark, layout", [("Square", "tree"), ("Circle", "bubbles")])
def test_sized_marks_with_no_axis_are_packed(mark, layout):
    s = spec("", "", pane(mark, color="region", size="sales"))
    assert s["kind"] == "viz" and layers(s, "layout") == [(layout,)]


def test_stack_marks_switched_off():
    s = spec("sales", "region", pane("Bar", color="segment") | {"stack": "off"})
    assert s["kind"] == "viz" and layers(s, "mark", "loose") == [("Bar", True)]


def test_a_gantt_bar_on_an_axis_is_drawn():
    s = spec("region", "month", pane("GanttBar", size="sales"))
    assert s["kind"] == "viz" and layers(s, "mark") == [("GanttBar",)]


def test_a_total_the_rows_cannot_give_is_checked_on_the_page():
    """An average over another layer's field is never added up."""
    js = (Path(viz.__file__).parent / "charts.js").read_text("utf-8")
    assert "how === 'same'" in js and "Not drawn: marks Tableau adds here" in js
    assert not (viz.ADD | viz.LEAST) & {"avg", "med", "cntd", "stdev"}


@pytest.mark.parametrize("rows, cols, side", [("region", "sales", "rows"), ("sales", "region", "cols")])
def test_field_names_over_headers_go_where_the_workbook_hides_them(rows, cols, side):
    ws = {"name": "W", "title": None, "rows": {"fields": [ref(rows)]}, "cols": {"fields": [ref(cols)]}, "panes": [pane("Bar")]}
    q = {"columns": [{"field": COLS[n][0], "alias": n, "label": n.title(), "type": COLS[n][1], "role": COLS[n][2]} for n in (rows, cols)]}
    assert "unlabelled" not in build.chart_spec(ws, q, "src")
    assert build.chart_spec(ws | {"unlabelled": [side]}, q, "src")["unlabelled"] == [side]


@pytest.mark.parametrize("ground, want", [("#070536", "#070536"), ("url(//x)", None), (None, None)])
def test_the_sheets_own_colour_is_known_so_a_hole_in_it_is_one(ground, want):
    s = spec("sales", "region", pane("Bar"), more={"ground": ground})
    assert s.get("ground") == want


def test_bars_of_dates_alone_are_ticks_and_not_added_up():
    assert layers(spec("month", "region", pane("Bar")), "mark") == [("GanttBar",)]
    assert layers(spec("sales", "month", pane("Bar")), "mark") == [("Bar",)]
    sized = spec("month", "region", pane("Bar", size="sales"))      # as thick as that, not as long
    assert "size" not in sized["layers"][0] and any("as the size" in n for n in sized["notes"])


@pytest.mark.parametrize("text, filters, want", [
    ("25", {}, {"size": 25.0}), ("25", {"p1": {"control": {}}}, {"w": "p1", "size": 25.0}), ("many", {}, {})])
def test_a_bin_s_size_from_a_parameter(text, filters, want):
    s = spec("sales", "bin", pane("Bar"))
    s["xs"][0][0]["col"]["bin"] = "[Parameters].[Parameter 1]"
    build._live(s, filters, {"Parameter 1": {"text": text, "blank": "p1"}}, {}, {})
    assert s["xs"][0][0]["col"]["bin"] == want


LINE = ('<reference-line id="r" axis-column="[ds].[sum:sales:qk]" value-column="[ds].[sum:sales:qk]" '
        'formula="average" scope="per-pane" {}>{}</reference-line>')


def line(xml="", inside=""):
    e = ET.fromstring(LINE.format("", inside))
    e.attrib |= ET.fromstring(f"<a {xml}/>").attrib
    return parse._line_of(e)


@pytest.mark.parametrize("xml, inside, want", [
    ('label-type="custom" label="Avg: &lt;Value&gt;"', "", {"how": "average", "scope": "pane", "words": "Avg: <Value>"}),
    ('formula="constant" value="975.0"', "", {"at": 975.0}),
    ('formula="constant" value="#2024-12-15 00:00:00#"', "", {"at": "2024-12-15 00:00:00"}),
    ('formula="quantiles" tile-count="4" symmetric="true"', "", {"tiles": 4, "symmetric": True}),
    ('percentage-bands="true"', '<reference-line-value percentage="80"/><reference-line-value percentage="60"/>', {"steps": [60.0, 80.0]}),
    ('boxplot-whisker-type="standard" boxplot-mark-exclusion="true"', "", {"how": "box", "far": False, "alone": True}),
    ('boxplot-whisker-type="other" formula="x"', "", {"how": "box", "far": True, "alone": False}),
    ('formula="stdev" type="population"', '<reference-line-value factor="-1"/>', {"steps": [-1.0], "population": True}),
])
def test_a_reference_line_is_read(xml, inside, want):
    assert want.items() <= line(xml, inside).items()


@pytest.mark.parametrize("xml, inside", [
    ('formula="medianconfidence"', ""), ('formula="constant" value="x"', ""),
    ('formula="constant"', ""), ('formula="stdev"', ""), ('formula="quantiles" tile-count="9999"', ""), ('scope="per-x"', ""),
    ('axis-column=""', ""), ('percentage-bands="true"', '<reference-line-value percentage="nan"/>'),
    ('', '<reference-line-value factor="1"/>'),
])
def test_a_line_that_is_not_understood_is_left_out(xml, inside):
    assert line(xml, inside) is None


def lines(styles=(), more=(), **how):
    one = {"id": "r", "axis": field("sales"), "value": ref("sales"), "how": "average", "scope": "pane", "label": "none"} | how
    s = spec("sales", "region", pane("Bar") | {"lines": [one, *more]}, more={"line_styles": [
        {"of": of, "id": i, "scope": None, "attr": a, "value": v} for of, i, a, v in styles]})
    return s["layers"][0].get("lines"), s.get("notes", [])


def test_a_line_looks_as_its_author_made_it():
    (x,), _ = lines([("refline", "", "line-visibility", "off"), ("refline", "r", "line-visibility", "on"),
                     ("refline", "r", "stroke-color", "#ff000080"), ("refline", "r", "line-pattern-only", "dashed"),
                     ("refline", "r", "color", "red;x"), ("refline", "r", "stroke-size", "1e9"),
                     ("refline", "r", "text-format", "c\"$\"#,##0;(\"$\"#,##0)")])
    assert x["ink"] == ["#ff0000", 0.502] and x["dash"] == "5 4" and x["fmt"]
    assert not {"bare", "word_ink", "width"} & set(x)


def test_both_sides_of_a_band_share_a_style():
    other = {"id": "q", "axis": field("sales"), "value": ref("sales"), "how": "max", "scope": "pane", "label": "none", "pair": "r"}
    got, _ = lines([("refband", "r", "fill-color", "#ffc5c6"), ("refband", "r", "line-visibility", "on")], [other], how="min", pair="q")
    assert [(x["fill"], x["to"], "bare" in x) for x in got] == [(["#ffc5c6", 1.0], "q", False), (["#ffc5c6", 1.0], "r", False)]


@pytest.mark.parametrize("how", [
    {"value": {"datasource": "d", "name": "sum:gone:qk"}},          # a field this chart has not
    {"axis": "sum:gone:qk"}, {"how": "constant", "at": "2024-01-01"},
    {"value": ref("price"), "how": "total"},                        # an average's total
])
def test_a_line_this_chart_cannot_work_out_is_said(how):
    got, notes = lines(**how)
    assert not got and any("reference line" in n for n in notes)


def test_a_table_says_its_reference_lines_are_left_out():
    one = {"id": "r", "axis": field("sales"), "value": ref("sales"), "how": "average", "scope": "pane", "label": "none"}
    s = spec("region", "", pane("Text", text="sales") | {"lines": [one]})
    assert s["kind"] != "viz" and any("reference line" in n for n in s["notes"])


@pytest.mark.parametrize("style, want", [
    ([], {}), ([("fill-color", "#aabbcc"), ("opacity", "51")], {"fill": ["#aabbcc", 1.0], "seen": 0.2}),
    ([("fill-color", "#aabbcc"), ("palette", "bp_grayblue"), ("opacity", "999")], {}),
])
def test_a_box_has_its_author_s_fill(style, want):
    (x,), _ = lines([("refboxplot", "r", *s) for s in style], how="box", far=False, alone=False)
    assert {k: v for k, v in x.items() if k in ("fill", "seen")} == want


def trend(xml, inside=""):
    return parse._trend_of(ET.fromstring(f"<trendline {xml}>{inside}</trendline>"))


@pytest.mark.parametrize("xml, inside, want", [
    ('fit="linear" enable-confidence-bands="true" exclude-color="false"', "", {"fit": "linear", "likely": True}),
    ('fit="polynomial" degree="3" exclude-intercept="true"', "", {"fit": "polynomial", "degree": 3, "zero": True}),
    ('fit="log" exclude-color="true"', "<excluded-factors><column>[ds].[none:segment:nk]</column></excluded-factors>",
     {"fit": "log", "one": True, "without": ["none:segment:nk"]}),
    ('fit="polynomial" degree="99"', "", None), ('fit="polynomial"', "", None), ('fit="new"', "", None), ("", "", None),
])
def test_a_trend_line_is_read(xml, inside, want):
    assert trend(xml, inside) == want


def test_a_trend_line_looks_as_its_author_made_it():
    p = pane("Line", color="segment") | {"trend": {"fit": "linear"}, "trend_style": {"stroke-color": "#a0cbe867", "stroke-size": "1"}}
    s = spec("sales", "month", p)
    assert s["layers"][0]["trend"] == {"fit": "linear", "ink": ["#a0cbe8", 0.404], "width": 1.0, "by": "segment"}


@pytest.mark.parametrize("p, cols, said", [
    (pane("Text", text="sales") | {"trend": {"fit": "linear"}}, "", "A table has none"),
    (pane("Line") | {"trend": {"fit": "log"}}, "year", "numbers on both axes"),
])
def test_a_trend_line_that_cannot_be_drawn_is_said(p, cols, said):
    s = spec("sales" if cols else "region", cols, p)
    assert any(said in n for n in s["notes"]) and not any(x.get("trend") for x in s.get("layers", []))
