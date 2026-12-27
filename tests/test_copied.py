"""What a page copies from the workbook as its author wrote it: colours, axis
titles, titles and texts, the order of sheets and filters, the arrangement."""

import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest
from test_charts import COLS, pane, ref, spec

from exitkit import build, inks, looks, parse

NODE = shutil.which("node")


def sheet(*panes, **more):
    return {"name": "W", "title": None, "panes": list(panes), "datasources": ["d"],
            "rows": {"fields": [ref("sales")]}, "cols": {"fields": [ref("region")]}} | more


def column(name):
    f, typ, role = COLS[name]
    return {"field": f, "alias": name, "label": name.title(), "type": typ, "role": role}


def drawn(ws, *names, sources=()):
    return build.chart_spec(ws, {"columns": [column(n) for n in names]}, "src", datasources=list(sources))


def rule(xml):
    return parse._colours(ET.fromstring(f"<style-rule element='mark'>{xml}</style-rule>"))


def test_each_value_keeps_the_colour_its_author_gave_it():
    given = rule("<encoding attr='color' field='[none:segment:nk]' type='palette'>"
                 "<map to='#AA0000'><bucket>&quot;Late&quot;</bucket></map>"
                 "<map to='#008400'><bucket>%null%</bucket></map></encoding>")
    ds = {"name": "d", "columns": [], "colours": given}
    s = drawn(sheet(pane("Bar", color="segment")), "sales", "region", "segment", sources=[ds])
    assert s["layers"][0]["color"]["inks"] == [["Late", "#aa0000"], ["\0", "#008400"]]
    # The sheet's own come first.
    own = rule("<encoding attr='color' field='[d].[none:segment:nk]' type='palette'>"
               "<map to='#111111'><bucket>&quot;Late&quot;</bucket></map></encoding>")
    s = drawn(sheet(pane("Bar", color="segment"), colours=own), "sales", "region", "segment", sources=[ds])
    assert s["layers"][0]["color"]["inks"] == [["Late", "#111111"]]


def test_only_a_colour_reaches_the_page():
    bad = rule("<encoding attr='color' field='[none:segment:nk]' type='palette'>"
               "<map to='red;background:url(//x)'><bucket>&quot;a&quot;</bucket></map></encoding>")
    s = drawn(sheet(pane("Bar", color="segment"), colours=bad), "sales", "region", "segment")
    assert "inks" not in s["layers"][0]["color"]
    assert drawn(sheet(pane("Bar") | {"colour": "url(//x)"}), "sales", "region")["layers"][0]["paint"] == inks.TABLEAU10[0]


def test_one_colour_for_the_marks():
    assert drawn(sheet(pane("Bar") | {"colour": "#8CD17D"}), "sales", "region")["layers"][0]["paint"] == "#8cd17d"
    assert drawn(sheet(pane("Bar")), "sales", "region")["layers"][0]["paint"] == "#4e79a7"


@pytest.mark.parametrize("given, want", [
    ({}, {"stops": inks.RAMPS["blue_10_0"], "across": inks.RAMPS["orange_blue_diverging_10_0"]}),
    ({"palette": "green_gold_10_0"}, {"stops": list(inks.RAMPS["green_gold_10_0"]), "two": False}),
    ({"palette": "green_gold_10_0", "reverse": "true"}, {"stops": list(inks.RAMPS["green_gold_10_0"])[::-1], "two": False}),
    ({"stops": ["#ffffff", "#000000"], "min": "2", "num-steps": "4"},
     {"stops": ["#ffffff", "#000000"], "two": False, "min": 2.0, "steps": 4.0}),
])
def test_gradients(given, want):
    assert looks.ramp_of({"ramp": given}) == (want, None)
    assert looks.ramp_of({"ramp": {"palette": "house colours"}})[1] == "house colours"


def test_bars_shaded_by_a_number_or_coloured_by_their_own_field():
    x = spec("region", "sales", pane("Bar", color="profit"))["layers"][0]
    assert (x["mark"], x["color"]["name"], x["split"]) == ("Bar", "profit", []) and x["color"]["ramp"]
    for cols in ("region", "region segment"):
        x = spec("sales", cols, pane("Bar", color="region"))["layers"][0]
        assert (x["color"]["name"], x["split"]) == ("region", [])      # a colour each, and no stack


