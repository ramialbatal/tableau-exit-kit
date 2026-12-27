"""Stage 5 (the code checks and the judge) and stage 6 (the dashboard's documents)."""

import json

import pytest

from exitkit import build, catalogue, checks, loader, parse, query, sqlcheck

from conftest import ROOT

ALLOWED = {("p", "d"), ("publicdata", "samples")}


# --- stage 5: one read-only SELECT on allowed datasets ---------------------------

@pytest.mark.parametrize("sql", [
    "SELECT a FROM `p.d.t`",
    "SELECT a FROM `p`.d.t",
    "WITH c AS (SELECT 1 AS x) SELECT * FROM c",
    "SELECT * FROM `p.d.t` AS t, UNNEST(t.arr) AS x",
    "SELECT EXTRACT(YEAR FROM d) FROM `p.d.t`",
    # The part can have brackets of its own: Tableau's week numbers.
    "SELECT EXTRACT(WEEK(SUNDAY) FROM `d`) FROM `p.d.t`",
    "SELECT (EXTRACT(WEEK(MONDAY) FROM `d`) + IF(EXTRACT(WEEK(MONDAY) FROM DATE_TRUNC(`d`, YEAR)) = 1, 0, 1)) FROM `p.d.t`",
    "SELECT * FROM `p.d.t` a LEFT JOIN b ON a.x IS NOT DISTINCT FROM b.y".replace("JOIN b", "JOIN `p.d.u` b"),
    "SELECT 'DELETE FROM x' AS s FROM `p.d.t` -- DROP TABLE x",
    "SELECT AVG(mean_temp) FROM `publicdata.samples.gsod`;",
    # A table function of an allowed dataset, as custom SQL calls one.
    "SELECT * FROM `p.d.metrics`(DATE '2025-01-01', SPLIT('a,b', ','), 30)",
    "SELECT * FROM `p`.d.metrics('x') AS m, `p.d.t`",
])
def test_accepted(sql):
    sqlcheck.check(sql, ALLOWED)


@pytest.mark.parametrize("sql,code", [
    ("SELECT 1; DROP TABLE `p.d.t`", "TEK-T201"),
    ("DELETE FROM `p.d.t` WHERE TRUE", "TEK-T201"),
    ("SELECT * FROM `p.d.t` WHERE x IN (SELECT 1) AND 1 = 1 UNION ALL SELECT * FROM `x.y.z`", "TEK-T202"),
    ("SELECT * FROM `p.d.t` a, `x.y.z` b", "TEK-T202"),
    ("SELECT * FROM `p.e.t`", "TEK-T202"),
    ("SELECT * FROM t", "TEK-T202"),
    ("SELECT * FROM d.t", "TEK-T202"),
    ("SELECT * FROM ML.PREDICT(MODEL `p.d.m`, TABLE `p.d.t`)", "TEK-T202"),
    ("SELECT 'not closed FROM `p.d.t`", "TEK-T201"),
    ("CALL `p.d.proc`()", "TEK-T201"),
    # Another table after a subquery or UNNEST, in an old-style join.
    ("SELECT * FROM (SELECT 1 AS a) s, `x.y.z` b", "TEK-T202"),
    # A subquery inside EXTRACT still has its table checked.
    ("SELECT EXTRACT(WEEK(SUNDAY) FROM (SELECT MAX(d) FROM `x.y.z`)) FROM `p.d.t`", "TEK-T202"),
    ("SELECT * FROM `p.d.t`, UNNEST([1, 2]) AS n, `x.y.z`", "TEK-T202"),
    ("SELECT * FROM UNNEST([1]) AS n WITH OFFSET AS o, `x.y.z`", "TEK-T202"),
    ("SELECT * FROM (SELECT 1 AS a", "TEK-T201"),
    # A table function is held to the same datasets as a table, and its
    # arguments are checked like the rest of the query.
    ("SELECT * FROM `x.y.metrics`(1)", "TEK-T202"),
    ("SELECT * FROM metrics(1)", "TEK-T202"),
    ("SELECT * FROM d.metrics(1)", "TEK-T202"),
    ("SELECT * FROM `p.d.metrics`((SELECT MAX(d) FROM `x.y.z`))", "TEK-T202"),
    ("SELECT * FROM `p.d.metrics`(1), `x.y.z`", "TEK-T202"),
])
def test_refused(sql, code):
    with pytest.raises(sqlcheck.Refused) as e:
        sqlcheck.check(sql, ALLOWED)
    assert e.value.code == code


