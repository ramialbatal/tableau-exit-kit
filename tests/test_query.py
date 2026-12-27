"""Stage 4: one query per worksheet.

The truth tests run the generated SQL on a small table with awkward values,
in DuckDB, after sqlglot turns it from BigQuery's dialect into DuckDB's. The
expected numbers are worked out by hand in the comments, from Tableau's
documented order of operations. They are not yet numbers recorded from
Tableau itself (DESIGN.md section 15): that still needs Tableau.
"""

import json

import pytest

from exitkit import catalogue, loader, parse, query, rules

from conftest import ROOT

sqlglot = pytest.importorskip("sqlglot")
duckdb = pytest.importorskip("duckdb")

GOLDEN = ROOT / "tests" / "golden"
NS = "xmlns:user='http://www.tableausoftware.com/xml/user'"

ORDERS = [
    # order_id, region, category, customer_id, sales
    (1, "East", "A", 1, 10.0),
    (2, "East", "B", 1, 20.0),
    (3, "West", "A", 1, 100.0),
    (4, "West", "B", 2, 5.0),
    (5, None, "A", 2, 7.0),
    (6, "East", "A", 3, -3.0),
    (7, None, "B", None, 50.0),
    (8, "O'Neil, \"x\"", "A", 3, 0.0),
]
CUSTOMERS = [(1, "Retail"), (2, "Corporate"), (4, "Retail")]

ORDERS_SCHEMA = {"order_id": "INT64", "region": "STRING", "category": "STRING",
                 "customer_id": "INT64", "sales": "FLOAT64"}
CUSTOMERS_SCHEMA = {"id": "INT64", "segment": "STRING"}

COLUMNS = """
  <column name='[order_id]' datatype='integer' role='dimension' type='ordinal'/>
  <column name='[region]' datatype='string' role='dimension' type='nominal'/>
  <column name='[category]' datatype='string' role='dimension' type='nominal'/>
  <column name='[customer_id]' datatype='integer' role='dimension' type='ordinal'/>
  <column name='[sales]' datatype='real' role='measure' type='quantitative'/>
  <column caption='Customer Sales' name='[Calc_cs]' datatype='real' role='measure' type='quantitative'>
    <calculation class='tableau' formula='{ FIXED [customer_id] : SUM([sales]) }'/></column>
"""
INSTANCES = """
  <column-instance column='[region]' derivation='None' name='[none:region:nk]' pivot='key' type='nominal'/>
  <column-instance column='[category]' derivation='None' name='[none:category:nk]' pivot='key' type='nominal'/>
  <column-instance column='[sales]' derivation='Sum' name='[sum:sales:qk]' pivot='key' type='quantitative'/>
  <column-instance column='[Calc_cs]' derivation='Avg' name='[avg:Calc_cs:qk]' pivot='key' type='quantitative'/>
"""
ONE_TABLE = "<relation connection='bq' name='orders' table='[s].[orders]' type='table'/>"
JOINED = """<relation join='{kind}' type='join'>
    <clause type='join'><expression op='='>
      <expression op='[orders].[customer_id]'/><expression op='[customers].[id]'/>
    </expression></clause>
    <relation connection='bq' name='orders' table='[s].[orders]' type='table'/>
    <relation connection='bq' name='customers' table='[s].[customers]' type='table'/>
  </relation>"""


def compile_book(tmp_path, *, rows, cols, filters="", relation=ONE_TABLE, columns=COLUMNS,
                 instances=INSTANCES, tables=None, ds_extra="", view_extra="",
                 pane="<mark class='Automatic'/>", parameters="", dashboards="", pages="", windows=""):
    xml = f"""<workbook {NS} version='18.1'><datasources>{parameters}
<datasource name='ds' inline='true'>
  <connection class='federated'><named-connections><named-connection name='bq'>
    <connection class='bigquery' CATALOG='p' schema='s' connection-dialect='google-sql'/>
  </named-connection></named-connections>{relation}</connection>
  {columns}{ds_extra}
</datasource></datasources>
<worksheets><worksheet name='W'><table><view>
  <datasources><datasource name='ds'/></datasources>
  <datasource-dependencies datasource='ds'>{instances}</datasource-dependencies>
  {filters}{view_extra}
  <aggregation value='true'/></view>
  <panes><pane>{pane}</pane></panes>
  <rows>{rows}</rows><cols>{cols}</cols>{pages}
</table></worksheet></worksheets>{dashboards}{windows}</workbook>"""
    path = tmp_path / "w.twb"
    path.write_text(xml, encoding="utf-8")
    inv = parse.build_inventory(loader.load(path))
    tables = tables or {"orders": {"columns": ORDERS_SCHEMA}}
    cat = catalogue.build_catalogue(inv, {"schema_version": 1,
                                          "datasources": {"ds": {"tables": tables}}})
    out = query.build_queries(inv, cat)
    return inv, out["worksheets"][0]


def run(sql: str) -> list:
    """The BigQuery SQL, run in DuckDB on ORDERS and CUSTOMERS. Every query
    first passes stage 5's own check, as it must before it is run."""
    from exitkit import sqlcheck
    sqlcheck.check(sqlcheck.fill_blanks(sql, _Blanks()), {("p", "s")})
    sql = sql.replace("`p.s.orders`", "orders").replace("`p.s.customers`", "customers")
    duck = sqlglot.transpile(sql, read="bigquery", write="duckdb")[0]
    con = duckdb.connect()
    con.execute("CREATE TABLE orders (order_id INT, region VARCHAR, category VARCHAR, "
                "customer_id INT, sales DOUBLE)")
    con.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?)", ORDERS)
    con.execute("CREATE TABLE customers (id INT, segment VARCHAR)")
    con.executemany("INSERT INTO customers VALUES (?, ?)", CUSTOMERS)
    return con.execute(duck).fetchall()


class _Blanks(dict):
    """Any filter blank, filled with nothing, for the stage 5 check."""
    def __contains__(self, key):
        return True

    def __missing__(self, key):
        return ""


def categorical(field, members, *, exclude=False, context=False):
    inner = "".join(f"<groupfilter function='member' level='[{field}]' member='{m}'/>" for m in members)
    if len(members) > 1:
        inner = f"<groupfilter function='union'>{inner}</groupfilter>"
    if exclude:
        inner = (f"<groupfilter function='except'><groupfilter function='level-members' "
                 f"level='[{field}]'/>{inner}</groupfilter>")
    ctx = " context='true'" if context else ""
    return f"<filter class='categorical' column='[ds].[{field}]'{ctx}>{inner}</filter>"


Q = "&quot;"


# --- truth: the order of operations ------------------------------------------

def test_fixed_ignores_a_dimension_filter(tmp_path):
    """FIXED totals per customer over all rows: 1 -> 130, 2 -> 12, 3 -> -3,
    NULL -> 50. Excluding West afterwards keeps rows 1, 2, 5, 6, 7, 8.
    The average is over customers, once each (Tableau's LOD aggregation):
    A has customers 1, 2, 3 -> (130 + 12 - 3) / 3. B has 1 and NULL -> (130 + 50) / 2 = 90."""
    _, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[avg:Calc_cs:qk]",
                        filters=categorical("none:region:nk", [f"{Q}West{Q}"], exclude=True))
    assert w["status"] == "compiled", w["reason"]
    assert run(w["sql"]) == [("A", pytest.approx(139 / 3)), ("B", 90.0)]


def test_fixed_follows_a_context_filter(tmp_path):
    """With West excluded as a context filter, FIXED is worked out after it:
    1 -> 30, 2 -> 7, 3 -> -3, NULL -> 50.
    A, over its customers 1, 2, 3: (30 + 7 - 3) / 3. B: (30 + 50) / 2 = 40."""
    _, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[avg:Calc_cs:qk]",
                        filters=categorical("none:region:nk", [f"{Q}West{Q}"], exclude=True,
                                            context=True))
    assert run(w["sql"]) == [("A", pytest.approx(34 / 3)), ("B", 40.0)]
    assert w["filters"][0]["step"] == "base"


def test_exclude_keeps_null_rows(tmp_path):
    """Excluding East keeps rows 3, 4, 5, 7, 8, NULL regions included.
    A: 100 + 7 + 0 = 107. B: 5 + 50 = 55."""
    _, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[sum:sales:qk]",
                        filters=categorical("none:region:nk", [f"{Q}East{Q}"], exclude=True))
    assert run(w["sql"]) == [("A", 107.0), ("B", 55.0)]


def test_include_with_null(tmp_path):
    """East or NULL region: A: 10 + 7 - 3 = 14. B: 20 + 50 = 70."""
    _, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[sum:sales:qk]",
                        filters=categorical("none:region:nk", [f"{Q}East{Q}", "%null%"]))
    assert run(w["sql"]) == [("A", 14.0), ("B", 70.0)]


def test_value_with_apostrophe_and_comma(tmp_path):
    """The SQL string must survive an apostrophe and a comma. How Tableau writes
    a double quote inside a filter value is not confirmed, so it is not tested."""
    global ORDERS
    saved = ORDERS
    ORDERS = saved[:7] + [(8, "O'Neil, x", "A", 3, 4.0)]
    try:
        _, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[sum:sales:qk]",
                            filters=categorical("none:region:nk", [f"{Q}O&apos;Neil, x{Q}"]))
        assert w["status"] == "compiled", w["reason"]
        assert "'O\\'Neil, x'" in w["sql"]
        assert run(w["sql"]) == [("A", 4.0)]
    finally:
        ORDERS = saved


def test_measure_filter_is_applied_after_grouping(tmp_path):
    """SUM(sales) by region: East 27, West 105, NULL 57, O'Neil 0. At least 20: three rows."""
    flt = ("<filter class='quantitative' column='[ds].[sum:sales:qk]' included-values='in-range'>"
           "<min>20</min></filter>")
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=flt)
    assert w["filters"][0]["step"] == "having"
    got = sorted(run(w["sql"]), key=lambda r: (r[0] is None, r[0] or ""))
    assert got == [("East", 27.0), ("West", 105.0), (None, 57.0)]


# --- truth: joins ------------------------------------------------------------

JOIN_COLUMNS = """
  <column name='[customer_id]' datatype='integer' role='dimension' type='ordinal'/>
  <column name='[sales]' datatype='real' role='measure' type='quantitative'/>
  <column name='[id]' datatype='integer' role='dimension' type='ordinal'/>
  <column name='[segment]' datatype='string' role='dimension' type='nominal'/>
"""
JOIN_INSTANCES = """
  <column-instance column='[segment]' derivation='None' name='[none:segment:nk]' pivot='key' type='nominal'/>
  <column-instance column='[sales]' derivation='Sum' name='[sum:sales:qk]' pivot='key' type='quantitative'/>
"""
JOIN_TABLES = {"orders": {"columns": ORDERS_SCHEMA}, "customers": {"columns": CUSTOMERS_SCHEMA}}


@pytest.mark.parametrize("kind,expected", [
    # Inner: customers 1 and 2 only. Retail 10 + 20 + 100, Corporate 5 + 7.
    ("inner", [("Corporate", 12.0), ("Retail", 130.0)]),
    # Left: also customer 3 and the order with no customer, under NULL: -3 + 0 + 50.
    ("left", [("Corporate", 12.0), ("Retail", 130.0), (None, 47.0)]),
])
def test_join(tmp_path, kind, expected):
    _, w = compile_book(tmp_path, rows="[ds].[none:segment:nk]", cols="[ds].[sum:sales:qk]",
                        relation=JOINED.format(kind=kind), columns=JOIN_COLUMNS,
                        instances=JOIN_INSTANCES, tables=JOIN_TABLES)
    assert w["status"] == "compiled", w["reason"]
    assert sorted(run(w["sql"]), key=lambda r: (r[0] is None, r[0] or "")) == expected


# --- what is not compiled ------------------------------------------------------

def test_data_source_filter_applies_before_fixed(tmp_path):
    """A data source filter names its field without the source, and works like
    a context filter: West out before FIXED, so the numbers match the context case."""
    ds_filter = ("<filter class='categorical' column='[region]'><groupfilter function='except'>"
                 "<groupfilter function='level-members' level='[region]'/>"
                 f"<groupfilter function='member' level='[region]' member='{Q}West{Q}'/>"
                 "</groupfilter></filter>")
    _, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[avg:Calc_cs:qk]",
                        ds_extra=ds_filter)
    assert w["status"] == "compiled", w["reason"]
    assert w["filters"][0]["origin"] == "data source" and w["filters"][0]["step"] == "base"
    assert run(w["sql"]) == [("A", pytest.approx(34 / 3)), ("B", 40.0)]


def rows_only(tmp_path, **kw):
    inv, _ = compile_book(tmp_path, **kw)
    inv["worksheets"][0]["aggregated"] = False
    cat = catalogue.build_catalogue(inv, {"schema_version": 1, "datasources": {
        "ds": {"tables": {"orders": {"columns": ORDERS_SCHEMA}}}}})
    return query.build_queries(inv, cat)["worksheets"][0]


