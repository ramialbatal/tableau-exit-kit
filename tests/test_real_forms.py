"""Forms found in workbooks exported from Tableau.

Each case here copies the shape of something seen in Tableau's own public
sample files (see samples/SOURCES.md), rewritten with synthetic names, so the
suite does not depend on the downloaded files.
"""

import pytest

from exitkit import loader, parse

from conftest import ROOT

NS = "xmlns:user='http://www.tableausoftware.com/xml/user'"
OBJ = "__tableau_internal_object_id__"


def book(tmp_path, *, columns="", ds_extra="", conn_extra="", deps="", view_extra="",
         table_extra="", rows="[ds].[none:a:nk]", cols="[ds].[sum:n:qk]",
         pane="<mark class='Automatic'/>"):
    xml = f"""<workbook {NS} version='18.1'><datasources>
<datasource name='ds' inline='true'>
  <connection class='federated'><named-connections><named-connection name='bq'>
    <connection class='bigquery' CATALOG='p' schema='s' connection-dialect='google-sql'/>
  </named-connection></named-connections>
  <relation connection='bq' name='t' table='[s].[t]' type='table'/>{conn_extra}</connection>
  <column name='[a]' datatype='string' role='dimension' type='nominal'/>
  <column name='[n]' datatype='integer' role='measure' type='quantitative'/>
  {columns}{ds_extra}
</datasource></datasources>
<worksheets><worksheet name='W'><table><view>
  <datasources><datasource name='ds'/></datasources>
  <datasource-dependencies datasource='ds'>
    <column-instance column='[a]' derivation='None' name='[none:a:nk]' pivot='key' type='nominal'/>
    <column-instance column='[n]' derivation='Sum' name='[sum:n:qk]' pivot='key' type='quantitative'/>
    {deps}
  </datasource-dependencies>{view_extra}
  <aggregation value='true'/></view>
  <panes><pane>{pane}</pane></panes>
  <rows>{rows}</rows><cols>{cols}</cols>{table_extra}
</table></worksheet></worksheets></workbook>"""
    path = tmp_path / "w.twb"
    path.write_text(xml, encoding="utf-8")
    inv = parse.build_inventory(loader.load(path))
    return inv, inv["worksheets"][0]


def test_baseline_is_clean(tmp_path):
    inv, ws = book(tmp_path)
    assert ws["parse_status"] == "ok" and inv["flags"] == []


def test_table_row_count_field(tmp_path):
    """Since 2020.2 each table has a count field with an extra name in front."""
    inv, ws = book(
        tmp_path,
        columns=f"<_.fcp.ObjectModelTableType.true...column caption='t' datatype='table' "
                f"name='[{OBJ}].[t_ABC123]' role='measure' type='quantitative'/>"
                f"<column name='[Calculation_1]' datatype='real' role='measure' type='quantitative'>"
                f"<calculation class='tableau' formula='SUM([n]) / COUNT([{OBJ}].[t_ABC123])'/></column>",
        deps=f"<column-instance column='[{OBJ}].[t_ABC123]' derivation='Count' "
             f"name='[{OBJ}].[cnt:t_ABC123:qk]' pivot='key' type='quantitative'/>"
             f"<column-instance column='[Calculation_1]' derivation='User' "
             f"name='[usr:Calculation_1:qk]' pivot='key' type='quantitative'/>",
        rows=f"[ds].[{OBJ}].[cnt:t_ABC123:qk]", cols="[ds].[usr:Calculation_1:qk]")
    assert ws["parse_status"] == "ok", inv["flags"]
    assert ws["rows"]["fields"] == [{"datasource": "ds", "name": "cnt:t_ABC123:qk"}]
    assert {"datasource": "ds", "column": "t_ABC123"} in ws["fields_used"]


