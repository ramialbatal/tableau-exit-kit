"""Totals and subtotals: worked out from the rows, as Tableau's are, and put
where Tableau puts them. The expected numbers are worked out by hand."""

import json
import shutil
import subprocess

import pytest

from exitkit import build
from test_query import COLUMNS, INSTANCES, categorical, compile_book, measure_names_filter, run

R, C, S = "[ds].[none:region:nk]", "[ds].[none:category:nk]", "[ds].[sum:sales:qk]"
MORE = INSTANCES + """
  <column-instance column='[sales]' derivation='Avg' name='[avg:sales:qk]' pivot='key' type='quantitative'/>
  <column-instance column='[customer_id]' derivation='CountD' name='[ctd:customer_id:qk]' pivot='key' type='quantitative'/>
"""


def book(tmp_path, rows, cols, on="", *, grand="", within="", text=S, instances=MORE, pane=None, **kw):
    """A sheet with totals: grand, the shelves with a grand total."""
    pages = f"<subtotals><column>{within}</column></subtotals>" if within else ""
    pane = pane or f"<mark class='Text'/><encodings><text column='{text}'/>{on}</encodings>"
    import test_query
    real = test_query.loader.load

    def load(path):
        x = path.read_text(encoding="utf-8")
        for side in grand.split():
            x = x.replace(f"<{side}>", f"<{side} total='true'>")
        path.write_text(x, encoding="utf-8")
        return real(path)
    test_query.loader.load, was = load, real
    try:
        return compile_book(tmp_path, rows=rows, cols=cols, pane=pane, pages=pages, instances=instances, **kw)
    finally:
        test_query.loader.load = was


def rows_of(w, level):
    """The rows of one level, without the level."""
    return sorted((r[:-1] for r in run(w["sql"]) if r[-1] == level), key=str)


def test_a_crosstab_s_totals_down_across_and_both(tmp_path):
    """East 27, West 105, no region 57, O'Neil 0; A 114, B 75; all 189. The
    row with no region is a row, and not a total."""
    _, w = book(tmp_path, R, C, grand="rows cols")
    assert w["totals"] == {"name": "total_level", "dims": ["region", "category"]}
    assert rows_of(w, 1) == [(None, "A", 114.0), (None, "B", 75.0)]
    assert rows_of(w, 2) == [("East", None, 27.0), ("O'Neil, \"x\"", None, 0.0), ("West", None, 105.0), (None, None, 57.0)]
    assert rows_of(w, 3) == [(None, None, 189.0)]
    assert (None, "A", 7.0) in rows_of(w, 0) and len(rows_of(w, 0)) == 7


def test_an_average_and_a_distinct_count_are_worked_out_again(tmp_path):
    """The average of the rows, 189 / 8, not of the marks' averages; 3
    customers in all, though A has 3 and B has 2."""
    _, w = book(tmp_path, C, "", grand="rows", text="[ds].[avg:sales:qk]", on="<text column='[ds].[ctd:customer_id:qk]'/>")
    assert rows_of(w, 1) == [(None, 189 / 8, 3)]
    assert rows_of(w, 0) == [("A", 114 / 5, 3), ("B", 25.0, 2)]


def test_a_total_follows_the_sheet_s_filters(tmp_path):
    _, w = book(tmp_path, R, "", grand="rows", filters=categorical("none:region:nk", ["&quot;West&quot;"], exclude=True))
    assert rows_of(w, 1) == [(None, 84.0)]


def test_subtotals_within_each_value(tmp_path):
    _, w = book(tmp_path, f"({R} / {C})", "", within=R)
    assert rows_of(w, 2)[0] == ("East", None, 27.0) and not rows_of(w, 3) and not rows_of(w, 1)
    _, w = book(tmp_path, f"({R} / {C})", "", within=R, grand="rows")
    assert rows_of(w, 3) == [(None, None, 189.0)]
    _, w = book(tmp_path, f"({R} / {C})", "", within=C)      # nothing is under the last name
    assert "totals" not in w and "totals_left_out" not in w and "GROUPING" not in w["sql"]


def test_a_name_on_the_marks_card_splits_a_total(tmp_path):
    """Category on Detail: the grand total is one mark for each category."""
    _, w = book(tmp_path, R, "", grand="rows", on=f"<lod column='{C}'/>")
    assert {r[2]: r[1] for r in rows_of(w, 1)} == {"A": 114.0, "B": 75.0}


@pytest.mark.parametrize("kw, why", [
    ({"text": "[ds].[avg:Calc_cs:qk]"}, "of a level of detail expression"),
    ({"on": f"<color column='{R}'/>"}, "of a field that is also on Color"),
    ({"instances": MORE.replace("name='[sum:sales:qk]'", "visual-totals='Hide' name='[sum:sales:qk]'")},
     "worked out in a way not known here"),
    ({"instances": MORE.replace("name='[sum:sales:qk]' pivot='key' type='quantitative'/>",
      "name='[sum:sales:qk]' pivot='key' type='quantitative'><table-calc ordering-type='Rows' type='CumTotal'"
      " aggregation='Sum'/></column-instance>")}, "of a table calculation"),
])
def test_a_total_not_known_is_left_out_and_said(tmp_path, kw, why):
    """Never a wrong number: the marks stay, and the card says why."""
    inv, w = book(tmp_path, R, "", grand="rows", **kw)
    assert w["status"] == "compiled" and "totals" not in w and w["totals_left_out"] == why
    spec = build.chart_spec(inv["worksheets"][0], w, "src")
    assert any(why in n for n in spec["notes"])


