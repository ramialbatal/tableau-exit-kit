"""Blends (DESIGN.md 7.6): two data sources on one sheet, joined on their
active links. Worked out by hand on small tables, run in DuckDB."""
import pytest

from exitkit import catalogue, loader, parse, query

duckdb = pytest.importorskip("duckdb")

NS = "xmlns:user='http://www.tableausoftware.com/xml/user'"

# Orders (primary): region, segment, sales. Targets (secondary): region,
# owner, target; the West target is in two rows, and North has no orders.
ORDERS = [("East", "A", 10), ("East", "B", 5), ("West", "A", 7), (None, "A", 1)]
TARGETS = [("East", "Ann", 20), ("West", "Bo", 3), ("West", "Cy", 4), ("North", "Di", 9)]


def source(name, table, cols):
    columns = "".join(f"<column name='[{c}]' datatype='{t}' role='{r}' type='{k}'{cap}/>"
                      for c, t, r, k, cap in cols)
    return (f"<datasource name='{name}' caption='{name}' inline='true'><connection class='federated'>"
            f"<named-connections><named-connection name='bq'><connection class='bigquery' CATALOG='p' "
            f"schema='s' connection-dialect='google-sql'/></named-connection></named-connections>"
            f"<relation connection='bq' name='{table}' table='[s].[{table}]' type='table'/></connection>"
            f"{columns}</datasource>")


ORDERS_COLS = [("region", "string", "dimension", "nominal", " caption='Region'"),
               ("segment", "string", "dimension", "nominal", ""),
               ("sales", "integer", "measure", "quantitative", "")]
TARGETS_COLS = [("area", "string", "dimension", "nominal", " caption='Region'"),
                ("owner", "string", "dimension", "nominal", ""),
                ("target", "integer", "measure", "quantitative", "")]
SCHEMA = {"schema_version": 1, "datasources": {
    "o": {"tables": {"orders": {"columns": {"region": "STRING", "segment": "STRING", "sales": "INT64"}}}},
    "g": {"tables": {"targets": {"columns": {"area": "STRING", "owner": "STRING", "target": "INT64"}}}}}}


def blended(tmp_path, rows, cols, deps, order=("o", "g"), extra=""):
    xml = (f"<workbook {NS} version='18.1'><datasources>"
           f"{source('o', 'orders', ORDERS_COLS)}{source('g', 'targets', TARGETS_COLS)}</datasources>"
           f"<worksheets><worksheet name='W'><table><view><datasources>"
           + "".join(f"<datasource name='{d}'/>" for d in order)
           + f"</datasources>{deps}{extra}<aggregation value='true'/></view>"
           f"<panes><pane><mark class='Automatic'/></pane></panes>"
           f"<rows>{rows}</rows><cols>{cols}</cols></table></worksheet></worksheets></workbook>")
    path = tmp_path / "b.twb"
    path.write_text(xml, encoding="utf-8")
    inv = parse.build_inventory(loader.load(path))
    return query.build_queries(inv, catalogue.build_catalogue(inv, SCHEMA))["worksheets"][0]


def deps(ds, *instances):
    return (f"<datasource-dependencies datasource='{ds}'>"
            + "".join(f"<column-instance column='[{c}]' derivation='{d}' name='[{n}]' pivot='key' type='{t}'/>"
                      for c, d, n, t in instances) + "</datasource-dependencies>")


REGION = ("region", "None", "none:region:nk", "nominal")
SALES = ("sales", "Sum", "sum:sales:qk", "quantitative")
TARGET = ("target", "Sum", "sum:target:qk", "quantitative")


def run(sql):
    con = duckdb.connect()
    con.execute("CREATE SCHEMA s; CREATE TABLE s.orders (region VARCHAR, segment VARCHAR, sales INTEGER);"
                "CREATE TABLE s.targets (area VARCHAR, owner VARCHAR, target INTEGER)")
    con.executemany("INSERT INTO s.orders VALUES (?, ?, ?)", ORDERS)
    con.executemany("INSERT INTO s.targets VALUES (?, ?, ?)", TARGETS)
    sql = (sql.replace("`p.s.orders`", "s.orders").replace("`p.s.targets`", "s.targets")
           .replace("`", '"'))
    return con.execute(sql).fetchall()


def test_a_secondary_measure_joins_the_marks_on_the_link(tmp_path):
    """Linked by the same name, Region (the secondary's field is "area",
    captioned Region). Each primary mark keeps its row; the secondary is
    totalled per region (West: 3 + 4); North, with no orders, is not a
    mark; the Null region has no target."""
    w = blended(tmp_path, "[o].[none:region:nk]", "([o].[sum:sales:qk] + [g].[sum:target:qk])",
                deps("o", REGION, SALES) + deps("g", TARGET))
    assert w["status"] == "compiled", w["reason"]
    assert [c["label"] for c in w["columns"]] == ["Region", "sales", "target"]
    assert run(w["sql"]) == [(None, 1, None), ("East", 15, 20), ("West", 7, 7)]