def test_number_of_records_field(tmp_path):
    inv, ws = book(
        tmp_path,
        columns="<column datatype='integer' name='[Number of Records]' role='measure' "
                "type='quantitative' user:auto-column='numrec'>"
                "<calculation class='tableau' formula='1'/></column>",
        conn_extra="<calculations><calculation column='[Number of Records]' formula='1'/></calculations>",
        deps="<column-instance column='[Number of Records]' derivation='Sum' "
             "name='[sum:Number of Records:qk]' pivot='key' type='quantitative'/>",
        cols="[ds].[sum:Number of Records:qk]")
    assert ws["parse_status"] == "ok", inv["flags"]


def test_connection_calculation_gives_a_field_its_formula(tmp_path):
    """In real files the field often has no formula of its own."""
    inv, ws = book(
        tmp_path,
        conn_extra="<calculations><calculation column='[Number of Records]' formula='1'/></calculations>",
        deps="<column datatype='integer' name='[Number of Records]' role='measure' type='quantitative'/>"
             "<column-instance column='[Number of Records]' derivation='Sum' "
             "name='[sum:Number of Records:qk]' pivot='key' type='quantitative'/>",
        cols="[ds].[sum:Number of Records:qk]")
    assert ws["parse_status"] == "ok", inv["flags"]
    col = next(c for c in inv["datasources"][0]["columns"] if c["name"] == "Number of Records")
    assert col["formula"] == "1"


def test_connection_calculation_that_disagrees_is_flagged(tmp_path):
    inv, ws = book(
        tmp_path,
        columns="<column datatype='integer' name='[x]' role='measure' type='quantitative'>"
                "<calculation class='tableau' formula='1'/></column>",
        conn_extra="<calculations><calculation column='[x]' formula='2'/></calculations>",
        deps="<column-instance column='[x]' derivation='Sum' name='[sum:x:qk]' "
             "pivot='key' type='quantitative'/>",
        cols="[ds].[sum:x:qk]")
    assert ws["blocking"] == ["TEK-F002"]


def test_dashboard_action_link_is_not_a_set(tmp_path):
    """Tableau adds a hidden group per dashboard action. It is not a set the
    author made, and the filter on it is left out with a note."""
    inv, ws = book(
        tmp_path,
        ds_extra="<group caption='Action (A)' hidden='true' name='[Action (A)]' "
                 "name-style='unqualified' user:auto-column='sheet_link'>"
                 "<groupfilter function='level-members' level='[a]'/></group>",
        view_extra="<filter class='categorical' column='[ds].[Action (A)]'>"
                   "<groupfilter function='level-members' level='[a]' "
                   "user:ui-action-filter='[Action1]' user:ui-enumeration='all' "
                   "user:ui-marker='enumerate'/></filter>"
                   "<slices><column>[ds].[Action (A)]</column></slices>")
    assert ws["parse_status"] == "ok", inv["flags"]
    assert ws["notes"] == ["TEK-N010"]
    assert ws["filters"][0]["kind"] == "action"
    assert inv["datasources"][0]["action_fields"] == ["Action (A)"]


def test_a_listed_set_is_a_formula(tmp_path):
    inv, ws = book(
        tmp_path,
        ds_extra="<group caption='MySet' name='[MySet]' name-style='unqualified' "
                 "user:ui-builder='filter-group'><groupfilter function='member' "
                 "level='[a]' member='&quot;x&quot;'/></group>",
        deps="<column-instance column='[MySet]' derivation='InOut' name='[io:MySet:nk]' "
             "pivot='key' type='nominal'/>",
        rows="[ds].[io:MySet:nk]")
    assert ws["blocking"] == []
    (col,) = [c for c in inv["datasources"][0]["columns"] if c["name"] == "MySet"]
    assert col["formula"] == 'IF ISNULL([a]) THEN FALSE ELSE [a] IN ("x") END'


def test_a_set_of_another_form_is_flagged_once_as_a_set(tmp_path):
    inv, ws = book(
        tmp_path,
        ds_extra="<group caption='MySet' name='[MySet]' name-style='unqualified' "
                 "user:ui-builder='filter-group'><groupfilter expression='SUM([b]) &gt; 0' function='filter'>"
                 "<groupfilter function='member' level='[a]' member='&quot;x&quot;'/></groupfilter></group>",
        deps="<column-instance column='[MySet]' derivation='InOut' name='[io:MySet:nk]' "
             "pivot='key' type='nominal'/>",
        rows="[ds].[io:MySet:nk]")
    assert ws["blocking"] == ["TEK-F025"]      # and not "missing field"


