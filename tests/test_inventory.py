"""Stage 2 on the demo workbooks: what is found, what is flagged, what is kept out."""

import json

import pytest

import inventory as cli
from exitkit import canon, loader, parse
from exitkit.errors import CATALOGUE, StopError

from conftest import GOLDEN


def build(path, *datasource_files):
    return parse.build_inventory(loader.load(path), [loader.load(f) for f in datasource_files])


def sheet(inv, name):
    return next(w for w in inv["worksheets"] if w["name"] == name)


def codes(inv, kind=None, name=None):
    return sorted(f["code"] for f in inv["flags"]
                  if (kind is None or f["scope"]["kind"] == kind)
                  and (name is None or f["scope"].get("name") == name))


# --- the supported path -------------------------------------------------------

def test_demo_summary(demo_sales):
    inv = build(demo_sales)
    assert inv["summary"]["worksheets"] == {"total": 6, "ok": 5, "flagged": 1, "empty": 0}
    assert inv["summary"]["datasources"] == {"total": 1, "bigquery": 1}
    assert [d["name"] for d in inv["dashboards"]] == ["Overview"]


def test_connection_is_read_by_name_only(demo_sales):
    ds = build(demo_sales)["datasources"][0]
    assert ds["connection"]["connections"] == [{
        "name": "bigquery.demo01", "class": "bigquery", "project": "demo-project",
        "billing_project": "demo-billing", "dataset": "sales", "dialect": "google-sql",
    }]
    assert ds["connection"]["relation"]["table_parts"] == ["demo-project.sales", "orders"]
    assert ds["date_options"] == {"start_of_week": "monday"}


def test_feature_prefixed_elements_are_read_once(demo_sales):
    # The demo holds the table relation twice, in both feature-prefixed forms.
    inv = build(demo_sales)
    assert inv["datasources"][0]["connection"]["relation"]["type"] == "table"
    assert "TEK-F001" not in codes(inv)


def test_parameters(demo_sales):
    params = {p["name"]: p for p in build(demo_sales)["parameters"]}
    assert params["Parameter 1"]["range"] == {"min": "100", "max": "1000", "granularity": "50"}
    assert [m["value"]["value"] for m in params["Parameter 2"]["members"]] == ["USD", "EUR"]


def test_filters(demo_sales):
    inv = build(demo_sales)
    include = sheet(inv, "Sales by Region")["filters"][0]
    assert include["kind"] == "include" and include["context"] is False
    assert [m["value"] for m in include["members"]] == ["Furniture", "Technology"]

    by_kind = {f["kind"]: f for f in sheet(inv, "Monthly Sales")["filters"]}
    assert by_kind["range"]["min"] == "#2025-01-01#" and by_kind["range"]["max"] == "#2025-12-31#"
    assert by_kind["exclude"]["context"] is True
    assert [m["value"] for m in by_kind["exclude"]["members"]] == ["LATAM"]


def test_fields_follow_calculated_fields(demo_sales):
    inv = build(demo_sales)
    ws = sheet(inv, "Profit Ratio by Size")
    assert [f["column"] for f in ws["fields_used"]] == [
        "Calculation_1001", "Calculation_1003", "profit", "sales"]
    assert ws["parameters_used"] == ["Parameter 1"]
    # A FIXED expression is supported, and its dimension counts as used.
    loose = sheet(inv, "Loose Sheet")
    assert "customer_id" in [f["column"] for f in loose["fields_used"]]
    assert loose["parse_status"] == "ok"


def test_table_calculation_blocks_only_the_sheet_that_uses_it(demo_sales):
    # The demo's running total is written with PREVIOUS_VALUE, which this
    # version does not build. RUNNING_SUM would migrate (DESIGN.md 7.4).
    inv = build(demo_sales)
    assert sheet(inv, "Running Total")["blocking"] == ["TEK-F020"]
    assert all(w["blocking"] == [] for w in inv["worksheets"] if w["name"] != "Running Total")


def test_unused_calculated_field_is_a_note(demo_sales):
    inv = build(demo_sales)
    assert codes(inv, "column", "Calculation_1004") == ["TEK-N006"]


