"""Stage 3: the metric catalogue built from an inventory and a warehouse schema."""

import copy
import json

import pytest

import translate as cli
from exitkit import canon, catalogue, loader, parse
from exitkit.errors import BugError, StopError

from conftest import GOLDEN, ROOT
from test_real_forms import book

SCHEMAS = ROOT / "tests" / "schemas"


def schema(**columns):
    """A warehouse schema for the one-table workbook that book() writes."""
    return {"schema_version": 1,
            "datasources": {"ds": {"tables": {"t": {"columns": columns or {"a": "STRING", "n": "INT64"}}}}}}


def entry(cat, column):
    return next(e for e in cat["fields"] if e["column"] == column)


def demo(demo_sales):
    inv = parse.build_inventory(loader.load(demo_sales))
    return inv, json.loads((SCHEMAS / "demo_sales.schema.json").read_text())


CALC = ("<column name='[c]' datatype='real' role='measure' type='quantitative'>"
        "<calculation class='tableau' formula='{formula}'/></column>")
USE_C = ("<column-instance column='[c]' derivation='User' name='[usr:c:qk]' "
         "pivot='key' type='quantitative'/>")


# --- the demo workbook ---------------------------------------------------------------

def test_demo_catalogue(demo_sales):
    cat = catalogue.build_catalogue(*demo(demo_sales))
    assert cat["summary"]["worksheets"] == {
        "total": 6, "translated": 5, "untranslated": 0, "flagged": 1, "empty": 0}
    ratio = entry(cat, "Calculation_1001")
    assert ratio["sql"] == "SAFE_DIVIDE(SUM(`profit`), SUM(`sales`))"
    assert ratio["origin"] == "rules" and ratio["aggregate"] is True
    assert ratio["fields"] == {"profit": {"column": "`profit`", "type": "FLOAT64"},
                               "sales": {"column": "`sales`", "type": "FLOAT64"}}
    assert ratio["used_in"] == ["Profit Ratio by Size"]

    fixed = entry(cat, "Calculation_1002")
    assert fixed["sql"] == "`__fixed_1`"
    assert fixed["fixed"] == [{"id": "__fixed_1", "dimensions": ["`customer_id`"],
                               "expression": "SUM(`sales`)", "type": "real"}]

    size = entry(cat, "Calculation_1003")
    assert size["sql"] == "CASE WHEN `sales` >= SAFE_CAST(TRUNC({{parameter_1}}) AS INT64) THEN 'Big' ELSE 'Small' END"
    assert cat["parameters"] == [{"name": "Parameter 1", "caption": "Big order threshold",
                                  "blank": "parameter_1", "type": "integer"}]
    assert entry(cat, "region")["origin"] == "column"


def test_fields_of_flagged_worksheets_are_not_translated(demo_sales):
    cat = catalogue.build_catalogue(*demo(demo_sales))
    # The running total belongs to a flagged sheet only, so it has no entry.
    assert "Calculation_1005" not in [e["column"] for e in cat["fields"]]
    assert next(w for w in cat["worksheets"] if w["name"] == "Running Total")["status"] == "flagged"


def test_golden_and_same_bytes(demo_sales):
    """Regenerate with translate.py and copy metrics.json to tests/golden/."""
    inv, sch = demo(demo_sales)
    first = canon.to_json(catalogue.build_catalogue(inv, sch))
    assert first == canon.to_json(catalogue.build_catalogue(inv, sch))
    assert first == (GOLDEN / "demo_sales.metrics.json").read_text(encoding="utf-8")


def test_schema_needs(demo_sales):
    inv, _ = demo(demo_sales)
    needs = catalogue.schema_needs(inv)
    table = needs["datasources"]["federated.demo0001"]["tables"]["orders"]
    assert table["table"] == "demo-project.sales.orders"
    assert table["billing_project"] == "demo-billing"
    assert "order_date" in table["columns"] and table["custom_sql"] is False


# --- a field that cannot be translated ---------------------------------------------------

def test_untranslated_field_keeps_its_worksheet_in_the_count(tmp_path):
    inv, _ = book(tmp_path, columns=CALC.format(formula="REGEXP_EXTRACT_NTH([a], &quot;x&quot;, 1)"),
                  deps=USE_C, cols="[ds].[usr:c:qk]")
    cat = catalogue.build_catalogue(inv, schema())
    e = entry(cat, "c")
    assert e["status"] == "untranslated" and e["sql"] is None
    assert e["reason"]["code"] == "TEK-T001" and e["reason"]["detail"] == "REGEXP_EXTRACT_NTH"
    assert cat["worksheets"] == [{"name": "W", "status": "untranslated", "reasons": [
        {"field": "ds/c", "code": "TEK-T001", "detail": "REGEXP_EXTRACT_NTH"}]}]
    assert cat["summary"]["worksheets"]["untranslated"] == 1
    assert cat["summary"]["fields"] == {"total": 2, "translated": 1, "untranslated": 1}