def test_subtotals_are_a_note_and_pages_block(tmp_path):
    _, ws = book(tmp_path, table_extra="<subtotals><column>[ds].[none:a:nk]</column></subtotals>")
    assert ws["parse_status"] == "ok" and ws["notes"] == ["TEK-N011"]
    _, ws = book(tmp_path, table_extra="<pages><column>[ds].[none:a:nk]</column></pages>"
                                       "<page-trail-options enabled='true'/>")
    assert ws["blocking"] == ["TEK-F031"]


def test_sorts_are_recorded_and_do_not_block(tmp_path):
    inv, ws = book(
        tmp_path,
        view_extra="<manual-sort column='[ds].[none:a:nk]' direction='ASC'><dictionary>"
                   "<bucket>\"b\"</bucket><bucket>\"a\"</bucket></dictionary></manual-sort>"
                   "<shelf-sorts><shelf-sort-v2 dimension-to-sort='[ds].[none:a:nk]' "
                   "direction='DESC' measure-to-sort-by='[ds].[sum:n:qk]' shelf='rows'/></shelf-sorts>"
                   "<sort class='computed' column='[ds].[none:a:nk]' direction='DESC' "
                   "using='[ds].[sum:n:qk]'/>")
    assert ws["parse_status"] == "ok", inv["flags"]
    assert [s["kind"] for s in ws["sorts"]] == ["manual-sort", "shelf-sort-v2", "sort"]
    assert ws["sorts"][0]["order"] == ['"b"', '"a"']


@pytest.mark.parametrize("value, blocked", [("false", []), ("true", ["TEK-F002"])])
def test_scope_isolation(tmp_path, value, blocked):
    _, ws = book(
        tmp_path,
        columns=f"<column name='[c]' datatype='real' role='measure' type='quantitative'>"
                f"<calculation class='tableau' formula='SUM([n])' scope-isolation='{value}'/></column>",
        deps="<column-instance column='[c]' derivation='User' name='[usr:c:qk]' "
             "pivot='key' type='quantitative'/>",
        cols="[ds].[usr:c:qk]")
    assert ws["blocking"] == blocked


def test_table_calculation_inside_a_calculation(tmp_path):
    _, ws = book(
        tmp_path,
        columns="<column name='[c]' datatype='real' role='measure' type='quantitative'>"
                "<calculation class='tableau' formula='SUM([n])'>"
                "<table-calc ordering-type='Rows'/></calculation></column>",
        deps="<column-instance column='[c]' derivation='User' name='[usr:c:qk]' "
             "pivot='key' type='quantitative'/>",
        cols="[ds].[usr:c:qk]")
    assert ws["blocking"] == []      # read; stage 4 builds it


def test_cosmetic_parts_seen_in_real_files_are_skipped(tmp_path):
    inv, ws = book(
        tmp_path,
        ds_extra="<field-sort-info field-sort-order-type='custom-order'/>"
                 "<extract count='-1' enabled='false' units='records' user-specific='false'/>",
        conn_extra="<refresh increment-key='' incremental-updates='false'/>",
        columns="<column name='[r]' datatype='string' role='dimension' type='nominal' "
                "aggregate-role-from='[a]'/>"
                "<column name='[u]' datatype='integer' role='measure' type='quantitative' "
                "user:unnamed='W'><calculation class='tableau' formula='SUM([n])'/></column>")
    assert ws["parse_status"] == "ok"
    assert [f["code"] for f in inv["flags"]] == ["TEK-N006"]     # [u] is unused


# --- the downloaded files themselves, when they are present -------------------------

SAMPLES = ROOT / "samples"
REAL = sorted(p for p in SAMPLES.rglob("*") if p.suffix.lower() in (".twb", ".twbx")) \
    if SAMPLES.is_dir() else []