def test_subquery_then_allowed_table_is_accepted():
    assert sqlcheck.check("SELECT * FROM (SELECT 1 AS a) s, `p.d.t` b", ALLOWED) == ["p.d.t"]


def test_table_function_is_listed_with_its_tables():
    assert sqlcheck.check("SELECT * FROM `p.d.metrics`(1) m JOIN `p.d.t` t ON TRUE", ALLOWED) == \
        ["p.d.metrics", "p.d.t"]


def test_blanks_are_filled_or_refused():
    assert sqlcheck.fill_blanks("x >= ({{p_1}})", {"p_1": "500"}) == "x >= (500)"
    with pytest.raises(sqlcheck.Refused):
        sqlcheck.fill_blanks("x = {{nope}}", {})


# --- stage 5: the judge ----------------------------------------------------------

@pytest.fixture
def demo():
    inv = parse.build_inventory(loader.load(ROOT / "tests" / "workbooks" / "demo_sales.twb"))
    schema = json.loads((ROOT / "tests" / "schemas" / "demo_sales.schema.json").read_text())
    cat = catalogue.build_catalogue(inv, schema)
    q = query.build_queries(inv, cat)
    return inv, cat, q, checks.plan(inv, cat, q, "demo-billing")


def answer(cols, rows=1, total=1000):
    fields = [{"name": c, "type": "STRING"} for c in cols]
    return {"dry_run": {"schema": {"fields": fields}, "jobComplete": True,
                        "totalBytesProcessed": str(total)},
            "trial_run": {"schema": {"fields": fields}, "jobComplete": True, "totalRows": str(rows)}}


def test_plan_fills_parameters_with_saved_values(demo):
    _, _, _, plan = demo
    w = next(w for w in plan["worksheets"] if w["name"] == "Profit Ratio by Size")
    assert w["status"] == "to_check"
    assert "{{" not in w["run_sql"] and ">= SAFE_CAST(TRUNC(500) AS INT64)" in w["run_sql"]
    assert w["tables"] == ["demo-project.sales.orders"]


def test_judge(demo):
    _, _, _, plan = demo
    todo = {w["name"]: w["columns"] for w in plan["worksheets"] if w["status"] == "to_check"}
    names = sorted(todo)
    results = {n: answer(todo[n]) for n in names}
    results[names[0]] = {"dry_run": {"error": "Unrecognized name: x"}}
    results[names[1]] = answer(todo[names[1]], total=10**12)
    results[names[2]] = answer(todo[names[2]], rows=50_000)
    results[names[3]] = answer(["wrong"])
    out = checks.judge(plan, results)
    by = {w["name"]: w for w in out["worksheets"]}
    assert by[names[0]]["reason"]["code"] == "TEK-T203"
    assert by[names[1]]["reason"]["code"] == "TEK-T204"
    assert by[names[2]]["reason"]["code"] == "TEK-T205"
    assert by[names[3]]["reason"]["code"] == "TEK-T206"
    assert by[names[4]]["status"] == "passed"
    s = out["summary"]
    assert s["passed"] + s["failed"] + s["refused"] + s["skipped"] == s["total"] == len(out["worksheets"])


def test_an_answer_of_another_shape_fails_and_does_not_crash(demo):
    _, _, _, plan = demo
    todo = [w for w in plan["worksheets"] if w["status"] == "to_check"]
    results = {todo[0]["name"]: {"dry_run": ["not", "an", "object"]},
               todo[1]["name"]: {"dry_run": {"schema": "odd"}, "trial_run": None},
               todo[2]["name"]: {"dry_run": {"error": 42}}}
    by = {w["name"]: w for w in checks.judge(plan, results)["worksheets"]}
    assert by[todo[0]["name"]]["reason"]["code"] == "TEK-T203"
    assert by[todo[1]["name"]]["reason"]["code"] == "TEK-T206"
    assert by[todo[2]["name"]]["reason"]["detail"] == "42"


def _saved(kind, value):
    inv = {"parameters": [{"name": "P", "value": value}]}
    cat = {"parameters": [{"name": "P", "blank": "p", "type": kind}]}
    return checks.default_values(inv, cat).get("p")


