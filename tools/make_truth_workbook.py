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
    typ = {"string": "nominal", "date": "ordinal"}.get(kind, "quantitative" if role == "measure" else "ordinal")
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

    params = (
        "<datasource hasconnection='false' inline='true' name='Parameters' version='18.1'>"
        "<aliases enabled='yes' />"
        "<column caption='Big order threshold' datatype='integer' name='[Parameter 1]' "
        "param-domain-type='range' role='measure' type='quantitative' value='500'>"
        "<calculation class='tableau' formula='500' /><range granularity='50' max='1000' min='100' />"
        "</column></datasource>")
    return ("<datasources>" + params + demo + joined("federated.inner1", "inner", "Truth inner join")
            + joined("federated.left01", "left", "Truth left join") + sales + "</datasources>")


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
    windows = "".join(f"<window class='worksheet' name={n} />" for n in names)
    return ("<?xml version='1.0' encoding='utf-8' ?>\n"
            "<!-- Truth workbook for tableau-exit-kit. Written by tools/make_truth_workbook.py. -->\n"
            "<workbook original-version='18.1' source-build='2023.2.4 (20232.23.1215.0350)' "
            "source-platform='mac' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>"
            "<preferences><preference name='ui.shelf.height' value='26' /></preferences>"
            + datasources(project)
            + "<worksheets>" + "".join(sheets) + "</worksheets>"
            + f"<windows source-height='30'>{windows}</windows></workbook>\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.write_text(workbook(args.project), encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