@pytest.mark.skipif(not REAL, reason="samples/ is not downloaded (see samples/SOURCES.md)")
@pytest.mark.parametrize("path", REAL, ids=lambda p: p.name)
def test_real_workbook_has_no_part_the_parser_does_not_know(path):
    inv = parse.build_inventory(loader.load(path))
    unknown = [(f["code"], f["detail"]) for f in inv["flags"]
               if f["code"] in ("TEK-F001", "TEK-F002", "TEK-F030")]
    assert unknown == []


# --- Forms first seen in public workbooks that connect to BigQuery ---------


def test_parameter_copy_in_a_worksheet_keeps_its_range(tmp_path):
    """A worksheet repeats a parameter, range included, under its dependencies."""
    param = ("<column caption='Top N' datatype='integer' name='[Parameter 2]' "
             "param-domain-type='range' role='measure' type='quantitative' value='10'>"
             "<calculation class='tableau' formula='10'/>"
             "<range granularity='1' max='20' min='5'/></column>")
    xml_deps = f"</datasource-dependencies><datasource-dependencies datasource='Parameters'>{param}"
    inv, ws = book(tmp_path, deps=xml_deps)
    assert not [f for f in inv["flags"] if f["code"] == "TEK-F001"], inv["flags"]


def test_computed_sort_is_a_sort(tmp_path):
    inv, ws = book(tmp_path, view_extra=(
        "<computed-sort column='[ds].[none:a:nk]' direction='DESC' using='[ds].[sum:n:qk]'/>"))
    assert ws["parse_status"] == "ok", inv["flags"]
    assert ws["sorts"][0]["kind"] == "computed-sort"
    assert ws["sorts"][0]["settings"]["direction"] == "DESC"


def test_look_only_parts_are_skipped(tmp_path):
    inv, ws = book(
        tmp_path,
        pane="<mark class='Bar'/><mark-sizing mark-sizing-setting='marks-scaling-off'/>"
             "<label-data column='[ds].[sum:n:qk]'/>",
        table_extra="<show-full-range><column>[ds].[none:a:nk]</column></show-full-range>")
    assert ws["parse_status"] == "ok", inv["flags"]


def test_forecast_blocks_only_when_on(tmp_path):
    off = "<forecast-specification enabled='false' model-type='auto-season'/>"
    _, ws = book(tmp_path, table_extra=off)
    assert ws["parse_status"] == "ok"
    _, ws = book(tmp_path, table_extra="<forecast-specification model-type='auto-season'/>")
    assert ws["blocking"] == ["TEK-F032"]


def test_pie_slice_size_is_an_encoding(tmp_path):
    inv, ws = book(tmp_path, pane="<mark class='Pie'/><encodings>"
                                  "<wedge-size column='[ds].[sum:n:qk]'/></encodings>")
    assert ws["parse_status"] == "ok", inv["flags"]
    assert [e["channel"] for e in ws["panes"][0]["encodings"]] == ["wedge-size"]


def test_geometry_is_a_map(tmp_path):
    _, ws = book(tmp_path, pane="<mark class='Automatic'/><encodings>"
                                "<geometry column='[ds].[none:a:nk]'/></encodings>")
    assert ws["blocking"] == ["TEK-F024"]


def test_filter_that_moves_to_the_latest_value(tmp_path):
    flt = ("<filter class='categorical' column='[ds].[none:a:nk]'>"
           "<groupfilter function='member' level='[none:a:nk]' member='&quot;x&quot;' "
           "user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate'/>"
           "<preset type='last-values'/></filter>")
    _, ws = book(tmp_path, view_extra=flt)
    assert ws["parse_status"] == "ok" and ws["filters"][0]["latest"] is True


def test_filter_values_drop_tableau_escapes():
    """Seen in public workbooks: "Nagaland\\#" and "P\\#LE3008" for values with #."""
    assert parse.member('"P\\#LE3008"')["value"] == "P#LE3008"
    assert parse.member('"plain"')["value"] == "plain"