def test_dashboard_zones_and_sheets(demo_sales):
    inv = build(demo_sales)
    zones = inv["dashboards"][0]["zones"]
    control = next(z for z in zones if z["type"] == "filter")
    assert control["name"] == "Sales by Region"
    assert control["field"] == {"datasource": "federated.demo0001", "name": "none:category:nk"}
    param = next(z for z in zones if z["type"] == "paramctrl")
    assert param["field"] == {"datasource": "Parameters", "name": "Parameter 1"}
    assert sheet(inv, "Loose Sheet")["dashboards"] == []
    assert sheet(inv, "Customers")["hidden"] is True
    assert codes(inv, "dashboard", "Overview") == ["TEK-N002"]   # the image


# --- the flagged cases ---------------------------------------------------------

@pytest.mark.parametrize("name, expected", [
    ("Published", ["TEK-F011"]),
    ("Blend", ["TEK-F010", "TEK-F011"]),     # the blend itself migrates (DESIGN.md 7.6)
    ("Related", ["TEK-F012"]),
    ("My Rows", ["TEK-F026"]),
    ("Top Countries", []),                   # its Top 5 filter and its table calculation migrate
    ("Mystery", ["TEK-F001"]),
    ("By Country", []),
])
def test_flagged_cases(demo_mixed, name, expected):
    assert sheet(build(demo_mixed), name)["blocking"] == expected


def test_unknown_element_flags_its_worksheet_and_names_the_part(demo_mixed):
    inv = build(demo_mixed)
    flag = next(f for f in inv["flags"] if f["code"] == "TEK-F001")
    assert flag["scope"] == {"kind": "worksheet", "name": "Mystery"}
    assert flag["detail"] == "feature-from-the-future"
    # The sheet beside it on the same data source is untouched.
    assert sheet(inv, "By Country")["parse_status"] == "ok"


def test_row_level_rule_is_marked(demo_mixed):
    inv = build(demo_mixed)
    assert sheet(inv, "My Rows")["row_level_rules"] is True
    assert sheet(inv, "By Country")["row_level_rules"] is False


def test_extract_of_bigquery_is_a_note_not_a_block(demo_mixed):
    inv = build(demo_mixed)
    assert "TEK-N005" in codes(inv, "datasource", "federated.rel0001")
    ds = next(d for d in inv["datasources"] if d["name"] == "federated.rel0001")
    assert ds["extract"]["enabled"] is True
    assert ds["extract"]["filters"][0]["kind"] == "include"


def test_custom_sql_is_kept_exactly(demo_mixed):
    ds = next(d for d in build(demo_mixed)["datasources"] if d["name"] == "federated.sql0001")
    assert ds["connection"]["relation"]["sql_raw"].endswith("WHERE amount >> 0")


def test_empty_sheet_is_counted(demo_mixed):
    inv = build(demo_mixed)
    assert sheet(inv, "Blank")["parse_status"] == "empty"
    assert inv["summary"]["worksheets"]["empty"] == 1


def test_published_source_with_its_file(demo_mixed, sales_ds):
    inv = build(demo_mixed, sales_ds)
    assert "TEK-F011" not in codes(inv)
    assert sheet(inv, "Published")["parse_status"] == "ok"
    pub = next(d for d in inv["datasources"] if d["name"] == "sqlproxy.pub0001")
    assert pub["connection"]["published"]["provided_file"] == "Sales_DS.tds"
    assert inv["provided_datasources"][0]["connection"]["relation"]["table_parts"] == ["sales", "team_sales"]


# --- secrets -------------------------------------------------------------------

@pytest.mark.parametrize("needle", [
    "someone@example.com", "secret", "tableau.internal", "budget.xlsx", ".hyper",
])
def test_no_secret_reaches_the_inventory(demo_sales, demo_mixed, sales_ds, needle):
    text = canon.to_json(build(demo_sales)) + canon.to_json(build(demo_mixed, sales_ds))
    assert needle not in text


def test_unknown_connection_setting_is_named_but_its_value_is_not(demo_mixed):
    inv = build(demo_mixed)
    flag = next(f for f in inv["flags"] if f["code"] == "TEK-N003")
    assert flag["detail"] == "mystery-setting"
    assert "secret-value" not in canon.to_json(inv)


# --- determinism and accounting ---------------------------------------------------

@pytest.mark.parametrize("name", ["demo_sales", "demo_mixed"])
def test_same_input_same_bytes(name, request):
    path = request.getfixturevalue(name)
    assert canon.to_json(build(path)) == canon.to_json(build(path))


