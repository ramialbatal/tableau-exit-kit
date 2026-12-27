"""How values look and the order they come in (looks.py, and written and
arrange in charts.js run in Node): number formats, renamed values, sorts."""

import json
import re
import shutil
import subprocess

import pytest

from exitkit import build, looks, parity
from test_real_forms import book
from test_verify_and_report import export
from test_table_calcs import compiled

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="Node is not installed")


def in_node(body):
    """Run code beside the page's own functions for values and order."""
    js = build.charts_js()
    start = js.index("  // --- how values are written and ordered")
    code = js[start:js.index("  // A date and time with no zone", start)]
    code += re.search(r"  const idOf = .*?\n(?=\n)", js, re.S).group(0)
    script = ("const big = (v) => `${v / 1e6}M`; const fmt = (v) => String(v);\n"
              "const word = (v, c) => (c.names && renamed(v, c)) || String(v);\n" + code
              + f"console.log(JSON.stringify((() => {{ {body} }})()));")
    out = subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, timeout=60, check=True)
    return json.loads(out.stdout)


WRITTEN = [
    ("p0.0%", 0.285, "28.5%"), ("p0%", 0.285, "29%"), ("p0.0%", -0.05, "-5.0%"), ("*0%", 1, "100%"),
    ('c"$"#,##0;("$"#,##0)', 1234567.5, "$1,234,568"), ('c"$"#,##0;("$"#,##0)', -1234.4, "($1,234)"),
    ('c"$"#,##0;("$"#,##0)', -0.2, "$0"),                   # never "($0)"
    ('c"$"#,##0,.0K;("$"#,##0,.0K)', 12345, "$12.3K"), ('c"$"#,##0,,.00M;("$"#,##0,,.00M)', 1234567, "$1.23M"),
    ('c"$"#,##0,,,.00B', 1234567890, "$1.23B"), ("*00000", 2134, "02134"), ("n#,##0.00;-#,##0.00", 1.005, "1.01"),
    ("n0;-0", 12345, "12345"), ("*#,###.#", 1234, "1,234"), ("*#,###.#", 0.25, "0.3"),
    ('n#,##0" €";-#,##0" €"', -1500, "-1,500 €"), ('c"₹ "#,##0,,.00M;"₹ "-#,##0,,.00M', -2500000, "₹ -2.50M"),
    ("*▲0.0%;▼0.0%", -0.123, "▼12.3%"), ("*▲ 0.0%; ▼ -0.0%;", 0, "▲ 0.0%"), ("*+#%;-#%", 0.5, "+50%"),
    ('n0;-0;"-"', 0, "-"), ("C1033%", 1234.5, "$1,234.50"), ("n#,##0", 1e21, "1e+21"), ("p0.00%", 1e-9, "0.00%"),
]


@needs_node
def test_numbers_are_written_as_tableau_writes_them():
    cases = [[looks.number_format(f), v] for f, v, _ in WRITTEN]
    got = in_node(f"return {json.dumps(cases)}.map(([f, v]) => written(f, v));")
    assert got == [w for _, _, w in WRITTEN]


@pytest.mark.parametrize("text", [
    None, "", "*", "N", "*YYYY", "iLLL", "*dd-mm", '*"Q"Q - YY', "C16393%", "*000-0000", "*[Red]0", "*0.0E+00",
    "*# ?/?", '*"unclosed 0', "S"])
def test_a_format_that_is_not_certain_is_left_alone(text):
    assert looks.number_format(text) is None


def arranged(order, rows, columns):
    s = {"order": order, "columns": columns}
    return in_node(f"const s = {json.dumps(s)}; const r = arrange({json.dumps(rows)}, s);"
                   "return [r, Object.fromEntries(Object.entries(s.rank).map(([k, m]) => [k, [...m.keys()]]))];")


A, B = ({"name": n, "type": "text"} for n in "ab")
ROWS = [{"a": a, "b": b, "n": n} for a, b, n in
        [(None, "p", 1), ("x", "p", 5), ("x", "q", 6), ("y", "p", 9), ("y", "q", 1), ("z", "p", None)]]


