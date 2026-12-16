"""Tableau's relationships (DESIGN.md 7.5): each measure over its own table.

The numbers are checked against Tableau's in tests/test_truth.py (R1-R3 of
the session of 15 December 2026). These pin down the SQL and what is
refused: orders -> customers -> regions, two steps from orders to regions.
"""

import pytest

from exitkit import catalogue, loader, parse, query

duckdb = pytest.importorskip("duckdb")

NS = "xmlns:user='http://www.tableausoftware.com/xml/user'"
TABLES = {"orders": {"order_id": "INT64", "customer_id": "INT64", "sales": "FLOAT64", "kind": "STRING"},
          "customers": {"id": "INT64", "segment": "STRING", "region_id": "INT64"},
          "regions": {"rid": "INT64", "region": "STRING"}}
LOCAL = {"orders": "o", "customers": "c", "regions": "r"}
SCHEMA = {"schema_version": 1, "datasources": {"ds": {"tables": {
    t: {"columns": cols} for t, cols in TABLES.items()}}}}
DATA = {"orders": [(1, 1, 10.0, "a"), (2, 1, 20.0, "b"), (3, 2, 5.0, "a"), (4, None, 7.0, "a"), (5, 9, 1.0, "b")],
        "customers": [(1, "Retail", 1), (2, "Corporate", 2), (3, "Retail", 1)],
        "regions": [(1, "North"), (2, "South")]}


def workbook(tmp_path, deps, rows, cols, filters="", extra_columns=""):
    metas = "".join(
        f"<metadata-record class='column'><remote-name>{c}</remote-name><local-name>[{c}]</local-name>"
        f"<parent-name>[{t}]</parent-name><local-type>{'string' if k == 'STRING' else 'real'}</local-type>"
        "</metadata-record>"
        for t, cols_ in TABLES.items() for c, k in cols_.items())
    rels = "".join(f"<relation connection='bq' name='{t}' table='[p.s].[{t}]' type='table'/>" for t in TABLES)
    objs = "".join(f"<object caption='{t}' id='{t}_ID'><properties context=''><relation connection='bq' "
                   f"name='{t}' table='[p.s].[{t}]' type='table'/></properties></object>" for t in TABLES)
    rel = ("<relationship><expression op='='><expression op='[{a}]'/><expression op='[{b}]'/></expression>"
           "<first-end-point object-id='{x}_ID'/><second-end-point object-id='{y}_ID'/></relationship>")
    graph = (f"<object-graph><objects>{objs}</objects><relationships>"
             + rel.format(a="customer_id", b="id", x="orders", y="customers")
             + rel.format(a="region_id", b="rid", x="customers", y="regions")
             + "</relationships></object-graph>")
    cols_xml = "".join(f"<column name='[{c}]' datatype='{'string' if k == 'STRING' else 'real'}' "
                       f"role='{'measure' if c == 'sales' else 'dimension'}' "
                       f"type='{'quantitative' if c == 'sales' else 'nominal'}'/>"
                       for cols_ in TABLES.values() for c, k in cols_.items())
    count = ("<column caption='customers' datatype='table' name='[__tableau_internal_object_id__].[customers_ID]' "
             "role='measure' type='quantitative'/>")
    xml = f"""<workbook {NS} version='18.1'><datasources><datasource name='ds' inline='true'>
<connection class='federated'><named-connections><named-connection name='bq'>
<connection class='bigquery' CATALOG='p' schema='s' connection-dialect='google-sql'/></named-connection>
</named-connections><relation type='collection'>{rels}</relation><metadata-records>{metas}</metadata-records>
</connection>{cols_xml}{count}{extra_columns}{graph}</datasource></datasources>
<worksheets><worksheet name='W'><table><view><datasources><datasource name='ds'/></datasources>
<datasource-dependencies datasource='ds'>{deps}</datasource-dependencies>{filters}
<aggregation value='true'/></view><panes><pane><mark class='Automatic'/></pane></panes>
<rows>{rows}</rows><cols>{cols}</cols></table></worksheet></worksheets></workbook>"""
    path = tmp_path / "w.twb"
    path.write_text(xml, encoding="utf-8")
    inv = parse.build_inventory(loader.load(path))
    return query.build_queries(inv, catalogue.build_catalogue(inv, SCHEMA))["worksheets"][0]


def inst(col, derivation="None", short="none", typ="nominal"):
    return (f"<column-instance column='[{col}]' derivation='{derivation}' name='[{short}:{col}:nk]' "
            f"pivot='key' type='{typ}'/>")


SALES = "<column-instance column='[sales]' derivation='Sum' name='[sum:sales:qk]' pivot='key' type='quantitative'/>"
COUNT = ("<column-instance column='[__tableau_internal_object_id__].[customers_ID]' derivation='Count' "
         "name='[__tableau_internal_object_id__].[cnt:customers_ID:qk]' pivot='key' type='quantitative'/>")