def test_aggregate_measures_off_is_one_mark_per_row(tmp_path):
    out = rows_only(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[sum:sales:qk]")
    assert out["status"] == "compiled", out["reason"]
    assert "GROUP BY" not in out["sql"]
    assert sorted(run(out["sql"]), key=str) == sorted([(c, v) for _, _, c, _, v in ORDERS], key=str)


def test_aggregate_measures_off_with_a_measure_filter_on_rows(tmp_path):
    flt = ("<filter class='quantitative' column='[ds].[sum:sales:qk]' included-values='in-range'>"
           "<min>10</min></filter>")
    out = rows_only(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[sum:sales:qk]", filters=flt)
    assert out["status"] == "compiled", out["reason"]
    assert sorted(v for _, v in run(out["sql"])) == [10.0, 20.0, 50.0, 100.0]


def test_aggregate_measures_off_refuses_counts(tmp_path):
    cnt = "<column-instance column='[sales]' derivation='Count' name='[cnt:sales:qk]' pivot='key' type='quantitative'/>"
    out = rows_only(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[cnt:sales:qk]",
                    instances=INSTANCES + cnt)
    assert out["status"] == "not_compiled" and out["reason"]["code"] == "TEK-T101"


def test_week_without_a_week_start_starts_on_sunday_with_a_note(tmp_path):
    """No week start in the data source or a locale: Tableau takes the
    computer's; the migration uses Sunday (English, US) and says so."""
    cols = COLUMNS + "<column name='[d]' datatype='date' role='dimension' type='ordinal'/>"
    inst = INSTANCES + ("<column-instance column='[d]' derivation='Week-Trunc' "
                        "name='[twk:d:qk]' pivot='key' type='quantitative'/>")
    inv, w = compile_book(tmp_path, rows="[ds].[twk:d:qk]", cols="[ds].[sum:sales:qk]",
                          columns=cols, instances=inst,
                          tables={"orders": {"columns": ORDERS_SCHEMA | {"d": "DATE"}}})
    assert w["status"] == "compiled", w.get("reason")
    assert "DATE_TRUNC(`d`, WEEK(SUNDAY))" in w["sql"]
    assert [f["code"] for f in inv["flags"] if f["code"] == "TEK-N015"] == ["TEK-N015"]


def test_custom_sql_with_a_parameter_is_not_compiled():
    with pytest.raises(query.NotCompiled) as e:
        query.decode_custom_sql("SELECT * FROM t WHERE a = <[Parameters].[Parameter 1]>")
    assert e.value.code == "TEK-T104"


# --- parameters in custom SQL ------------------------------------------------------

def test_custom_sql_parameters_become_blanks_of_their_type():
    """Where Tableau writes a parameter's value, the blank is written as a
    value of the same type: text quoted, a date as a DATE, a whole number
    kept whole."""
    pars = {"Region": rules.Parameter("region", "string"), "From": rules.Parameter("from", "date"),
            "N": rules.Parameter("n", "integer"), "Rate": rules.Parameter("rate", "real"),
            "At": rules.Parameter("at", "datetime"), "On": rules.Parameter("on", "boolean")}
    raw = ("SELECT * FROM t WHERE r = <[Parameters].[Region]> AND d >= <[Parameters].[From]> "
           "AND n < <[Parameters].[N]> AND x > <[Parameters].[Rate]> AND t <= <[Parameters].[At]> "
           "AND <[Parameters].[On]>")
    assert query.decode_custom_sql(raw, pars) == (
        "SELECT * FROM t WHERE r = '{{region}}' AND d >= DATE '{{from}}' "
        "AND n < SAFE_CAST(TRUNC({{n}}) AS INT64) AND x > ({{rate}}) AND t <= DATETIME '{{at}}' "
        "AND ({{on}})")


def test_custom_sql_doubled_brackets_beside_a_parameter():
    """"<<" is a literal "<": read left to right, "<<<[Parameters].[N]>" is
    "<" and then the parameter, and ">>" after one is a literal ">"."""
    pars = {"N": rules.Parameter("n", "real")}
    assert query.decode_custom_sql("SELECT a FROM t WHERE a <<<[Parameters].[N]> AND b >> 0", pars) == \
        "SELECT a FROM t WHERE a <({{n}}) AND b > 0"
    assert query.custom_sql_parameters("a <<[Parameters].[N]>> b") == []


def test_custom_sql_with_a_parameter_of_no_known_type():
    with pytest.raises(query.NotCompiled) as e:
        query.decode_custom_sql("SELECT <[Parameters].[Gone]>", {})
    assert e.value.code == "TEK-T104" and "Gone" in e.value.detail


CUSTOM_SQL = ("<relation connection='bq' name='Custom SQL Query' type='text'>"
              "SELECT * FROM `p.s.orders` WHERE category = &lt;[Parameters].[Category]&gt; "
              "AND sales &gt;= &lt;[Parameters].[Min sales]&gt;</relation>")
CUSTOM_SQL_PARAMS = (
    "<datasource hasconnection='false' inline='true' name='Parameters' version='18.1'>"
    "<column caption='Category' datatype='string' name='[Category]' param-domain-type='list' role='measure' "
    "type='nominal' value='&quot;A&quot;'><calculation class='tableau' formula='&quot;A&quot;'/>"
    "<members><member value='&quot;A&quot;'/><member value='&quot;B&quot;'/></members></column>"
    "<column caption='Min sales' datatype='real' name='[Min sales]' param-domain-type='any' role='measure' "
    "type='quantitative' value='5.'><calculation class='tableau' formula='5.'/></column>"
    "<column caption='Unused' datatype='integer' name='[Unused]' param-domain-type='any' role='measure' "
    "type='quantitative' value='1'><calculation class='tableau' formula='1'/></column></datasource>")


# The types a dry run of the custom SQL returns, under the query's own name
# (stage 3): the query is not a table, so it has no other way to be read.
CUSTOM_SQL_TABLES = {"Custom SQL Query": {"columns": ORDERS_SCHEMA}}


def test_custom_sql_is_dry_run_for_its_columns(tmp_path):
    """Stage 3 lists each custom SQL query with the SQL to dry-run for its
    column types: parameters at their saved values, already checked."""
    inv, _ = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                          relation=CUSTOM_SQL, parameters=CUSTOM_SQL_PARAMS, tables=CUSTOM_SQL_TABLES)
    table = catalogue.schema_needs(inv)["datasources"]["ds"]["tables"]["Custom SQL Query"]
    assert table["custom_sql"] is True
    assert table["dry_run_sql"] == "SELECT * FROM `p.s.orders` WHERE category = 'A' AND sales >= (5.0)"


def test_custom_sql_outside_the_workbook_datasets_is_not_dry_run(tmp_path):
    rel = ("<relation connection='bq' name='Custom SQL Query' type='text'>"
           "SELECT * FROM `other.place.orders`</relation>")
    inv, _ = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]", relation=rel)
    table = catalogue.schema_needs(inv)["datasources"]["ds"]["tables"]["Custom SQL Query"]
    assert table["dry_run_sql"] is None and table["reason"] == "TEK-T202 other.place"


def test_custom_sql_without_its_types_is_not_translated(tmp_path):
    """Left out of the schema (no dry run), its fields say why: no type."""
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        relation=CUSTOM_SQL, parameters=CUSTOM_SQL_PARAMS,
                        tables={"Custom SQL Query": {"columns": {}}})
    assert w["status"] == "skipped"


def test_custom_sql_with_parameters_compiles_and_runs(tmp_path):
    """Category A with sales of 5 or more: East 10, West 100, NULL 7.
    Category B with sales of 20 or more: East 20, NULL 50."""
    inv, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                          relation=CUSTOM_SQL, parameters=CUSTOM_SQL_PARAMS, tables=CUSTOM_SQL_TABLES)
    assert w["status"] == "compiled", w["reason"]
    assert "category = '{{category}}' AND sales >= ({{min_sales}})" in w["sql"]
    # Only the parameters the custom SQL uses; a sheet's parameters reach
    # its filter bar through these.
    assert w["parameters"] == ["Category", "Min sales"]
    assert inv["worksheets"][0]["parameters_used"] == ["Category", "Min sales"]
    fill = lambda cat, low: w["sql"].replace("{{category}}", cat).replace("{{min_sales}}", low)
    assert by_region(run(fill("A", "5"))) == [("East", 10.0), ("West", 100.0), (None, 7.0)]
    assert by_region(run(fill("B", "20"))) == [("East", 20.0), (None, 50.0)]


# A parameter on the Marks card: one value for every mark, so it changes no
# number. The custom SQL parameters above, and one more used nowhere else.
MARKS_PARAMS = CUSTOM_SQL_PARAMS.replace("</datasource>", (
    "<column caption='Highlight' datatype='string' name='[Parameter 3]' param-domain-type='any' "
    "role='measure' type='nominal' value='&quot;x&quot;'><calculation class='tableau' "
    "formula='&quot;x&quot;'/></column></datasource>"))
MARKS_DEPENDENCIES = (
    "<datasource-dependencies datasource='Parameters'>"
    "<column caption='Category' datatype='string' name='[Category]' param-domain-type='list' role='measure' "
    "type='nominal' value='&quot;A&quot;'><calculation class='tableau' formula='&quot;A&quot;'/></column>"
    "<column caption='Highlight' datatype='string' name='[Parameter 3]' param-domain-type='any' "
    "role='measure' type='nominal' value='&quot;x&quot;'><calculation class='tableau' "
    "formula='&quot;x&quot;'/></column></datasource-dependencies>")


def marks_book(tmp_path, encodings):
    return compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        relation=CUSTOM_SQL, parameters=MARKS_PARAMS, tables=CUSTOM_SQL_TABLES,
                        view_extra=MARKS_DEPENDENCIES,
                        pane=f"<mark class='Automatic'/><encodings>{encodings}</encodings>")


@pytest.mark.parametrize("channel, shelf", [
    ("lod", "Detail"), ("tooltip", "Tooltip"), ("text", "Label"), ("color", "Color"),
    ("size", "Size"), ("shape", "Shape"), ("path", "Path"),
])
def test_a_parameter_on_the_marks_card_is_left_out(tmp_path, channel, shelf):
    """Both parameters on one shelf: the sheet compiles to the same query as
    without them, with the same numbers, and each is a note naming the
    shelf. Category A with sales of 5 or more: East 10, West 100, NULL 7."""
    _, plain = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                            relation=CUSTOM_SQL, parameters=MARKS_PARAMS, tables=CUSTOM_SQL_TABLES)
    inv, w = marks_book(tmp_path, f"<{channel} column='[Parameters].[Category]'/>"
                                  f"<{channel} column='[Parameters].[Parameter 3]'/>")
    assert w["status"] == "compiled", w["reason"]
    assert w["sql"] == plain["sql"] and w["columns"] == plain["columns"]
    notes = sorted(f["detail"] for f in inv["flags"] if f["code"] == "TEK-N016")
    assert notes == [f"Category on {shelf}", f"Highlight on {shelf}"]
    assert all(f["scope"] == {"kind": "worksheet", "name": "W"}
               for f in inv["flags"] if f["code"] == "TEK-N016")
    # Category stays a filter of the sheet, through its custom SQL; the
    # parameter only on the Marks card is not one.
    assert w["parameters"] == ["Category", "Min sales"]
    assert inv["worksheets"][0]["parameters_used"] == ["Category", "Min sales"]
    assert inv["worksheets"][0]["panes"][0]["encodings"] == []
    fill = w["sql"].replace("{{category}}", "A").replace("{{min_sales}}", "5")
    assert by_region(run(fill)) == [("East", 10.0), ("West", 100.0), (None, 7.0)]


def test_a_parameter_beside_a_field_on_the_marks_card(tmp_path):
    """The field on the same card stays: Category splits the marks, the
    parameter on Tooltip does not. Category A with sales of 5 or more:
    East A 10, West A 100, NULL A 7."""
    inv, w = marks_book(tmp_path, "<color column='[ds].[none:category:nk]'/>"
                                  "<tooltip column='[Parameters].[Parameter 3]'/>")
    assert w["status"] == "compiled", w["reason"]
    assert [c["label"] for c in w["columns"]] == ["region", "sales", "category"]
    assert [f["detail"] for f in inv["flags"] if f["code"] == "TEK-N016"] == ["Highlight on Tooltip"]
    fill = w["sql"].replace("{{category}}", "A").replace("{{min_sales}}", "5")
    assert sorted(run(fill), key=lambda r: (r[0] is None, r[0] or "")) == \
        [("East", 10.0, "A"), ("West", 100.0, "A"), (None, 7.0, "A")]


def test_a_parameter_left_out_is_named_on_the_dashboard_and_in_the_report(tmp_path):
    from exitkit import build, checks, report
    inv, _ = marks_book(tmp_path, "<lod column='[Parameters].[Category]'/>"
                                  "<tooltip column='[Parameters].[Parameter 3]'/>")
    cat = catalogue.build_catalogue(inv, {"schema_version": 1,
                                          "datasources": {"ds": {"tables": CUSTOM_SQL_TABLES}}})
    q = query.build_queries(inv, cat)
    plan = checks.plan(inv, cat, q, "demo-billing")
    fields = lambda w: [{"name": c, "type": "STRING"} for c in w["columns"]]
    results = {w["name"]: {"dry_run": {"schema": {"fields": fields(w)}, "jobComplete": True,
                                       "totalBytesProcessed": "1000"},
                           "trial_run": {"schema": {"fields": fields(w)}, "jobComplete": True,
                                         "totalRows": "3"}}
               for w in plan["worksheets"] if w["status"] == "to_check"}
    chk = checks.judge(plan, results)
    out = build.build(inv, q, chk, "demo-billing", cat)
    assert out["outcomes"] == {"W": "migrated"}
    page = out["documents"]["files/index.html"]["text"]
    assert "Category on Detail" not in page         # nor does Tableau show anything for it
    assert '<p class="tek-note">Not drawn: Highlight on Tooltip.</p>' in page
    text = report.render(inv, cat, q, chk, {k: v for k, v in out.items() if k != "documents"})
    assert "Not drawn (TEK-N016): Category on Detail, Highlight on Tooltip." in text
    assert "A parameter on the Marks card is left out." in text


def test_custom_sql_parameters_become_dashboard_filters(tmp_path):
    """The list parameter is a list on the filter bar and the number a number
    box, each starting at its saved value; the stage 5 check runs the query
    at those values."""
    from exitkit import checks, params
    inv, _ = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                          relation=CUSTOM_SQL, parameters=CUSTOM_SQL_PARAMS, tables=CUSTOM_SQL_TABLES)
    cat = catalogue.build_catalogue(inv, {"schema_version": 1, "datasources": {"ds": {"tables": CUSTOM_SQL_TABLES}}})
    assert [p["name"] for p in cat["parameters"]] == ["Category", "Min sales"]
    ok, kept = params.filters(inv, cat)
    assert ok["category"]["control"]["kind"] == "list" and ok["category"]["default"] == "A"
    assert ok["min_sales"]["control"]["kind"] == "number" and ok["min_sales"]["default"] == 5
    assert kept == {}
    plan = checks.plan(inv, cat, query.build_queries(inv, cat), "billing")
    assert "category = 'A' AND sales >= (5.0)" in plan["worksheets"][0]["run_sql"]


def test_custom_sql_calling_a_table_function(tmp_path):
    """Custom SQL that passes parameters to a table function
    of the workbook's dataset. A free text too long for a viewer to type is
    written in at its saved value (and reported) instead of being a filter."""
    from exitkit import checks, params
    long_text = ",".join(["label#one"] * 20)
    rel = ("<relation connection='bq' name='Custom SQL Query' type='text'>"
           "SELECT * FROM `p.s.metrics`(&lt;[Parameters].[from_date]&gt;, "
           "SPLIT(&lt;[Parameters].[labels]&gt;, ','))</relation>")
    pars = ("<datasource hasconnection='false' inline='true' name='Parameters' version='18.1'>"
            "<column caption='from_date' datatype='date' name='[from_date]' param-domain-type='any' "
            "role='measure' type='quantitative' value='#2025-01-01#'><calculation class='tableau' "
            "formula='#2025-01-01#'/></column>"
            "<column caption='label_list' datatype='string' name='[labels]' param-domain-type='any' "
            f"role='measure' type='nominal' value='&quot;{long_text}&quot;'><calculation class='tableau' "
            f"formula='&quot;{long_text}&quot;'/></column></datasource>")
    inv, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                          relation=rel, parameters=pars, tables=CUSTOM_SQL_TABLES)
    assert w["status"] == "compiled", w["reason"]
    assert "`p.s.metrics`(DATE '{{from_date}}', SPLIT('{{labels}}', ','))" in w["sql"]
    cat = catalogue.build_catalogue(inv, {"schema_version": 1, "datasources": {"ds": {"tables": CUSTOM_SQL_TABLES}}})
    ok, kept = params.filters(inv, cat)
    assert ok["from_date"]["control"]["kind"] == "date" and ok["from_date"]["default"] == "2025-01-01"
    assert "signs a viewer cannot type" in kept["labels"]
    plan = checks.plan(inv, cat, query.build_queries(inv, cat), "billing")
    entry = plan["worksheets"][0]
    assert entry["status"] == "to_check", entry["reason"]
    assert entry["tables"] == ["p.s.metrics"]
    assert f"`p.s.metrics`(DATE '2025-01-01', SPLIT('{long_text}', ','))" in entry["run_sql"]

    # On the dashboard: the date is a filter, the text is written in.
    from exitkit import build
    fields = [{"name": c, "type": "STRING"} for c in entry["columns"]]
    judged = checks.judge(plan, {"W": {
        "dry_run": {"schema": {"fields": fields}, "jobComplete": True, "totalBytesProcessed": "1000"},
        "trial_run": {"schema": {"fields": fields}, "jobComplete": True, "totalRows": "1"}}})
    out = build.build(inv, query.build_queries(inv, cat), judged, "billing", cat)
    ds = next(v for k, v in out["documents"].items() if k.startswith("datasets/"))
    sql = ds["source"]["args"]["query"]
    assert f"`p.s.metrics`(DATE '{{{{from_date}}}}', SPLIT('{long_text}', ','))" in sql
    assert list(ds["source"]["rules"]) == ["from_date"]
    assert [f["blank"] for f in out["filters"]] == ["from_date"]
    assert "labels" in out["kept_at_saved_value"]