@pytest.mark.parametrize("columns, code", [
    ({"a": "STRING"}, "TEK-T004"),                              # n is gone from the warehouse
    ({"a": "STRING", "n": "ARRAY<INT64>"}, "TEK-T006"),         # a type not migrated
    ({"a": "STRING", "n": "FLOAT64"}, "TEK-T003"),              # Tableau says integer
])
def test_column_problems(tmp_path, columns, code):
    inv, _ = book(tmp_path)
    cat = catalogue.build_catalogue(inv, schema(**columns))
    assert entry(cat, "n")["reason"]["code"] == code
    assert cat["worksheets"][0]["status"] == "untranslated"


def test_data_source_missing_from_the_schema(tmp_path):
    inv, _ = book(tmp_path)
    cat = catalogue.build_catalogue(inv, {"schema_version": 1, "datasources": {}})
    assert {e["reason"]["code"] for e in cat["fields"]} == {"TEK-T004"}


def test_a_problem_column_reaches_the_formulas_that_use_it(tmp_path):
    inv, _ = book(tmp_path, columns=CALC.format(formula="SUM([n]) * 2"),
                  deps=USE_C, cols="[ds].[usr:c:qk]")
    cat = catalogue.build_catalogue(inv, schema(a="STRING"))
    assert entry(cat, "c")["reason"]["code"] == "TEK-T004"


# --- types come from the warehouse ------------------------------------------------------------

WHEN = ("<column name='[when]' datatype='{datatype}' role='dimension' type='ordinal'/>"
        "<column name='[c]' datatype='integer' role='measure' type='quantitative'>"
        "<calculation class='tableau' formula='COUNTD(IF [when] &gt;= "
        "DATEADD(&quot;day&quot;, -30, TODAY()) THEN [n] END)'/></column>")


@pytest.mark.parametrize("datatype, warehouse, expected", [
    ("date", "DATE",
     "COUNT(DISTINCT CASE WHEN `when` >= DATE_ADD(CURRENT_DATE(), INTERVAL -30 DAY) THEN `n` END)"),
    ("datetime", "TIMESTAMP",
     "COUNT(DISTINCT CASE WHEN `when` >= TIMESTAMP(DATE_ADD(CURRENT_DATE(), INTERVAL -30 DAY)) THEN `n` END)"),
    # Tableau was told to read a TIMESTAMP as a date, so the column is cut to a date first.
    ("date", "TIMESTAMP",
     "COUNT(DISTINCT CASE WHEN DATE(`when`) >= DATE_ADD(CURRENT_DATE(), INTERVAL -30 DAY) THEN `n` END)"),
])
def test_same_formula_different_column_type(tmp_path, datatype, warehouse, expected):
    inv, _ = book(tmp_path, columns=WHEN.format(datatype=datatype), deps=USE_C, cols="[ds].[usr:c:qk]")
    cat = catalogue.build_catalogue(inv, schema(a="STRING", n="INT64", when=warehouse))
    e = entry(cat, "c")
    assert e["sql"] == expected
    assert e["uses_clock"] is True


def test_the_hash_follows_the_column_types(tmp_path):
    inv, _ = book(tmp_path, columns=WHEN.format(datatype="datetime"), deps=USE_C, cols="[ds].[usr:c:qk]")
    as_timestamp = entry(catalogue.build_catalogue(inv, schema(a="STRING", n="INT64", when="TIMESTAMP")), "c")
    as_datetime = entry(catalogue.build_catalogue(inv, schema(a="STRING", n="INT64", when="DATETIME")), "c")
    assert as_timestamp["formula_hash"] != as_datetime["formula_hash"]
    assert as_timestamp["formula_hash"].startswith("sha256:")


def test_sized_types_are_read(tmp_path):
    inv, _ = book(tmp_path)
    cat = catalogue.build_catalogue(inv, schema(a="STRING(50)", n="INT64"))
    assert entry(cat, "a")["type"] == "string"


# --- more than one table -----------------------------------------------------------------------

JOINED = """<workbook version='18.1'><datasources><datasource name='ds' inline='true'>
<connection class='federated'><named-connections><named-connection name='bq'>
<connection class='bigquery' CATALOG='p' schema='s' connection-dialect='google-sql'/>
</named-connection></named-connections>
<relation join='inner' type='join'>
<clause type='join'><expression op='='><expression op='[orders].[cid]'/>
<expression op='[customers].[id]'/></expression></clause>
<relation connection='bq' name='orders' table='[s].[orders]' type='table'/>
<relation connection='bq' name='customers' table='[s].[customers]' type='table'/></relation>
<metadata-records>
<metadata-record class='column'><remote-name>amount</remote-name><local-name>[amount]</local-name>
<parent-name>[orders]</parent-name><local-type>real</local-type></metadata-record>
<metadata-record class='column'><remote-name>name</remote-name><local-name>[name (customers)]</local-name>
<parent-name>[customers]</parent-name><local-type>string</local-type></metadata-record>
</metadata-records></connection></datasource></datasources>
<worksheets><worksheet name='W'><table><view><datasources><datasource name='ds'/></datasources>
<datasource-dependencies datasource='ds'>
<column-instance column='[name (customers)]' derivation='None' name='[none:name (customers):nk]' pivot='key' type='nominal'/>
<column-instance column='[amount]' derivation='Sum' name='[sum:amount:qk]' pivot='key' type='quantitative'/>
</datasource-dependencies><aggregation value='true'/></view>
<panes><pane><mark class='Automatic'/></pane></panes>
<rows>[ds].[none:name (customers):nk]</rows><cols>[ds].[sum:amount:qk]</cols></table></worksheet>
</worksheets></workbook>"""