def run(sql):
    con = duckdb.connect()
    con.execute("CREATE SCHEMA s")
    con.execute("CREATE MACRO safe_divide(a, b) AS CASE WHEN b = 0 THEN NULL ELSE a / b END")
    for t, cols in TABLES.items():
        kinds = {"INT64": "BIGINT", "FLOAT64": "DOUBLE", "STRING": "VARCHAR"}
        con.execute(f"CREATE TABLE s.{t} ({', '.join(f'{c} {kinds[k]}' for c, k in cols.items())})")
        con.executemany(f"INSERT INTO s.{t} VALUES ({', '.join('?' * len(cols))})", DATA[t])
    for t in TABLES:
        sql = sql.replace(f"`p.s.{t}`", f"s.{t}")
    return sorted(con.execute(sql.replace("`", '"')).fetchall(), key=str)


def test_a_measure_by_a_dimension_of_a_related_table(tmp_path):
    w = workbook(tmp_path, SALES + inst("segment"), "[ds].[none:segment:nk]", "[ds].[sum:sales:qk]")
    assert w["status"] == "compiled", w.get("reason")
    # Orders with no customer, or one not in customers, keep their sales.
    assert run(w["sql"]) == sorted([("Corporate", 5.0), ("Retail", 30.0), (None, 8.0)], key=str)


def test_measures_of_two_tables_side_by_side(tmp_path):
    w = workbook(tmp_path, SALES + COUNT + inst("segment"), "[ds].[none:segment:nk]",
                 "([ds].[sum:sales:qk] + [ds].[__tableau_internal_object_id__].[cnt:customers_ID:qk])")
    assert w["status"] == "compiled", w.get("reason")
    assert "UNION ALL" in w["sql"]
    # Customer 3 has no orders: still counted. The orders with no customer: 0 customers.
    assert run(w["sql"]) == sorted([("Corporate", 5.0, 1), ("Retail", 30.0, 2), (None, 8.0, 0)], key=str)


def test_a_measure_repeats_for_each_value_of_a_related_dimension(tmp_path):
    # Customers counted by the kind of their orders: customer 1 is in a and b.
    w = workbook(tmp_path, COUNT + inst("kind"), "[ds].[none:kind:nk]",
                 "[ds].[__tableau_internal_object_id__].[cnt:customers_ID:qk]")
    assert w["status"] == "compiled", w.get("reason")
    assert run(w["sql"]) == sorted([("a", 2), ("b", 1), (None, 1)], key=str)


def test_dimensions_only_are_the_values_that_exist_together(tmp_path):
    w = workbook(tmp_path, inst("segment") + inst("kind"), "([ds].[none:segment:nk] / [ds].[none:kind:nk])", "")
    assert w["status"] == "compiled", w.get("reason")
    assert run(w["sql"]) == sorted([("Corporate", "a"), ("Retail", "a"), ("Retail", "b")], key=str)


def test_a_filter_on_the_measure_s_own_table(tmp_path):
    flt = ("<filter class='categorical' column='[ds].[none:kind:nk]'><groupfilter function='member' "
           "level='[none:kind:nk]' member='&quot;a&quot;'/></filter>")
    w = workbook(tmp_path, SALES + inst("segment") + inst("kind"), "[ds].[none:segment:nk]",
                 "[ds].[sum:sales:qk]", flt)
    assert w["status"] == "compiled", w.get("reason")
    assert run(w["sql"]) == sorted([("Corporate", 5.0), ("Retail", 10.0), (None, 7.0)], key=str)


def test_a_table_two_steps_away(tmp_path):
    """Sales by region, orders -> customers -> regions: customers 1 and 3
    are North (orders 10 + 20), 2 South (5); the orders of no customer, or
    of one not in the table, have no region (7 + 1). 17 public sheets."""
    w = workbook(tmp_path, SALES + inst("region"), "[ds].[none:region:nk]", "[ds].[sum:sales:qk]")
    assert w["status"] == "compiled", w.get("reason")
    assert sorted(run(w["sql"]), key=str) == sorted([("North", 30.0), ("South", 5.0), (None, 8.0)], key=str)


def test_dimensions_two_steps_apart(tmp_path):
    """Only dimensions: the kinds of order and regions that go together."""
    w = workbook(tmp_path, inst("kind") + inst("region"), "([ds].[none:kind:nk] / [ds].[none:region:nk])", "")
    assert w["status"] == "compiled", w.get("reason")
    assert sorted(run(w["sql"]), key=str) == sorted([("a", "North"), ("a", "South"), ("b", "North")], key=str)


def test_a_filter_two_steps_away(tmp_path):
    """Sales by kind, only orders of customers in the North: 10 (a), 20 (b)."""
    flt = ("<filter class='categorical' column='[ds].[none:region:nk]'><groupfilter function='member' "
           "level='[none:region:nk]' member='&quot;North&quot;'/></filter>")
    w = workbook(tmp_path, SALES + inst("kind") + inst("region"), "[ds].[none:kind:nk]", "[ds].[sum:sales:qk]", flt)
    assert w["status"] == "compiled", w.get("reason")
    assert sorted(run(w["sql"]), key=str) == [("a", 10.0), ("b", 20.0)]