def test_custom_sql_angle_brackets_are_decoded():
    assert query.decode_custom_sql("SELECT a FROM t WHERE a >> 0 AND b << 2;") == \
        "SELECT a FROM t WHERE a > 0 AND b < 2"


def test_split_instance():
    assert query.split_instance("sum:sales:qk") == ("Sum", "sales")
    assert query.split_instance("tmn:order date:ok") == ("Month-Trunc", "order date")
    assert query.split_instance("region") == (None, "region")


# --- the demo workbook -----------------------------------------------------------

@pytest.fixture
def demo_queries():
    inv = parse.build_inventory(loader.load(ROOT / "tests" / "workbooks" / "demo_sales.twb"))
    schema = json.loads((ROOT / "tests" / "schemas" / "demo_sales.schema.json").read_text())
    return query.build_queries(inv, catalogue.build_catalogue(inv, schema))


def test_demo_golden(demo_queries):
    """Regenerate with compile.py and copy queries.json to tests/golden/."""
    from exitkit import canon
    assert canon.to_json(demo_queries) == \
        (GOLDEN / "demo_sales.queries.json").read_text(encoding="utf-8")


def test_demo_queries_parse_as_bigquery(demo_queries):
    compiled = [w for w in demo_queries["worksheets"] if w["status"] == "compiled"]
    assert compiled
    for w in compiled:
        sql = w["sql"].replace("{{", "").replace("}}", "")     # blanks are filled later
        tree = sqlglot.parse(sql, read="bigquery")
        assert len(tree) == 1 and tree[0].key in ("select", "with")


def test_every_worksheet_has_one_outcome(demo_queries):
    s = demo_queries["summary"]
    assert s["compiled"] + s["not_compiled"] + s["skipped"] == s["total"]
    assert s["total"] == len(demo_queries["worksheets"])


def test_same_input_same_output(demo_queries):
    from exitkit import canon
    inv = parse.build_inventory(loader.load(ROOT / "tests" / "workbooks" / "demo_sales.twb"))
    schema = json.loads((ROOT / "tests" / "schemas" / "demo_sales.schema.json").read_text())
    again = query.build_queries(inv, catalogue.build_catalogue(inv, schema))
    assert canon.to_json(again) == canon.to_json(demo_queries)


# --- ATTR and simple date parts ------------------------------------------------

def test_attr_is_the_value_only_where_all_rows_share_it(tmp_path):
    """ATTR(category) by category is the category. ATTR(region) by category is
    NULL, since each category has several regions (Tableau draws "*")."""
    inst = INSTANCES + (
        "<column-instance column='[category]' derivation='Attribute' name='[attr:category:nk]' "
        "pivot='key' type='nominal'/>"
        "<column-instance column='[region]' derivation='Attribute' name='[attr:region:nk]' "
        "pivot='key' type='nominal'/>")
    _, w = compile_book(tmp_path, rows="[ds].[none:category:nk]",
                        cols="[ds].[attr:category:nk] [ds].[attr:region:nk]".replace(" ", " + "),
                        instances=inst)
    assert w["status"] == "compiled", w["reason"]
    assert run(w["sql"]) == [("A", "A", None), ("B", "B", None)]


@pytest.mark.parametrize("derivation,prefix,kind,expect", [
    ("MY", "my", "DATE", "DATE_TRUNC(`d`, MONTH)"),
    ("MDY", "mdy", "TIMESTAMP", "DATE(`d`)"),
    ("Weekday", "wd", "DATE", "EXTRACT(DAYOFWEEK FROM `d`)"),
    ("Hour", "hr", "DATETIME", "EXTRACT(HOUR FROM `d`)"),
])
def test_date_parts(tmp_path, derivation, prefix, kind, expect):
    tableau = {"DATE": "date", "DATETIME": "datetime", "TIMESTAMP": "datetime"}[kind]
    cols = COLUMNS + f"<column name='[d]' datatype='{tableau}' role='dimension' type='ordinal'/>"
    inst = INSTANCES + (f"<column-instance column='[d]' derivation='{derivation}' "
                        f"name='[{prefix}:d:ok]' pivot='key' type='ordinal'/>")
    _, w = compile_book(tmp_path, rows=f"[ds].[{prefix}:d:ok]", cols="[ds].[sum:sales:qk]",
                        columns=cols, instances=inst,
                        tables={"orders": {"columns": ORDERS_SCHEMA | {"d": kind}}})
    assert w["status"] == "compiled", w["reason"]
    assert expect in w["sql"]
    sqlglot.parse_one(w["sql"], read="bigquery")


def test_hour_of_a_date_is_not_compiled(tmp_path):
    cols = COLUMNS + "<column name='[d]' datatype='date' role='dimension' type='ordinal'/>"
    inst = INSTANCES + "<column-instance column='[d]' derivation='Hour' name='[hr:d:ok]' pivot='key' type='ordinal'/>"
    _, w = compile_book(tmp_path, rows="[ds].[hr:d:ok]", cols="[ds].[sum:sales:qk]",
                        columns=cols, instances=inst,
                        tables={"orders": {"columns": ORDERS_SCHEMA | {"d": "DATE"}}})
    assert w["status"] == "not_compiled" and w["reason"]["code"] == "TEK-T102"


def test_numeric_bin(tmp_path):
    """Bins of 10, from a peg of 0. Sales 10, 20, 100, 5, 7, -3, 50, 0 fall in
    10, 20, 100, 0, 0, -10, 50, 0. Sum of sales per bin."""
    cols = COLUMNS + ("<column name='[sales (bin)]' datatype='integer' role='dimension' type='ordinal'>"
                      "<calculation class='bin' decimals='0' formula='[sales]' peg='0' size='10'/></column>")
    inst = INSTANCES + ("<column-instance column='[sales (bin)]' derivation='None' "
                        "name='[none:sales (bin):ok]' pivot='key' type='ordinal'/>")
    _, w = compile_book(tmp_path, rows="[ds].[none:sales (bin):ok]", cols="[ds].[sum:sales:qk]",
                        columns=cols, instances=inst)
    assert w["status"] == "compiled", w["reason"]
    got = {int(b): s for b, s in run(w["sql"])}
    assert got == {-10: -3.0, 0: 12.0, 10: 10.0, 20: 20.0, 50: 50.0, 100: 100.0}


# --- several measures and Measure Values -------------------------------------------

MV_INSTANCES = INSTANCES + ("<column-instance column='[order_id]' derivation='Count' "
                            "name='[cnt:order_id:qk]' pivot='key' type='quantitative'/>")


def measure_names_filter(*names):
    members = "".join(f"<groupfilter function='member' level='[:Measure Names]' "
                      f"member='&quot;[ds].[{n}]&quot;'/>" for n in names)
    return (f"<filter class='categorical' column='[ds].[:Measure Names]'>"
            f"<groupfilter function='union' user:op='manual'>{members}</groupfilter></filter>")


def test_measure_values_become_one_column_each(tmp_path):
    """Measure Values listing SUM(sales) and COUNT(order_id), by category.
    A: 10 + 100 + 7 - 3 + 0 = 114 over 5 orders. B: 20 + 5 + 50 = 75 over 3."""
    inv, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[:Measure Names]",
                          pane="<mark class='Text'/><encodings><text column='[ds].[Multiple Values]'/></encodings>",
                          instances=MV_INSTANCES,
                          filters=measure_names_filter("sum:sales:qk", "cnt:order_id:qk")
                          + "<manual-sort column='[ds].[:Measure Names]' direction='ASC'><dictionary>"
                            "<bucket>&quot;[ds].[sum:sales:qk]&quot;</bucket>"
                            "<bucket>&quot;[ds].[cnt:order_id:qk]&quot;</bucket></dictionary></manual-sort>")
    ws = inv["worksheets"][0]
    assert ws["parse_status"] == "ok", ws["blocking"]
    # The shelves name Measure Values on a card, as Tableau does.
    assert w["status"] == "compiled", w["reason"]
    assert [c["field"] for c in w["columns"]] == ["none:category:nk", "sum:sales:qk", "cnt:order_id:qk"]
    assert not [f for f in w["filters"] if f["field"] == ":Measure Names"]
    assert run(w["sql"]) == [("A", 114.0, 5), ("B", 75.0, 3)]


def test_measure_values_with_a_hidden_measure(tmp_path):
    """A list of two measures plus a hide filter on one of them, as Tableau
    writes it when a viewer hides a row of Measure Names: one column left."""
    hide = ("<filter class='categorical' column='[ds].[:Measure Names]' kind='hide'>"
            "<groupfilter function='except' user:ui-enumeration='exclusive'>"
            "<groupfilter function='level-members' level='[:Measure Names]'/>"
            "<groupfilter function='member' level='[:Measure Names]' "
            "member='&quot;[ds].[cnt:order_id:qk]&quot;'/></groupfilter></filter>")
    inv, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[:Measure Names]",
                          pane="<mark class='Text'/><encodings><text column='[ds].[Multiple Values]'/></encodings>",
                          instances=MV_INSTANCES,
                          filters=measure_names_filter("sum:sales:qk", "cnt:order_id:qk") + hide)
    ws = inv["worksheets"][0]
    assert ws["parse_status"] == "ok", ws["blocking"]
    assert [m["name"] for m in ws["measure_values"]] == ["sum:sales:qk"]
    assert w["status"] == "compiled", w["reason"]
    assert run(w["sql"]) == [("A", 114.0), ("B", 75.0)]


def test_measure_values_without_a_list_stays_blocked(tmp_path):
    inv, _ = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[Multiple Values]")
    assert "TEK-F023" in inv["worksheets"][0]["blocking"]


def test_two_measures_on_two_panes(tmp_path):
    """Two measures on rows give two panes in Tableau: no longer blocked."""
    inv, w = compile_book(tmp_path, rows="[ds].[sum:sales:qk] [ds].[cnt:order_id:qk]",
                          cols="[ds].[none:category:nk]", instances=MV_INSTANCES)
    assert inv["worksheets"][0]["parse_status"] == "ok"
    assert run(w["sql"]) == [(114.0, 5, "A"), (75.0, 3, "B")]


# --- Top N filters ------------------------------------------------------------------

def top(field, n, end="top", direction="DESC", by="SUM([sales])"):
    count = n if isinstance(n, int) else f"[Parameters].[{n}]"
    return (f"<filter class='categorical' column='[ds].[{field}]'>"
            f"<groupfilter count='{count}' end='{end}' function='end' units='records' "
            f"user:ui-marker='end' user:ui-top-by-field='true'>"
            f"<groupfilter direction='{direction}' expression='{by}' function='order' user:ui-marker='order'>"
            f"<groupfilter function='level-members' level='[{field}]'/></groupfilter></groupfilter></filter>")


def by_region(rows):
    return sorted(rows, key=lambda r: (r[0] is None, r[0] or ""))


def test_top_n(tmp_path):
    """SUM(sales) by region: West 105, NULL 57, East 27, O'Neil 0. Top 2: West and NULL."""
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=top("none:region:nk", 2))
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == [("West", 105.0), (None, 57.0)]


def test_bottom_n(tmp_path):
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=top("none:region:nk", 1, end="bottom"))
    assert run(w["sql"]) == [("O'Neil, \"x\"", 0.0)]


def test_top_n_is_worked_out_before_a_dimension_filter(tmp_path):
    """Top 2 is West and NULL whatever the other filters keep; excluding West
    afterwards leaves NULL alone (Tableau's order of operations)."""
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=top("none:region:nk", 2)
                        + categorical("none:region:nk", [f"{Q}West{Q}"], exclude=True))
    assert run(w["sql"]) == [(None, 57.0)]


def test_top_n_follows_a_context_filter(tmp_path):
    """With West excluded in context, Top 2 is chosen among the rest: NULL and East."""
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=top("none:region:nk", 2)
                        + categorical("none:region:nk", [f"{Q}West{Q}"], exclude=True, context=True))
    assert by_region(run(w["sql"])) == [("East", 27.0), (None, 57.0)]


def test_top_n_by_a_parameter(tmp_path):
    params = ("<datasource hasconnection='false' inline='true' name='Parameters' version='18.1'>"
              "<column caption='Top N' datatype='integer' name='[Parameter 1]' param-domain-type='range' "
              "role='measure' type='quantitative' value='2'><calculation class='tableau' formula='2'/>"
              "<range granularity='1' max='10' min='1'/></column></datasource>")
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=top("none:region:nk", "Parameter 1"), parameters=params)
    assert w["status"] == "compiled", w["reason"]
    assert "{{parameter_1}}" in w["sql"] and w["parameters"] == ["parameter_1"]
    assert run(w["sql"].replace("{{parameter_1}}", "1")) == [("West", 105.0)]


# --- more filter kinds ----------------------------------------------------------------

def test_range_of_values(tmp_path):
    """Regions from "East" to "Q", both kept: East and O'Neil (alphabetical). NULL is out."""
    flt = ("<filter class='categorical' column='[ds].[none:region:nk]'>"
           "<groupfilter from='&quot;East&quot;' function='range' level='[none:region:nk]' to='&quot;Q&quot;'/></filter>")
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]", filters=flt)
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == [("East", 27.0), ("O'Neil, \"x\"", 0.0)]


def test_exclude_null(tmp_path):
    flt = ("<filter class='categorical' column='[ds].[none:region:nk]'>"
           "<groupfilter function='except'><groupfilter function='level-members' level='[none:region:nk]'/>"
           "<groupfilter function='empty-level' member='[none:region:nk]'/></groupfilter></filter>")
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]", filters=flt)
    assert w["status"] == "compiled", w["reason"]
    assert None not in [r[0] for r in run(w["sql"])] and len(run(w["sql"])) == 3


def condition(field, expression):
    return (f"<filter class='categorical' column='[ds].[{field}]'>"
            f"<groupfilter expression='{expression}' function='filter' user:ui-marker='filter-by'>"
            f"<groupfilter function='level-members' level='[{field}]'/></groupfilter></filter>")