@needs_node
def test_rows_are_ordered_as_the_sheet_is():
    def pairs(order):
        return ["".join((r["a"] or "-") + r["b"]) for r in arranged(order, ROWS, [A, B])[0]]
    total = {"name": "a", "by": "n", "agg": "sum", "within": [], "desc": True}
    # x has 11, y 10, Null 1; no number is last.
    assert pairs([total, {"name": "b"}]) == ["xp", "xq", "yp", "yq", "-p", "zp"]
    assert pairs([total | {"agg": "max"}, {"name": "b"}])[:2] == ["yp", "yq"]
    # Within each value of the outer field, on its own.
    nested = {"name": "b", "by": "n", "agg": "sum", "within": ["a"], "desc": True}
    assert pairs([{"name": "a"}, nested]) == ["-p", "xq", "xp", "yp", "yq", "zp"]
    assert pairs([{"name": "a"}, nested | {"within": []}]) == ["-p", "xp", "xq", "yp", "yq", "zp"]
    # By hand: a value the author never placed comes last.
    assert pairs([{"name": "a", "list": ["y", "\0", "x"]}, {"name": "b", "desc": True}]) == \
        ["yq", "yp", "-p", "xq", "xp", "zp"]
    assert arranged([total, {"name": "b"}], ROWS, [A, B])[1] == {"a": ["x", "y", "\0", "z"]}
    named = A | {"names": [["x", "Zed"]]}
    assert [r["a"] for r in arranged([{"name": "a", "shown": True}, {"name": "b"}], ROWS, [named, B])[0]] == \
        [None, "y", "y", "z", "x", "x"]


# --- what is read from a workbook ---

def sheet(tmp_path, **kw):
    """The chart spec of a one-sheet workbook."""
    w = compiled(tmp_path, **kw)
    assert w["status"] == "compiled", w["reason"]
    inv, _ = book(tmp_path, **{k: v for k, v in kw.items() if k not in ("columns", "deps")},
                  columns="<column name='[b]' datatype='string' role='dimension' type='nominal'/>"
                          + kw.get("columns", ""),
                  deps="<column-instance column='[b]' derivation='None' name='[none:b:nk]' pivot='key' "
                       "type='nominal'/>" + kw.get("deps", ""))
    return build.chart_spec(inv["worksheets"][0], w, "src", frozenset(), inv["datasources"]), inv, w


def computed(by, down="DESC"):
    return f"<computed-sort column='[ds].[none:a:nk]' direction='{down}' using='[ds].[{by}]'/>"


def test_a_sort_by_the_sheets_own_measure(tmp_path):
    s, _, _ = sheet(tmp_path, view_extra=computed("sum:n:qk"))
    assert s["order"] == [{"name": "a", "by": "sum_of_n", "agg": "sum", "within": [], "desc": True}]
    assert "notes" not in s


def test_a_sort_by_a_number_that_is_not_shown(tmp_path):
    avg = "<column-instance column='[n]' derivation='Avg' name='[avg:n:qk]' pivot='key' type='quantitative'/>"
    s, _, _ = sheet(tmp_path, deps=avg, view_extra=computed("avg:n:qk"))
    assert s["order"] == [{"name": "a", "by": "sort", "agg": "max", "within": [], "desc": True}]
    assert "notes" not in s and [c["name"] for c in s["columns"]] == ["a", "sum_of_n"]
    # An average does not add up over a second field: it is worked out for each value of a.
    s, _, _ = sheet(tmp_path, deps=avg, rows="([ds].[none:a:nk] / [ds].[none:b:nk])", cols="[ds].[avg:n:qk]",
                    view_extra=computed("avg:n:qk"))
    assert s["order"][0] == {"name": "a", "by": "sort", "agg": "max", "within": [], "desc": True}


def test_a_sort_the_page_cannot_do_is_told(tmp_path):
    s, _, _ = sheet(tmp_path, view_extra=computed("none:b:nk"))
    assert "order" not in s and s["notes"] == ["a is in its own order here. Tableau sorts it by b."]


def test_a_sort_from_the_axis_is_within_the_outer_field(tmp_path):
    s, _, _ = sheet(tmp_path, rows="([ds].[none:a:nk] / [ds].[none:b:nk])",
                    view_extra="<shelf-sorts><shelf-sort-v2 dimension-to-sort='[ds].[none:b:nk]' direction='DESC' "
                               "is-on-innermost-dimension='true' measure-to-sort-by='[ds].[sum:n:qk]' shelf='rows'/>"
                               "</shelf-sorts>")
    assert s["order"] == [{"name": "a"}, {"name": "b", "by": "sum_of_n", "agg": "sum", "within": ["a"], "desc": True}]


HAND = "<manual-sort column='{}' direction='ASC'><dictionary><bucket>\"y\"</bucket><bucket>%null%</bucket><bucket>%all%</bucket>" \
       "</dictionary></manual-sort>"


def test_an_order_set_by_hand_on_the_sheet_or_the_field(tmp_path):
    want = [{"name": "a", "list": ["y", "\0"]}]
    assert sheet(tmp_path, view_extra=HAND.format("[ds].[none:a:nk]"))[0]["order"] == want
    default = "<default-sorts>" + HAND.format("[none:a:nk]") + "</default-sorts>"
    assert sheet(tmp_path, ds_extra=default)[0]["order"] == want
    up = "<natural-sort column='[ds].[none:a:nk]' direction='ASC'/>"
    assert "order" not in sheet(tmp_path, ds_extra=default, view_extra=up)[0]


def style(element, value, field="[ds].[sum:n:qk]"):
    return (f"<style><style-rule element='{element}'><format attr='text-format' field='{field}' "
            f"value='{value}'/></style-rule></style>")