@pytest.mark.parametrize("kind,value,expect", [
    # The blank sits inside its own SQL ('{{p}}', DATE '{{p}}', ({{p}})), so
    # the value is the bare text, never a literal with its own quotes.
    ("string", '"West"', "West"),
    ("string", "\"O'Neil\"", "O\\'Neil"),
    ("integer", "500", "500"),
    ("boolean", "true", "TRUE"),
    ("date", "#2024-01-31#", "2024-01-31"),
    ("date", "#2024-01-31 00:00:00#", "2024-01-31"),
    ("datetime", "#2024-01-31 10:20:30#", "2024-01-31 10:20:30"),
    ("datetime", "#2024-01-31#", "2024-01-31 00:00:00"),
    ("date", "#2024-01-31 10:00:00#", None),
    ("date", "#2024-01-31') OR TRUE --#", None),
])
def test_saved_values_fit_their_blank(kind, value, expect):
    assert _saved(kind, value) == expect


def test_a_text_parameter_runs_with_its_saved_value():
    """A text parameter's query, filled at its saved value, is valid SQL that
    keeps the saved region (the blank was once filled with 'West' in quotes,
    giving ''West'')."""
    import duckdb
    import sqlglot
    sql = sqlcheck.fill_blanks("SELECT r FROM t WHERE r = '{{p}}'", {"p": _saved("string", "\"O'Neil\"")})
    duck = sqlglot.transpile(sql, read="bigquery", write="duckdb")[0]
    con = duckdb.connect()
    con.execute("CREATE TABLE t (r VARCHAR)")
    con.executemany("INSERT INTO t VALUES (?)", [("West",), ("O'Neil",)])
    assert con.execute(duck).fetchall() == [("O'Neil",)]


def test_missing_answer_fails(demo):
    _, _, _, plan = demo
    out = checks.judge(plan, {})
    assert all(w["status"] != "passed" for w in out["worksheets"])


# --- stage 6: the dashboard's documents -------------------------------------------

def test_build(demo):
    inv, _, q, plan = demo
    results = {w["name"]: answer(w["columns"]) for w in plan["worksheets"] if w["status"] == "to_check"}
    judged = checks.judge(plan, results)
    out = build.build(inv, q, judged, "demo-billing")
    docs = out["documents"]
    page = docs["files/index.html"]["text"]
    assert page.startswith('<meta name="dash-one-writer">')

    # Every worksheet has exactly one outcome.
    assert set(out["outcomes"]) == {w["name"] for w in inv["worksheets"]}
    assert out["outcomes"]["Running Total"] == "placeholder"
    assert "TEK-F020" in page

    # The stored query is exactly the one that passed stage 5.
    passed = {w["name"]: w["run_sql"] for w in judged["worksheets"] if w["status"] == "passed"}
    stored = {d["title"]: d["source"]["args"]["query"] for p, d in docs.items() if p.startswith("datasets/")}
    assert stored == passed
    for p, d in docs.items():
        if p.startswith("datasets/"):
            assert d["source"]["connector"] == "Google Cloud BigQuery"
            assert d["source"]["tool"] == "execute_sql_readonly"
            assert d["source"]["args"]["projectId"] == "demo-billing"

    kinds = {}
    for m in __import__("re").finditer(r'data-chart="([^"]+)"', page):
        spec = json.loads(__import__("html").unescape(m.group(1)))
        kinds[spec["label"]] = spec["kind"]
    assert kinds == {"Sales by region": "viz", "Monthly Sales": "viz", "Customers": "kpi",
                     "Profit Ratio by Size": "viz", "Loose Sheet": "viz"}


def test_build_is_deterministic(demo):
    inv, _, q, plan = demo
    results = {w["name"]: answer(w["columns"]) for w in plan["worksheets"] if w["status"] == "to_check"}
    judged = checks.judge(plan, results)
    a = build.build(inv, q, judged, "demo-billing")
    b = build.build(inv, q, judged, "demo-billing")
    assert a == b


# --- parameters as dashboard filters -----------------------------------------------

from exitkit import params  # noqa: E402


def test_parameter_becomes_a_filter(demo):
    inv, cat, q, plan = demo
    results = {w["name"]: answer(w["columns"]) for w in plan["worksheets"] if w["status"] == "to_check"}
    out = build.build(inv, q, checks.judge(plan, results), "demo-billing", cat)
    ds = next(d for p, d in out["documents"].items() if p.startswith("datasets/") and d["title"] == "Profit Ratio by Size")
    assert "{{parameter_1}}" in ds["source"]["args"]["query"]
    assert ds["source"]["rules"] == {"parameter_1": {"type": "number", "minimum": 100, "maximum": 1000}}
    assert out["documents"]["dash/params"] == {"parameter_1": 500}
    page = out["documents"]["files/index.html"]["text"]
    assert 'data-param="parameter_1"' in page and '<option value="500">500</option>' in page
    # A query without parameters gets no rules.
    other = next(d for p, d in out["documents"].items() if p.startswith("datasets/") and d["title"] == "Sales by Region")
    assert "rules" not in other["source"]