def test_condition_on_a_total(tmp_path):
    """Regions whose SUM(sales) > 50: West 105 and NULL 57. Worked out before
    the other filters, like Top N: excluding West afterwards leaves NULL."""
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=condition("none:region:nk", "SUM([sales]) &gt; 50"))
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == [("West", 105.0), (None, 57.0)]
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=condition("none:region:nk", "SUM([sales]) &gt; 50")
                        + categorical("none:region:nk", [f"{Q}West{Q}"], exclude=True))
    assert run(w["sql"]) == [(None, 57.0)]


def test_condition_on_the_field_itself(tmp_path):
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=condition("none:region:nk", "[region] = &quot;East&quot;"))
    assert w["status"] == "compiled", w["reason"]
    assert run(w["sql"]) == [("East", 27.0)]


def test_latest_value(tmp_path):
    """The latest region in sort order is West, whatever value was saved."""
    flt = ("<filter class='categorical' column='[ds].[none:region:nk]'>"
           "<groupfilter function='member' level='[none:region:nk]' member='&quot;East&quot;'/>"
           "<preset type='last-values'/></filter>")
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]", filters=flt)
    assert w["status"] == "compiled", w["reason"]
    assert run(w["sql"]) == [("West", 105.0)]


def test_crossjoin_of_everything_and_action_fields_do_not_filter(tmp_path):
    flt = ("<filter class='categorical' column='[ds].[none:region:nk]'>"
           "<groupfilter function='crossjoin'><groupfilter function='level-members' level='[none:region:nk]'/>"
           "<groupfilter function='level-members' level='[none:category:nk]'/></groupfilter></filter>"
           "<filter class='categorical' column='[ds].[Action (region,category)]'>"
           "<groupfilter function='crossjoin'><groupfilter function='member' level='[region]' member='&quot;x&quot;'/>"
           "</groupfilter></filter>")
    group = ("<group caption='Action (region,category)' hidden='true' name='[Action (region,category)]' "
             "name-style='unqualified' user:auto-column='sheet_link'><groupfilter function='crossjoin'>"
             "<groupfilter function='level-members' level='[region]'/>"
             "<groupfilter function='level-members' level='[category]'/></groupfilter></group>")
    inv, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[sum:sales:qk]",
                          filters=flt, ds_extra=group)
    assert w["status"] == "compiled", (w["reason"], inv["worksheets"][0]["blocking"])
    assert "TEK-N010" in inv["worksheets"][0]["notes"]
    assert run(w["sql"]) == [("A", 114.0), ("B", 75.0)]


# --- filter cards as dashboard filters ------------------------------------------------

def card(field, mode="checkdropdown"):
    return ("<dashboards><dashboard name='D'><size maxheight='800' maxwidth='1000' minheight='800' minwidth='1000'/>"
            "<zones><zone h='100000' id='1' type-v2='layout-basic' w='100000' x='0' y='0'>"
            "<zone h='50000' id='2' name='W' w='100000' x='0' y='0' />"
            f"<zone h='6000' id='3' mode='{mode}' name='W' param='[ds].[{field}]' type-v2='filter' "
            "w='20000' x='0' y='50000' /></zone></zones></dashboard></dashboards>")


def fill(sql, value):
    import re
    return re.sub(r"\{\{f_[a-z0-9_]+\}\}", value, sql)


@pytest.mark.parametrize("picked,expected", [
    ("", [("East", 27.0), ("O'Neil, \"x\"", 0.0), ("West", 105.0), (None, 57.0)]),   # every value
    ("A", [("East", 7.0), ("O'Neil, \"x\"", 0.0), ("West", 100.0), (None, 7.0)]),
    ("A,B", [("East", 27.0), ("O'Neil, \"x\"", 0.0), ("West", 105.0), (None, 57.0)]),
    ("B", [("East", 20.0), ("West", 5.0), (None, 50.0)]),
])
def test_a_filter_card_is_a_blank_the_page_fills(tmp_path, picked, expected):
    inv, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                          filters=categorical("none:category:nk", ['"A"']),
                          dashboards=card("none:category:nk"))
    assert w["status"] == "compiled", w["reason"]
    (c,) = w["controls"]
    assert c["default"] == ["A"] and c["one"] is False and c["label"] == "category"
    assert [f.get("blank") for f in w["filters"]] == [c["blank"]]
    assert by_region(run(fill(w["sql"], picked))) == by_region(expected)
    assert sorted(v for (v,) in run(c["values_sql"])) == ["A", "B"]


def test_a_one_value_card_saved_at_all(tmp_path):
    flt = ("<filter class='categorical' column='[ds].[none:category:nk]'>"
           "<groupfilter function='level-members' level='[none:category:nk]' user:ui-enumeration='all'/></filter>")
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=flt, dashboards=card("none:category:nk", "dropdown"))
    (c,) = w["controls"]
    assert c["one"] is True and c["default"] == ""


def test_a_card_has_a_pick_for_the_rows_with_no_value(tmp_path):
    """Tableau's "Null" in a card's list. Orders 5 and 7 have no region: 7 + 50."""
    shelves = {"rows": "[ds].[none:region:nk]", "cols": "[ds].[sum:sales:qk]"}
    none, everything = [(None, 57.0)], [("East", 27.0), ("O'Neil, \"x\"", 0.0), ("West", 105.0), (None, 57.0)]
    for exclude, saved, alone, with_east in (
            (False, ["%null%", '"East"'], none, [("East", 27.0), (None, 57.0)]),
            (True, ["%null%"], everything[:3], [("O'Neil, \"x\"", 0.0), ("West", 105.0)])):
        flt = categorical("none:region:nk", saved, exclude=exclude)
        _, fixed = compile_book(tmp_path, **shelves, filters=flt)
        _, w = compile_book(tmp_path, **shelves, filters=flt, dashboards=card("none:region:nk"))
        (c,) = w["controls"]
        assert c["default"] == (["~"] if exclude else ["East", "~"])
        assert by_region(run(fill(w["sql"], ",".join(c["default"])))) == by_region(run(fixed["sql"]))
        assert by_region(run(fill(w["sql"], "~"))) == by_region(alone)
        assert by_region(run(fill(w["sql"], "East,~"))) == by_region(with_east)
        assert by_region(run(fill(w["sql"], ""))) == by_region(everything)
    # Left out, a value: the rows with no value stay, as Tableau keeps them.
    assert by_region(run(fill(w["sql"], "East"))) == by_region(everything[1:])
    assert None in [v for (v,) in run(c["values_sql"])]


def test_a_card_takes_a_value_with_a_comma_and_quotes(tmp_path):
    """Such a value is sent as its bytes in hexadecimal, so it cannot end the
    text it is written in, nor be taken for two picks."""
    odd = "O'Neil, \"x\""
    code = "=" + odd.encode().hex()
    for exclude in (False, True):
        shelves = {"rows": "[ds].[none:region:nk]", "cols": "[ds].[sum:sales:qk]", "filters": categorical(
            "none:region:nk", ['&quot;O&apos;Neil, \\&quot;x\\&quot;&quot;'], exclude=exclude)}
        _, fixed = compile_book(tmp_path, **shelves)
        _, w = compile_book(tmp_path, **shelves, dashboards=card("none:region:nk"))
        (c,) = w["controls"]
        assert c["default"] == [code]
        assert by_region(run(fill(w["sql"], code))) == by_region(run(fixed["sql"]))
        both = by_region(run(fill(w["sql"], "East," + code)))
        assert both == by_region([(None, 57.0), ("West", 105.0)] if exclude else [("East", 27.0), (odd, 0.0)])
    assert sorted(v for (v,) in run(c["values_sql"]) if v) == ["East", odd, "West"]


def test_a_text_that_looks_like_a_pick_is_not_taken_for_one():
    """A region whose name is "~" or "=7e": "~" picks the rows with no value
    alone, and "=7e" the region named "~" alone. Found by review, after 0.6.2."""
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        _, w = compile_book(Path(d), rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                            filters=categorical("none:region:nk", ['"East"']), dashboards=card("none:region:nk"))
    sql = w["sql"].replace("`p.s.orders`", "(SELECT * REPLACE (CASE order_id WHEN 1 THEN '~' WHEN 2 THEN '=7e' "
                                           "ELSE region END AS region) FROM `p.s.orders`)")
    assert sorted(run(fill(sql, "~")), key=str) == [(None, 57.0)]
    assert run(fill(sql, "=7e")) == [("~", 10.0)]
    assert run(fill(sql, "=3d3765")) == [("=7e", 20.0)]
    assert sorted(r for r, _ in run(fill(sql, "East,=7e"))) == ["East", "~"]


def test_a_card_that_excludes_takes_the_values_to_leave_out(tmp_path):
    """Tableau ticks the values left out. At the saved ones the query gives
    what the fixed filter gives, rows with no value kept; with none left out,
    every row."""
    shelves = {"rows": "[ds].[none:region:nk]", "cols": "[ds].[sum:sales:qk]",
               "filters": categorical("none:category:nk", ['"A"'], exclude=True)}
    _, fixed = compile_book(tmp_path, **shelves)
    _, w = compile_book(tmp_path, **shelves, dashboards=card("none:category:nk"))
    (c,) = w["controls"]
    assert c["exclude"] is True and c["default"] == ["A"] and c["one"] is False
    assert by_region(run(fill(w["sql"], "A"))) == by_region(run(fixed["sql"]))
    assert by_region(run(fill(w["sql"], ""))) == by_region(
        [("East", 27.0), ("O'Neil, \"x\"", 0.0), ("West", 105.0), (None, 57.0)])
    assert by_region(run(fill(w["sql"], "A,B"))) == by_region(run(fixed["sql"].replace("('A')", "('A', 'B')")))
    # A card of one value has nothing to leave out: it stays as saved.
    _, one = compile_book(tmp_path, **shelves, dashboards=card("none:category:nk", "dropdown"))
    assert one["controls"] == [] and "{{" not in one["sql"]


def fill_each(sql, values):
    import re
    return re.sub(r"\{\{(f_[a-z0-9_]+)\}\}", lambda m: values[m.group(1).rsplit("_", 1)[-1]], sql)


def range_filter(field, lo=None, hi=None, included="in-range"):
    ends = "".join(f"<{k}>{v}</{k}>" for k, v in (("min", lo), ("max", hi)) if v is not None)
    return (f"<filter class='quantitative' column='[ds].[{field}]' included-values='{included}'>"
            f"{ends}</filter>")


@pytest.mark.parametrize("lo,hi,expected", [
    ("", "", [("East", 27.0), ("O'Neil, \"x\"", 0.0), ("West", 105.0), (None, 57.0)]),
    ("0", "", [("East", 30.0), ("O'Neil, \"x\"", 0.0), ("West", 105.0), (None, 57.0)]),
    ("5", "20", [("East", 30.0), ("West", 5.0), (None, 7.0)]),
    ("", "-1", [("East", -3.0)]),
    ("10.5", "", [("East", 20.0), ("West", 100.0), (None, 50.0)]),
])
def test_a_range_card_is_two_boxes(tmp_path, lo, hi, expected):
    """A range on the row's sales: an empty box is no limit on that side."""
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=range_filter("none:sales:qk", "0", "100"),
                        instances=INSTANCES + "<column-instance column='[sales]' derivation='None' "
                                              "name='[none:sales:qk]' pivot='key' type='quantitative'/>",
                        dashboards=card("none:sales:qk", "slider"))
    assert w["status"] == "compiled", w["reason"]
    (c,) = w["controls"]
    assert c["kind"] == "range" and c["default"] == ["0", "100"] and "values_sql" not in c
    got = run(fill_each(w["sql"], {"from": lo, "to": hi}))
    assert by_region(got) == by_region(expected)


def test_a_range_card_at_its_saved_ends_matches_the_fixed_filter(tmp_path):
    inst = INSTANCES + ("<column-instance column='[sales]' derivation='None' name='[none:sales:qk]' "
                        "pivot='key' type='quantitative'/>")
    args = dict(rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                filters=range_filter("none:sales:qk", "5", "60"), instances=inst)
    _, fixed = compile_book(tmp_path, **args)
    _, live = compile_book(tmp_path, **args, dashboards=card("none:sales:qk", "slider"))
    assert "{{" not in fixed["sql"] and live["controls"]
    assert by_region(run(fill_each(live["sql"], {"from": "5", "to": "60"}))) == by_region(run(fixed["sql"]))


def test_a_range_card_keeps_every_digit_of_a_real_end(tmp_path):
    """Tableau saves a real end as its double. The one just above 7 leaves the
    sales of 7 out; rounded to nine decimals it would let them in."""
    inst = INSTANCES + ("<column-instance column='[sales]' derivation='None' name='[none:sales:qk]' "
                        "pivot='key' type='quantitative'/>")
    args = dict(rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                filters=range_filter("none:sales:qk", "7.0000000000000009", "100"), instances=inst)
    _, fixed = compile_book(tmp_path, **args)
    _, live = compile_book(tmp_path, **args, dashboards=card("none:sales:qk", "slider"))
    (c,) = live["controls"]
    assert c["default"] == ["7.000000000000001", "100"]
    at_saved = by_region(run(fill_each(live["sql"], {"from": c["default"][0], "to": "100"})))
    assert at_saved == by_region(run(fixed["sql"])) == by_region([("East", 30.0), ("West", 100.0), (None, 50.0)])
    assert at_saved != by_region(run(fill_each(live["sql"], {"from": "7", "to": "100"})))


def test_a_card_on_a_true_or_false_field_is_a_list(tmp_path):
    """Sales of 20 and more: 20 (East), 100 (West), 50 (no region)."""
    calc = ("<column caption='big' name='[big]' datatype='boolean' role='dimension' type='nominal'>"
            "<calculation class='tableau' formula='[sales] &gt;= 20'/></column>")
    args = dict(rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]", columns=COLUMNS + calc,
                filters=categorical("none:big:nk", ["true"]),
                instances=INSTANCES + "<column-instance column='[big]' derivation='None' "
                                      "name='[none:big:nk]' pivot='key' type='nominal'/>")
    _, fixed = compile_book(tmp_path, **args)
    _, w = compile_book(tmp_path, **args, dashboards=card("none:big:nk"))
    assert w["status"] == "compiled", w["reason"]
    (c,) = w["controls"]
    assert c["default"] == ["true"]
    big = [("East", 20.0), ("West", 100.0), (None, 50.0)]
    assert by_region(run(fill(w["sql"], "true"))) == by_region(run(fixed["sql"])) == by_region(big)
    assert by_region(run(fill(w["sql"], "false"))) == by_region(
        [("East", 7.0), ("O'Neil, \"x\"", 0.0), ("West", 5.0), (None, 7.0)])
    assert sorted(v for (v,) in run(c["values_sql"])) == ["false", "true"]


def test_a_card_on_whole_numbers_is_a_list(tmp_path):
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=categorical("none:order_id:ok", ["1", "3"]),
                        instances=INSTANCES + "<column-instance column='[order_id]' derivation='None' "
                                              "name='[none:order_id:ok]' pivot='key' type='ordinal'/>",
                        dashboards=card("none:order_id:ok"))
    assert w["status"] == "compiled", w["reason"]
    (c,) = w["controls"]
    assert c["default"] == ["1", "3"]
    assert by_region(run(fill(w["sql"], "1,3"))) == by_region([("East", 10.0), ("West", 100.0)])
    assert sorted(v for (v,) in run(c["values_sql"])) == [str(i) for i in range(1, 9)]


