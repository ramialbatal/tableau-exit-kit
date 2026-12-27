"""Table calculations inside others, along sorted fields, and over the rows
of several marks (DESIGN.md 7.4), each worked out by hand and run on DuckDB."""

import json
import re

import pytest

from exitkit import catalogue, query, windows
from test_real_forms import book
from test_table_calcs import B, B_INST, SCHEMA, calc, compiled, quick, run

INST = "<column-instance column='[n]' derivation='{}' name='[{}:n:qk]' pivot='key' type='quantitative'/>"
CUM = quick("CumTotal", prefix="cum")
BY_N = "<computed-sort column='[ds].[none:a:nk]' direction='{}' using='[ds].[{}:n:qk]'/>"
# By a: None 5; x 1 + 2; y 3 + 4.


# --- layers ---------------------------------------------------------------------------

def test_one_window_needs_no_other_query():
    cols = [("a", "`a`"), ("r", "SUM(SUM(`n`)) OVER (ORDER BY `a`)")]
    assert windows.layers(cols) == [cols]


def test_a_window_over_a_window_is_a_query_around_a_query():
    cols = [("a", "`a`"), ("r", "RANK() OVER (ORDER BY SUM(SUM(`n`)) OVER (ORDER BY `a`), `b (`) + 1")]
    assert [windows.depth(x) for _, x in cols] == [0, 2]
    assert windows.layers(cols) == [
        [("a", "`a`"), ("__w1", "SUM(SUM(`n`)) OVER (ORDER BY `a`)"), ("__w2", "`b (`")],
        [("a", "`a`"), ("r", "RANK() OVER (ORDER BY `__w1`, `__w2`) + 1")]]


def test_words_in_text_are_not_read_as_sql():
    text = r"IF(`a` = 'SUM(x) OVER (\'', 1, 2)"
    assert windows.depth(text) == 0
    assert windows.replace_totals(text + " + SUM(`n`)", lambda x: "T") == text + " + T"


def test_totals_are_replaced_and_totals_of_them_kept():
    sql = "SAFE_DIVIDE(SUM(SUM(`n`)) OVER (PARTITION BY `a`), COUNT(DISTINCT IF(`a` = ')', 1, 2)))"
    seen = []
    out = windows.replace_totals(sql, lambda x: seen.append(x) or f"`t{len(seen)}`")
    assert out == "SAFE_DIVIDE(SUM(`t1`) OVER (PARTITION BY `a`), `t2`)"
    assert seen == ["SUM(`n`)", "COUNT(DISTINCT IF(`a` = ')', 1, 2))"]


# --- along a sorted field ---------------------------------------------------------------

def running(tmp_path, sort, **kw):
    w = compiled(tmp_path, deps=CUM + kw.pop("deps", ""), cols="[ds].[cum:sum:n:qk]", view_extra=sort, **kw)
    assert w["status"] == "compiled", w["reason"]
    return {r[0]: r[1] for r in run(w["sql"])}


SHELF = ("<shelf-sorts><shelf-sort-v2 dimension-to-sort='[ds].[none:a:nk]' direction='DESC' "
         "measure-to-sort-by='[ds].[sum:n:qk]' shelf='rows'/></shelf-sorts>")
HAND = ("<manual-sort column='[ds].[none:a:nk]' direction='ASC'><dictionary>"
        "<bucket>\"y\"</bucket><bucket>\"x\"</bucket></dictionary></manual-sort>")


@pytest.mark.parametrize("sort, want", [
    ("<natural-sort column='[ds].[none:a:nk]' direction='ASC'/>", {None: 5, "x": 8, "y": 15}),
    ("<natural-sort column='[ds].[none:a:nk]' direction='DESC'/>", {"y": 7, "x": 10, None: 15}),
    ("<alphabetic-sort column='[ds].[none:a:nk]' direction='DESC'/>", {"y": 7, "x": 10, None: 15}),
    (SHELF, {"y": 7, None: 12, "x": 15}),
    (BY_N.format("ASC", "sum"), {"x": 3, None: 8, "y": 15}),
    (HAND, {"y": 7, "x": 10, None: 15}),        # a value not in the author's list is last
])
def test_a_running_total_follows_the_sheets_order(tmp_path, sort, want):
    assert running(tmp_path, sort) == want


def test_a_fields_default_order_counts_unless_the_sheet_sorts_it(tmp_path):
    default = "<default-sorts>" + HAND.replace("[ds].", "") + "</default-sorts>"
    assert running(tmp_path, "", ds_extra=default)["y"] == 7
    own = "<natural-sort column='[ds].[none:a:nk]' direction='ASC'/>"
    assert running(tmp_path, own, ds_extra=default)["y"] == 15