@pytest.mark.parametrize("saved,kind,expect", [
    ({"domain": "list", "value": '"USD"', "members": [{"value": {"type": "string", "value": "USD"}},
                                                      {"value": {"type": "string", "value": "EUR"}}]},
     "string", {"enum": ["USD", "EUR"]}),
    ({"domain": "any", "value": '"x"'}, "string", {"pattern": params.FREE_TEXT, "description": "Any short text"}),
    ({"domain": "any", "value": "#2025-01-01#"}, "date", {"pattern": params.DATE, "description": "Any date"}),
    ({"domain": "range", "value": "5", "range": {"min": "1", "max": "1000", "granularity": "1"}},
     "integer", {"type": "number", "minimum": 1, "maximum": 1000}),
])
def test_rules(saved, kind, expect):
    f = params.filter_for({"blank": "p", "name": "P", "type": kind}, saved)
    assert f["rule"] == expect


def test_a_long_saved_text_is_a_filter_in_a_box_of_several_lines():
    f = params.filter_for({"blank": "p", "name": "P", "type": "string"},
                          {"domain": "any", "value": '"' + ",".join(["label_one"] * 20) + '"'})
    assert f["rule"]["pattern"] == params.LONG_TEXT and f["control"]["long"]
    assert "<textarea" in build._controls([f])


def test_a_value_with_a_quote_is_never_a_filter():
    with pytest.raises(params.NotAFilter):
        params.filter_for({"blank": "p", "name": "P", "type": "string"},
                          {"domain": "list", "value": "\"O'Neil\"",
                           "members": [{"value": {"type": "string", "value": "O'Neil"}}]})


def test_free_text_rule_refuses_quotes():
    import re
    for rule in (params.FREE_TEXT, params.LONG_TEXT):
        rx = re.compile(rule.replace(r"\p{L}", "a-zA-Z").replace(r"\p{M}", "").replace(r"\p{N}", "0-9"))
        assert rx.match("North East (2025)")
        for bad in ("a'b", 'a"b', "a`b", "a\\b", "a\nb"):
            assert not rx.match(bad)


# --- several measures in one chart ----------------------------------------------------

def _ws(mark="Automatic", rows=(), cols=()):
    return {"name": "W", "title": None, "panes": [{"mark": mark, "encodings": []}],
            "rows": {"fields": [{"datasource": "ds", "name": n} for n in rows]},
            "cols": {"fields": [{"datasource": "ds", "name": n} for n in cols]}}


def _col(alias, field, role, typ):
    return {"alias": alias, "field": field, "role": role, "type": typ, "label": alias.title()}


def test_several_measures_by_one_dimension_share_its_names():
    q = {"columns": [_col("region", "none:region:nk", "dimension", "string"),
                     _col("sales", "sum:sales:qk", "measure", "real"),
                     _col("orders", "cnt:order_id:qk", "measure", "integer")]}
    spec = build.chart_spec(_ws(rows=["none:region:nk"], cols=["sum:sales:qk", "cnt:order_id:qk"]), q, "src")
    assert spec["kind"] == "viz" and [c["name"] for c in spec["down"]] == ["region"]
    assert [(x["mark"], x["x"], x["y"]) for x in spec["layers"]] == [("Bar", [0, 0], None), ("Bar", [1, 0], None)]
    assert [b[0]["col"]["name"] for b in spec["xs"]] == ["sales", "orders"]
    assert build._card(spec, "c1", "W").count('data-draw="c1"') == 1


def test_several_measures_alone_are_headline_numbers():
    q = {"columns": [_col("sales", "sum:sales:qk", "measure", "real"),
                     _col("orders", "cnt:order_id:qk", "measure", "integer")]}
    spec = build.chart_spec(_ws(), q, "src")
    assert spec["kind"] == "kpis" and [p["y"] for p in spec["panels"]] == ["sales", "orders"]


def test_measure_values_as_text_is_a_table():
    q = {"columns": [_col("region", "none:region:nk", "dimension", "string"),
                     _col("sales", "sum:sales:qk", "measure", "real"),
                     _col("orders", "cnt:order_id:qk", "measure", "integer")]}
    assert build.chart_spec(_ws(mark="Text"), q, "src")["kind"] == "table"


# --- filter cards ------------------------------------------------------------------