def test_a_filter_on_a_related_table_not_in_the_view(tmp_path):
    # Customers by segment, kept to those with an order of kind a.
    flt = ("<filter class='categorical' column='[ds].[none:kind:nk]'><groupfilter function='member' "
           "level='[none:kind:nk]' member='&quot;a&quot;'/></filter>")
    w = workbook(tmp_path, COUNT + inst("segment") + inst("kind"), "[ds].[none:segment:nk]",
                 "[ds].[__tableau_internal_object_id__].[cnt:customers_ID:qk]", flt)
    assert w["status"] == "compiled", w.get("reason")
    assert "EXISTS" in w["sql"]
    assert run(w["sql"]) == sorted([("Corporate", 1), ("Retail", 1)], key=str)


def test_a_table_calculation_on_relationships(tmp_path):
    pct = ("<column-instance column='[sales]' derivation='Sum' name='[pcto:sum:sales:qk]' pivot='key' "
           "type='quantitative'><table-calc ordering-type='Columns' type='PctTotal'/></column-instance>")
    w = workbook(tmp_path, pct + inst("segment"), "[ds].[none:segment:nk]", "[ds].[pcto:sum:sales:qk]")
    assert w["status"] == "compiled", w.get("reason")
    got = dict(run(w["sql"]))
    assert got == pytest.approx({"Corporate": 5 / 43, "Retail": 30 / 43, None: 8 / 43})


def test_columns_keep_the_view_s_order(tmp_path):
    w = workbook(tmp_path, SALES + inst("segment"), "[ds].[sum:sales:qk]", "[ds].[none:segment:nk]")
    assert [c["role"] for c in w["columns"]] == ["measure", "dimension"]
    assert run(w["sql"]) == sorted([(5.0, "Corporate"), (30.0, "Retail"), (8.0, None)], key=str)


def test_a_top_n_on_relationships(tmp_path):
    # Top 1 segment by sales: Retail (30), worked out across the relationship.
    top = ("<filter class='categorical' column='[ds].[none:segment:nk]'><groupfilter count='1' end='top' "
           "function='end' units='records' user:ui-marker='end' user:ui-top-by-field='true'>"
           "<groupfilter direction='DESC' expression='SUM([sales])' function='order' user:ui-marker='order'>"
           "<groupfilter function='level-members' level='[none:segment:nk]'/></groupfilter></groupfilter></filter>")
    w = workbook(tmp_path, SALES + inst("segment"), "[ds].[none:segment:nk]", "[ds].[sum:sales:qk]", top)
    assert w["status"] == "compiled", w.get("reason")
    assert run(w["sql"]) == [("Retail", 30.0)]


def test_a_filter_on_a_total_on_relationships(tmp_path):
    """Sales by segment (Corporate 5, Retail 30, none 8), totals of 8 and
    more kept: over the marks, as Tableau filters measures."""
    flt = ("<filter class='quantitative' column='[ds].[sum:sales:qk]' included-values='in-range'>"
           "<min>8</min></filter>")
    w = workbook(tmp_path, SALES + inst("segment"), "[ds].[none:segment:nk]", "[ds].[sum:sales:qk]", flt)
    assert w["status"] == "compiled", w.get("reason")
    assert sorted(run(w["sql"]), key=str) == sorted([("Retail", 30.0), (None, 8.0)], key=str)


def test_a_filter_on_a_parameter_test_on_relationships(tmp_path):
    """A field made of no column (1 = 1): true for every row of every table."""
    calc = ("<column caption='always' name='[always]' datatype='boolean' role='dimension' type='nominal'>"
            "<calculation class='tableau' formula='1 = 1'/></column>")
    flt = ("<filter class='categorical' column='[ds].[none:always:nk]'><groupfilter function='member' "
           "level='[none:always:nk]' member='true'/></filter>")
    w = workbook(tmp_path, SALES + inst("segment") + inst("always"), "[ds].[none:segment:nk]",
                 "[ds].[sum:sales:qk]", flt, extra_columns=calc)
    assert w["status"] == "compiled", w.get("reason")
    assert sorted(run(w["sql"]), key=str) == sorted([("Corporate", 5.0), ("Retail", 30.0), (None, 8.0)], key=str)


def test_a_level_of_detail_expression_on_one_table_of_the_model(tmp_path):
    """Every field of the sheet is of orders: Tableau reads orders alone.
    Sales per customer, {FIXED [customer_id]: SUM([sales])}: 30, 5, 7 (no
    customer) and 1; averaged by kind over those customers: a 14, b 15.5."""
    calc = ("<column caption='per customer' name='[pc]' datatype='real' role='measure' type='quantitative'>"
            "<calculation class='tableau' formula='{FIXED [customer_id]: SUM([sales])}'/></column>")
    avg = "<column-instance column='[pc]' derivation='Avg' name='[avg:pc:qk]' pivot='key' type='quantitative'/>"
    w = workbook(tmp_path, avg + inst("kind"), "[ds].[none:kind:nk]", "[ds].[avg:pc:qk]", extra_columns=calc)
    assert w["status"] == "compiled", w.get("reason")
    assert "customers" not in w["sql"] and "regions" not in w["sql"]
    assert sorted(run(w["sql"]), key=str) == [("a", 14.0), ("b", 15.5)]