def test_a_range_card_that_keeps_empty_values(tmp_path):
    """Customer ids 1 to 2, and the order with no customer: 10+20+100 (1), 5+7 (2), 50 (none)."""
    inst = INSTANCES + ("<column-instance column='[customer_id]' derivation='None' name='[none:customer_id:qk]' "
                        "pivot='key' type='quantitative'/>")
    args = dict(rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]", instances=inst,
                filters=range_filter("none:customer_id:qk", "1", "2", "in-range-or-null"))
    _, fixed = compile_book(tmp_path, **args)
    _, live = compile_book(tmp_path, **args, dashboards=card("none:customer_id:qk", "slider"))
    (c,) = live["controls"]
    assert c["default"] == ["1", "2"]
    expect = [("East", 30.0), ("West", 105.0), (None, 57.0)]
    assert by_region(run(fixed["sql"])) == by_region(expect)
    assert by_region(run(fill_each(live["sql"], {"from": "1", "to": "2"}))) == by_region(expect)
    # From customer 2 up, and still the order with no customer.
    assert by_region(run(fill_each(live["sql"], {"from": "2", "to": ""}))) == by_region(
        [("East", -3.0), ("O'Neil, \"x\"", 0.0), ("West", 5.0), (None, 57.0)])


# --- groups -------------------------------------------------------------------------

def group_column(bins, default=None):
    body = "".join(
        f"<bin default-name='false' value='{name}'>" + "".join(f"<value>{v}</value>" for v in values) + "</bin>"
        for name, values in bins)
    other = f" default='{default}'" if default else ""
    return (f"<column caption='Region group' datatype='string' name='[Region (group)]' role='dimension' type='nominal'>"
            f"<calculation class='categorical-bin' column='[region]'{other} new-bin='true'>{body}</calculation></column>")


GROUP_INST = INSTANCES + ("<column-instance column='[Region (group)]' derivation='None' "
                          "name='[none:Region (group):nk]' pivot='key' type='nominal'/>")


@pytest.mark.parametrize("default,expected", [
    # The other values keep their own names.
    (None, [("Coast", 132.0), ("No region", 57.0), ("O'Neil, \"x\"", 0.0)]),
    # Or all get the "Other" name.
    ("&quot;Other&quot;", [("Coast", 132.0), ("No region", 57.0), ("Other", 0.0)]),
])
def test_a_group(tmp_path, default, expected):
    cols = COLUMNS + group_column([("&quot;Coast&quot;", ["&quot;East&quot;", "&quot;West&quot;"]),
                                   ("&quot;No region&quot;", ["%null%"])], default)
    inv, w = compile_book(tmp_path, rows="[ds].[none:Region (group):nk]", cols="[ds].[sum:sales:qk]",
                          columns=cols, instances=GROUP_INST)
    assert not [f for f in inv["flags"] if f["code"] == "TEK-F025"]
    assert w["status"] == "compiled", w["reason"]
    assert sorted(run(w["sql"])) == sorted(expected)


def test_a_group_of_values_with_both_quotes(tmp_path):
    """O'Neil, "x" is one of the regions: both kinds of quote in one value."""
    cols = COLUMNS + group_column([("&quot;G&quot;", ["&quot;O&apos;Neil, \\&quot;x\\&quot;&quot;"])])
    _, w = compile_book(tmp_path, rows="[ds].[none:Region (group):nk]", cols="[ds].[sum:sales:qk]",
                        columns=cols, instances=GROUP_INST)
    assert w["status"] == "compiled", w["reason"]
    assert ("G", 0.0) in run(w["sql"])


def test_measure_names_on_colour_with_the_measures_on_the_shelves(tmp_path):
    """Measure Names only tells two measures already on the shelves apart."""
    inv, w = compile_book(tmp_path, rows="([ds].[sum:sales:qk] + [ds].[cnt:order_id:qk])",
                          cols="[ds].[none:category:nk]", instances=MV_INSTANCES,
                          pane="<mark class='Automatic'/><encodings><color column='[ds].[:Measure Names]'/></encodings>")
    assert inv["worksheets"][0]["blocking"] == [], inv["worksheets"][0]["blocking"]
    assert w["status"] == "compiled", w["reason"]
    assert run(w["sql"]) == [(114.0, 5, "A"), (75.0, 3, "B")]


def test_a_measure_names_filter_hides_a_measure_on_the_shelves(tmp_path):
    """Sales and the order count on rows; the Measure Names filter keeps sales only."""
    inv, w = compile_book(tmp_path, rows="([ds].[sum:sales:qk] + [ds].[cnt:order_id:qk])",
                          cols="[ds].[none:category:nk]", instances=MV_INSTANCES,
                          filters=measure_names_filter("sum:sales:qk"),
                          pane="<mark class='Automatic'/><encodings><color column='[ds].[:Measure Names]'/></encodings>")
    assert inv["worksheets"][0]["blocking"] == []
    assert w["status"] == "compiled", w["reason"]
    assert [c["field"] for c in w["columns"]] == ["sum:sales:qk", "none:category:nk"]
    assert run(w["sql"]) == [(114.0, "A"), (75.0, "B")]


# --- Top N among a chosen list, and combinations of values --------------------------

def member_xml(level, v):
    return f"<groupfilter function='member' level='[{level}]' member='{v}'/>"


def top_within(n, members, exclude=False):
    inner = "".join(member_xml("none:region:nk", m) for m in members)
    inner = f"<groupfilter function='union'>{inner}</groupfilter>" if len(members) > 1 else inner
    if exclude:
        inner = (f"<groupfilter function='except'><groupfilter function='level-members' "
                 f"level='[none:region:nk]'/>{inner}</groupfilter>")
    return ("<filter class='categorical' column='[ds].[none:region:nk]'>"
            f"<groupfilter count='{n}' end='top' function='end' units='records' user:ui-marker='end'>"
            "<groupfilter direction='DESC' expression='SUM([sales])' function='order' user:ui-marker='order'>"
            f"{inner}</groupfilter></groupfilter></filter>")


@pytest.mark.parametrize("members,exclude,expected", [
    # Top 1 of East and West: West (105).
    (["&quot;East&quot;", "&quot;West&quot;"], False, [("West", 105.0)]),
    # Top 1 of everything but West: Null (57), ahead of East (27).
    (["&quot;West&quot;"], True, [(None, 57.0)]),
    # Top 2 of East and O'Neil: both, though Null and West are bigger.
    (["&quot;East&quot;", "&quot;O&apos;Neil, \\&quot;x\\&quot;&quot;"], False,
     [("East", 27.0), ("O'Neil, \"x\"", 0.0)]),
])
def test_top_n_among_a_chosen_list(tmp_path, members, exclude, expected):
    n = 2 if len(expected) == 2 else 1
    inv, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                          filters=top_within(n, members, exclude))
    assert not [f for f in inv["flags"] if f["code"] == "TEK-F021"]
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == by_region(expected)


def pairs(mode, combos):
    boxes = "".join(f"<groupfilter function='crossjoin'>{member_xml('none:region:nk', r)}"
                    f"{member_xml('none:category:nk', c)}</groupfilter>" for r, c in combos)
    listed = f"<groupfilter function='union'>{boxes}</groupfilter>" if len(combos) > 1 else boxes
    col = f"[ds].[{'Exclusions' if mode == 'exclude' else 'Inclusions'} (region,category)]"
    if mode == "include":
        return f"<filter class='categorical' column='{col}'>{listed}</filter>"
    every = ("<groupfilter function='crossjoin'><groupfilter function='level-members' level='[none:region:nk]'/>"
             "<groupfilter function='level-members' level='[none:category:nk]'/></groupfilter>")
    return (f"<filter class='categorical' column='{col}'><groupfilter function='except'>{every}{listed}"
            "</groupfilter></filter>")


Q = "&quot;"


@pytest.mark.parametrize("mode,combos,expected", [
    # East with A (10, -3) and West with B (5).
    ("include", [(f"{Q}East{Q}", f"{Q}A{Q}"), (f"{Q}West{Q}", f"{Q}B{Q}")],
     [("A", "East", 7.0), ("B", "West", 5.0)]),
    # Everything but those two: East B, O'Neil A, West A, and both Null-region rows.
    ("exclude", [(f"{Q}East{Q}", f"{Q}A{Q}"), (f"{Q}West{Q}", f"{Q}B{Q}")],
     [("A", "O'Neil, \"x\"", 0.0), ("A", "West", 100.0), ("A", None, 7.0), ("B", "East", 20.0), ("B", None, 50.0)]),
    # A listed Null region is matched too.
    ("exclude", [("%null%", f"{Q}B{Q}")],
     [("A", "East", 7.0), ("A", "O'Neil, \"x\"", 0.0), ("A", "West", 100.0), ("A", None, 7.0),
      ("B", "East", 20.0), ("B", "West", 5.0)]),
])
def test_combinations_of_values(tmp_path, mode, combos, expected):
    inv, w = compile_book(tmp_path, rows="[ds].[none:category:nk] / [ds].[none:region:nk]",
                          cols="[ds].[sum:sales:qk]", filters=pairs(mode, combos))
    assert not [f for f in inv["flags"] if f["code"] in ("TEK-F021", "TEK-F001")], inv["flags"]
    assert w["status"] == "compiled", w["reason"]
    got = sorted(run(w["sql"]), key=lambda r: (r[0], r[1] is None, r[1] or ""))
    assert got == sorted(expected, key=lambda r: (r[0], r[1] is None, r[1] or ""))


# --- relative dates and date-and-time ranges ----------------------------------------

DATED_COLUMNS = ("<column name='[d]' datatype='date' role='dimension' type='ordinal'/>"
                 "<column name='[t]' datatype='datetime' role='dimension' type='ordinal'/>"
                 "<column name='[sales]' datatype='real' role='measure' type='quantitative'/>")
DATED_INST = ("<column-instance column='[sales]' derivation='Sum' name='[sum:sales:qk]' pivot='key' type='quantitative'/>"
              "<column-instance column='[d]' derivation='None' name='[none:d:qk]' pivot='key' type='quantitative'/>"
              "<column-instance column='[t]' derivation='None' name='[none:t:qk]' pivot='key' type='quantitative'/>")


def run_dated(sql, rows):
    """The SQL on a table of (d DATE, t DATETIME, sales), dates as offsets from today."""
    import datetime as dt
    today = dt.date.today()
    sql = sql.replace("`p.s.orders`", "orders")
    duck = sqlglot.transpile(sql, read="bigquery", write="duckdb")[0]
    con = duckdb.connect()
    con.execute("CREATE TABLE orders (d DATE, t TIMESTAMP, sales DOUBLE)")
    con.executemany("INSERT INTO orders VALUES (?, ?, ?)",
                    [(None if d is None else today + dt.timedelta(days=d), t, s) for d, t, s in rows])
    return con.execute(duck).fetchall()


def dated_book(tmp_path, filters, dashboards=""):
    return compile_book(tmp_path, rows="", cols="[ds].[sum:sales:qk]", filters=filters,
                        columns=DATED_COLUMNS, instances=DATED_INST, dashboards=dashboards,
                        tables={"orders": {"columns": {"d": "DATE", "t": "DATETIME", "sales": "FLOAT64"}}})


@pytest.mark.parametrize("attrs,expected", [
    # The last 7 days, today included, nothing after today: -6 .. 0.
    ("first-period='-6' include-future='false' include-null='false' last-period='0' period-type-v2='day'", 1 + 2 + 4),
    # The same, keeping empty dates.
    ("first-period='-6' include-future='false' include-null='true' last-period='0' period-type-v2='day'", 1 + 2 + 4 + 32),
    # Yesterday only.
    ("first-period='-1' include-future='true' include-null='false' last-period='-1' period-type-v2='day'", 2),
])
def test_relative_dates(tmp_path, attrs, expected):
    flt = f"<filter class='relative-date' column='[ds].[none:d:qk]' {attrs}/>"
    _, w = dated_book(tmp_path, flt)
    assert w["status"] == "compiled", w["reason"]
    rows = [(0, None, 1.0), (-1, None, 2.0), (-6, None, 4.0), (-7, None, 8.0), (1, None, 16.0), (None, None, 32.0)]
    assert run_dated(w["sql"], rows) == [(float(expected),)]


def test_a_relative_week_with_no_week_start_starts_on_sunday(tmp_path):
    flt = ("<filter class='relative-date' column='[ds].[none:d:qk]' first-period='-1' include-future='true' "
           "include-null='false' last-period='0' period-type-v2='week'/>")
    _, w = dated_book(tmp_path, flt)
    assert w["status"] == "compiled", w.get("reason")
    assert "WEEK(SUNDAY)" in w["sql"]


def test_the_week_start_follows_the_workbook_locale():
    assert parse.week_start_of("en_US") == "sunday" and parse.week_start_of("en_GB") == "monday"
    assert parse.week_start_of("fr-FR") == "monday" and parse.week_start_of("ja_JP") == "sunday"
    assert parse.week_start_of("zh_Hant_TW") == "sunday" and parse.week_start_of(None) is None


def test_a_date_and_time_range_card(tmp_path):
    import datetime as dt
    flt = range_filter("none:t:qk", "#2025-01-01 10:00:00#", "#2025-01-01 12:00:00#")
    _, w = dated_book(tmp_path, flt, card("none:t:qk", "slider").replace("[ds].[none:t:qk]", "[ds].[none:t:qk]"))
    assert w["status"] == "compiled", w["reason"]
    (c,) = w["controls"]
    assert c["type"] == "datetime" and c["default"] == ["2025-01-01T10:00:00", "2025-01-01T12:00:00"]
    # An end saved to the fraction of a second keeps it.
    _, part = dated_book(tmp_path, range_filter("none:t:qk", None, "#2025-01-01 12:00:00.200#"), card("none:t:qk", "slider"))
    assert part["controls"][0]["default"] == ["", "2025-01-01T12:00:00.200"]
    assert run_dated(fill_each(part["sql"], {"from": "", "to": "2025-01-01T12:00:00.200"}),
                     [(0, dt.datetime(2025, 1, 1, 12, 0, 0, 200000), 1.0), (0, dt.datetime(2025, 1, 1, 12, 0, 0, 201000), 2.0)]) == [(1.0,)]
    rows = [(0, dt.datetime(2025, 1, 1, 9, 59, 59), 1.0), (0, dt.datetime(2025, 1, 1, 10, 0, 0), 2.0),
            (0, dt.datetime(2025, 1, 1, 12, 0, 0), 4.0), (0, dt.datetime(2025, 1, 1, 12, 0, 1), 8.0)]
    sql = fill_each(w["sql"], {"from": "2025-01-01T10:00:00", "to": "2025-01-01T12:00:00"})
    assert run_dated(sql, rows) == [(6.0,)]
    assert run_dated(fill_each(w["sql"], {"from": "", "to": ""}), rows) == [(15.0,)]