def test_look_only_parts_from_public_workbooks(tmp_path):
    inv, ws = book(
        tmp_path,
        table_extra="<tooltip-style tooltip-mode='none'/><mark-labels/><annotations/>"
                    "<percentages enabled='false' mode='column'/>",
        view_extra="<natural-sort/><hide-sort-controls/>",
        pane="<mark class='Bar'/><dropline/><trendline/>")
    assert ws["parse_status"] == "ok", inv["flags"]
    assert ws["notes"] == ["TEK-N012"]


def test_percentage_of_is_read(tmp_path):
    _, ws = book(tmp_path, table_extra="<percentages enabled='true' mode='column'/>")
    assert ws["blocking"] == [] and ws["percentages"] == "column"     # built at stage 4
    _, ws = book(tmp_path, table_extra="<percentages enabled='false' mode='row'/>")
    assert ws["percentages"] is None


def test_measure_names_filter_of_all(tmp_path):
    # "All" hides nothing. With Measure Values, the measures are those the
    # view depends on.
    flt = ("<filter class='categorical' column='[ds].[:Measure Names]'>"
           "<groupfilter function='level-members' level='[:Measure Names]'/></filter>")
    _, ws = book(tmp_path, view_extra=flt, rows="[ds].[:Measure Names]", cols="[ds].[sum:n:qk]")
    assert ws["blocking"] == [], ws


def test_the_group_exclude_on_marks_makes_is_not_a_set(tmp_path):
    """Tableau adds a hidden group for "Exclude" (and "Keep Only") on marks;
    the combinations are in the sheet's filter, so the group is no blocker
    (22 such groups in the public workbooks)."""
    grp = ("<group hidden='true' name='[Exclusions (a,n)]' name-style='unqualified' user:auto-column='exclude'>"
           "<groupfilter function='crossjoin'><groupfilter function='level-members' level='[none:a:nk]'/>"
           "<groupfilter function='level-members' level='[none:n:ok]'/></groupfilter></group>")
    inv, ws = book(tmp_path, columns=grp)
    assert ws["parse_status"] == "ok"
    assert not [f for f in inv["flags"] if f["code"] == "TEK-F025"]


def _workbook_with(tmp_path, extra: str):
    path = tmp_path / "g.twb"
    path.write_text(f"<workbook {NS} version='18.1'><datasources/><worksheets/>{extra}</workbook>", encoding="utf-8")
    return parse.build_inventory(loader.load(path))


def test_datagraph_wiring_a_title_to_a_parameter_is_read(tmp_path):
    """Tableau 2023.2 on: an axis title written from a parameter (seen in
    three public workbooks, which it blocked whole)."""
    inv = _workbook_with(tmp_path, "<datagraph><graph><nodes>"
                         "<single-value-field-node fieldname='[Parameters].[P]' node-guid='a'/>"
                         "<_.fcp.DatagraphNodeAxisTitle.true...axis-title-node fieldname='[x].[y]' node-guid='b'/>"
                         "</nodes><edges/></graph></datagraph>")
    assert not inv["flags"]
    inv = _workbook_with(tmp_path, "<datagraph><graph><nodes>"
                         "<dashboard-zone-visibility-node node-guid='c'/></nodes></graph></datagraph>")
    assert [f["code"] for f in inv["flags"]] == ["TEK-N014"]
    inv = _workbook_with(tmp_path, "<datagraph><graph><nodes><new-kind-node/></nodes></graph></datagraph>")
    assert [f["code"] for f in inv["flags"]] == ["TEK-F001"]


def test_a_data_source_filter_scoped_to_its_only_table(tmp_path):
    """Tableau 2023 on writes data source filters "scoped" to a logical
    table; with one table that is the data source (nine public sheets)."""
    flt = ("<filter _.fcp.ObjectFiltersUI.true...logical-table-scoped='true' class='quantitative' "
           "column='[n]' filter-group='2' included-values='in-range'><min>2011</min></filter>")
    inv, ws = book(tmp_path, ds_extra=flt)
    assert ws["parse_status"] == "ok"
    assert not [f for f in inv["flags"] if f["code"] in ("TEK-F002", "TEK-F012")]
