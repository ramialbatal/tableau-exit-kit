"""Table calculations (DESIGN.md 7.4): windows over the view's marks.

The numbers are checked against Tableau's own in tests/test_truth.py (the
session of 15 December 2026). These pin down the SQL: which dimensions a
calculation moves along, which it restarts at, and what is refused.
"""

import pytest

from exitkit import catalogue, query, rules
from test_real_forms import book

duckdb = pytest.importorskip("duckdb")

SCHEMA = {"schema_version": 1, "datasources": {"ds": {"tables": {"t": {"columns": {
    "a": "STRING", "b": "STRING", "n": "INT64"}}}}}}
B = "<column name='[b]' datatype='string' role='dimension' type='nominal'/>"
B_INST = "<column-instance column='[b]' derivation='None' name='[none:b:nk]' pivot='key' type='nominal'/>"
ROWS = [("x", "p", 1), ("x", "q", 2), ("y", "p", 3), ("y", "q", 4), (None, "p", 5)]


def compiled(tmp_path, **kw):
    kw["columns"] = B + kw.get("columns", "")
    kw["deps"] = B_INST + kw.get("deps", "")
    inv, _ = book(tmp_path, **kw)
    cat = catalogue.build_catalogue(inv, SCHEMA)
    return query.build_queries(inv, cat)["worksheets"][0]


def run(sql):
    con = duckdb.connect()
    con.execute("CREATE SCHEMA s; CREATE TABLE s.t (a VARCHAR, b VARCHAR, n INTEGER)")
    con.executemany("INSERT INTO s.t VALUES (?, ?, ?)", ROWS)
    sql = sql.replace("`p.s.t`", "s.t").replace("`", '"').replace("SAFE_DIVIDE", "_div")
    con.execute("CREATE MACRO _div(a, b) AS CASE WHEN b = 0 THEN NULL ELSE a / b END")
    return con.execute(sql).fetchall()


def calc(name, formula, setting=""):
    tc = f"<table-calc ordering-type='{setting}'/>" if setting else ""
    return (f"<column caption='{name}' name='[{name}]' datatype='real' role='measure' type='quantitative'>"
            f"<calculation class='tableau' formula='{formula}'>{tc}</calculation></column>",
            f"<column-instance column='[{name}]' derivation='User' name='[usr:{name}:qk]' "
            f"pivot='key' type='quantitative'/>")


def quick(kind, setting="Columns", extra="", prefix="pcto"):
    return (f"<column-instance column='[n]' derivation='Sum' name='[{prefix}:sum:n:qk]' pivot='key' "
            f"type='quantitative'><table-calc ordering-type='{setting}' type='{kind}' {extra}/></column-instance>")


def test_percent_of_total_down_the_table(tmp_path):
    w = compiled(tmp_path, deps=quick("PctTotal"), cols="[ds].[pcto:sum:n:qk]")
    assert w["status"] == "compiled"
    assert "SUM(SUM(`n`)) OVER ()" in w["sql"]
    assert sorted(run(w["sql"]), key=str) == sorted(
        [("x", 3 / 15), ("y", 7 / 15), (None, 5 / 15)], key=str)


def test_percent_of_total_across_restarts_at_each_row(tmp_path):
    w = compiled(tmp_path, deps=quick("PctTotal", "Rows"), cols="[ds].[pcto:sum:n:qk]")
    assert "PARTITION BY `a`" in w["sql"]
    assert all(v == 1 for _, v in run(w["sql"]))


def test_down_moves_along_the_rows_and_restarts_at_each_column(tmp_path):
    # a on rows, b on columns: down the table restarts at each b.
    w = compiled(tmp_path, deps=quick("CumTotal", "Columns", "aggregation='Sum'", "cum"),
                 rows="[ds].[none:a:nk]", cols="([ds].[none:b:nk] / [ds].[cum:sum:n:qk])")
    assert "PARTITION BY `b` ORDER BY `a` ASC NULLS FIRST" in w["sql"]
    got = {(a, b): v for a, b, v in run(w["sql"])}
    assert got[(None, "p")] == 5 and got[("x", "p")] == 6 and got[("y", "p")] == 9
    assert got[("x", "q")] == 2 and got[("y", "q")] == 6


def test_a_field_setting_moves_along_that_field(tmp_path):
    setting = ("<column-instance column='[n]' derivation='Sum' name='[cum:sum:n:qk]' pivot='key' "
               "type='quantitative'><table-calc aggregation='Sum' ordering-field='[ds].[b]' "
               "ordering-type='Field' type='CumTotal'/></column-instance>")
    w = compiled(tmp_path, deps=setting, rows="([ds].[none:a:nk] / [ds].[none:b:nk])",
                 cols="[ds].[cum:sum:n:qk]")
    assert "PARTITION BY `a` ORDER BY `b` ASC NULLS FIRST" in w["sql"]


def test_rank_and_difference(tmp_path):
    w = compiled(tmp_path, deps=quick("Rank", extra="rank-options='Competition,Descending'", prefix="rank"),
                 cols="[ds].[rank:sum:n:qk]")
    assert sorted(run(w["sql"]), key=str) == sorted([("x", 3), ("y", 1), (None, 2)], key=str)
    diff = ("<column-instance column='[n]' derivation='Sum' name='[diff:sum:n:qk]' pivot='key' "
            "type='quantitative'><table-calc diff-options='Relative' ordering-type='Columns' "
            "type='Difference'><address><value>-1</value></address></table-calc></column-instance>")
    w = compiled(tmp_path, deps=diff, cols="[ds].[diff:sum:n:qk]")
    assert dict(run(w["sql"])) == {None: None, "x": -2, "y": 4}