def test_axis_titles_and_hidden_axes():
    f = ref("sales")
    s = drawn(sheet(pane("Bar"), axis_titles=[{"field": f, "value": "Money in"}]), "sales", "region")
    assert s["ys"][0][0]["col"]["title"] == "Money in"
    for off in ({"field": f, "value": ""}, {"field": f, "hidden": True}):
        s = drawn(sheet(pane("Bar"), axis_titles=[off]), "sales", "region")
        assert not s["ys"][0][0]["col"].get("title")
    assert s["ys"][0][0]["col"]["bare"]


def test_a_title_keeps_its_words_and_follows_its_values():
    runs = parse._runs(ET.fromstring(
        "<t><run bold='true'>Sales &lt;b&gt; in </run><run>&lt;</run><run>[Parameters].[P 1]</run><run>&gt;</run>"
        "<run>\u00c6&#10;</run><run>&lt;Sheet Name&gt;, &lt;[d].[none:region:nk]&gt;</run></t>"))
    flt = {"p1": {"default": 2024, "type": "integer", "control": {"values": [2024], "labels": ["This year"]}}}
    out = build._text(runs, "t", None, {"source": "s", "fields": [column("region")]}, flt,
                      {"P 1": {"blank": "p1"}}, {"Sheet Name": "A & B"})
    assert out.startswith("<strong>Sales &lt;b&gt; in </strong>")
    assert ">This year</span>\nA &amp; B, <span" in out and 'data-word="p1"' in out


def item(n, x, y, w, h):
    return {"html": n, "x": x, "y": y, "w": w, "h": h}


def test_a_dashboard_is_arranged_as_in_tableau():
    page = build.arrange([item("[wide]", 0, 0, 100000, 20000), item("[left]", 0, 20000, 30000, 80000),
                          item("[top]", 30000, 20000, 70000, 40000), item("[low]", 30000, 60000, 70000, 40000)])
    assert re.sub(r"<div class=\"tek-(\w+)\"(?: style=\"flex-grow:(\d+)\")?>", r"<\1\2 ", page).replace("</div>", ">") \
        == "<col [wide]<row <part30 [left]><part70 <col [top][low]>>>>"
    # Laid over each other: nothing is lost, in reading order.
    over = build.arrange([item("b", 100, 5000, 50000, 50000), item("a", 0, 0, 50000, 50000)])
    assert over == '<div class="tek-grid">ab</div>'


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_colours_nobody_chose_are_tableau_s_nothing_first():
    js = build.charts_js()
    ordered = re.search(r"  const SUM = .*?  const ordered = .*?;\n", js, re.S).group(0)
    part = re.search(r"  const TEN = .*?(?=  // A number's colour on a gradient)", js, re.S).group(0)
    script = "const keyOf = (v) => (v === null ? '0' : String(v));" + ordered + part + """
      const of = (c, v) => Object.fromEntries(colours(c, v));
      console.log(JSON.stringify([of({}, ['b', null, 'a']), of({inks: [['a', '#111111']]}, ['b', 'a'])]));"""
    out = json.loads(subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, timeout=60,
                                    check=True).stdout)
    a, b, c = inks.TABLEAU10[:3]
    assert out == [{"0": a, "a": b, "b": c}, {"a": "#111111", "b": b}]


@pytest.mark.parametrize("rows, cols, p, down, across, cells", [
    ("region", "year", pane("Automatic", text="sales"), ["region"], ["year"], ["sales"]),
    ("region segment", "year month_no", pane("Text", text="sales"), ["region", "segment"], ["year", "month_no"], ["sales"]),
    ("", "region", pane("Automatic", text="sales"), [], ["region"], ["sales"]),
    ("region", "year", pane("Square", color="sales", text="sales"), ["region"], ["year"], ["sales"]),
    ("region", "year", pane("Automatic", color="sales"), ["region"], ["year"], []),
    ("region", "year", pane("Text", text="segment"), ["region"], ["year"], ["segment"]),
])
def test_fields_across_the_top_make_a_crosstab(rows, cols, p, down, across, cells):
    s = spec(rows, cols, p)
    assert s["kind"] == "cross"
    assert [[c["name"] for c in s[k]] for k in ("down", "across", "cells")] == [down, across, cells]
    assert s["blank"] == (not cells)


@pytest.mark.parametrize("rows, cols, p", [
    ("region segment", "", pane("Text", text="sales")),                     # a plain list
    ("region", "year", pane("Text", text="sales", lod="segment")),          # several numbers in a cell, unnamed
])
def test_what_is_no_crosstab_stays_a_list(rows, cols, p):
    assert spec(rows, cols, p)["kind"] == "table"