def values_answer(values, total=None):
    rows = [{"f": [{"v": v}]} for v in values]
    return {"jobComplete": True, "totalRows": str(len(rows) if total is None else total), "rows": rows}


def test_plan_reads_each_cards_values_once(demo):
    _, _, _, plan = demo
    (c,) = plan["controls"]
    assert c["label"] == "Category" and c["default"] == ["Furniture", "Technology"]
    w = next(w for w in plan["worksheets"] if w["name"] == "Sales by Region")
    assert "SPLIT('Furniture,Technology', ',')" in w["run_sql"] and "{{" not in w["run_sql"]
    sqlcheck.check(c["values_sql"], {("demo-project", "sales")})


@pytest.mark.parametrize("answer,ok", [
    (values_answer(["Furniture", "Office Supplies", "Technology", None]), True),
    (values_answer(["Furniture", "Technology"], total=5), False),          # not read in full
    (values_answer(["Furniture", "Technology", "x" * 101]), False),        # too long for a pick
    (values_answer(["Office Supplies"]), False),                           # saved picks gone
    (values_answer([str(i) for i in range(201)] + ["Furniture", "Technology"]), False),
    ({"error": "Access Denied"}, False),
    (None, False),
])
def test_judge_reads_a_cards_values(demo, answer, ok):
    _, _, _, plan = demo
    (c,) = plan["controls"]
    got = checks.judge(plan, {}, {c["blank"]: answer})["controls"][c["blank"]]
    if ok:
        # The rows with no value are a pick of their own, Tableau's "Null".
        assert got == {"values": ["Furniture", "Office Supplies", "Technology", "~"]}
    else:
        assert got["reason"]["code"] == "TEK-N013"


@pytest.mark.parametrize("odd", ["Tech, Inc", "O'Neil", "’quoted", "", " padded", "é\\"])
def test_a_value_a_pick_cannot_hold_is_sent_in_hexadecimal(demo, odd):
    """A comma, a quote, a look-alike of one: the list has the value as its
    bytes, the page and the report its own text."""
    from exitkit import params, report
    inv, cat, q, plan = demo
    (c,) = plan["controls"]
    code = "=" + odd.encode().hex()
    assert params.choice(odd) == code and params.plain(code) == odd and params.safe_choice(code) is False
    assert params.choice("~") == "=7e" and params.plain("~") == "Null"         # the text "~" is not "Null"
    chk = checks.judge(plan, _passed(plan), {c["blank"]: values_answer(["Furniture", "Technology", odd])})
    assert chk["controls"][c["blank"]] == {"values": ["Furniture", "Technology", code]}
    out = build.build(inv, q, chk, "demo-billing", cat)
    (f,) = [f for f in out["filters"] if f["blank"] == c["blank"]]
    assert f["rule"]["items"]["enum"] == ["Furniture", "Technology", code]
    assert report._rule_words(f).endswith(f"Furniture, Technology, {odd}.")
    import html
    assert f'value="{code}"><span>{html.escape(odd)}</span>' in out["documents"]["files/index.html"]["text"]


def _passed(plan):
    todo = {w["name"]: w["columns"] for w in plan["worksheets"] if w["status"] == "to_check"}
    return {n: answer(cols) for n, cols in todo.items()}


def test_a_card_becomes_a_checklist(demo):
    inv, cat, q, plan = demo
    (c,) = plan["controls"]
    vals = ["Furniture", "Office Supplies", "Technology"]
    chk = checks.judge(plan, _passed(plan), {c["blank"]: values_answer(vals)})
    out = build.build(inv, q, chk, "demo-billing", cat)
    docs = out["documents"]
    b = c["blank"]
    assert docs["dash/params"][b] == ["Furniture", "Technology"]
    ds = docs["datasets/sales-by-region"]["source"]
    assert ds["rules"][b] == {"type": "array", "items": {"enum": vals}, "minItems": 0, "maxItems": 3}
    assert "{{" + b + "}}" in ds["args"]["query"]
    page = docs["files/index.html"]["text"]
    assert f'data-param="{b}" data-type="list"' in page and page.count('type="checkbox"') == 3
    assert f'data-draw="pick-{b}"' in page


def test_a_card_whose_values_were_not_read_keeps_its_saved_picks(demo):
    inv, cat, q, plan = demo
    chk = checks.judge(plan, _passed(plan), {})
    out = build.build(inv, q, chk, "demo-billing", cat)
    query_text = out["documents"]["datasets/sales-by-region"]["source"]["args"]["query"]
    assert "SPLIT('Furniture,Technology', ',')" in query_text and "{{" not in query_text
    assert any("Category" in why for why in out["kept_at_saved_value"].values())