# --- pages --------------------------------------------------------------------------

def paged_book(tmp_path, current, field="none:region:nk"):
    """A worksheet with pages, saved on one page (its window's current page)."""
    xml_window = (f"<windows><window class='worksheet' name='W'><viewpoint><current-page><multibucket>"
                  f"<bucket>{current}</bucket></multibucket></current-page></viewpoint></window></windows>"
                  if current is not None else "")
    return compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[sum:sales:qk]",
                        view_extra="", pages=f"<pages><column>[ds].[{field}]</column></pages>",
                        windows=xml_window)


@pytest.mark.parametrize("page,expected", [
    ("West", [("A", 100.0), ("B", 5.0)]),
    ("East", [("A", 7.0), ("B", 20.0)]),
])
def test_pages_are_a_choice_of_one_value(tmp_path, page, expected):
    inv, w = paged_book(tmp_path, "&quot;West&quot;")
    assert not [f for f in inv["flags"] if f["code"] == "TEK-F031"]
    assert w["status"] == "compiled", w["reason"]
    (c,) = w["controls"]
    assert c["one"] and c["all"] is False and c["default"] == "West"
    assert run(fill(w["sql"], page)) == expected
    assert sorted(v for (v,) in run(c["values_sql"]) if v) == ["East", "O'Neil, \"x\"", "West"]


def test_pages_with_no_saved_page_stay_blocked(tmp_path):
    inv, _ = paged_book(tmp_path, None)
    assert [f["detail"] for f in inv["flags"] if f["code"] == "TEK-F031"] == ["pages with no saved page"]


# --- sets that list their members ----------------------------------------------------

def set_xml(members, exclude=False):
    inner = "".join(member_xml("region", m) for m in members)
    inner = f"<groupfilter function='union'>{inner}</groupfilter>" if len(members) > 1 else inner
    if exclude:
        inner = f"<groupfilter function='except'><groupfilter function='level-members' level='[region]'/>{inner}</groupfilter>"
    return (f"<group caption='Coast' name='[Coast]' name-style='unqualified' user:ui-builder='filter-group'>"
            f"{inner}</group>")


SET_INST = INSTANCES + ("<column-instance column='[Coast]' derivation='InOut' name='[io:Coast:nk]' "
                        "pivot='key' type='nominal'/>")


@pytest.mark.parametrize("members,exclude,expected", [
    # In: East and West (27 + 105). Out: O'Neil and the Null region (0 + 57).
    (["&quot;East&quot;", "&quot;West&quot;"], False, [(False, 57.0), (True, 132.0)]),
    # A listed Null is in.
    (["&quot;East&quot;", "%null%"], False, [(False, 105.0), (True, 84.0)]),
    # Everything but West: a Null region is in, as it is not left out.
    (["&quot;West&quot;"], True, [(False, 105.0), (True, 84.0)]),
])
def test_a_listed_set_in_and_out(tmp_path, members, exclude, expected):
    inv, w = compile_book(tmp_path, rows="[ds].[io:Coast:nk]", cols="[ds].[sum:sales:qk]",
                          ds_extra=set_xml(members, exclude), instances=SET_INST)
    assert not [f for f in inv["flags"] if f["code"] in ("TEK-F025", "TEK-F022")], inv["flags"]
    assert w["status"] == "compiled", w["reason"]
    assert run(w["sql"]) == expected


def test_a_filter_on_a_set(tmp_path):
    flt = ("<filter class='categorical' column='[ds].[io:Coast:nk]'>"
           "<groupfilter function='member' level='[io:Coast:nk]' member='true'/></filter>")
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]", filters=flt,
                        ds_extra=set_xml(["&quot;East&quot;", "&quot;West&quot;"]), instances=SET_INST)
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == [("East", 27.0), ("West", 105.0)]


def top_set_xml(n, end="top", direction="DESC"):
    return (f"<group caption='Big regions' name='[Big]' name-style='unqualified' user:ui-builder='filter-group'>"
            f"<groupfilter count='{n}' end='{end}' function='end' units='records' user:ui-marker='end'>"
            f"<groupfilter direction='{direction}' expression='SUM([sales])' function='order' user:ui-marker='order'>"
            "<groupfilter function='level-members' level='[region]'/></groupfilter></groupfilter></group>")


TOP_SET_INST = INSTANCES + ("<column-instance column='[Big]' derivation='InOut' name='[io:Big:nk]' "
                            "pivot='key' type='nominal'/>")


@pytest.mark.parametrize("n,end,expected", [
    # Top 2 by sales: West (105) and the Null region (57) are in.
    (2, "top", [("East", False, 27.0), ("O'Neil, \"x\"", False, 0.0), ("West", True, 105.0), (None, True, 57.0)]),
    # Bottom 1: O'Neil (0).
    (1, "bottom", [("East", False, 27.0), ("O'Neil, \"x\"", True, 0.0), ("West", False, 105.0), (None, False, 57.0)]),
])
def test_a_top_n_set(tmp_path, n, end, expected):
    inv, w = compile_book(tmp_path, rows="[ds].[none:region:nk] / [ds].[io:Big:nk]", cols="[ds].[sum:sales:qk]",
                          ds_extra=top_set_xml(n, end), instances=TOP_SET_INST)
    assert not [f for f in inv["flags"] if f["code"] == "TEK-F025"], inv["flags"]
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == by_region(expected)


def test_a_filter_on_a_top_n_set_keeps_its_members(tmp_path):
    flt = ("<filter class='categorical' column='[ds].[io:Big:nk]'>"
           "<groupfilter function='member' level='[io:Big:nk]' member='true'/></filter>")
    _, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[sum:sales:qk]", filters=flt,
                        ds_extra=top_set_xml(2), instances=TOP_SET_INST)
    assert w["status"] == "compiled", w["reason"]
    # West (100 A, 5 B) and the Null region (7 A, 50 B).
    assert run(w["sql"]) == [("A", 107.0), ("B", 55.0)]


# --- sets by a condition, and sets made of other sets --------------------------------

def cond_set_xml(name, expression, null_out=False):
    inner = "<groupfilter function='level-members' level='[region]'/>"
    if null_out:
        inner = (f"<groupfilter function='except'>{inner}"
                 "<groupfilter function='member' level='[region]' member='%null%'/></groupfilter>")
    return (f"<group caption='{name}' name='[{name}]' name-style='unqualified' user:ui-builder='filter-group'>"
            f"<groupfilter expression='{expression}' function='filter' user:ui-marker='filter-by'>{inner}"
            "</groupfilter></group>")


def io(name):
    return f"<column-instance column='[{name}]' derivation='InOut' name='[io:{name}:nk]' pivot='key' type='nominal'/>"


@pytest.mark.parametrize("expression,null_out,inside", [
    # Sales of 50 or more: West (105) and the Null region (57).
    ("SUM([sales]) &gt;= 50.", False, {"West", None}),
    # The same with Null left out.
    ("SUM([sales]) &gt;= 50.", True, {"West"}),
    # Sales at or below 0: O'Neil (0).
    ("SUM([sales]) &lt;= 0.", False, {"O'Neil, \"x\""}),
])
def test_a_set_by_a_condition(tmp_path, expression, null_out, inside):
    inv, w = compile_book(tmp_path, rows="[ds].[none:region:nk] / [ds].[io:S:nk]", cols="[ds].[sum:sales:qk]",
                          ds_extra=cond_set_xml("S", expression, null_out), instances=INSTANCES + io("S"))
    assert not [f for f in inv["flags"] if f["code"] == "TEK-F025"], inv["flags"]
    assert w["status"] == "compiled", w["reason"]
    assert {r[0] for r in run(w["sql"]) if r[1]} == inside


@pytest.mark.parametrize("fn,inside", [
    ("union", {"West", None, "O'Neil, \"x\""}),
    ("intersection", set()),
    ("except", {"West", None}),
])
def test_a_set_made_of_two_sets(tmp_path, fn, inside):
    big = cond_set_xml("Big", "SUM([sales]) &gt;= 50.")
    small = cond_set_xml("Small", "SUM([sales]) &lt;= 0.")
    both = (f"<group caption='Both' name='[Both]' name-style='unqualified'><groupfilter function='{fn}'>"
            "<groupfilter field='[Big]' function='reference'/><groupfilter field='[Small]' function='reference'/>"
            "</groupfilter></group>")
    inv, w = compile_book(tmp_path, rows="[ds].[none:region:nk] / [ds].[io:Both:nk]", cols="[ds].[sum:sales:qk]",
                          ds_extra=big + small + both, instances=INSTANCES + io("Both"))
    assert not [f for f in inv["flags"] if f["code"] == "TEK-F025"], inv["flags"]
    assert w["status"] == "compiled", w["reason"]
    assert {r[0] for r in run(w["sql"]) if r[1]} == inside


# --- maps ---------------------------------------------------------------------------

GEO = "[ds].[Latitude (generated)]", "[ds].[Longitude (generated)]"


def geo_columns(role="[State].[Name]"):
    return COLUMNS.replace("<column name='[region]' datatype='string' role='dimension' type='nominal'/>",
                           f"<column name='[region]' datatype='string' role='dimension' type='nominal' "
                           f"semantic-role='{role}'/>")


def map_book(tmp_path, mark="Multipolygon", encodings="<lod column='[ds].[none:region:nk]'/>"
             "<color column='[ds].[sum:sales:qk]'/>", role="[State].[Name]", rows=GEO[0], cols=GEO[1]):
    return compile_book(tmp_path, rows=rows, cols=cols, columns=geo_columns(role),
                        pane=f"<mark class='{mark}'/><encodings>{encodings}</encodings>")


def test_a_filled_map_of_states(tmp_path):
    inv, w = map_book(tmp_path)
    assert inv["worksheets"][0]["blocking"] == [], inv["flags"]
    assert w["status"] == "compiled", w["reason"]
    assert w["map"]["kind"] == "places" and w["map"]["level"] == "us_state"
    assert w["map"]["geo"] == [{"alias": "region", "level": "us_state"}]
    assert sorted(c["alias"] for c in w["columns"]) == ["region", "sum_of_sales"]
    got = {r[1]: r[0] for r in run(w["sql"])}           # colour (sales), then detail (region)
    assert got == {"East": 27.0, "O'Neil, \"x\"": 0.0, "West": 105.0, None: 57.0}
    # The check reads the names the map will draw.
    assert sorted(v for (v,) in run(w["map"]["checks"][0]["sql"]) if v) == ["East", "O'Neil, \"x\"", "West"]


def test_a_map_of_cities(tmp_path):
    inv, w = map_book(tmp_path, role="[City].[Name]", mark="Automatic")
    assert inv["worksheets"][0]["blocking"] == [], inv["flags"]
    assert w["status"] == "compiled", w["reason"]
    assert w["map"]["level"] == "city" and w["map"]["geo"] == [{"alias": "region", "level": "city"}]
    assert w["map"]["defaults"] == {"country": None, "us_state": None}
    assert w["map"]["checks"][0]["level"] == "city"


def test_maps_of_other_places_stay_blocked(tmp_path):
    inv, _ = map_book(tmp_path, role="[AreaCode].[Name]")
    assert [f["detail"] for f in inv["flags"] if f["code"] == "TEK-F024"] == ["a map of places of kind AreaCode"]


@pytest.mark.parametrize("role,level", [("[ZipCode].[Name]", "zip"), ("[County].[Name]", "county")])
def test_maps_of_zip_codes_and_counties(tmp_path, role, level):
    _, w = map_book(tmp_path, role=role)
    assert w["status"] == "compiled", w["reason"]
    assert w["map"]["level"] == level and [c["level"] for c in w["map"]["checks"]] == [level]


@pytest.mark.parametrize("mark", ["Pie", "Heatmap", "Line", "Text"])
def test_maps_with_other_marks(tmp_path, mark):
    _, w = map_book(tmp_path, mark=mark)
    assert w["status"] == "compiled" and w["map"]["mark"] == mark, w["reason"]


def test_a_map_with_an_unknown_mark_stays_blocked(tmp_path):
    inv, _ = map_book(tmp_path, mark="GanttBar")
    assert [f["detail"] for f in inv["flags"] if f["code"] == "TEK-F024"] == ["a map with ganttbar marks"]


def test_a_map_for_each_value_of_another_field(tmp_path):
    _, w = map_book(tmp_path, rows=f"([ds].[none:category:nk] / {GEO[0]})")
    assert w["status"] == "compiled", w["reason"]
    assert w["map"]["by"] == {"rows": ["category"], "cols": []}


def test_a_map_with_a_number_on_rows_stays_blocked(tmp_path):
    inv, _ = map_book(tmp_path, rows=f"({GEO[0]} * [ds].[sum:sales:qk])")
    assert [f["detail"] for f in inv["flags"] if f["code"] == "TEK-F024"] == \
        ["a map with other fields on rows or columns"]


def test_regions_made_of_states_carry_their_states(tmp_path):
    """Regions are drawn as the outlines of the states in them."""
    columns = geo_columns().replace("name='[category]'", "name='[category]' aggregate-role-from='[region]'")
    inv, w = compile_book(tmp_path, rows=GEO[0], cols=GEO[1], columns=columns,
                          pane="<mark class='Multipolygon'/><encodings><lod column='[ds].[none:category:nk]'/>"
                               "<color column='[ds].[sum:sales:qk]'/></encodings>")
    assert w["status"] == "compiled", w["reason"]
    assert w["map"]["members"] == "places" and [c["alias"] for c in w["columns"]] == ["sum_of_sales", "category"]
    names = [c["alias"] for c in w["columns"]] + ["places"]
    assert {r[1]: r[2] for r in run(w["sql"])}["A"].split("\n")[0] == "East", names
    assert "East" in {v for (v,) in run(w["map"]["checks"][0]["sql"])}


def test_a_point_map_of_countries(tmp_path):
    inv, w = map_book(tmp_path, mark="Automatic", role="[Country].[ISO3166_2]",
                      encodings="<lod column='[ds].[none:region:nk]'/><size column='[ds].[sum:sales:qk]'/>")
    assert w["status"] == "compiled", w["reason"]
    assert w["map"]["level"] == "country" and w["map"]["mark"] == "Automatic"


def test_tableau_2020_filled_map_with_generated_outlines(tmp_path):
    """Newer Tableau keeps a filled map's outlines as a geometry encoding."""
    inv, w = map_book(tmp_path, mark="Automatic",
                      encodings="<lod column='[ds].[none:region:nk]'/><color column='[ds].[none:category:nk]'/>"
                                "<geometry column='[ds].[Geometry (generated)]'/>")
    assert inv["worksheets"][0]["blocking"] == [], inv["flags"]
    assert w["map"]["mark"] == "Multipolygon" and w["status"] == "compiled", w["reason"]


def test_a_map_of_shapes_from_a_spatial_file_stays_blocked(tmp_path):
    inv, _ = map_book(tmp_path, encodings="<lod column='[ds].[none:region:nk]'/>"
                                          "<geometry column='[ds].[clct:Geometry:nk]'/>")
    assert "a map of shapes from a spatial file" in [f["detail"] for f in inv["flags"] if f["code"] == "TEK-F024"]