@pytest.mark.parametrize("name", ["demo_sales", "demo_mixed"])
def test_golden(name, request):
    """The stored inventory. If a change is intended, regenerate with:
    python skill/scripts/inventory.py tests/workbooks/<name>.twb --out /tmp/x
    and copy inventory.json to tests/golden/<name>.inventory.json."""
    path = request.getfixturevalue(name)
    assert canon.to_json(build(path)) == (GOLDEN / f"{name}.inventory.json").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["demo_sales", "demo_mixed"])
def test_nothing_vanishes(name, request):
    inv = build(request.getfixturevalue(name))
    counts = inv["summary"]["worksheets"]
    assert counts["ok"] + counts["flagged"] + counts["empty"] == counts["total"] == len(inv["worksheets"])
    for w in inv["worksheets"]:
        assert (w["parse_status"] == "flagged") == bool(w["blocking"])
    for f in inv["flags"]:
        assert CATALOGUE[f["code"]].kind == f["severity"]


def test_validation_catches_a_lost_worksheet(demo_sales):
    from exitkit.errors import BugError
    inv = build(demo_sales)
    inv["worksheets"].pop()
    with pytest.raises(BugError):
        parse.validate_inventory(inv)


# --- the command line ----------------------------------------------------------------

def test_cli_writes_the_inventory(demo_sales, tmp_path, capsys):
    assert cli.main([str(demo_sales), "--out", str(tmp_path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok"
    assert (tmp_path / "inventory.json").read_text(encoding="utf-8") == canon.to_json(build(demo_sales))


def test_cli_stops_when_nothing_is_bigquery(tmp_path, capsys):
    book = tmp_path / "excel.twb"
    book.write_text(
        "<workbook version='18.1'><datasources><datasource name='x' inline='true'>"
        "<connection class='excel-direct'/></datasource></datasources></workbook>")
    assert cli.main([str(book), "--out", str(tmp_path / "out")]) == cli.EXIT_STOP
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "stop" and out["code"] == "TEK-S009"
    # The inventory is still there, to show which sources were found.
    assert (tmp_path / "out" / "inventory.json").exists()


def test_cli_refuses_a_data_source_as_the_workbook(sales_ds, tmp_path, capsys):
    assert cli.main([str(sales_ds), "--out", str(tmp_path)]) == cli.EXIT_STOP
    assert json.loads(capsys.readouterr().out)["code"] == "TEK-S002"


def test_duplicate_sheet_names_stop(tmp_path):
    book = tmp_path / "dup.twb"
    book.write_text("<workbook><worksheets><worksheet name='A'/><worksheet name='A'/>"
                    "</worksheets></workbook>")
    with pytest.raises(StopError) as e:
        build(book)
    assert e.value.code == "TEK-S005"


# --- references to things that are not there -------------------------------------------

DANGLING = """<workbook><datasources>
<datasource name='ds' inline='true'><connection class='bigquery' schema='s'>
<relation name='t' table='[s].[t]' type='table'/></connection>
<column name='[a]' datatype='string' role='dimension' type='nominal'/></datasource>
</datasources><worksheets><worksheet name='W'><table><view>
<datasources><datasource name='{ds}'/></datasources>
<datasource-dependencies datasource='{ds}'>
<column-instance column='[{col}]' derivation='None' name='[none:{col}:nk]' pivot='key' type='nominal'/>
</datasource-dependencies></view>
<rows>[{ds}].[{ref}]</rows><cols/></table></worksheet></worksheets></workbook>"""


@pytest.mark.parametrize("ds, col, ref, expected", [
    ("ds", "a", "none:a:nk", []),                    # all there
    ("gone", "a", "none:a:nk", ["TEK-F030"]),        # the data source is missing
    ("ds", "zzz", "none:zzz:nk", ["TEK-F030"]),      # the field is missing
    ("ds", "a", "none:other:nk", ["TEK-F030"]),      # the shelf names a field never declared
])
def test_broken_references_block_the_sheet(tmp_path, ds, col, ref, expected):
    book = tmp_path / "w.twb"
    book.write_text(DANGLING.format(ds=ds, col=col, ref=ref))
    assert sheet(build(book), "W")["blocking"] == expected