@pytest.mark.parametrize("value,ok", [
    ("Office Supplies", True), ("São Paulo", True), ("R&D / 2024 (EU)", True),
    ("a,b", False), ("O'Neil", False), ("x’", False), ("tab\there", False),
    (" lead", False), ("", False), ("x" * 101, False), ("é", True),
])
def test_safe_choice(value, ok):
    from exitkit import params
    assert params.safe_choice(value) is ok


def test_a_range_card_becomes_two_boxes():
    """Build from a worksheet with a range card: two blanks, each a plain date or empty."""
    q = {"worksheets": [{"name": "W", "controls": [
        {"kind": "range", "blank": "f_d_1", "blanks": ["f_d_1_from", "f_d_1_to"], "label": "Order Date",
         "type": "date", "pattern": params_BOUND_DATE(), "default": ["2025-01-01", ""]}]}]}
    ok, kept = build.card_filters(q, {"controls": {}})
    assert kept == {} and set(ok) == {"f_d_1_from", "f_d_1_to"}
    assert ok["f_d_1_from"]["default"] == "2025-01-01" and ok["f_d_1_to"]["default"] == ""
    assert checks.control_defaults(q) == {"f_d_1_from": "2025-01-01", "f_d_1_to": ""}
    html_bar = build._controls([ok["f_d_1_from"]])
    assert 'type="date"' in html_bar and 'data-type="bound"' in html_bar


def params_BOUND_DATE():
    from exitkit import params
    return params.BOUND_DATE


@pytest.mark.parametrize("value,ok", [("", True), ("2025-01-31", True), ("0002-01-01", False),
                                      ("2025-01-31' OR 1=1 --", False), ("2025-1-31", False)])
def test_bound_date_rule(value, ok):
    import re
    from exitkit import params
    assert bool(re.fullmatch(params.BOUND_DATE.strip("^$"), value)) is ok


@pytest.mark.parametrize("value,ok", [("", True), ("10", True), ("-3.25", True), ("1e5", False),
                                      ("5)) OR TRUE --", False), ("1,000", False)])
def test_bound_number_rule(value, ok):
    import re
    from exitkit import params
    assert bool(re.fullmatch(params.BOUND_NUMBER.strip("^$"), value)) is ok


def test_judge_fails_odd_counts_and_answers_instead_of_crashing():
    plan_doc = {"source": {}, "project": "p", "limits": {"max_bytes": 10, "max_rows": 10},
                "worksheets": [{"name": n, "status": "to_check", "reason": None, "tables": [],
                                "run_sql": "SELECT 1", "columns": ["a"]} for n in "ABC"]}
    schema = {"schema": {"fields": [{"name": "a"}]}, "jobComplete": True}
    results = {"A": "an error text, not answers",
               "B": {"dry_run": schema | {"totalBytesProcessed": "lots"}},
               "C": {"dry_run": schema | {"totalBytesProcessed": "5"},
                     "trial_run": schema | {"totalRows": "-1", "rows": []}}}
    got = {w["name"]: (w["status"], w["reason"]["code"]) for w in checks.judge(plan_doc, results)["worksheets"]}
    assert got == {"A": ("failed", "TEK-T203"), "B": ("failed", "TEK-T203"), "C": ("failed", "TEK-T205")}



def test_a_query_over_the_byte_cap_fails_from_its_dry_run_alone():
    """Over the cap, Claude never runs the query for real, so there is no
    trial run: the dry run is enough to fail it. A card's values query over
    the cap is not run either, and the card keeps its saved picks."""
    plan_doc = {"source": {}, "project": "p",
                "limits": dict(checks.DEFAULT_LIMITS, max_bytes=10),
                "worksheets": [{"name": "A", "status": "to_check", "reason": None, "tables": [],
                                "run_sql": "SELECT 1", "columns": ["a"]}],
                "controls": [{"blank": "f", "label": "F", "one": True, "default": "x",
                              "values_sql": "SELECT 1"}]}
    dry = {"schema": {"fields": [{"name": "a"}]}, "totalBytesProcessed": "11"}
    doc = checks.judge(plan_doc, {"A": {"dry_run": dry}},
                       {"f": "not run: the dry run would scan 11 bytes, over the limit"})
    assert [(w["status"], w["reason"]["code"]) for w in doc["worksheets"]] == [("failed", "TEK-T204")]
    assert doc["controls"]["f"]["reason"]["code"] == "TEK-N013"
    assert "job_timeout_ms" in doc["limits"]