# --- statistics, a condition with a list, a set on the Filters shelf ---------------

@pytest.mark.parametrize("derivation,expected", [
    ("Stdev", {"A": 43.5}),        # A: 10, 100, 7, -3, 0 (statistics.stdev: 43.47)
    ("Var", {"A": 1889.7}),        # statistics.variance: 1889.7
])
def test_standard_deviation_and_variance(tmp_path, derivation, expected):
    prefix = {"Stdev": "stdev", "Var": "var"}[derivation]
    inst = INSTANCES + (f"<column-instance column='[sales]' derivation='{derivation}' "
                        f"name='[{prefix}:sales:qk]' pivot='key' type='quantitative'/>")
    _, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols=f"[ds].[{prefix}:sales:qk]", instances=inst)
    assert w["status"] == "compiled", w["reason"]
    got = {c: round(v, 1) for c, v in run(w["sql"]) if c == "A"}
    assert got == expected


def test_a_condition_among_chosen_values(tmp_path):
    """Regions with sales over 10, among East and O'Neil: East (27) only."""
    flt = ("<filter class='categorical' column='[ds].[none:region:nk]'>"
           "<groupfilter expression='SUM([sales]) &gt; 10' function='filter' user:ui-marker='filter-by'>"
           "<groupfilter function='union'>"
           "<groupfilter function='member' level='[none:region:nk]' member='&quot;East&quot;'/>"
           "<groupfilter function='member' level='[none:region:nk]' member='&quot;O&apos;Neil, \\&quot;x\\&quot;&quot;'/>"
           "</groupfilter></groupfilter></filter>")
    inv, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]", filters=flt)
    assert not [f for f in inv["flags"] if f["code"] == "TEK-F021"]
    assert w["status"] == "compiled", w["reason"]
    assert run(w["sql"]) == [("East", 27.0)]


def test_a_set_on_the_filters_shelf_keeps_its_members(tmp_path):
    flt = "<filter class='categorical' column='[ds].[Coast]'/>"
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]", filters=flt,
                        ds_extra=set_xml(["&quot;East&quot;", "&quot;West&quot;"]), instances=SET_INST)
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == [("East", 27.0), ("West", 105.0)]


def test_a_filter_with_no_rule_on_another_field_is_not_compiled(tmp_path):
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters="<filter class='categorical' column='[ds].[none:category:nk]'/>")
    assert w["status"] == "not_compiled" and "not a set" in w["reason"]["detail"]


def test_a_card_changes_only_the_sheet_it_belongs_to(tmp_path):
    # The card is sheet X's filter: W's own filter on the same field stays
    # at its saved picks, as in Tableau.
    other = card("none:category:nk").replace("mode='checkdropdown' name='W'", "mode='checkdropdown' name='X'")
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        filters=categorical("none:category:nk", ['"A"']), dashboards=other)
    assert w["status"] == "compiled", w["reason"]
    assert w["controls"] == [] and "{{" not in w["sql"]


def test_cards_of_two_sheets_have_blanks_of_their_own():
    zones = [{"type": "worksheet", "name": "A"}, {"type": "worksheet", "name": "B"},
             {"type": "filter", "name": "A", "field": {"datasource": "ds", "name": "f"}, "mode": "checkdropdown"},
             {"type": "filter", "name": None, "field": {"datasource": "ds", "name": "g"}, "mode": ""}]
    got = query._controls({"dashboards": [{"name": "D", "zones": zones}], "worksheets": []})
    assert got["A"] == {("ds", "f"): "checkdropdown", ("ds", "g"): ""}
    assert got["B"] == {("ds", "g"): ""}          # a card that names no sheet: every sheet shown
    assert got[query.SHARED] == {("ds", "f"): "checkdropdown", ("ds", "g"): ""}


def test_a_card_changes_the_sheets_its_author_chose():
    """"Apply to selected worksheets": the sheets of one group, and no other."""
    ref = {"datasource": "ds", "name": "f"}
    sheets = [{"name": n, "filters": [{"field": ref, "group": g}]} for n, g in (("A", "2"), ("B", "2"), ("C", "3"), ("D", None))]
    zones = [{"type": "filter", "name": "A", "field": ref, "mode": "checkdropdown"}]
    got = query._controls({"dashboards": [{"name": "Board", "zones": zones}], "worksheets": sheets})
    assert {n for n in got if n != query.SHARED} == {"A", "B"}


def test_a_card_on_a_shared_filter_changes_the_sheets_that_share_it(tmp_path):
    # "All using this data source": one filter state, so the card of any
    # sheet changes this one too, even though it names another sheet.
    only_a = categorical("none:category:nk", ['"A"'])
    shared = ("<shared-views><shared-view name='ds'><datasources><datasource name='ds'/></datasources>"
              f"<datasource-dependencies datasource='ds'>{INSTANCES}</datasource-dependencies>"
              f"{only_a}</shared-view></shared-views>")
    other = card("none:category:nk").replace("mode='checkdropdown' name='W'", "mode='checkdropdown' name='X'")
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]",
                        dashboards=shared + other)
    assert w["status"] == "compiled", w["reason"]
    (c,) = w["controls"]
    assert [f["origin"] for f in w["filters"]] == ["shared"] and w["filters"][0]["control"]
    assert by_region(run(fill(w["sql"], "B"))) == by_region([("East", 20.0), ("West", 5.0), (None, 50.0)])


# --- pivots (columns to rows) ------------------------------------------------

PIVOT = """<relation name='Pivot' type='pivot'>
    <columns><column datatype='string' name='Pivot Field Names'/>
      <column datatype='string' name='Pivot Field Values'/></columns>
    <tag name='Pivot Field Names'><value name='[region]'/><value name='[category]'/></tag>
    <groups><group name='Pivot Field Values'>
      <field name='[orders].[region]'/><field name='[orders].[category]'/></group></groups>
    {inner}
  </relation>"""
PIVOT_COLUMNS = COLUMNS + """
  <column name='[Pivot Field Names]' datatype='string' role='dimension' type='nominal'/>
  <column name='[Pivot Field Values]' datatype='string' role='dimension' type='nominal'/>
"""
PIVOT_INSTANCES = INSTANCES + """
  <column-instance column='[Pivot Field Names]' derivation='None' name='[none:Pivot Field Names:nk]' pivot='key' type='nominal'/>
  <column-instance column='[Pivot Field Values]' derivation='None' name='[none:Pivot Field Values:nk]' pivot='key' type='nominal'/>
"""


def test_a_pivot_turns_columns_into_rows(tmp_path):
    """region and category turned into rows: each order twice. A Null value
    keeps its row: orders 5 and 7 have no region, 7 + 50 = 57."""
    _, w = compile_book(tmp_path, rows="[ds].[none:Pivot Field Names:nk]/[ds].[none:Pivot Field Values:nk]",
                        cols="[ds].[sum:sales:qk]", relation=PIVOT.format(inner=ONE_TABLE),
                        columns=PIVOT_COLUMNS, instances=PIVOT_INSTANCES)
    assert w["status"] == "compiled", w["reason"]
    assert "UNPIVOT INCLUDE NULLS" in w["sql"]
    got = sorted(run(w["sql"]), key=lambda r: (r[0], r[1] or ""))
    assert got == [("category", "A", 114.0), ("category", "B", 75.0),
                   ("region", None, 57.0), ("region", "East", 27.0),
                   ("region", "O'Neil, \"x\"", 0.0), ("region", "West", 105.0)]


def test_a_pivot_counts_its_rows(tmp_path):
    # Number of Records counts the rows after the pivot: 8 orders, twice.
    cols = PIVOT_COLUMNS + "<column name='[Number of Records]' datatype='integer' role='measure' type='quantitative'><calculation class='tableau' formula='1'/></column>"
    inst = PIVOT_INSTANCES + "<column-instance column='[Number of Records]' derivation='Sum' name='[sum:Number of Records:qk]' pivot='key' type='quantitative'/>"
    _, w = compile_book(tmp_path, rows="[ds].[none:Pivot Field Names:nk]", cols="[ds].[sum:Number of Records:qk]",
                        relation=PIVOT.format(inner=ONE_TABLE), columns=cols, instances=inst)
    assert w["status"] == "compiled", w["reason"]
    assert sorted(run(w["sql"])) == [("category", 8), ("region", 8)]


@pytest.mark.parametrize("change,why", [
    (lambda x: x.replace(ONE_TABLE, JOINED.format(kind="inner")), "joined"),
    (lambda x: x.replace("<value name='[category]'/>", ""), None),
])
def test_a_pivot_this_cannot_do_is_refused(tmp_path, change, why):
    _, w = compile_book(tmp_path, rows="[ds].[none:Pivot Field Values:nk]", cols="[ds].[sum:sales:qk]",
                        relation=change(PIVOT.format(inner=ONE_TABLE)), columns=PIVOT_COLUMNS,
                        instances=PIVOT_INSTANCES, tables={"orders": {"columns": ORDERS_SCHEMA},
                                                           "customers": {"columns": CUSTOMERS_SCHEMA}})
    assert w["status"] != "compiled"
    if why:
        assert why in json.dumps(w["reason"])


def test_a_pivot_of_columns_of_different_types_says_why(tmp_path):
    inv, w = compile_book(tmp_path, rows="[ds].[none:Pivot Field Values:nk]", cols="[ds].[sum:sales:qk]",
                          relation=PIVOT.format(inner=ONE_TABLE).replace("[orders].[category]", "[orders].[sales]"),
                          columns=PIVOT_COLUMNS, instances=PIVOT_INSTANCES)
    assert w["status"] != "compiled"
    cat = catalogue.build_catalogue(inv, {"schema_version": 1,
                                          "datasources": {"ds": {"tables": {"orders": {"columns": ORDERS_SCHEMA}}}}})
    (f,) = [f for f in cat["fields"] if f["column"] == "Pivot Field Values"]
    assert f["reason"]["code"] == "TEK-T007"


def test_a_pivot_asks_for_the_turned_columns_types(tmp_path):
    inv, _ = compile_book(tmp_path, rows="[ds].[none:Pivot Field Values:nk]", cols="[ds].[sum:sales:qk]",
                          relation=PIVOT.format(inner=ONE_TABLE), columns=PIVOT_COLUMNS,
                          instances=PIVOT_INSTANCES)
    needs = catalogue.schema_needs(inv)["datasources"]["ds"]["tables"]
    assert list(needs) == ["orders"] and {"region", "category"} <= set(needs["orders"]["columns"])


# --- totals of level of detail values (FIXED, INCLUDE, EXCLUDE) ------------------

LOD_COLUMNS = COLUMNS + """
  <column caption='Region Sales' name='[Calc_rs]' datatype='real' role='measure' type='quantitative'>
    <calculation class='tableau' formula='{ FIXED [region] : SUM([sales]) }'/></column>
  <column caption='Per Customer' name='[Calc_inc]' datatype='real' role='measure' type='quantitative'>
    <calculation class='tableau' formula='{ INCLUDE [customer_id] : SUM([sales]) }'/></column>
  <column caption='Without Category' name='[Calc_exc]' datatype='real' role='measure' type='quantitative'>
    <calculation class='tableau' formula='{ EXCLUDE [category] : SUM([sales]) }'/></column>
  <column caption='Row Mix' name='[Calc_mix]' datatype='real' role='measure' type='quantitative'>
    <calculation class='tableau' formula='[sales] - { INCLUDE [customer_id] : SUM([sales]) }'/></column>
  <column caption='Inside' name='[Calc_in]' datatype='real' role='measure' type='quantitative'>
    <calculation class='tableau' formula='AVG({ INCLUDE [customer_id] : SUM([sales]) })'/></column>
  <column caption='Share' name='[Calc_share]' datatype='real' role='measure' type='quantitative'>
    <calculation class='tableau' formula='SUM([sales]) - AVG({ EXCLUDE [category] : SUM([sales]) })'/></column>
"""
LOD_INSTANCES = INSTANCES + "".join(
    f"<column-instance column='[{c}]' derivation='{d}' name='[{p}:{c}:qk]' pivot='key' type='quantitative'/>"
    for c in ("Calc_rs", "Calc_inc", "Calc_exc", "Calc_mix", "Calc_in", "Calc_share", "Calc_cs")
    for d, p in (("Sum", "sum"), ("Avg", "avg"), ("User", "usr"), ("Count", "cnt"), ("Attribute", "attr")))


def lod_book(tmp_path, rows, cols, filters=""):
    return compile_book(tmp_path, rows=rows, cols=cols, filters=filters,
                        columns=LOD_COLUMNS, instances=LOD_INSTANCES)[1]


def test_a_coarser_fixed_is_shown_once_per_mark(tmp_path):
    """SUM of a region total in a region-and-category view: Tableau ignores
    the SUM when the expression is coarser than the view, so East and A
    (orders 1 and 6) shows East's 27, not 54."""
    w = lod_book(tmp_path, "[ds].[none:region:nk]/[ds].[none:category:nk]", "[ds].[sum:Calc_rs:qk]")
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == by_region([
        (None, "A", 57.0), (None, "B", 57.0), ("East", "A", 27.0), ("East", "B", 27.0),
        ("O'Neil, \"x\"", "A", 0.0), ("West", "A", 105.0), ("West", "B", 105.0)])


@pytest.mark.parametrize("filters,expected", [
    # Per customer within each region, then the average of those:
    # East: customer 1 -> 30, 3 -> -3 -> 13.5. West: 1 -> 100, 2 -> 5 -> 52.5.
    # No region: 2 -> 7, no customer -> 50 -> 28.5. O'Neil: 3 -> 0.
    ("", [(None, 28.5), ("East", 13.5), ("O'Neil, \"x\"", 0.0), ("West", 52.5)]),
    # INCLUDE is worked out after dimension filters: without B,
    # East: 1 -> 10, 3 -> -3 -> 3.5. West: 1 -> 100. No region: 2 -> 7.
    (categorical("none:category:nk", [f"{Q}B{Q}"], exclude=True),
     [(None, 7.0), ("East", 3.5), ("O'Neil, \"x\"", 0.0), ("West", 100.0)]),
])
def test_include_totals_at_its_grain(tmp_path, filters, expected):
    w = lod_book(tmp_path, "[ds].[none:region:nk]", "[ds].[avg:Calc_inc:qk]", filters)
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == by_region(expected)


def test_include_next_to_an_ordinary_total(tmp_path):
    w = lod_book(tmp_path, "[ds].[none:region:nk]", "[ds].[sum:sales:qk]/[ds].[avg:Calc_inc:qk]")
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == by_region([
        (None, 57.0, 28.5), ("East", 27.0, 13.5), ("O'Neil, \"x\"", 0.0, 0.0), ("West", 105.0, 52.5)])


def test_include_with_no_dimension_in_the_view(tmp_path):
    # Per customer over every order: 1 -> 130, 2 -> 12, 3 -> -3, none -> 50.
    w = lod_book(tmp_path, "", "[ds].[avg:Calc_inc:qk]")
    assert w["status"] == "compiled", w["reason"]
    assert run(w["sql"]) == [(47.25,)]