def test_a_mark_finer_than_the_link_repeats_the_secondary_value(tmp_path):
    """Region and segment on the sheet, linked on Region only: East A and
    East B both show East's target, 20."""
    seg = ("segment", "None", "none:segment:nk", "nominal")
    w = blended(tmp_path, "([o].[none:region:nk] / [o].[none:segment:nk])", "[g].[sum:target:qk]",
                deps("o", REGION, seg) + deps("g", TARGET))
    assert w["status"] == "compiled", w["reason"]
    assert run(w["sql"]) == [(None, "A", None), ("East", "A", 20), ("East", "B", 20), ("West", "A", 7)]


def test_a_secondary_dimension_is_its_one_value_or_none(tmp_path):
    """The owner per region: East's is Ann; West has two, which Tableau
    draws as "*" (NULL here)."""
    owner = ("owner", "None", "none:owner:nk", "nominal")
    w = blended(tmp_path, "[o].[none:region:nk]", "[g].[none:owner:nk]",
                deps("o", REGION) + deps("g", owner))
    assert w["status"] == "compiled", w["reason"]
    assert run(w["sql"]) == [(None, None), ("East", "Ann"), ("West", None)]


def test_the_primary_is_the_source_listed_first(tmp_path):
    """Targets first: its regions are the marks, North included; the
    orders' Null region is not one."""
    w = blended(tmp_path, "[g].[none:area:nk]", "[o].[sum:sales:qk]",
                deps("g", ("area", "None", "none:area:nk", "nominal")) + deps("o", SALES), order=("g", "o"))
    assert w["status"] == "compiled", w["reason"]
    assert run(w["sql"]) == [("East", 15), ("North", None), ("West", 7)]


def test_no_active_link_is_refused(tmp_path):
    """Only the segment on the sheet: Region is not in the view, so its link
    is not active, and Tableau itself shows an error."""
    seg = ("segment", "None", "none:segment:nk", "nominal")
    w = blended(tmp_path, "[o].[none:segment:nk]", "[g].[sum:target:qk]", deps("o", seg) + deps("g", TARGET))
    assert w["status"] == "not_compiled" and w["reason"]["code"] == "TEK-F013"


def test_a_link_the_author_drew(tmp_path):
    """Data > Edit Blend Relationships: segment to owner, names that differ."""
    seg = ("segment", "None", "none:segment:nk", "nominal")
    rel = ("<datasource-relationships><datasource-relationship source='o' target='g'><column-mapping>"
           "<map key='[o].[none:segment:nk]' value='[g].[none:owner:nk]'/></column-mapping>"
           "</datasource-relationship></datasource-relationships>")
    xml_extra = rel
    w = blended(tmp_path, "[o].[none:segment:nk]", "[g].[sum:target:qk]", deps("o", seg) + deps("g", TARGET))
    assert w["status"] == "not_compiled"
    # The relationship sits at the workbook's end, after the worksheets.
    path = tmp_path / "b.twb"
    text = path.read_text(encoding="utf-8").replace("</workbook>", xml_extra + "</workbook>")
    path.write_text(text, encoding="utf-8")
    inv = parse.build_inventory(loader.load(path))
    w = query.build_queries(inv, catalogue.build_catalogue(inv, SCHEMA))["worksheets"][0]
    assert w["status"] == "compiled", w["reason"]
    # Segment A matches no owner; B neither: no targets.
    assert run(w["sql"]) == [("A", None), ("B", None)]


def test_a_link_switched_off_by_hand(tmp_path):
    """Region is on the sheet but its link is switched off (exclude
    overrides): no active link left, as Tableau would say."""
    off = "<join-lod-exclude-overrides><column>[g].[area]</column></join-lod-exclude-overrides>"
    path_rows = "[o].[none:region:nk]"
    xml_w = blended(tmp_path, path_rows, "[g].[sum:target:qk]", deps("o", REGION) + deps("g", TARGET))
    assert xml_w["status"] == "compiled"
    path = tmp_path / "b.twb"
    path.write_text(path.read_text(encoding="utf-8").replace("</cols>", "</cols>" + off), encoding="utf-8")
    inv = parse.build_inventory(loader.load(path))
    assert inv["worksheets"][0]["blend"]["overrides"] == {"exclude": [{"datasource": "g", "name": "area"}]}
    w = query.build_queries(inv, catalogue.build_catalogue(inv, SCHEMA))["worksheets"][0]
    assert w["status"] == "not_compiled" and w["reason"]["code"] == "TEK-F013"


def test_a_blend_s_totals_are_left_out_and_said(tmp_path, monkeypatch):
    """Its marks alone: a total among them would be one more, with no name."""
    real = loader.load

    def load(path):
        path.write_text(path.read_text("utf-8").replace("<rows>", "<rows total='true'>"), encoding="utf-8")
        return real(path)
    monkeypatch.setattr(loader, "load", load)
    w = blended(tmp_path, "[o].[none:region:nk]", "([o].[sum:sales:qk] + [g].[sum:target:qk])",
                deps("o", REGION, SALES) + deps("g", TARGET))
    assert w["status"] == "compiled" and "GROUPING" not in w["sql"] and "totals" not in w
    assert w["totals_left_out"] == "on blended or related tables"