# --- parameters as filters: every kind of parameter -------------------------------

def _num(v):
    return {"value": {"type": "number", "value": v}}


@pytest.mark.parametrize("saved,kind,control,rule", [
    # A list of numbers: a number rule over the list.
    ({"domain": "list", "value": "2", "members": [_num("1"), _num("2")]}, "integer",
     {"kind": "list", "values": [1, 2], "labels": ["1", "2"]}, {"type": "number", "enum": [1, 2]}),
    # A short range with a step: a list of its values. Tableau saves "1." for a real 1.
    ({"domain": "range", "value": "0.5", "range": {"min": "0.", "max": "1.", "granularity": "0.25"}}, "real",
     {"kind": "list", "values": [0, 0.25, 0.5, 0.75, 1], "labels": ["0", "0.25", "0.5", "0.75", "1"]},
     {"type": "number", "minimum": 0, "maximum": 1}),
    # A step that misses the saved value: the value is added.
    ({"domain": "range", "value": "3", "range": {"min": "0", "max": "10", "granularity": "5"}}, "integer",
     {"kind": "list", "values": [0, 3, 5, 10], "labels": ["0", "3", "5", "10"]},
     {"type": "number", "minimum": 0, "maximum": 10}),
    # A whole-number range with no step: steps of one, in a number box.
    ({"domain": "range", "value": "7", "range": {"min": "1", "max": None, "granularity": None}}, "integer",
     {"kind": "number", "min": 1, "max": None, "step": 1}, {"type": "number", "minimum": 1}),
    ({"domain": "range", "value": "7", "range": {"min": None, "max": "9", "granularity": None}}, "real",
     {"kind": "number", "min": None, "max": 9, "step": None}, {"type": "number", "maximum": 9}),
    ({"domain": "any", "value": "4"}, "integer",
     {"kind": "number", "min": None, "max": None, "step": 1}, {"type": "number"}),
    ({"domain": "any", "value": "true"}, "boolean",
     {"kind": "list", "values": [True, False], "labels": ["True", "False"]}, {"type": "boolean"}),
])
def test_every_kind_of_parameter(saved, kind, control, rule):
    f = params.filter_for({"blank": "p", "name": "P", "type": kind}, saved)
    assert f["control"] == control and f["rule"] == rule


@pytest.mark.parametrize("saved,kind", [
    ({"domain": "list", "value": "3", "members": [_num("1"), _num("2")]}, "integer"),   # saved value not listed
    ({"domain": "any", "value": "1e5"}, "real"),                                        # a number not understood
    ({"domain": "any", "value": "#2025-01-01 10:00:00#"}, "datetime"),                  # no date-time box
    ({"domain": "any", "value": '"x"'}, "integer"),                                     # text for a number
    ({"domain": "any", "value": "#2025-13-45 10:00#"}, "date"),
])
def test_a_parameter_that_stays_at_its_saved_value(saved, kind):
    with pytest.raises(params.NotAFilter):
        params.filter_for({"blank": "p", "name": "P", "type": kind}, saved)


def test_filters_splits_kept_from_ok():
    inv = {"parameters": [{"name": "A", "domain": "any", "value": "1"},
                          {"name": "B", "domain": "any", "value": '"x"'}]}
    cat = {"parameters": [{"name": "A", "blank": "a", "type": "integer"},
                          {"name": "B", "blank": "b", "type": "integer"}]}
    ok, kept = params.filters(inv, cat)
    assert list(ok) == ["a"] and list(kept) == ["b"]


def test_a_week_start_that_is_not_a_day_is_dropped():
    # It would go into SQL as WEEK(...), so only a day's name is kept.
    from exitkit.loader import parse_xml
    xml = ("<workbook><datasources><datasource name='d'><connection class='federated'/>"
           "<date-options start-of-week='monday) FROM x --'/></datasource>"
           "<datasource name='e'><connection class='federated'/><date-options start-of-week='Sunday'/>"
           "</datasource></datasources></workbook>")
    root = parse_xml(xml.encode())
    inv = parse.build_inventory(loader.Loaded(kind="workbook", root=root, file_name="w.twb", sha256="0",
                                              packaged=False))
    opts = {d["name"]: d["date_options"] for d in inv["datasources"]}
    # d's is dropped, and d starts its weeks as Tableau would with none set:
    # by the locale, here none, so Sunday (TEK-N015 when weeks are used).
    assert opts == {"d": {"start_of_week": "sunday"}, "e": {"start_of_week": "sunday"}}