def test_joined_tables_get_qualified_names(tmp_path):
    path = tmp_path / "j.twb"
    path.write_text(JOINED)
    inv = parse.build_inventory(loader.load(path))
    cat = catalogue.build_catalogue(inv, {"schema_version": 1, "datasources": {"ds": {"tables": {
        "orders": {"columns": {"amount": "FLOAT64", "cid": "INT64"}},
        "customers": {"columns": {"name": "STRING", "id": "INT64"}}}}}})
    # The Tableau name differs from the column's own name in the warehouse.
    assert entry(cat, "name (customers)")["sql"] == "`customers`.`name`"
    assert entry(cat, "amount")["sql"] == "`orders`.`amount`"


def test_published_source_is_reported_not_guessed(demo_mixed, sales_ds):
    inv = parse.build_inventory(loader.load(demo_mixed), [loader.load(sales_ds)])
    cat = catalogue.build_catalogue(inv, {"schema_version": 1, "datasources": {}})
    published = [e for e in cat["fields"] if e["datasource"] == "sqlproxy.pub0001"]
    assert published and all(e["reason"]["code"] == "TEK-T005" for e in published)
    assert next(w for w in cat["worksheets"] if w["name"] == "Published")["status"] == "untranslated"


# --- inputs that are wrong ------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    [], {"schema_version": 2, "datasources": {}}, {"schema_version": 1},
    {"schema_version": 1, "datasources": {"ds": {}}},
    {"schema_version": 1, "datasources": {"ds": {"tables": {"t": {"columns": {"a": 1}}}}}},
])
def test_bad_schema_stops(tmp_path, bad):
    inv, _ = book(tmp_path)
    with pytest.raises(StopError) as e:
        catalogue.build_catalogue(inv, bad)
    assert e.value.code == "TEK-S010"


def test_changed_inventory_stops(tmp_path):
    inv, _ = book(tmp_path)
    cut = copy.deepcopy(inv)
    cut["worksheets"].pop()
    with pytest.raises(StopError) as e:
        catalogue.build_catalogue(cut, schema())
    assert e.value.code == "TEK-S010"


def test_validation_catches_a_lost_worksheet(tmp_path):
    inv, _ = book(tmp_path)
    cat = catalogue.build_catalogue(inv, schema())
    cat["worksheets"].pop()
    with pytest.raises(BugError):
        catalogue.validate_catalogue(cat, inv)


# --- the command line -----------------------------------------------------------------------------

def test_cli(demo_sales, tmp_path, capsys):
    import inventory
    assert inventory.main([str(demo_sales), "--out", str(tmp_path)]) == 0
    capsys.readouterr()
    inv_path = str(tmp_path / "inventory.json")

    assert cli.main(["--inventory", inv_path, "--needs", "--out", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ok"
    assert (tmp_path / "schema-needs.json").exists()

    assert cli.main(["--inventory", inv_path, "--schema",
                     str(SCHEMAS / "demo_sales.schema.json"), "--out", str(tmp_path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["summary"]["fields"]["untranslated"] == 0
    assert (tmp_path / "metrics.json").read_text() == (GOLDEN / "demo_sales.metrics.json").read_text()


@pytest.mark.parametrize("args", [
    ["--inventory", "{tmp}/nope.json", "--schema", "{tmp}/s.json"],
    ["--inventory", "{tmp}/broken.json", "--schema", "{tmp}/s.json"],
    ["--inventory", "{tmp}/inventory.json"],                       # no schema given
    ["--inventory", "{tmp}/inventory.json", "--schema", "{tmp}/broken.json"],
])
def test_cli_stops_on_missing_or_damaged_files(demo_sales, tmp_path, capsys, args):
    import inventory
    inventory.main([str(demo_sales), "--out", str(tmp_path)])
    (tmp_path / "broken.json").write_text("{ not json")
    (tmp_path / "s.json").write_text('{"schema_version": 1, "datasources": {}}')
    capsys.readouterr()
    argv = [a.replace("{tmp}", str(tmp_path)) for a in args] + ["--out", str(tmp_path / "o")]
    assert cli.main(argv) == cli.cli.EXIT_STOP
    assert json.loads(capsys.readouterr().out)["code"] == "TEK-S010"


def test_a_metrics_file_from_another_version_is_refused():
    from exitkit.errors import StopError
    with pytest.raises(StopError) as e:
        catalogue.check_catalogue({"schema_version": 1, "fields": []})
    assert e.value.code == "TEK-S010"