def test_a_running_total_by_a_number_that_is_not_shown(tmp_path):
    # Average of n: None 5, y 3.5, x 1.5.
    w = compiled(tmp_path, deps=CUM + INST.format("Avg", "avg"), cols="[ds].[cum:sum:n:qk]",
                 view_extra=BY_N.format("DESC", "avg"))
    assert [c["alias"] for c in w["columns"]] == ["a", "running_total_of_sum_of_n"] or len(w["columns"]) == 2
    assert w["sorters"] == [{"alias": "sort", "sorts": "a", "type": "real"}]
    assert {r[0]: r[1:] for r in run(w["sql"])} == {None: (5, 5.0), "y": (12, 3.5), "x": (15, 1.5)}


def test_with_two_fields_the_sort_is_over_all_of_a_values_marks(tmp_path):
    # a by its average, over both its values of b; the total runs down a, then b.
    w = compiled(tmp_path, deps=CUM + INST.format("Avg", "avg"), rows="([ds].[none:a:nk] / [ds].[none:b:nk])",
                 cols="[ds].[cum:sum:n:qk]", view_extra=BY_N.format("DESC", "avg"))
    got = {r[:2]: r[2] for r in run(w["sql"])}
    assert got == {(None, "p"): 5, ("y", "p"): 8, ("y", "q"): 12, ("x", "p"): 13, ("x", "q"): 15}


def test_a_table_calculation_cannot_be_the_order_it_moves_along(tmp_path):
    w = compiled(tmp_path, deps=CUM, cols="[ds].[cum:sum:n:qk]", view_extra=BY_N.format("DESC", "sum").replace(
        "sum:n:qk", "cum:sum:n:qk"))
    assert w["status"] == "not_compiled" and w["reason"]["code"] == "TEK-F020"


# --- one inside another -------------------------------------------------------------------

def test_a_running_total_of_a_rank(tmp_path):
    # Ranks: y 1, None 2, x 3. Down a: None, x, y.
    col, inst = calc("r", "RUNNING_SUM(RANK(SUM([n])))", "Columns")
    w = compiled(tmp_path, columns=col, deps=inst, cols="[ds].[usr:r:qk]")
    assert dict(run(w["sql"])) == {None: 2, "x": 5, "y": 6}


PARETO = ("<column-instance column='[n]' derivation='Sum' name='[pcto:cum:sum:n:qk]' pivot='key' type='quantitative'>"
          "<table-calc aggregation='Sum' ordering-type='Columns' type='CumTotal'/>"
          "<table-calc ordering-type='Columns' type='PctTotal'/></column-instance>")


def test_a_pareto_line_ends_at_the_whole(tmp_path):
    w = compiled(tmp_path, deps=PARETO, cols="[ds].[pcto:cum:sum:n:qk]", view_extra=SHELF)
    assert w["status"] == "compiled", w["reason"]
    got = {r[0]: r[1] for r in run(w["sql"])}
    assert got == {"y": pytest.approx(7 / 15), None: pytest.approx(12 / 15), "x": 1.0}


def test_each_calculation_moves_along_its_own_fields(tmp_path):
    # inner: the running total along b, within a. outer: its largest along a, within b.
    inner, _ = calc("inner", "RUNNING_SUM(SUM([n]))")
    outer, _ = calc("outer", "WINDOW_MAX([inner])")
    inst = ("<column-instance column='[outer]' derivation='User' name='[usr:outer:qk]' pivot='key' type='quantitative'>"
            "<table-calc ordering-field='[ds].[a]' ordering-type='Field'/>"
            "<table-calc field='[ds].[inner]' ordering-field='[ds].[b]' ordering-type='Field'/></column-instance>")
    w = compiled(tmp_path, columns=inner + outer, deps=inst, rows="([ds].[none:a:nk] / [ds].[none:b:nk])",
                 cols="[ds].[usr:outer:qk]")
    assert w["status"] == "compiled", w["reason"]
    # inner: x 1, 3; y 3, 7; None 5. The largest at p is 5, at q 7.
    assert {r[:2]: r[2] for r in run(w["sql"])} == {
        ("x", "p"): 5, ("y", "p"): 5, (None, "p"): 5, ("x", "q"): 7, ("y", "q"): 7}


# --- over the rows of several marks ----------------------------------------------------------