def test_a_card_that_excludes_strikes_out_its_picks():
    """The same checklist, marked: the page ticks only what is left out, and
    the report says what the rule lets a viewer ask for."""
    from exitkit import report
    c = {"kind": "list", "blank": "f_region_1", "label": "Region", "one": False, "exclude": True, "default": ["East"]}
    ok, kept = build.card_filters({"worksheets": [{"name": "W", "controls": [c]}]},
                                  {"controls": {"f_region_1": {"values": ["East", "West"]}}})
    f = ok["f_region_1"]
    assert kept == {} and f["control"]["exclude"] is True and f["default"] == ["East"]
    assert 'data-type="list" aria-label="Region" data-exclude>' in build._controls([f])
    assert report._rule_words(f) == "Every value, or all but any of these 2: East, West."


CHECKLISTS = r"""
const { chromium } = require('playwright'), fs = require('fs');
(async () => {
  const [html, js, start] = JSON.parse(fs.readFileSync(0, 'utf8'));
  const b = await chromium.launch().catch(() => chromium.launch({ channel: 'chrome' }));
  const p = await b.newPage(), wrong = [];
  p.on('pageerror', (e) => wrong.push(e.message));
  await p.setContent('<body>' + html);
  await p.addScriptTag({ content: `(() => { let now = ${JSON.stringify(start)}; const all = [];
    const go = ([n, f]) => { const e = document.querySelector('[data-draw="' + n + '"]'); if (e) f(e); };
    window.dash = { params: () => now, setParams: (x) => { now = { ...now, ...x }; all.forEach(go); },
                    draw: (n, f) => { all.push([n, f]); go([n, f]); } }; })()` });
  await p.addScriptTag({ content: js });
  const see = () => p.evaluate(() => ({ params: dash.params(), said: document.querySelector('[data-draw]').textContent,
    ticked: [...document.querySelectorAll('input:checked')].map((x) => x.value),
    struck: [...document.querySelectorAll('input:checked + span')].filter((x) => getComputedStyle(x).textDecorationLine === 'line-through').length }));
  const out = [await see()];
  for (const v of ['West', 'East', 'North', 'East']) {
    await p.evaluate((v) => document.querySelector(`input[value="${v}"]`).click(), v);
    out.push(await see());
  }
  await b.close();
  console.log(JSON.stringify({ out, wrong }));
})().catch((e) => { console.error(e); process.exit(1); });
"""


def test_a_card_that_excludes_in_a_browser():
    """Ticked is left out, and struck through. Nothing ticked is every value;
    the last value cannot be left out too."""
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("needs node")
    c = {"kind": "list", "blank": "f_r", "label": "Region", "one": False, "exclude": True, "default": ["East"]}
    ok, _ = build.card_filters({"worksheets": [{"name": "W", "controls": [c]}]},
                               {"controls": {"f_r": {"values": ["East", "North", "West"]}}})
    page = f"<style>{build.CSS}</style>" + build._controls([ok["f_r"]])
    done = subprocess.run(["node", "-e", CHECKLISTS], input=json.dumps([page, build.CONTROLS_JS, {"f_r": ["East"]}]),
                          capture_output=True, text=True)
    if "Cannot find module" in done.stderr:
        pytest.skip("needs playwright")
    assert done.returncode == 0, done.stderr
    got = json.loads(done.stdout)
    assert got["wrong"] == []
    first, west, none, north, all_but_one = (
        (x["params"]["f_r"], x["ticked"], x["said"], x["struck"]) for x in got["out"][:5])
    assert first == (["East"], ["East"], "All but East", 1)
    assert west == (["East", "West"], ["East", "West"], "All but 2 values", 2)
    assert none[0] == ["West"] and none[2] == "All but West"
    # North too: two of three left out. East as well would leave nothing.
    assert north[0] == ["North", "West"] and all_but_one == north


def test_a_time_box_steps_by_what_its_saved_end_has():
    c = {"kind": "range", "blank": "f_t", "blanks": ["f_t_from", "f_t_to"], "label": "When", "type": "datetime",
         "default": ["", "2024-06-21T15:52:53.200"], "pattern": "^.*$"}
    ok, _ = build.card_filters({"worksheets": [{"name": "W", "controls": [c]}]}, {"controls": {}})
    page = build._controls(list(ok.values()))
    assert 'step="1" data-param="f_t_from"' in page and 'step="0.001" data-param="f_t_to"' in page