def drawn(spec, data):
    """The page's own arrange() and summed(), on these rows."""
    js = build.charts_js()
    part = js[js.index("  // --- how values are written and ordered"):js.index("  // A date and time with no zone")]
    names = js[js.index("  const idOf = "):js.index("  function axisNumber")]
    names = names[:names.index("\n\n")]
    script = ("const d3 = {sum: (a, f) => a.reduce((s, x) => s + f(x), 0), mean: (a, f) => d3.sum(a, f) / a.length, "
              "min: (a, f) => Math.min(...a.map(f)), max: (a, f) => Math.max(...a.map(f))};\n"
              "const fmt = String, parseDate = (v) => new Date(v);\n" + part + names +
              f"const word = (v) => (isSum(v) ? v.slice(1) : String(v)); const s = {json.dumps(spec)}, data = {json.dumps(data)}, T = s.totals;\n"
              "const own = data.filter((r) => !r[T.name]);\n"
              "console.log(JSON.stringify(arrange(own, s, summed(own, data.filter((r) => r[T.name]), T))));")
    return json.loads(subprocess.run([shutil.which("node"), "-"], input=script, capture_output=True, text=True,
                                     timeout=60, check=True).stdout)


def test_the_page_puts_totals_last_whatever_the_order(tmp_path):
    inv, w = book(tmp_path, f"({R} / {C})", "", within=R, grand="rows", view_extra=(
        f"<sort class='computed' column='{R}' direction='DESC' using='{S}'/>"))
    spec = build.chart_spec(inv["worksheets"][0], w, "src")
    assert spec["totals"]["sides"] == [[["region", "Grand Total"], ["category", "Total"]], []]
    names = [c["alias"] for c in w["columns"]] + ["total_level"]
    data = [dict(zip(names, r)) for r in run(w["sql"])]
    out = [(str(r["region"]).strip("\x02"), str(r["category"]).strip("\x02"), r["sum_of_sales"]) for r in drawn(spec, data)]
    assert out == [("West", "A", 100), ("West", "B", 5), ("West", "Total", 105),
                   ("None", "A", 7), ("None", "B", 50), ("None", "Total", 57),
                   ("East", "A", 7), ("East", "B", 20), ("East", "Total", 27),
                   ("O'Neil, \"x\"", "A", 0), ("O'Neil, \"x\"", "Total", 0),
                   ("Grand Total", "", 189)]


def test_total_using_average_is_of_the_marks(tmp_path):
    """Four regions: 27, 105, 57 and 0. Their average is 47.25."""
    inv, w = book(tmp_path, R, "", grand="rows",
                  instances=MORE.replace("name='[sum:sales:qk]'", "visual-totals='Avg' name='[sum:sales:qk]'"))
    spec = build.chart_spec(inv["worksheets"][0], w, "src")
    data = [dict(zip(["region", "sum_of_sales", "total_level"], r)) for r in run(w["sql"])]
    assert drawn(spec, data)[-1]["sum_of_sales"] == 47.25


def test_a_total_of_measure_names_is_left_out_and_said(tmp_path):
    """Sales and profit added up, as Tableau does it, is not worked out here."""
    _, w = book(tmp_path, R, "[ds].[:Measure Names]", grand="cols", text="[ds].[Multiple Values]",
                filters=measure_names_filter("sum:sales:qk", "avg:sales:qk"))
    assert w["totals_left_out"] == "across Measure Names" and "totals" not in w
    inv, w = book(tmp_path, R, "[ds].[:Measure Names]", grand="rows cols", text="[ds].[Multiple Values]",
                  filters=measure_names_filter("sum:sales:qk", "avg:sales:qk"))
    spec = build.chart_spec(inv["worksheets"][0], w, "src")         # one of two: drawn, and said
    assert spec["totals"] and any("across Measure Names" in n for n in spec["notes"])


def test_subtotals_follow_their_group_with_no_sort_of_the_sheet_s_own(tmp_path):
    inv, w = book(tmp_path, f"({R} / {C})", "", within=R, grand="rows")
    spec = {k: v for k, v in build.chart_spec(inv["worksheets"][0], w, "src").items() if k != "order"}
    names = [c["alias"] for c in w["columns"]] + ["total_level"]
    out = [(r["region"], str(r["category"]).strip("\x02")) for r in drawn(spec, [dict(zip(names, r)) for r in run(w["sql"])])]
    assert out.index(("East", "Total")) == out.index(("East", "B")) + 1 and out[-1][0].endswith("Grand Total")