def test_the_sheets_format_comes_before_the_fields(tmp_path):
    def of(s):
        return next(a["col"] for b in s["ys"] + s["xs"] for a in b if not a["col"]["dim"])

    s, _, _ = sheet(tmp_path, table_extra=style("cell", "n0;-0"))
    assert of(s)["fmt"] == looks.number_format("n0;-0")
    s, _, _ = sheet(tmp_path, table_extra=style("label", "p0%"))
    assert of(s)["axis"] == looks.number_format("p0%") and "fmt" not in of(s)
    ws = {"datasources": ["ds"], "instances": [{"name": "avg:r:qk", "column": "r"}, {"name": "cnt:r:qk", "column": "r"}],
          "rows": {"fields": []}, "cols": {"fields": []}, "panes": [], "formats": []}
    ds = [{"name": "ds", "columns": [{"name": "r", "default_format": "p0.0%", "aliases": []}]}]
    cols = [{"field": f, "type": "real", "role": "measure", "label": f} for f in ("avg:r:qk", "cnt:r:qk", "pcto:sum:x:qk")]
    avg, count, share = looks.dress(ws, cols, ds)
    assert avg["fmt"] == looks.number_format("p0.0%")
    assert "fmt" not in count                                       # a number of rows is no percentage
    assert share["fmt"] == looks.number_format("p0.00%")



def test_renamed_values():
    ws = {"datasources": ["ds"], "instances": [{"name": "none:seg:nk", "column": "seg"}]}
    ds = [{"name": "ds", "columns": [{"name": "seg", "aliases": [
        {"key": '"x"', "value": "Ex"}, {"key": "%null%", "value": "None yet"}, {"key": "3.", "value": "?"}]}]}]
    assert looks.names_of(ws, {"field": "none:seg:nk", "type": "string"}, ds) == [["x", "Ex"], ["\0", "None yet"]]
    assert looks.names_of(ws, {"field": "none:seg:nk", "type": "real"}, ds) == [["\0", "None yet"], ["3", "?"]]
    assert looks.names_of(ws, {"field": "cnt:seg:nk", "type": "integer"}, ds) is None
    assert looks.filter_names(ws, "none:seg:nk", ds)[0] == ["x", "Ex"]
    # A true-or-false field's values, as the query reads them, by Tableau's words for them.
    yes = [{"name": "ds", "columns": [{"name": "seg", "datatype": "boolean", "aliases": [{"key": "true", "value": "Yes"}]}]}]
    assert looks.filter_names(ws, "none:seg:nk", yes) == [["true", "Yes"], ["false", "False"]]
    yes[0]["columns"][0] |= {"set": True, "aliases": []}
    assert looks.filter_names(ws, "none:seg:nk", yes) == [["true", "In"], ["false", "Out"]]


def test_tableaus_own_numbers_match_under_the_names_it_shows():
    cols = [{"name": "seg", "label": "Seg", "role": "dimension", "type": "string",
             "renamed": {"names": [["x", "Ex"]], "label": None}},
            {"name": "sum_of_n", "label": "Sum of N", "role": "measure", "type": "integer",
             "renamed": {"names": [], "label": "Headcount"}}]
    ours = {"jobComplete": True, "schema": {"fields": [{"name": "seg"}, {"name": "sum_of_n"}]}, "totalRows": "2",
            "rows": [{"f": [{"v": "x"}, {"v": "3"}]}, {"f": [{"v": "y"}, {"v": "4"}]}]}
    assert parity.check(cols, ours, export("Seg,Headcount\nEx,3\ny,4\n"))["outcome"] == parity.VERIFIED
    assert parity.check(cols, ours, export("Seg,Headcount\nEx,3\ny,5\n"))["outcome"] == parity.FAILED


def test_the_order_and_names_of_measure_names():
    on = {"datasource": "ds", "name": ":Measure Names"}
    ws = {"datasources": ["ds"], "instances": [], "rows": {"fields": []}, "cols": {"fields": [on]}, "panes": [],
          "sorts": [{"kind": "manual-sort", "settings": {"column": "[ds].[:Measure Names]", "direction": "ASC"},
                     "order": ['"[ds].[sum:b:qk]"', '"[ds].[sum:a:qk]"']}]}
    ds = [{"name": "ds", "columns": [{"name": ":Measure Names", "aliases": [
        {"key": '"[ds].[sum:b:qk]"', "value": "Bees"}]}]}]
    cols = [{"field": f, "type": "real", "role": "measure", "label": f} for f in ("sum:a:qk", "sum:b:qk")]
    assert [c["label"] for c in looks.dress(ws, cols, ds)] == ["Bees", "sum:a:qk"]
    ws["cols"] = {"fields": []}
    assert [c["label"] for c in looks.dress(ws, cols, ds)] == ["sum:a:qk", "sum:b:qk"]