@pytest.mark.parametrize("cols, p, mark", [
    ("year", pane("Square", color="sales", size="profit"), "Square"),       # squares of several sizes
    ("month", pane("Text", text="sales"), "Text"),                          # words along an axis of dates
])
def test_what_looks_like_a_crosstab_may_be_a_drawing(cols, p, mark):
    s = spec("region", cols, p)
    assert s["kind"] == "viz" and [x["mark"] for x in s["layers"]] == [mark]


@pytest.mark.parametrize("side", ["rows", "cols"])
def test_measures_are_a_level_of_a_crosstab(side):
    names, values = ({"datasource": "d", "name": n} for n in (looks.NAMES, "Multiple Values"))
    ws = sheet({"mark": "Automatic", "encodings": [{"channel": "text", "field": values}]},
               rows={"fields": [ref("region")]}, cols={"fields": [ref("year")]})
    ws[side]["fields"].append(names)
    s = drawn(ws, "region", "year", "sales", "profit")
    assert s["kind"] == "cross" and s["down" if side == "rows" else "across"][1] == {"measures": True}
    assert [c["name"] for c in s["cells"]] == ["sales", "profit"]


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
@pytest.mark.parametrize("measures", [False, True])
def test_each_number_is_under_its_own_names(measures):
    """The page's code on a stand-in for a page; the table is then read as a
    reader does, by where its headers stand. Some pairs have no row."""
    js = build.charts_js()
    ordered = re.search(r"  const idOf = .*?\n(?=\n)", js, re.S).group(0)
    cross = re.search(r"  const MOST = .*?\n  function cross\(.*?\n  \}\n", js, re.S).group(0)
    script = """
      class E { constructor(t) { this.tag = t; this.kids = []; this.style = {}; this.colSpan = this.rowSpan = 1; this.className = '';
          this.classList = { add() {}, toggle() {} }; }
        append(...k) { this.kids.push(...k); } replaceChildren(...k) { this.kids = k; }
        setAttribute() {} addEventListener() {}
        get text() { return this.textContent ?? this.kids.map((k) => k.text).join('+'); } }
      const document = { createElement: (t) => new E(t) };
      const word = (v) => String(v), cell = (v) => String(v), field = (label, text) => ({ name: label, text }), tooltip = () => ({}), nothing = () => {}, bright = () => null, lit = (s, paint) => paint();
    """ + ordered + cross + """
      const D = (name) => ({ name, label: name }), rows = [], M = %s;
      for (const a of ['A', 'B', 'C']) for (const b of ['x', 'y']) for (const y of [2024, 2025]) {
        if ((a === 'A' && y === 2024) || (a === 'B' && b === 'y')) continue;
        rows.push({ a, b, y, m: `${a}${b}${y}m`, n: `${a}${b}${y}n` });
      }
      const el = new E('div');
      cross(el, { down: [D('a'), D('b')], across: [D('y'), ...(M ? [{ measures: true }] : [])], cells: [D('m'), ...(M ? [D('n')] : [])], tips: [] }, rows);
      const [head, body] = el.kids[0].kids[0].kids, g = [];
      [...head.kids, ...body.kids].forEach((tr, i) => { g[i] = g[i] || []; let c = 0; tr.kids.forEach((td) => {
        while (g[i][c]) c += 1;
        for (let p = 0; p < td.rowSpan; p += 1) for (let q = 0; q < td.colSpan; q += 1) (g[i + p] = g[i + p] || [])[c + q] = td; }); });
      const H = head.kids.length, out = {};
      g.slice(H).forEach((r) => r.slice(2).forEach((td, c) => {
        out[r[0].text + r[1].text + g.slice(1, H).map((h) => h[c + 2].text).join('')] = td.text; }));
      console.log(JSON.stringify([out, rows.length]));""" % json.dumps(measures)
    out, n = json.loads(subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, timeout=60,
                                       check=True).stdout)
    full = {k: v for k, v in out.items() if v}
    assert len(full) == n * (2 if measures else 1) and len(out) > len(full)
    assert all(v == (k if measures else k + "m") for k, v in full.items())


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_pages_code_is_sound():
    subprocess.run([NODE, "--check", "-"], input=build.charts_js(), text=True, check=True, timeout=60)


def said(text, **more):
    return [{"text": text, **more}]


SALES = "<[d].[%s]>" % ref("sales")["name"]
REGION = "<[d].[%s]>" % ref("region")["name"]


def words_of(pieces):
    return [(p["c"]["name"],) if "c" in p else p["t"] for p in pieces]