def test_calculations_in_formulas(tmp_path):
    col, inst = calc("r", "RUNNING_SUM(SUM([n])) / TOTAL(SUM([n]))", "Columns")
    w = compiled(tmp_path, columns=col, deps=inst, cols="[ds].[usr:r:qk]")
    assert dict(run(w["sql"])) == {None: 5 / 15, "x": 8 / 15, "y": 1.0}
    col, inst = calc("i", "INDEX() + SIZE() * 10 + LOOKUP(SUM([n]), -1) * 100", "Columns")
    w = compiled(tmp_path, columns=col, deps=inst, cols="[ds].[usr:i:qk]")
    assert dict(run(w["sql"])) == {None: None, "x": 532, "y": 333}


def test_no_setting_is_table_across(tmp_path):
    col, inst = calc("r", "RUNNING_SUM(SUM([n]))")
    w = compiled(tmp_path, columns=col, deps=inst, cols="[ds].[usr:r:qk]")
    # Nothing on columns to move along: each row is its own partition.
    assert "PARTITION BY `a` ORDER BY NULL" in w["sql"]
    assert dict(run(w["sql"])) == {None: 5, "x": 3, "y": 7}


@pytest.mark.parametrize("kw, why", [
    ({"deps": quick("PctTotal", "CellInPane")}, "computed using CellInPane"),
    ({"deps": quick("WindowTotal")}, "of kind WindowTotal"),
    ({"deps": quick("PctTotal", extra="", prefix="pcto").replace("derivation='Sum'", "derivation='Avg'")
              .replace("sum:n", "avg:n")}, "percent of total of Avg"),
])
def test_what_is_refused(tmp_path, kw, why):
    name = "pcto:avg:n:qk" if "Avg" in why else "pcto:sum:n:qk"
    w = compiled(tmp_path, cols=f"[ds].[{name}]", **kw)
    assert w["status"] == "not_compiled" and w["reason"]["code"] == "TEK-F020"
    assert why in w["reason"]["detail"]


def test_a_filter_on_a_table_calculation_is_refused(tmp_path):
    col, inst = calc("r", "RANK(SUM([n]))", "Columns")
    flt = ("<filter class='quantitative' column='[ds].[usr:r:qk]' included-values='in-range'>"
           "<min>1</min><max>2</max></filter>")
    w = compiled(tmp_path, columns=col, deps=inst, cols="[ds].[usr:r:qk]", view_extra=flt)
    assert w["status"] == "not_compiled" and w["reason"]["code"] in ("TEK-F020", "TEK-T103")


def test_a_running_total_along_a_sorted_field_is_refused(tmp_path):
    sort = "<computed-sort column='[ds].[none:a:nk]' direction='DESC' using='[ds].[sum:n:qk]'/>"
    w = compiled(tmp_path, deps=quick("CumTotal", prefix="cum"), cols="[ds].[cum:sum:n:qk]",
                 table_extra="", view_extra=sort)
    assert w["status"] == "not_compiled" and "sorted" in w["reason"]["detail"]


def test_translations():
    from test_translate import tr, fails
    out, _ = tr("RANK(SUM([n]), 'asc')")
    assert out.text == (f"IF(SUM(`n`) IS NULL, NULL, RANK() OVER ({rules.TC_PART} ORDER BY SUM(`n`) "
                        "ASC NULLS LAST))") and out.agg
    out, _ = tr("TOTAL(AVG([x]))")
    assert out.text == (f"SAFE_DIVIDE(SUM(SUM(`x`)) OVER ({rules.TC_PART}), "
                        f"SUM(COUNT(`x`)) OVER ({rules.TC_PART}))")
    out, _ = tr("WINDOW_AVG(SUM([n]), -2, 0)")
    assert "ROWS BETWEEN 2 PRECEDING AND CURRENT ROW" in out.text
    assert fails("RUNNING_SUM([n])") == "TEK-T005"                 # of a row value
    assert fails("RUNNING_SUM(RANK(SUM([n])))") == "TEK-T005"      # of a table calculation
    assert fails("TOTAL(COUNTD([s]))") == "TEK-T001"
    assert fails("{ FIXED [s] : RANK(SUM([n])) }") == "TEK-T005"
    assert fails("LOOKUP(SUM([n]), [n2])") == "TEK-T002"


def test_a_window_along_a_computed_field_names_it_as_bigquery_accepts(tmp_path):
    """BigQuery refuses an expression of a column in a window's ORDER BY or
    PARTITION BY, even one the query groups by ("references column ...
    which is neither grouped nor aggregated"): ANY_VALUE of it is the
    group's own value. Found running a Superstore workbook's running total
    along YEAR(Order Date) on BigQuery, 16 December 2026."""
    ua = ("<column caption='ua' name='[ua]' datatype='string' role='dimension' type='nominal'>"
          "<calculation class='tableau' formula='UPPER([a])'/></column>")
    ua_inst = "<column-instance column='[ua]' derivation='None' name='[none:ua:nk]' pivot='key' type='nominal'/>"
    w = compiled(tmp_path, columns=ua, deps=ua_inst + quick("CumTotal", prefix="cum"),
                 rows="[ds].[none:ua:nk]", cols="[ds].[cum:sum:n:qk]")
    assert w["status"] == "compiled", w.get("reason")
    assert "ORDER BY ANY_VALUE(UPPER(`a`)) ASC NULLS FIRST" in w["sql"]
    assert sorted(run(w["sql"]), key=str) == sorted([(None, 5), ("X", 8), ("Y", 15)], key=str)
