#!/usr/bin/env python3
"""Write the truth workbook: a Tableau workbook whose sheets are the truth
cases, connected live to the BigQuery tables in the sandbox project.

Opened in Tableau Desktop (the free edition is enough), each sheet makes
Tableau send its own SQL to BigQuery. That SQL, and its results, are then
read from BigQuery's job history and compared with this project's queries
(DESIGN.md section 10).

    python tools/make_truth_workbook.py --project tableau-exit-kit --out truth.twb

The XML follows the shape of a workbook Tableau Desktop 2023.2 wrote for a
BigQuery connection, in the older single-table form that every version opens.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from xml.sax.saxutils import quoteattr

Q = "&quot;"
REMOTE_TYPE = {"string": 129, "integer": 20, "real": 5, "date": 7}


# Tableau's schema wants every window to hold its cards (the shelves and
# cards around the view), then an optional viewpoint.
CARDS = ("<cards><edge name='left'><strip size='160'><card type='pages' /><card type='filters' />"
         "<card type='marks' /></strip></edge><edge name='top'><strip size='2147483647'>"
         "<card type='columns' /></strip><strip size='2147483647'><card type='rows' /></strip>"
         "<strip size='31'><card type='title' /></strip></edge></cards>")


def window(name: str, inner: str = "") -> str:
    return f"<window class='worksheet' name={name}>{CARDS}{inner}</window>"


def attr(v: str) -> str:
    return quoteattr(v)


def connection(name: str, project: str, dataset: str) -> str:
    return (f"<named-connection caption='BigQuery' name='{name}'>"
            f"<connection CATALOG={attr(project)} EXECCATALOG={attr(project)} authentication='oauth' "
            f"class='bigquery' connection-dialect='google-sql' project={attr(project)} "
            f"schema={attr(dataset)} server-oauth='' username='' />"
            f"</named-connection>")


def metadata(cols: list) -> str:
    out = []
    for table, name, kind in cols:
        out.append(
            "<metadata-record class='column'>"
            f"<remote-name>{name}</remote-name><remote-type>{REMOTE_TYPE[kind]}</remote-type>"
            f"<local-name>[{name}]</local-name><parent-name>[{table}]</parent-name>"
            f"<remote-alias>{name}</remote-alias><local-type>{kind}</local-type>"
            f"<aggregation>{'Sum' if kind in ('integer', 'real') else 'Count'}</aggregation>"
            "<contains-null>true</contains-null></metadata-record>")
    return "<metadata-records>" + "".join(out) + "</metadata-records>"


def column(name: str, kind: str, role: str, caption: str | None = None, formula: str | None = None) -> str:
    typ = {"string": "nominal", "boolean": "nominal", "date": "ordinal"}.get(kind, "quantitative" if role == "measure" else "ordinal")
    cap = f" caption={attr(caption)}" if caption else ""
    if formula is None:
        return f"<column{cap} datatype='{kind}' name='[{name}]' role='{role}' type='{typ}' />"
    return (f"<column{cap} datatype='{kind}' name='[{name}]' role='{role}' type='{typ}'>"
            f"<calculation class='tableau' formula={attr(formula)} /></column>")


ORDERS_COLS = [("orders", "order_id", "integer"), ("orders", "region", "string"),
               ("orders", "category", "string"), ("orders", "customer_id", "integer"),
               ("orders", "sales", "real")]
CUSTOMER_COLS = [("customers", "id", "integer"), ("customers", "segment", "string")]
SALES_COLS = [("orders", "order_id", "integer"), ("orders", "order_date", "date"),
              ("orders", "region", "string"), ("orders", "category", "string"),
              ("orders", "customer_id", "integer"), ("orders", "sales", "real"),
              ("orders", "profit", "real")]

FIXED = "{ FIXED [customer_id] : SUM([sales]) }"


def datasources(project: str) -> str:
    table = lambda ds, t: f"[{project}.{ds}].[{t}]"
    demo = (
        f"<datasource caption='Truth orders' inline='true' name='federated.truth01' version='18.1'>"
        f"<connection class='federated'><named-connections>{connection('bigquery.truth01', project, 'demo')}"
        f"</named-connections><relation connection='bigquery.truth01' name='orders' "
        f"table='{table('demo', 'orders')}' type='table' />{metadata(ORDERS_COLS)}</connection>"
        + column("Calculation_cs", "real", "measure", "Customer Sales", FIXED)
        + column("category", "string", "dimension", "Category")
        + column("customer_id", "integer", "dimension", "Customer Id")
        + column("region", "string", "dimension", "Region")
        + column("sales", "real", "measure", "Sales")
        + "</datasource>")

    def joined(name: str, kind: str, caption: str) -> str:
        return (
            f"<datasource caption={attr(caption)} inline='true' name='{name}' version='18.1'>"
            f"<connection class='federated'><named-connections>{connection('bigquery.' + name[-6:], project, 'demo')}"
            f"</named-connections><relation join='{kind}' type='join'><clause type='join'>"
            f"<expression op='='><expression op='[orders].[customer_id]' /><expression op='[customers].[id]' />"
            f"</expression></clause>"
            f"<relation connection='bigquery.{name[-6:]}' name='orders' table='{table('demo', 'orders')}' type='table' />"
            f"<relation connection='bigquery.{name[-6:]}' name='customers' table='{table('demo', 'customers')}' type='table' />"
            f"</relation>{metadata(ORDERS_COLS + CUSTOMER_COLS)}</connection>"
            + column("sales", "real", "measure", "Sales")
            + column("segment", "string", "dimension", "Segment")
            + "</datasource>")

    sales = (
        f"<datasource caption='Demo sales' inline='true' name='federated.sales01' version='18.1'>"
        f"<connection class='federated'><named-connections>{connection('bigquery.sales01', project, 'sales')}"
        f"</named-connections><relation connection='bigquery.sales01' name='orders' "
        f"table='{table('sales', 'orders')}' type='table' />{metadata(SALES_COLS)}</connection>"
        + column("Calculation_cs", "real", "measure", "Customer Sales", FIXED)
        + column("Calculation_pr", "real", "measure", "Profit Ratio", "SUM([profit]) / SUM([sales])")
        + column("Calculation_size", "string", "dimension", "Order Size",
                 "IF [sales] >= [Parameters].[Parameter 1] THEN \"Big\" ELSE \"Small\" END")
        + column("category", "string", "dimension", "Category")
        + column("customer_id", "integer", "dimension", "Customer Id")
        + column("order_date", "date", "dimension", "Order Date")
        + column("region", "string", "dimension", "Region")
        + column("sales", "real", "measure", "Sales")
        + "</datasource>")

    ties = (
        f"<datasource caption='Truth ties' inline='true' name='federated.ties01' version='18.1'>"
        f"<connection class='federated'><named-connections>{connection('bigquery.ties01', project, 'demo')}"
        f"</named-connections><relation connection='bigquery.ties01' name='ties' "
        f"table='{table('demo', 'ties')}' type='table' />"
        f"{metadata([('ties', 'name', 'string'), ('ties', 'value', 'real')])}</connection>"
        + column("name", "string", "dimension", "Name")
        + column("value", "real", "measure", "Value")
        + "</datasource>")

    params = (
        "<datasource hasconnection='false' inline='true' name='Parameters' version='18.1'>"
        "<aliases enabled='yes' />"
        "<column caption='Big order threshold' datatype='integer' name='[Parameter 1]' "
        "param-domain-type='range' role='measure' type='quantitative' value='500'>"
        "<calculation class='tableau' formula='500' /><range granularity='50' max='1000' min='100' />"
        "</column></datasource>")
    return ("<datasources>" + params + demo + joined("federated.inner1", "inner", "Truth inner join")
            + joined("federated.left01", "left", "Truth left join") + sales + ties + "</datasources>")


def instance(column_name: str, derivation: str, name: str, typ: str) -> str:
    return (f"<column-instance column='[{column_name}]' derivation='{derivation}' "
            f"name='[{name}]' pivot='key' type='{typ}' />")


def exclude(ds: str, field: str, values: list, context: bool = False) -> str:
    ctx = " context='true'" if context else ""
    members = "".join(f"<groupfilter function='member' level='[{field}]' member='{m}' />" for m in values)
    if len(values) > 1:
        members = f"<groupfilter function='union'>{members}</groupfilter>"
    return (f"<filter class='categorical' column='[{ds}].[{field}]'{ctx}>"
            f"<groupfilter function='except' user:ui-domain='database' user:ui-enumeration='exclusive' "
            f"user:ui-marker='enumerate'><groupfilter function='level-members' level='[{field}]' />"
            f"{members}</groupfilter></filter>")


def include(ds: str, field: str, values: list, context: bool = False) -> str:
    ctx = " context='true'" if context else ""
    members = "".join(f"<groupfilter function='member' level='[{field}]' member='{m}' />" for m in values)
    if len(values) > 1:
        return (f"<filter class='categorical' column='[{ds}].[{field}]'{ctx}>"
                f"<groupfilter function='union' user:ui-domain='database' user:ui-enumeration='inclusive' "
                f"user:ui-marker='enumerate'>{members}</groupfilter></filter>")
    m = values[0]
    return (f"<filter class='categorical' column='[{ds}].[{field}]'{ctx}>"
            f"<groupfilter function='member' level='[{field}]' member='{m}' user:ui-domain='database' "
            f"user:ui-enumeration='inclusive' user:ui-marker='enumerate' /></filter>")


def worksheet(name: str, ds: str, caption: str, deps: str, rows: str, cols: str,
              filters: str = "", mark: str = "Automatic") -> str:
    return (
        f"<worksheet name={attr(name)}><table><view>"
        f"<datasources><datasource caption={attr(caption)} name='{ds}' /></datasources>"
        f"<datasource-dependencies datasource='{ds}'>{deps}</datasource-dependencies>"
        f"{filters}<aggregation value='true' /></view><style />"
        f"<panes><pane selection-relaxation-option='selection-relaxation-allow'>"
        f"<view><breakdown value='auto' /></view><mark class='{mark}' /></pane></panes>"
        f"<rows>{rows}</rows><cols>{cols}</cols></table></worksheet>")


def worksheets() -> list:
    T, I, L, S = "federated.truth01", "federated.inner1", "federated.left01", "federated.sales01"
    cat = column("category", "string", "dimension", "Category") + instance("category", "None", "none:category:nk", "nominal")
    reg = column("region", "string", "dimension", "Region") + instance("region", "None", "none:region:nk", "nominal")
    sales = column("sales", "real", "measure", "Sales") + instance("sales", "Sum", "sum:sales:qk", "quantitative")
    cs = (column("Calculation_cs", "real", "measure", "Customer Sales", FIXED)
          + column("customer_id", "integer", "dimension", "Customer Id")
          + instance("Calculation_cs", "Avg", "avg:Calculation_cs:qk", "quantitative"))
    seg = column("segment", "string", "dimension", "Segment") + instance("segment", "None", "none:segment:nk", "nominal")
    west, east = f"{Q}West{Q}", f"{Q}East{Q}"
    sheets = [
        worksheet("T1 FIXED with a dimension filter", T, "Truth orders", cat + reg + cs,
                  f"[{T}].[none:category:nk]", f"[{T}].[avg:Calculation_cs:qk]",
                  exclude(T, "none:region:nk", [west])),
        worksheet("T2 FIXED with a context filter", T, "Truth orders", cat + reg + cs,
                  f"[{T}].[none:category:nk]", f"[{T}].[avg:Calculation_cs:qk]",
                  exclude(T, "none:region:nk", [west], context=True)),
        worksheet("T3 Exclude keeps NULL", T, "Truth orders", cat + reg + sales,
                  f"[{T}].[none:category:nk]", f"[{T}].[sum:sales:qk]",
                  exclude(T, "none:region:nk", [east])),
        worksheet("T4 Include with NULL", T, "Truth orders", cat + reg + sales,
                  f"[{T}].[none:category:nk]", f"[{T}].[sum:sales:qk]",
                  include(T, "none:region:nk", [east, "%null%"])),
        worksheet("T5 Measure filter", T, "Truth orders", reg + sales,
                  f"[{T}].[none:region:nk]", f"[{T}].[sum:sales:qk]",
                  f"<filter class='quantitative' column='[{T}].[sum:sales:qk]' included-values='in-range'>"
                  f"<min>20</min></filter>"),
        worksheet("T6 Inner join", I, "Truth inner join", seg + sales,
                  f"[{I}].[none:segment:nk]", f"[{I}].[sum:sales:qk]"),
        worksheet("T7 Left join", L, "Truth left join", seg + sales,
                  f"[{L}].[none:segment:nk]", f"[{L}].[sum:sales:qk]"),
    ]
    # Ties at a Top N edge, and how Tableau writes a value with # or \ in a
    # filter (the SQL it sends shows the value it means).
    X = "federated.ties01"
    name = column("name", "string", "dimension", "Name") + instance("name", "None", "none:name:nk", "nominal")
    val = column("value", "real", "measure", "Value") + instance("value", "Sum", "sum:value:qk", "quantitative")
    sheets += [
        worksheet("T8 Top 1 with a tie", X, "Truth ties", name + val,
                  f"[{X}].[none:name:nk]", f"[{X}].[sum:value:qk]",
                  f"<filter class='categorical' column='[{X}].[none:name:nk]'>"
                  f"<groupfilter count='1' end='top' function='end' units='records' user:ui-marker='end' "
                  f"user:ui-top-by-field='true'><groupfilter direction='DESC' expression='SUM([value])' "
                  f"function='order' user:ui-marker='order'><groupfilter function='level-members' "
                  f"level='[none:name:nk]' /></groupfilter></groupfilter></filter>"),
        worksheet("T9 Filter value with #", X, "Truth ties", name + val,
                  f"[{X}].[none:name:nk]", f"[{X}].[sum:value:qk]",
                  include(X, "none:name:nk", [f"{Q}P\\#1{Q}"])),
        worksheet("T10 Filter value with backslash", X, "Truth ties", name + val,
                  f"[{X}].[none:name:nk]", f"[{X}].[sum:value:qk]",
                  include(X, "none:name:nk", [f"{Q}x\\\\y{Q}"])),
    ]

    # The demo dashboard's charts, on the demo sales table.
    d = lambda c, k, r="dimension", cap=None, f=None: column(c, k, r, cap, f)
    sheets += [
        worksheet("Sales by Region", S, "Demo sales",
                  d("category", "string") + d("region", "string") + d("sales", "real", "measure")
                  + instance("category", "None", "none:category:nk", "nominal")
                  + instance("region", "None", "none:region:nk", "nominal")
                  + instance("sales", "Sum", "sum:sales:qk", "quantitative"),
                  f"[{S}].[none:region:nk]", f"[{S}].[sum:sales:qk]",
                  include(S, "none:category:nk", [f"{Q}Technology{Q}", f"{Q}Furniture{Q}"])),
        worksheet("Monthly Sales", S, "Demo sales",
                  d("order_date", "date") + d("region", "string") + d("sales", "real", "measure")
                  + instance("order_date", "Month-Trunc", "tmn:order_date:qk", "quantitative")
                  + instance("order_date", "None", "none:order_date:qk", "quantitative")
                  + instance("region", "None", "none:region:nk", "nominal")
                  + instance("sales", "Sum", "sum:sales:qk", "quantitative"),
                  f"[{S}].[sum:sales:qk]", f"[{S}].[tmn:order_date:qk]",
                  f"<filter class='quantitative' column='[{S}].[none:order_date:qk]' included-values='in-range'>"
                  f"<min>#2025-01-01#</min><max>#2025-12-31#</max></filter>"
                  + exclude(S, "none:region:nk", [f"{Q}LATAM{Q}"], context=True), mark="Line"),
        worksheet("Customers", S, "Demo sales",
                  d("customer_id", "integer") + instance("customer_id", "CountD", "ctd:customer_id:qk", "quantitative"),
                  "", "", mark="Text").replace(
                      "<mark class='Text' /></pane>",
                      f"<mark class='Text' /><encodings><text column='[{S}].[ctd:customer_id:qk]' /></encodings></pane>"),
        worksheet("Profit Ratio by Size", S, "Demo sales",
                  d("Calculation_pr", "real", "measure", "Profit Ratio", "SUM([profit]) / SUM([sales])")
                  + d("Calculation_size", "string", "dimension", "Order Size",
                      "IF [sales] >= [Parameters].[Parameter 1] THEN \"Big\" ELSE \"Small\" END")
                  + instance("Calculation_pr", "User", "usr:Calculation_pr:qk", "quantitative")
                  + instance("Calculation_size", "None", "none:Calculation_size:nk", "nominal"),
                  f"[{S}].[none:Calculation_size:nk]", f"[{S}].[usr:Calculation_pr:qk]", mark="Bar"),
        worksheet("Loose Sheet", S, "Demo sales",
                  d("category", "string") + cs.replace("federated.truth01", S)
                  + instance("category", "None", "none:category:nk", "nominal"),
                  f"[{S}].[none:category:nk]", f"[{S}].[avg:Calculation_cs:qk]"),
    ]
    return sheets


def workbook(project: str) -> str:
    sheets = worksheets()
    names = [s.split("name=", 1)[1].split(">", 1)[0] for s in sheets]
    windows = "".join(window(n) for n in names)
    return ("<?xml version='1.0' encoding='utf-8' ?>\n"
            "<!-- Truth workbook for tableau-exit-kit. Written by tools/make_truth_workbook.py. -->\n"
            "<workbook original-version='18.1' source-build='2023.2.4 (20232.23.1215.0350)' "
            "source-platform='mac' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>"
            "<preferences><preference name='ui.shelf.height' value='26' /></preferences>"
            + datasources(project)
            + "<worksheets>" + "".join(sheets) + "</worksheets>"
            + f"<windows source-height='30'>{windows}</windows></workbook>\n")


# --------------------------------------------------------------------------
# The second workbook: relationships and table calculations. Kept apart so
# that, if Tableau refuses its newer XML, the first workbook still opens.
# Table calculations are worked out by Tableau itself, not by BigQuery, so
# these sheets are small text tables whose numbers can be read off the screen.
# --------------------------------------------------------------------------

OBJ = "__tableau_internal_object_id__"
OID_ORDERS = "orders_6F1C2A9E0B7D4E52A1C3D5E7F9A0B2C4"
OID_CUSTOMERS = "customers_0A1B2C3D4E5F40718293A4B5C6D7E8F9"


def relationship_datasource(project: str) -> str:
    table = lambda t: f"[{project}.demo].[{t}]"
    conn = "bigquery.rel001"
    rel = lambda t: f"<relation connection='{conn}' name='{t}' table='{table(t)}' type='table' />"
    records = []
    for tbl, name, kind in ORDERS_COLS + CUSTOMER_COLS:
        oid = OID_ORDERS if tbl == "orders" else OID_CUSTOMERS
        records.append(
            "<metadata-record class='column'>"
            f"<remote-name>{name}</remote-name><remote-type>{REMOTE_TYPE[kind]}</remote-type>"
            f"<local-name>[{name}]</local-name><parent-name>[{tbl}]</parent-name>"
            f"<remote-alias>{name}</remote-alias><local-type>{kind}</local-type>"
            f"<aggregation>{'Sum' if kind in ('integer', 'real') else 'Count'}</aggregation>"
            "<contains-null>true</contains-null>"
            f"<_.fcp.ObjectModelEncapsulateLegacy.true...object-id>[{oid}]</_.fcp.ObjectModelEncapsulateLegacy.true...object-id>"
            "</metadata-record>")
    obj = lambda oid, cap, t: (f"<object caption='{cap}' id='{oid}'><properties context=''>{rel(t)}"
                               "</properties></object>")
    return (
        "<datasource caption='Truth relationship' inline='true' name='federated.rel001' version='18.1'>"
        f"<connection class='federated'><named-connections>{connection(conn, project, 'demo')}</named-connections>"
        f"<_.fcp.ObjectModelEncapsulateLegacy.false...relation type='collection'>{rel('orders')}{rel('customers')}"
        "</_.fcp.ObjectModelEncapsulateLegacy.false...relation>"
        f"<_.fcp.ObjectModelEncapsulateLegacy.true...relation type='collection'>{rel('orders')}{rel('customers')}"
        "</_.fcp.ObjectModelEncapsulateLegacy.true...relation>"
        f"<metadata-records>{''.join(records)}</metadata-records></connection>"
        f"<_.fcp.ObjectModelTableType.true...column caption='customers' datatype='table' "
        f"name='[{OBJ}].[{OID_CUSTOMERS}]' role='measure' type='quantitative' />"
        f"<_.fcp.ObjectModelTableType.true...column caption='orders' datatype='table' "
        f"name='[{OBJ}].[{OID_ORDERS}]' role='measure' type='quantitative' />"
        + column("sales", "real", "measure", "Sales") + column("segment", "string", "dimension", "Segment")
        + "<_.fcp.ObjectModelEncapsulateLegacy.true...object-graph><objects>"
        + obj(OID_ORDERS, "orders", "orders") + obj(OID_CUSTOMERS, "customers", "customers")
        + "</objects><relationships><relationship><expression op='='>"
          "<expression op='[customer_id]' /><expression op='[id]' /></expression>"
        f"<first-end-point object-id='{OID_ORDERS}' /><second-end-point object-id='{OID_CUSTOMERS}' />"
          "</relationship></relationships></_.fcp.ObjectModelEncapsulateLegacy.true...object-graph>"
        "</datasource>")


def text_sheet(name: str, ds: str, caption: str, deps: str, rows: str, texts: list, cols: str = "") -> str:
    enc = "".join(f"<text column='[{ds}].[{t}]' />" for t in texts)
    return worksheet(name, ds, caption, deps, rows, cols, mark="Text").replace(
        "<mark class='Text' /></pane>", f"<mark class='Text' /><encodings>{enc}</encodings></pane>")


def worksheets_two() -> list:
    R, T = "federated.rel001", "federated.truth01"
    seg = column("segment", "string", "dimension", "Segment") + instance("segment", "None", "none:segment:nk", "nominal")
    sales = column("sales", "real", "measure", "Sales") + instance("sales", "Sum", "sum:sales:qk", "quantitative")
    cust = (f"<_.fcp.ObjectModelTableType.true...column caption='customers' datatype='table' "
            f"name='[{OBJ}].[{OID_CUSTOMERS}]' role='measure' type='quantitative' />"
            f"<column-instance column='[{OBJ}].[{OID_CUSTOMERS}]' derivation='Count' "
            f"name='[{OBJ}].[cnt:{OID_CUSTOMERS}:qk]' pivot='key' type='quantitative' />")
    cat = column("category", "string", "dimension", "Category") + instance("category", "None", "none:category:nk", "nominal")
    reg = column("region", "string", "dimension", "Region") + instance("region", "None", "none:region:nk", "nominal")
    base_sales = column("sales", "real", "measure", "Sales")

    def calc_instance(name, derivation, typ, inner):
        return (f"<column-instance column='[sales]' derivation='Sum' name='[{name}]' pivot='key' "
                f"type='quantitative'>{inner}</column-instance>")

    # Tableau's ordering-type names the direction the calculation moves along:
    # 'Columns' is Table (down), 'Rows' is Table (across). Found in the
    # session of 15 Dec 2026, where the two had been the wrong way round.
    pct_rows = calc_instance("pcto:sum:sales:qk", "Sum", "q", "<table-calc ordering-type='Columns' type='PctTotal' />")
    pct_cols = calc_instance("pcto:sum:sales:qk", "Sum", "q", "<table-calc ordering-type='Rows' type='PctTotal' />")
    running = calc_instance("cum:sum:sales:qk", "Sum", "q",
                            "<table-calc aggregation='Sum' ordering-type='Columns' type='CumTotal' />")
    rank = (column("Calculation_rank", "integer", "measure", "Sales rank", "RANK(SUM([sales]))")
            + "<column-instance column='[Calculation_rank]' derivation='User' name='[usr:Calculation_rank:qk]' "
              "pivot='key' type='quantitative'><table-calc ordering-type='Columns' /></column-instance>")
    sum_inst = instance("sales", "Sum", "sum:sales:qk", "quantitative")
    return [
        text_sheet("R1 Sales by segment (relationship)", R, "Truth relationship", seg + sales,
                   f"[{R}].[none:segment:nk]", ["sum:sales:qk"]),
        text_sheet("R2 Customers by segment (relationship)", R, "Truth relationship", seg + cust,
                   f"[{R}].[none:segment:nk]", [f"{OBJ}].[cnt:{OID_CUSTOMERS}:qk"]),
        text_sheet("R3 Sales and customers by segment", R, "Truth relationship", seg + sales + cust,
                   f"[{R}].[none:segment:nk]", ["sum:sales:qk", f"{OBJ}].[cnt:{OID_CUSTOMERS}:qk"]),
        text_sheet("C1 Percent of total, down", T, "Truth orders", cat + base_sales + sum_inst + pct_rows,
                   f"[{T}].[none:category:nk]", ["sum:sales:qk", "pcto:sum:sales:qk"]),
        text_sheet("C2 Percent of total, across", T, "Truth orders", cat + base_sales + sum_inst + pct_cols,
                   f"[{T}].[none:category:nk]", ["sum:sales:qk", "pcto:sum:sales:qk"]),
        text_sheet("C3 Running total", T, "Truth orders", reg + base_sales + sum_inst + running,
                   f"[{T}].[none:region:nk]", ["sum:sales:qk", "cum:sum:sales:qk"]),
        text_sheet("C4 Rank", T, "Truth orders", reg + base_sales + sum_inst + rank,
                   f"[{T}].[none:region:nk]", ["sum:sales:qk", "usr:Calculation_rank:qk"]),
    ]


def workbook_two(project: str) -> str:
    sheets = worksheets_two()
    names = [s.split("name=", 1)[1].split(">", 1)[0] for s in sheets]
    windows = "".join(window(n) for n in names)
    truth_orders = datasources(project).split("<datasource caption='Truth orders'")[1].split("</datasource>")[0]
    return ("<?xml version='1.0' encoding='utf-8' ?>\n"
            "<!-- Truth workbook 2 for tableau-exit-kit. Written by tools/make_truth_workbook.py. -->\n"
            "<workbook original-version='18.1' source-build='2024.2.0 (20242.24.0613.1930)' "
            "source-platform='mac' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>"
            "<document-format-change-manifest>"
            "<_.fcp.ObjectModelEncapsulateLegacy.true...ObjectModelEncapsulateLegacy />"
            "<_.fcp.ObjectModelTableType.true...ObjectModelTableType />"
            "<_.fcp.SchemaViewerObjectModel.true...SchemaViewerObjectModel />"
            "</document-format-change-manifest>"
            "<preferences><preference name='ui.shelf.height' value='26' /></preferences>"
            "<datasources>" + relationship_datasource(project)
            + "<datasource caption='Truth orders'" + truth_orders + "</datasource></datasources>"
            + "<worksheets>" + "".join(sheets) + "</worksheets>"
            + f"<windows source-height='30'>{windows}</windows></workbook>\n")


# --------------------------------------------------------------------------
# The third workbook: groups, sets, pages, relative dates, Top N among a
# list, combinations of values, a Measure Names filter. Kept apart for the
# same reason: if Tableau refuses one of these hand-written forms, the first
# two workbooks still open. Every sheet here runs in BigQuery, so job
# history shows Tableau's own SQL for each.
# --------------------------------------------------------------------------

def group_column() -> str:
    """The group, declared in full: Tableau wants it so in each sheet that
    uses it too, with the field it groups (found in the session, 15 Dec 2026)."""
    return ("<column caption='Region (group)' datatype='string' name='[Region (group)]' role='dimension' "
             "type='nominal'><calculation class='categorical-bin' column='[region]' new-bin='true'>"
             f"<bin default-name='false' value='{Q}Coast{Q}'><value>{Q}East{Q}</value><value>{Q}West{Q}</value></bin>"
             f"<bin default-name='false' value='{Q}No region{Q}'><value>%null%</value></bin>"
             "</calculation></column>")


def group_and_sets() -> str:
    m = lambda v: f"<groupfilter function='member' level='[region]' member='{Q}{v}{Q}' />"
    group = group_column()
    listed = ("<group caption='Coast set' name='[Coast set]' name-style='unqualified' user:ui-builder='filter-group'>"
              f"<groupfilter function='union'>{m('East')}{m('West')}</groupfilter></group>")
    top = ("<group caption='Top 2 regions' name='[Top 2 regions]' name-style='unqualified' user:ui-builder='filter-group'>"
           "<groupfilter count='2' end='top' function='end' units='records' user:ui-marker='end' user:ui-top-by-field='true'>"
           "<groupfilter direction='DESC' expression='SUM([sales])' function='order' user:ui-marker='order'>"
           "<groupfilter function='level-members' level='[region]' /></groupfilter></groupfilter></group>")
    low = ("<group caption='Low regions' name='[Low regions]' name-style='unqualified' user:ui-builder='filter-group'>"
           "<groupfilter expression='SUM([sales]) &lt;= 0.' function='filter' user:ui-filter-by-field='true' "
           "user:ui-marker='filter-by'><groupfilter function='level-members' level='[region]' /></groupfilter></group>")
    both = ("<group caption='Top or low' name='[Top or low]' name-style='unqualified'><groupfilter function='union'>"
            "<groupfilter field='[Top 2 regions]' function='reference' />"
            "<groupfilter field='[Low regions]' function='reference' /></groupfilter></group>")
    return group + listed + top + low + both


def workbook_three(project: str) -> str:
    T, S = "federated.truth03", "federated.sales03"
    table = lambda ds, t: f"[{project}.{ds}].[{t}]"
    datasources_xml = (
        "<datasources>"
        f"<datasource caption='Truth orders 3' inline='true' name='{T}' version='18.1'>"
        f"<connection class='federated'><named-connections>{connection('bigquery.truth03', project, 'demo')}"
        f"</named-connections><relation connection='bigquery.truth03' name='orders' "
        f"table='{table('demo', 'orders')}' type='table' />{metadata(ORDERS_COLS)}</connection>"
        + column("category", "string", "dimension", "Category")
        + column("order_id", "integer", "dimension", "Order Id")
        + column("region", "string", "dimension", "Region")
        + column("sales", "real", "measure", "Sales")
        + group_and_sets()
        # Tableau declares the field an "Exclude" of marks filters on: without
        # it, Tableau drops the filter (found in the session, 15 Dec 2026).
        + "<group hidden='true' name='[Exclusions (region,category)]' name-style='unqualified' "
          "user:auto-column='exclude'><groupfilter function='crossjoin'>"
          "<groupfilter function='level-members' level='[none:region:nk]' />"
          "<groupfilter function='level-members' level='[none:category:nk]' />"
          "</groupfilter></group>"
        + "</datasource>"
        f"<datasource caption='Demo sales 3' inline='true' name='{S}' version='18.1'>"
        f"<connection class='federated'><named-connections>{connection('bigquery.sales03', project, 'sales')}"
        f"</named-connections><relation connection='bigquery.sales03' name='orders' "
        f"table='{table('sales', 'orders')}' type='table' />{metadata(SALES_COLS)}</connection>"
        + column("order_date", "date", "dimension", "Order Date")
        + column("sales", "real", "measure", "Sales")
        + "</datasource></datasources>")
    cat = column("category", "string", "dimension", "Category") + instance("category", "None", "none:category:nk", "nominal")
    reg = column("region", "string", "dimension", "Region") + instance("region", "None", "none:region:nk", "nominal")
    reg_col = column("region", "string", "dimension", "Region")
    sales = column("sales", "real", "measure", "Sales") + instance("sales", "Sum", "sum:sales:qk", "quantitative")
    io = lambda n: instance(n, "InOut", f"io:{n}:nk", "nominal")
    mem = lambda lvl, v: f"<groupfilter function='member' level='[{lvl}]' member='{v}' />"
    combos = (f"<filter class='categorical' column='[{T}].[Exclusions (region,category)]'>"
              "<groupfilter function='except' user:ui-domain='database' user:ui-enumeration='exclusive' user:ui-marker='enumerate'>"
              "<groupfilter function='crossjoin'><groupfilter function='level-members' level='[none:region:nk]' />"
              "<groupfilter function='level-members' level='[none:category:nk]' /></groupfilter>"
              "<groupfilter function='union'>"
              f"<groupfilter function='crossjoin'>{mem('none:region:nk', Q + 'East' + Q)}{mem('none:category:nk', Q + 'A' + Q)}</groupfilter>"
              f"<groupfilter function='crossjoin'>{mem('none:region:nk', Q + 'West' + Q)}{mem('none:category:nk', Q + 'B' + Q)}</groupfilter>"
              "</groupfilter></groupfilter></filter>")
    within = (f"<filter class='categorical' column='[{T}].[none:region:nk]'>"
              "<groupfilter count='1' end='top' function='end' units='records' user:ui-marker='end' user:ui-top-by-field='true'>"
              "<groupfilter direction='DESC' expression='SUM([sales])' function='order' user:ui-marker='order'>"
              "<groupfilter function='union' user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate'>"
              f"{mem('none:region:nk', Q + 'East' + Q)}{mem('none:region:nk', Q + 'West' + Q)}"
              "</groupfilter></groupfilter></groupfilter></filter>")
    names = (f"<filter class='categorical' column='[{T}].[:Measure Names]'><groupfilter function='union' user:op='manual'>"
             f"<groupfilter function='member' level='[:Measure Names]' member='{Q}[{T}].[sum:sales:qk]{Q}' />"
             "</groupfilter></filter>")
    count = column("order_id", "integer", "dimension", "Order Id") + instance("order_id", "Count", "cnt:order_id:qk", "quantitative")
    month = (column("order_date", "date", "dimension", "Order Date")
             + instance("order_date", "Month-Trunc", "tmn:order_date:qk", "quantitative")
             + instance("order_date", "None", "none:order_date:qk", "quantitative")
             + column("sales", "real", "measure", "Sales") + instance("sales", "Sum", "sum:sales:qk", "quantitative"))
    sheets = [
        worksheet("G1 Group", T, "Truth orders 3",
                  sales + reg_col + group_column()
                  + instance("Region (group)", "None", "none:Region (group):nk", "nominal"),
                  f"[{T}].[none:Region (group):nk]", f"[{T}].[sum:sales:qk]"),
        worksheet("S1 Listed set", T, "Truth orders 3", reg + sales + io("Coast set"),
                  f"([{T}].[none:region:nk] / [{T}].[io:Coast set:nk])", f"[{T}].[sum:sales:qk]"),
        worksheet("S2 Top N set", T, "Truth orders 3", reg + sales + io("Top 2 regions"),
                  f"([{T}].[none:region:nk] / [{T}].[io:Top 2 regions:nk])", f"[{T}].[sum:sales:qk]"),
        worksheet("S3 Condition set", T, "Truth orders 3", reg + sales + io("Low regions"),
                  f"([{T}].[none:region:nk] / [{T}].[io:Low regions:nk])", f"[{T}].[sum:sales:qk]"),
        worksheet("S4 Set of sets", T, "Truth orders 3", reg + sales + io("Top or low"),
                  f"([{T}].[none:region:nk] / [{T}].[io:Top or low:nk])", f"[{T}].[sum:sales:qk]"),
        worksheet("F1 Top 1 of East and West", T, "Truth orders 3", reg + sales,
                  f"[{T}].[none:region:nk]", f"[{T}].[sum:sales:qk]", within),
        worksheet("F2 Exclude combinations", T, "Truth orders 3", reg + cat + sales,
                  f"([{T}].[none:category:nk] / [{T}].[none:region:nk])", f"[{T}].[sum:sales:qk]", combos),
        worksheet("F3 Last year by month", S, "Demo sales 3", month,
                  f"[{S}].[sum:sales:qk]", f"[{S}].[tmn:order_date:qk]",
                  f"<filter class='relative-date' column='[{S}].[none:order_date:qk]' first-period='-1' "
                  "include-future='true' include-null='false' last-period='-1' period-type='year' />", mark="Line"),
        worksheet("M1 Measure Names filter", T, "Truth orders 3", cat + sales + count,
                  f"([{T}].[sum:sales:qk] + [{T}].[cnt:order_id:qk])", f"[{T}].[none:category:nk]", names),
        worksheet("P1 Pages", T, "Truth orders 3", cat + reg + sales,
                  f"[{T}].[none:category:nk]", f"[{T}].[sum:sales:qk]").replace(
                      "</cols></table>", f"</cols><pages><column>[{T}].[none:region:nk]</column></pages></table>"),
    ]
    names_ = [s_.split("name=", 1)[1].split(">", 1)[0] for s_ in sheets]
    windows = "".join(
        window(n, "<viewpoint><current-page><multibucket><bucket>&quot;West&quot;</bucket></multibucket>"
                  "</current-page></viewpoint>" if "P1 Pages" in n else "")
        for n in names_)
    return ("<?xml version='1.0' encoding='utf-8' ?>\n"
            "<!-- Truth workbook 3 for tableau-exit-kit. Written by tools/make_truth_workbook.py. -->\n"
            "<workbook original-version='18.1' source-build='2023.2.4 (20232.23.1215.0350)' "
            "source-platform='mac' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>"
            "<preferences><preference name='ui.shelf.height' value='26' /></preferences>"
            + datasources_xml + "<worksheets>" + "".join(sheets) + "</worksheets>"
            + f"<windows source-height='30'>{windows}</windows></workbook>\n")


def workbook_four(project: str) -> str:
    """Level of detail totals, INCLUDE and EXCLUDE, a pivot, and a quote
    written twice: what changed on 14 December 2026 (DESIGN.md 19, v0.15
    to v0.18). Every expected answer is in tools/truth4-answers.md."""
    T, V = "federated.truth04", "federated.pivot04"
    table = lambda ds, t: f"[{project}.{ds}].[{t}]"
    calcs = [
        ("Calculation_rs", "Region Sales", "{ FIXED [region] : SUM([sales]) }"),
        ("Calculation_cs", "Customer Sales", FIXED),
        ("Calculation_inc", "Per Customer", "{ INCLUDE [customer_id] : SUM([sales]) }"),
        ("Calculation_exc", "Without Category", "{ EXCLUDE [category] : SUM([sales]) }"),
        ("Calculation_share", "Against Region", "SUM([sales]) - AVG({ EXCLUDE [category] : SUM([sales]) })"),
        ("Calculation_in", "Average Per Customer", "AVG({ INCLUDE [customer_id] : SUM([sales]) })"),
    ]
    oneil = ("Calculation_q", "Is O'Neil", "[region] = 'O''Neil, \"x\"'")
    pivot_cols = [("Pivot", "Pivot Field Names", "string"), ("Pivot", "Pivot Field Values", "string"),
                  ("orders", "order_id", "integer"), ("orders", "customer_id", "integer"),
                  ("orders", "sales", "real")]
    datasources_xml = (
        "<datasources>"
        f"<datasource caption='Truth orders 4' inline='true' name='{T}' version='18.1'>"
        f"<connection class='federated'><named-connections>{connection('bigquery.truth04', project, 'demo')}"
        f"</named-connections><relation connection='bigquery.truth04' name='orders' "
        f"table='{table('demo', 'orders')}' type='table' />{metadata(ORDERS_COLS)}</connection>"
        + "".join(column(n, "real", "measure", c, f) for n, c, f in calcs)
        + column(oneil[0], "boolean", "dimension", oneil[1], oneil[2])
        + column("category", "string", "dimension", "Category")
        + column("customer_id", "integer", "dimension", "Customer Id")
        + column("region", "string", "dimension", "Region")
        + column("sales", "real", "measure", "Sales")
        + "</datasource>"
        f"<datasource caption='Truth pivot 4' inline='true' name='{V}' version='18.1'>"
        f"<connection class='federated'><named-connections>{connection('bigquery.pivot04', project, 'demo')}"
        "</named-connections><relation name='Pivot' type='pivot'><columns>"
        "<column datatype='string' name='Pivot Field Names' /><column datatype='string' name='Pivot Field Values' />"
        "</columns><tag name='Pivot Field Names'><value name='[region]' /><value name='[category]' /></tag>"
        "<groups><group name='Pivot Field Values'><field name='[orders].[region]' /><field name='[orders].[category]' />"
        f"</group></groups><relation connection='bigquery.pivot04' name='orders' table='{table('demo', 'orders')}' "
        f"type='table' /></relation>{metadata(pivot_cols)}</connection>"
        + column("Pivot Field Names", "string", "dimension", "Pivot Field Names")
        + column("Pivot Field Values", "string", "dimension", "Pivot Field Values")
        + column("order_id", "integer", "dimension", "Order Id")
        + column("sales", "real", "measure", "Sales")
        + "</datasource></datasources>")

    def dim(ds, n, cap):
        return column(n, "string", "dimension", cap) + instance(n, "None", f"none:{n}:nk", "nominal")

    def meas(ds, n, cap, derivation, prefix, kind="real", role="measure", formula=None):
        typ = "nominal" if derivation == "Attribute" else "quantitative"
        return column(n, kind, role, cap, formula) + instance(n, derivation, f"{prefix}:{n}:qk", typ)

    f = {n: (c, x) for n, c, x in calcs}
    reg, cat = dim(T, "region", "Region"), dim(T, "category", "Category")
    no_b = exclude(T, "none:category:nk", [Q + "B" + Q])
    rc = f"([{T}].[none:region:nk] / [{T}].[none:category:nk])"
    r = f"[{T}].[none:region:nk]"

    def lod(name, calc, derivation, prefix, rows, deps, filters=""):
        c, x = f[calc]
        return worksheet(name, T, "Truth orders 4", deps + meas(T, calc, c, derivation, prefix, formula=x),
                         rows, f"[{T}].[{prefix}:{calc}:qk]", filters)

    sheets = [
        lod("L1 SUM of a coarser FIXED", "Calculation_rs", "Sum", "sum", rc, reg + cat),
        lod("L2 AVG of a finer FIXED", "Calculation_cs", "Avg", "avg", f"[{T}].[none:category:nk]", cat),
        lod("L3 AVG of INCLUDE", "Calculation_inc", "Avg", "avg", r, reg),
        lod("L4 AVG of INCLUDE, B left out", "Calculation_inc", "Avg", "avg", r, reg + cat, no_b),
        lod("L5 SUM of EXCLUDE, B left out", "Calculation_exc", "Sum", "sum", rc, reg + cat, no_b),
        lod("L6 ATTR of EXCLUDE", "Calculation_exc", "Attribute", "attr", rc, reg + cat),
        lod("L7 A mark against its region", "Calculation_share", "User", "usr", rc, reg + cat),
        lod("L8 AVG of INCLUDE in a formula", "Calculation_in", "User", "usr", r, reg),
        lod("L9 ATTR of a finer FIXED", "Calculation_cs", "Attribute", "attr", r, reg),
        worksheet("Q1 A quote written twice", T, "Truth orders 4",
                  column(oneil[0], "boolean", "dimension", oneil[1], oneil[2])
                  + instance(oneil[0], "None", f"none:{oneil[0]}:nk", "nominal")
                  + column("sales", "real", "measure", "Sales") + instance("sales", "Sum", "sum:sales:qk", "quantitative"),
                  f"[{T}].[none:{oneil[0]}:nk]", f"[{T}].[sum:sales:qk]"),
        worksheet("V1 Pivot", V, "Truth pivot 4",
                  dim(V, "Pivot Field Names", "Pivot Field Names") + dim(V, "Pivot Field Values", "Pivot Field Values")
                  + column("sales", "real", "measure", "Sales") + instance("sales", "Sum", "sum:sales:qk", "quantitative"),
                  f"([{V}].[none:Pivot Field Names:nk] / [{V}].[none:Pivot Field Values:nk])", f"[{V}].[sum:sales:qk]"),
        worksheet("V2 Pivot rows", V, "Truth pivot 4",
                  dim(V, "Pivot Field Names", "Pivot Field Names")
                  + column("order_id", "integer", "dimension", "Order Id")
                  + instance("order_id", "Count", "cnt:order_id:qk", "quantitative"),
                  f"[{V}].[none:Pivot Field Names:nk]", f"[{V}].[cnt:order_id:qk]"),
    ]
    names_ = [s_.split("name=", 1)[1].split(">", 1)[0] for s_ in sheets]
    windows = "".join(window(n) for n in names_)
    return ("<?xml version='1.0' encoding='utf-8' ?>\n"
            "<!-- Truth workbook 4 for tableau-exit-kit. Written by tools/make_truth_workbook.py. -->\n"
            "<workbook original-version='18.1' source-build='2023.2.4 (20232.23.1215.0350)' "
            "source-platform='mac' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>"
            "<preferences><preference name='ui.shelf.height' value='26' /></preferences>"
            + datasources_xml + "<worksheets>" + "".join(sheets) + "</worksheets>"
            + f"<windows source-height='30'>{windows}</windows></workbook>\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--second", action="store_true",
                    help="write the second workbook: relationships and table calculations")
    ap.add_argument("--third", action="store_true",
                    help="write the third workbook: groups, sets, pages, relative dates and filter forms")
    ap.add_argument("--fourth", action="store_true",
                    help="write the fourth workbook: level of detail totals, INCLUDE, EXCLUDE, a pivot")
    args = ap.parse_args()
    text = workbook_two(args.project) if args.second else workbook_three(args.project) if args.third \
        else workbook_four(args.project) if args.fourth else workbook(args.project)
    args.out.write_text(text, encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