def test_percent_of_total_of_a_distinct_count(tmp_path):
    pct = ("<column-instance column='[b]' derivation='CountD' name='[pcto:ctd:b:qk]' pivot='key' type='quantitative'>"
           "<table-calc ordering-type='Columns' type='PctTotal'/></column-instance>")
    w = compiled(tmp_path, deps=pct, cols="[ds].[pcto:ctd:b:qk]")
    # Two values of b in all, not the 5 that the marks add up to.
    assert dict(run(w["sql"])) == {"x": 1.0, "y": 1.0, None: 0.5}


def test_the_total_of_a_distinct_count_within_each_value(tmp_path):
    col, inst = calc("t", "TOTAL(COUNTD([a]))", "Columns")
    w = compiled(tmp_path, columns=col, deps=inst, cols="([ds].[none:b:nk] / [ds].[usr:t:qk])")
    assert {r[:2]: r[2] for r in run(w["sql"])} == {
        ("x", "p"): 2, ("y", "p"): 2, (None, "p"): 2, ("x", "q"): 2, ("y", "q"): 2}


def test_a_total_over_the_rows_is_refused_with_a_filter_on_a_total(tmp_path):
    col, inst = calc("t", "TOTAL(COUNTD([b]))", "Columns")
    flt = ("<filter class='quantitative' column='[ds].[sum:n:qk]' included-values='in-range'>"
           "<min>4</min><max>9</max></filter>")
    w = compiled(tmp_path, columns=col, deps=inst, cols="[ds].[usr:t:qk]", view_extra=flt)
    assert w["status"] == "not_compiled" and "filter on a total" in w["reason"]["detail"]


# --- medians, spreads and ranks -----------------------------------------------------------------

def test_a_median_and_a_percentile(tmp_path):
    med = INST.format("Median", "med")
    w = compiled(tmp_path, deps=med, rows="", cols="[ds].[med:n:qk]")
    assert w["columns"][0]["label"] == "Median n" and w["columns"][0]["type"] == "real"
    col, inst = calc("p", "PERCENTILE([n], 0.9)")
    p = compiled(tmp_path, columns=col, deps=inst, cols="[ds].[usr:p:qk]")
    # DuckDB counts a list from 1 and has no SAFE_OFFSET.
    def lists(sql):
        sql = re.sub(r"ARRAY_AGG\(`n` IGNORE NULLS ORDER BY `n`\)", "list(`n` ORDER BY `n`)", sql)
        return re.sub(r"\[SAFE_OFFSET\(", "[1+(", sql).replace("INT64", "BIGINT").replace("(0.9 ", "(0.9::DOUBLE ")
    assert run(lists(w["sql"])) == [(3.0,)]
    # x: 1 and 2, nine tenths of the way.
    assert dict(run(lists(p["sql"]))) == {None: 5.0, "x": pytest.approx(1.9), "y": pytest.approx(3.9)}


def test_a_unique_rank_and_a_spread(tmp_path):
    w = compiled(tmp_path, deps=quick("Rank", extra="rank-options='Unique,Descending'", prefix="rank"),
                 cols="[ds].[rank:sum:n:qk]")
    assert "ROW_NUMBER()" in w["sql"] and dict(run(w["sql"])) == {"y": 1, None: 2, "x": 3}
    col, inst = calc("s", "WINDOW_STDEVP(SUM([n]))", "Columns")
    w = compiled(tmp_path, columns=col, deps=inst, cols="[ds].[usr:s:qk]")
    # 5, 3 and 7: a mean of 5, and a variance of 8 / 3.
    assert list(dict(run(w["sql"])).values()) == [pytest.approx((8 / 3) ** 0.5)] * 3


def test_every_part_of_a_query_reads_names_the_one_before_gives(tmp_path):
    """No name of a layer is lost: each query runs, and gives each column once."""
    col, inst = calc("z", "RANK(RUNNING_SUM(SUM([n]) / TOTAL(COUNTD([b]))))", "Columns")
    inv, _ = book(tmp_path, columns=B + col, deps=B_INST + inst + INST.format("Avg", "avg"),
                  cols="[ds].[usr:z:qk]", view_extra=BY_N.format("ASC", "avg"))
    w = query.build_queries(inv, catalogue.build_catalogue(inv, SCHEMA))["worksheets"][0]
    # Shares of the 2 values: x 1.5, y 3.5, None 2.5; running 1.5, 5, 7.5.
    assert {r[0]: r[1] for r in run(w["sql"])} == {"x": 3, "y": 2, None: 1}
    assert json.dumps(w).count("\\u0000") == 0