@pytest.mark.parametrize("total", ["sum", "attr"])      # ATTR is Tableau's default for EXCLUDE
def test_exclude_leaves_a_dimension_out(tmp_path, total):
    """Each region's total over the categories the filter keeps, shown on
    every mark of the region: without B, East is 10 - 3 = 7."""
    w = lod_book(tmp_path, "[ds].[none:region:nk]/[ds].[none:category:nk]", f"[ds].[{total}:Calc_exc:qk]",
                 categorical("none:category:nk", [f"{Q}B{Q}"], exclude=True))
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == by_region([
        (None, "A", 7.0), ("East", "A", 7.0), ("O'Neil, \"x\"", "A", 0.0), ("West", "A", 100.0)])


def test_a_total_of_include_written_in_a_formula(tmp_path):
    # AVG({INCLUDE ...}) in the formula: the same as AVG on the shelf.
    w = lod_book(tmp_path, "[ds].[none:region:nk]", "[ds].[usr:Calc_in:qk]")
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == by_region(
        [(None, 28.5), ("East", 13.5), ("O'Neil, \"x\"", 0.0), ("West", 52.5)])


def test_a_mark_against_its_region_with_exclude(tmp_path):
    """SUM(sales) - AVG({EXCLUDE [category] : SUM(sales)}): each mark less
    its region's total. East and A: 7 - 27."""
    w = lod_book(tmp_path, "[ds].[none:region:nk]/[ds].[none:category:nk]", "[ds].[usr:Calc_share:qk]")
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == by_region([
        (None, "A", -50.0), (None, "B", -7.0), ("East", "A", -20.0), ("East", "B", -7.0),
        ("O'Neil, \"x\"", "A", 0.0), ("West", "A", -5.0), ("West", "B", -100.0)])


@pytest.mark.parametrize("rows,cols,filters", [
    ("[ds].[none:region:nk]", "[ds].[sum:Calc_mix:qk]", ""),        # INCLUDE beside a row value
    ("[ds].[none:region:nk]", "[ds].[cnt:Calc_rs:qk]", ""),         # COUNT of a value as coarse as the view
])
def test_include_where_its_grain_is_not_tested_is_refused(tmp_path, rows, cols, filters):
    w = lod_book(tmp_path, rows, cols, filters)
    assert w["status"] != "compiled"


def test_attr_of_a_finer_fixed_is_empty_where_it_differs(tmp_path):
    # ATTR of a per-customer total by region: East has customers 1 (130)
    # and 3 (-3), so no single value; West has 1 (130) and 2 (12) too;
    # O'Neil has only customer 3.
    w = lod_book(tmp_path, "[ds].[none:region:nk]", "[ds].[attr:Calc_cs:qk]")
    assert w["status"] == "compiled", w["reason"]
    assert by_region(run(w["sql"])) == by_region(
        [(None, None), ("East", None), ("O'Neil, \"x\"", -3.0), ("West", None)])


def test_a_join_on_constants():
    # Tableau's join calculation 1 = 1 (every row with every row), and a
    # column against a fixed value.
    cond = {"op": "AND", "args": [
        {"op": "=", "args": [{"op": "1"}, {"op": "1"}]},
        {"op": "=", "args": [{"op": "[b].[state]"}, {"op": '"Washington"'}]}]}
    assert query._join_condition(cond, {"a", "b"}) == "(1 = 1) AND (`b`.`state` = 'Washington')"
    with pytest.raises(query.NotCompiled):
        query._join_condition({"op": "=", "args": [{"op": "[c].[x]"}, {"op": "1"}]}, {"a", "b"})


@pytest.mark.parametrize("mode", ["table", "column", "row"])
def test_percentage_of(tmp_path, mode):
    # Category on rows, region on columns, sales as text.
    inv, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[none:region:nk]",
                          pane="<mark class='Text'/><encodings><text column='[ds].[sum:sales:qk]'/></encodings>",
                          pages=f"<percentages enabled='true' mode='{mode}'/>")
    assert w["status"] == "compiled", w["reason"]
    got = {(c, r): v for c, r, v in run(w["sql"])}
    sales = {}
    for _, r, c, _, v in ORDERS:
        sales[(c, r)] = sales.get((c, r), 0) + v
    def share(keep):
        tot = {}
        for k, v in sales.items():
            tot[keep(k)] = tot.get(keep(k), 0) + v
        return {k: (v / tot[keep(k)] if tot[keep(k)] else None) for k, v in sales.items()}
    want = share({"table": lambda k: 0, "column": lambda k: k[1], "row": lambda k: k[0]}[mode])
    assert got == pytest.approx(want)


def test_percentage_of_an_average_is_refused(tmp_path):
    avg = "<column-instance column='[sales]' derivation='Avg' name='[avg:sales:qk]' pivot='key' type='quantitative'/>"
    inv, w = compile_book(tmp_path, rows="[ds].[none:category:nk]", cols="[ds].[avg:sales:qk]",
                          instances=INSTANCES + avg, pages="<percentages enabled='true' mode='table'/>")
    assert w["status"] == "not_compiled" and "percentages of Avg" in w["reason"]["detail"]


def test_a_filter_on_a_comparison_is_kept_in_parentheses(tmp_path):
    """`a = b IN (TRUE)` is a syntax error in BigQuery (DuckDB reads it as
    (a = b) IN (TRUE)). Found on a Superstore workbook's filter on
    YEAR([Order Date]) = [Year], 16 December 2026."""
    from exitkit import catalogue, query
    from test_real_forms import book
    calc = ("<column caption='big' name='[big]' datatype='boolean' role='dimension' type='nominal'>"
            "<calculation class='tableau' formula='[n] = 2'/></column>")
    inst = "<column-instance column='[big]' derivation='None' name='[none:big:nk]' pivot='key' type='nominal'/>"
    flt = ("<filter class='categorical' column='[ds].[none:big:nk]'>"
           "<groupfilter function='member' level='[none:big:nk]' member='true' "
           "user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate'/></filter>")
    inv, _ = book(tmp_path, columns=calc, deps=inst, view_extra=flt)
    schema = {"schema_version": 1, "datasources": {"ds": {"tables": {"t": {"columns": {
        "a": "STRING", "n": "INT64"}}}}}}
    w = query.build_queries(inv, catalogue.build_catalogue(inv, schema))["worksheets"][0]
    assert w["status"] == "compiled", w.get("reason")
    assert "(`n` = 2) IN (TRUE)" in w["sql"]


def test_a_month_year_filter_saved_as_a_number(tmp_path):
    """A discrete Month / Year keeps July 2021 as 202107 (seen in a public
    Superstore workbook)."""
    cols = COLUMNS + "<column name='[d]' datatype='date' role='dimension' type='ordinal'/>"
    inst = INSTANCES + "<column-instance column='[d]' derivation='MY' name='[my:d:ok]' pivot='key' type='ordinal'/>"
    flt = ("<filter class='categorical' column='[ds].[my:d:ok]'><groupfilter function='member' level='[my:d:ok]' "
           "member='202107' user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate'/></filter>")
    _, w = compile_book(tmp_path, rows="[ds].[my:d:ok]", cols="[ds].[sum:sales:qk]", columns=cols, instances=inst,
                        filters=flt, tables={"orders": {"columns": ORDERS_SCHEMA | {"d": "DATE"}}})
    assert w["status"] == "compiled", w.get("reason")
    assert "DATE_TRUNC(`d`, MONTH) IN (DATE '2021-07-01')" in w["sql"]


# --- unions, FIXED of FIXED, sets by a row's condition, more functions ------------------------

def calculation(formula, kind="real", name="calc"):
    column = (f"<column name='[{name}]' datatype='{kind}' role='measure' type='quantitative'>"
              f"<calculation class='tableau' formula='{formula}'/></column>")
    instance = (f"<column-instance column='[{name}]' derivation='User' name='[usr:{name}:qk]' "
                "pivot='key' type='quantitative'/>")
    return COLUMNS + column, INSTANCES + instance


def test_a_union_puts_tables_together_by_column_name(tmp_path):
    union = ("<relation all='true' name='both' type='union'>"
             "<relation connection='bq' name='orders' table='[s].[orders]' type='table'/>"
             "<relation connection='bq' name='orders1' table='[s].[orders]' type='table'/></relation>")
    inv, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]", relation=union,
                          tables={"both/orders": {"columns": ORDERS_SCHEMA}, "both/orders1": {"columns": ORDERS_SCHEMA}})
    assert w["status"] == "compiled", (inv["flags"], w["reason"])
    assert "FULL OUTER UNION ALL BY NAME" in w["sql"]
    got = dict(run(w["sql"].replace("FULL OUTER UNION", "UNION")))      # as DuckDB writes the same
    assert got["West"] == 210.0 and got["East"] == 54.0


def test_a_column_of_a_union_takes_the_widest_kind():
    rel = {"type": "union", "name": "u", "relations": [{"type": "table", "name": "a"}, {"type": "table", "name": "b"}]}
    ds = {"connection": {"relation": rel}}
    got = catalogue._union_tables(ds, {"u/a": {"columns": {"x": "INT64", "y": "STRING", "z": "DATE"}},
                                       "u/b": {"columns": {"X": "FLOAT64", "y": "INT64"}}})
    assert got["u"]["columns"] == {"Table Name": "STRING", "x": "FLOAT64", "y": catalogue.MIXED, "z": "DATE"}


@pytest.mark.parametrize("formula,want", [
    # One value for each region and category, then their average: not one for each order.
    ("AVG({FIXED [region]: MAX({FIXED [region], [category]: SUM([sales])})})", None),
    ("MAX({FIXED : AVG({FIXED [region], [category]: SUM([sales])})})", "average"),
])
def test_a_fixed_total_of_another(tmp_path, formula, want):
    columns, instances = calculation(formula)
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[usr:calc:qk]",
                        columns=columns, instances=instances)
    assert w["status"] == "compiled", w["reason"]
    groups = {}
    for _id, region, category, _customer, sales in ORDERS:
        groups.setdefault((region, category), []).append(sales)
    sums = {k: sum(x for x in v if x is not None) if any(x is not None for x in v) else None for k, v in groups.items()}
    got = dict(run(w["sql"]))
    if want == "average":
        known = [v for v in sums.values() if v is not None]
        assert got["West"] == pytest.approx(sum(known) / len(known))
    else:
        assert got["West"] == pytest.approx(max(v for (r, _), v in sums.items() if r == "West" and v is not None))


@pytest.mark.parametrize("formula,sql", [
    ("REGEXP_MATCH([region], '^W')", "REGEXP_CONTAINS(`region`, '^W')"),
    ("REGEXP_EXTRACT([region], '(\\d+)')", "REGEXP_EXTRACT(`region`, '(\\\\d+)')"),
    ("REGEXP_REPLACE([region], '(a)b', '$1c')", "REGEXP_REPLACE(`region`, '(a)b', '\\\\1c')"),
    ("CHAR(10)", "CHR(10)"), ("PROPER([region])", "INITCAP(`region`)"), ("RANDOM()", "RAND()"),
    ("MAKETIME(1, 2, 3)", "SAFE.DATETIME(1899, 1, 1, 1, 2, 3)"),
    ("CORR([sales], [order_id])", "CORR(`sales`, `order_id`)"),
    ("__CONDSET([region], [region] = 'West', 1)", "(`region` IS NOT NULL AND COALESCE(`region` = 'West', FALSE))"),
])
def test_more_functions(formula, sql):
    kinds = {"region": "string", "sales": "real", "order_id": "integer"}
    tr = rules.Translator({n: rules.Column(f"`{n}`", k, "X") for n, k in kinds.items()}, {"f": formula}, {})
    assert tr.field("f", rules.Context()).text == sql


def test_a_set_by_another_fields_condition_stays_refused():
    tr = rules.Translator({n: rules.Column(f"`{n}`", "string", "STRING") for n in "ab"},
                          {"f": "__CONDSET([a], [b] = 'x', 0)"}, {})
    with pytest.raises(rules.Untranslatable, match="not on a total"):
        tr.field("f", rules.Context())


# --- found by review before 0.6.0 ----------------------------------------------------------

def test_a_union_leaves_out_a_column_whose_types_do_not_go_together(tmp_path):
    union = ("<relation all='true' name='both' type='union'>"
             "<relation connection='bq' name='orders' table='[s].[orders]' type='table'/>"
             "<relation connection='bq' name='old' table='[s].[customers]' type='table'/></relation>")
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]", relation=union,
                        tables={"both/orders": {"columns": ORDERS_SCHEMA},
                                "both/old": {"columns": ORDERS_SCHEMA | {"order_id": "STRING"}}})
    assert w["status"] == "compiled", w["reason"]
    assert w["sql"].count("SELECT * EXCEPT (`order_id`), ") == 2


def test_a_formula_of_constants_with_aggregate_measures_off_is_not_a_total(tmp_path):
    columns, instances = calculation("1 + 2")
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[usr:calc:qk]", columns=columns,
                        instances=instances, view_extra="", pane="<mark class='Automatic'/>")
    assert "MAX(1 + 2)" in w["sql"]
    xml_off = (tmp_path / "w.twb").read_text().replace("<aggregation value='true'/>", "<aggregation value='false'/>")
    (tmp_path / "w.twb").write_text(xml_off)
    inv = parse.build_inventory(loader.load(tmp_path / "w.twb"))
    cat = catalogue.build_catalogue(inv, {"schema_version": 1, "datasources": {"ds": {"tables": {
        "orders": {"columns": ORDERS_SCHEMA}}}}})
    off = query.build_queries(inv, cat)["worksheets"][0]
    assert off["status"] == "compiled" and "(1 + 2) AS" in off["sql"].replace("1 + 2 AS", "(1 + 2) AS") \
        and "MAX(" not in off["sql"]
    assert len(run(off["sql"])) == len(ORDERS)          # a mark for each row


def test_a_number_a_sheet_is_only_sorted_by_is_in_the_catalogue(tmp_path):
    sort = "<computed-sort column='[ds].[none:region:nk]' direction='DESC' using='[ds].[avg:sales:qk]'/>"
    inst = INSTANCES + ("<column-instance column='[sales]' derivation='Avg' name='[avg:sales:qk]' "
                        "pivot='key' type='quantitative'/>")
    columns = COLUMNS + "<column name='[other]' datatype='real' role='measure' type='quantitative'/>"
    _, w = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:order_id:qk]", view_extra=sort,
                        instances=inst + "<column-instance column='[order_id]' derivation='Sum' "
                        "name='[sum:order_id:qk]' pivot='key' type='quantitative'/>", columns=columns)
    assert w["status"] == "compiled", w["reason"]
    assert [x["sorts"] for x in w["sorters"]] == ["region"]


# --- found by the comparison with Tableau's files, after 0.6.0 -------------------------------

@pytest.mark.parametrize("saved,short", [("2.7000000000000002", "2.7"), ("5.8149999999999995", "5.8149999999999995"),
                                         ("670.80999999999995", "670.81"), ("1e-7", "0.0000001"), ("abc", "abc")])
def test_a_real_number_saved_with_every_digit_is_the_same_number_at_its_shortest(saved, short):
    assert query._shortest(saved) == short
    assert short == "abc" or float(saved) == float(short)