def test_a_tooltip_keeps_its_author_s_words():
    p = pane("Bar") | {"tooltip_runs": said("Where:\t") + said(REGION, bold=True) + said("\nSold " + SALES + " there\n\n")}
    s = spec("sales", "region", p)["layers"][0]
    assert words_of(s["tip"]) == ["Where:\t", ("region",), "\nSold ", ("sales",), " there"]
    assert s["tip"][1]["b"]


@pytest.mark.parametrize("text, tip", [
    ("", False),                                                    # emptied by its author
    ("Gone: <[d].[sum:gone:qk]>", ["Gone:"]),                       # a field since taken off the sheet
    ("A<Sheet name=\"Other\" maxwidth=\"300\" filter=\"<All Fields>\">B", ["AB"]),
])
def test_what_a_tooltip_cannot_show(text, tip):
    s = spec("sales", "region", pane("Bar") | {"tooltip_runs": said(text)})
    said_ = s["layers"][0]["tip"]
    assert (words_of(said_) if said_ else said_) == tip
    assert ("Other" in str(s.get("notes"))) == ("Other" in text)


def test_a_value_the_query_lacks_keeps_the_page_s_own_tooltip():
    here = {ref("profit")["name"]}
    assert looks._said(said("<[d].[%s]>" % ref("profit")["name"]), {}, here) is None
    assert looks._said(said("Sales: <SUM(Sales)>"), {}, set()) is None
    counted = {"cnt:orders_1:qk": {"name": "n"}}
    assert looks._said(said("<[d].[__tableau_internal_object_id__].[cnt:orders_1:qk]>"), counted, set()) == [
        {"c": {"name": "n"}}]


@pytest.mark.parametrize("p, labels, only", [
    (pane("Bar"), False, None),
    (pane("Bar", text="sales"), True, None),
    (pane("Bar") | {"labels": {"show": "true"}}, True, None),
    (pane("Bar", text="sales") | {"labels": {"show": "false"}}, False, None),
    (pane("Bar") | {"labels": {"show": "true", "mode": "highlight"}}, False, None),
    (pane("Bar") | {"labels": {"show": "true", "mode": "range", "range-min": "false"}}, True, {"min": False, "max": True}),
    (pane("Bar") | {"labels": {"show": "true", "mode": "line-ends"}}, True, {"first": True, "last": True}),
])
def test_marks_are_labelled_where_tableau_labels_them(p, labels, only):
    s = spec("sales", "region", p)["layers"][0]
    assert (s["labels"], s.get("only")) == (labels, only)


def test_a_label_keeps_its_author_s_words():
    p = pane("Bar", text="sales") | {"label_runs": said(REGION + "\n(" + SALES + ")")}
    assert words_of(spec("sales", "region", p)["layers"][0]["says"]) == [("region",), "\n(", ("sales",), ")"]
    assert "says" not in spec("sales", "region", pane("Bar", text="sales") | {"label_runs": said(SALES, size=9.0)})["layers"][0]


def test_a_headline_keeps_the_sizes_of_its_words():
    p = pane("Automatic", text="sales") | {"label_runs": said("Total\n", size=10.0) + said(SALES, size=20.0)}
    s = drawn(sheet(p), "sales")
    assert s["kind"] == "kpi" and [x["size"] for x in s["says"]] == [10.0, 20.0]


def test_parameters_in_a_tooltip():
    s = {"kind": "bar", "tip": [{"param": "P"}, {"param": "Q", "b": True}, {"token": "Sheet Name"}],
         "says": [{"param": "P"}]}
    filters = {"p1": {"control": {"values": [1], "labels": ["One"]}}}
    build._live(s, filters, {"P": {"blank": "p1"}, "Q": {"text": "saved"}}, {"Sheet Name": "S"}, {})
    assert s["tip"] == [{"w": "p1", "said": [["1", "One"]]}, {"t": "saved", "b": True}, {"t": "S"}] and "says" not in s


def test_the_page_shown_in_a_tooltip():
    page = {"page": {"field": ref("year"), "current": 2024}}
    p = pane("Bar") | {"tooltip_runs": said("Year: <[d].[%s]>, <Page Name>" % ref("year")["name"])}
    ws = sheet(p, rows={"fields": [ref("sales")]}, cols={"fields": [ref("region")]}, **page)
    filters = {"y": {"control": {"values": [2024], "labels": ["2024"]}}}
    s = drawn(ws, "region", "sales")
    build._live(s, filters, {}, {}, {ref("year")["name"]: "y"})
    assert [x.get("w") or x["t"] for x in s["layers"][0]["tip"]] == ["Year: ", "y", ", ", "y"]
    s = drawn(ws, "region", "sales")
    build._live(s, filters, {}, {}, {})
    assert "tip" not in s["layers"][0]
