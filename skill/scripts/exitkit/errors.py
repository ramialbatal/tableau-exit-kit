"""The fixed catalogue of error codes (DESIGN.md section 15).

Every stop and every flag has one code, one sentence for the user and one
action. Scripts report codes. Claude relays them and never works around one.

Kinds:
  stop   nothing is built (section 13)
  block  the worksheet that owns the item is not migrated
  note   the item is left out or changed, the worksheet still migrates
  bug    the skill itself failed
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Code:
    code: str
    kind: str
    message: str
    action: str


_CODES = [
    # --- stops -----------------------------------------------------------
    Code("TEK-S001", "stop", "The file could not be opened.",
         "Check the path and that the file still exists, then run again."),
    Code("TEK-S002", "stop", "The file is not a Tableau workbook or data source.",
         "Give a .twb or .twbx workbook, or a .tds or .tdsx data source."),
    Code("TEK-S003", "stop", "The packaged file is damaged or unsafe to open.",
         "Export the workbook again from Tableau."),
    Code("TEK-S004", "stop", "The package does not hold exactly one workbook or data source.",
         "Export the workbook again from Tableau as a single .twbx file."),
    Code("TEK-S005", "stop", "The workbook XML is damaged and cannot be read.",
         "Export the workbook again from Tableau."),
    Code("TEK-S006", "stop", "The file declares XML entities or a document type, which Tableau files never do.",
         "Do not use this file. Export the workbook again from Tableau."),
    Code("TEK-S007", "stop", "The file is larger or more deeply nested than the limits allow.",
         "Split the workbook, or raise the limit if you trust the file."),
    Code("TEK-S008", "stop", "The XML is not a Tableau workbook or data source.",
         "Give a file exported from Tableau."),
    Code("TEK-S009", "stop", "No data source in this workbook points at BigQuery.",
         "This version migrates BigQuery sources only. The sources found are listed in the inventory."),
    Code("TEK-S010", "stop", "A file from an earlier step is missing or cannot be read.",
         "Run the earlier step again. Do not write or repair the file by hand."),
    Code("TEK-S011", "stop", "A data source's queries have no billing project, or the one given is not a BigQuery project id.",
         "Ask the user which BigQuery project that data source's queries should bill to, then plan again with --bill."),
    Code("TEK-S012", "stop", "A data source named for billing is not one of the workbook's BigQuery data sources.",
         "Use a name or caption from the billing list that check_sql.py --billing prints."),
    Code("TEK-S013", "stop", "BigQuery's job history cannot be asked: the time, the location or the tables are not usable.",
         "Give the time with its time zone (2026-01-31T09:30:00+01:00) and the location of the data (us, eu, europe-west2). "
         "If no worksheet passed stage 5, there is nothing to compare."),
    # --- blocks ----------------------------------------------------------
    Code("TEK-F001", "block", "The workbook holds a part this version does not understand.",
         "Report the part named in the detail so a handler can be added."),
    Code("TEK-F002", "block", "A known part carries a setting this version does not understand.",
         "Report the setting named in the detail so a handler can be added."),
    Code("TEK-F010", "block", "The data source is not BigQuery.",
         "Move the data to BigQuery, or rebuild these charts by hand."),
    Code("TEK-F011", "block", "The data source is published on Tableau Server and its file was not provided.",
         "Download the data source from Tableau Server (.tds or .tdsx) and run again with it."),
    Code("TEK-F012", "block", "The data source uses relationships between tables in a way this version does not migrate.",
         "The detail says what. Relationships are migrated for measures of one table by dimensions of a related one; for the rest, use a join or a custom SQL query."),
    Code("TEK-F013", "block", "The worksheet blends data sources in a way this version does not migrate.",
         "The detail says what. Blends are migrated when each secondary source links to the primary on a field of the sheet; "
         "filters or pages on a secondary source's fields are not. Combine the sources in one query."),
    Code("TEK-F014", "block", "The connection runs initial SQL.",
         "Not migrated. Move what the initial SQL does into the tables or a view."),
    Code("TEK-F015", "block", "The connection uses BigQuery legacy SQL.",
         "Switch the connection to standard SQL in Tableau and export again."),
    Code("TEK-F016", "block", "The data source combines tables in a way this version does not migrate.",
         "The detail says what. Joins, pivots and unions of tables are migrated; unions of joined tables and all the files of a folder are not. Use a custom SQL query."),
    Code("TEK-F020", "block", "The worksheet uses a table calculation this version does not migrate.",
         "The detail says what. Running totals, rank, percent of total, differences and most table functions are migrated."),
    Code("TEK-F021", "block", "The worksheet uses a filter kind this version does not migrate.",
         "The detail says what. Lists, ranges, Top N, conditions and relative dates are migrated; wildcard filters and rarer forms are not."),
    Code("TEK-F022", "block", "A field is aggregated or split in a way this version does not migrate.",
         "The detail names the aggregation."),
    Code("TEK-F023", "block", "The worksheet uses Measure Names or Measure Values in a way this version does not migrate.",
         "Measure Names and Measure Values are migrated when the sheet lists its measures under Measure Values. The detail names the field."),
    Code("TEK-F024", "block", "The worksheet is a map this version does not migrate.",
         "The detail says why. Maps of countries, US states, counties, ZIP codes and cities, and of latitude and longitude, are migrated; "
         "maps of other places, of shapes from a spatial file, and with a number on rows or columns are not."),
    Code("TEK-F025", "block", "The worksheet uses a set, a bin or a group in a form this version does not migrate.",
         "The detail says what. Most sets, bins and groups are migrated; clusters are not. A calculated field with CASE can replace a group."),
    Code("TEK-F026", "block", "The worksheet depends on who is viewing it (a user filter or user function).",
         "The sheet is not migrated. Set the rule in BigQuery, with row access policies."),
    Code("TEK-F027", "block", "A calculated field passes raw SQL to the database.",
         "Not migrated. Rewrite the field with Tableau functions."),
    Code("TEK-F030", "block", "The worksheet refers to a data source or field that is not in the workbook.",
         "Open the workbook in Tableau, fix the broken reference and export again."),
    Code("TEK-F031", "block", "The worksheet uses the Pages shelf in a form that is not migrated.",
         "A sheet with one field on Pages shows the page saved in the workbook. Pages of several fields, or with no saved page, are not migrated. Use a filter in place of the page control."),
    Code("TEK-F032", "block", "The worksheet shows a forecast.",
         "Not migrated. Tableau works out forecasts itself, so no query can return them."),
    # --- blocks found while translating formulas (stage 3) ------------------
    Code("TEK-T001", "block", "A formula uses a function or operator outside the tested rules.",
         "The field is not translated. The detail names the function."),
    Code("TEK-T002", "block", "A formula could not be read.",
         "Open the field in Tableau and check that it is valid, then export again."),
    Code("TEK-T003", "block", "A formula combines types in a way the rules do not cover.",
         "The detail names the types. Add an explicit conversion in Tableau, or rebuild this field by hand."),
    Code("TEK-T004", "block", "A field's column was not found in the warehouse.",
         "The column may have been renamed or removed since the workbook was saved."),
    Code("TEK-T005", "block", "A formula uses a construct this version does not migrate.",
         "The detail names the construct."),
    Code("TEK-T006", "block", "A column has a type this version does not migrate.",
         "Arrays, records, bytes, time-of-day, geography and JSON columns are not migrated."),
    Code("TEK-T007", "block", "A pivot or a union puts columns of different types into one column.",
         "BigQuery needs one type for the column. Pivot or union only columns of one type, or cast them in a custom SQL query."),
    # --- blocks found while building the query (stage 4) ------------------
    Code("TEK-T101", "block", "The worksheet shows one mark per row (Aggregate Measures is off) with something this version does not migrate that way.",
         "The detail says what: a count, a total calculation, a level of detail value, a Top N, a set or a table calculation."),
    Code("TEK-T102", "block", "A field on the worksheet cannot be written as part of a query.",
         "The detail names the field or how it is totalled."),
    Code("TEK-T103", "block", "A filter on the worksheet cannot be written as SQL.",
         "The detail names the filter kind or value."),
    Code("TEK-T104", "block", "The data source's tables cannot be written as SQL.",
         "The detail names the part: a join, custom SQL with a parameter of an unknown type, or a table with no name."),
    # --- blocks found while checking each query (stage 5) ------------------
    Code("TEK-T201", "block", "The query is not a single read-only SELECT.",
         "Custom SQL must be one SELECT. The detail names what was found."),
    Code("TEK-T202", "block", "The query reads a table outside the datasets the workbook names.",
         "The detail names the dataset, or a table function that is not in one of them. "
         "Check the workbook's connection, or the custom SQL."),
    Code("TEK-T203", "block", "BigQuery rejected the query in a dry run.",
         "The detail gives BigQuery's message. A column or table may have changed since the workbook was saved."),
    Code("TEK-T204", "block", "The query would scan more data than the limit allows.",
         "Every viewer runs it on each load. Narrow it in Tableau with a filter, or raise the limit on purpose."),
    Code("TEK-T205", "block", "The query failed, or returned too many rows, when it was run once.",
         "The detail gives BigQuery's message or the row count."),
    Code("TEK-T206", "block", "BigQuery's answer does not have the columns the query names.",
         "This is a bug in the skill if it ever happens. Report it."),
    # --- notes -----------------------------------------------------------
    Code("TEK-T208", "block", "The map's places are not all known places of their kind.",
         "This version draws maps of countries, US states, counties, ZIP codes and cities. The detail names values it does not find. "
         "The sheet stays as a placeholder rather than a map that leaves places out."),
    Code("TEK-N001", "note", "Phone and tablet layouts are ignored.",
         "The default layout is used."),
    Code("TEK-N002", "note", "A dashboard object is left out.",
         "Images, web pages and extensions are not migrated."),
    Code("TEK-N003", "note", "The connection has settings that were not read.",
         "Only their names are listed. Values are never copied."),
    Code("TEK-N004", "note", "A reference line's confidence interval is left out.",
         "The marks and the other reference lines are drawn. Add it by hand on the new dashboard if needed."),
    Code("TEK-N005", "note", "The data source is an extract. It is migrated as a live query.",
         "Numbers will come from live data, not from the last extract refresh."),
    Code("TEK-N006", "note", "A calculated field is not used by any worksheet.",
         "It is not translated."),
    Code("TEK-N007", "note", "A custom SQL query contains parameters.",
         "Each becomes a dashboard filter where it can. One that cannot is written in at its saved value, "
         "and the report lists it."),
    Code("TEK-N008", "note", "Some dashboard actions are not migrated.",
         "Click to filter and highlighting are. Links and actions that change a parameter or a set are not."),
    Code("TEK-N009", "note", "A story is not migrated.",
         "Its sheets and dashboards are migrated on their own."),
    Code("TEK-N010", "note", "What a click had chosen when the workbook was saved is left out.",
         "The chart opens unfiltered. Click on the other chart to filter it."),
    Code("TEK-N012", "note", "A trend line of a kind this version does not know is left out.",
         "The chart's own numbers are unchanged. Add the line by hand on the new dashboard if needed."),
    Code("TEK-N013", "note", "A filter card stays at the choice saved in the workbook.",
         "Its values could not be read as a list a viewer can pick from. The detail says why."),
    Code("TEK-N011", "note", "A sheet's totals or subtotals are left out.",
         "They could not be worked out exactly: the detail says why. The other numbers are unchanged. Add totals by hand on the new dashboard if needed."),
    Code("TEK-N015", "note", "Weeks start on Sunday: the workbook does not say.",
         "Neither the data source nor the workbook's locale sets a week start, so Tableau takes it from "
         "the computer that opens the workbook. The migration uses Sunday, as Tableau does in English (US). "
         "Set the week start in Tableau (Date Properties) before migrating if the dashboard's weeks start on Monday."),
    Code("TEK-N017", "note", "Fiscal years are shown as calendar years.",
         "A data source's fiscal year starts in the month the detail names. The migration counts years "
         "and quarters from January, so a fiscal year or quarter on a sheet differs from Tableau's."),
    Code("TEK-N016", "note", "A parameter on the Marks card is left out.",
         "It is one value for every mark, so the chart's numbers are unchanged. The new chart does not "
         "draw or show it (as a color, label, size or tooltip line). The detail names the parameter and "
         "the shelf."),
    Code("TEK-N014", "note", "A dashboard part that a value shows or hides is always shown.",
         "Tableau shows or hides it by a parameter or a field (dynamic zone visibility); "
         "the new dashboard shows it. Its numbers are unchanged."),
    # --- bugs ------------------------------------------------------------
    Code("TEK-B001", "bug", "The skill failed in a way it should not.",
         "This is a bug in the skill. Report the code and the step. Do not write the missing output by hand."),
    Code("TEK-B002", "bug", "A file written by the skill does not pass its own checks.",
         "This is a bug in the skill. Report the code and the step. Do not edit the file by hand."),
]

CATALOGUE: dict[str, Code] = {c.code: c for c in _CODES}
assert len(CATALOGUE) == len(_CODES), "duplicate error code"


class StopError(Exception):
    """Raised to stop the run with a catalogue code. Never carries data values."""

    def __init__(self, code: str, detail: str = ""):
        assert CATALOGUE[code].kind == "stop", code
        super().__init__(f"{code} {detail}".strip())
        self.code = code
        self.detail = detail


class BugError(Exception):
    """Raised when the skill's own output is wrong."""

    def __init__(self, code: str, detail: str = ""):
        assert CATALOGUE[code].kind == "bug", code
        super().__init__(f"{code} {detail}".strip())
        self.code = code
        self.detail = detail


def describe(code: str, detail: str = "") -> dict:
    c = CATALOGUE[code]
    return {"code": c.code, "kind": c.kind, "message": c.message,
            "action": c.action, "detail": detail}


def reason(code: str, detail: str = "") -> dict:
    """Why a worksheet stopped at a stage, as the stage files record it."""
    c = CATALOGUE[code]
    return {"code": code, "message": c.message, "action": c.action, "detail": (detail or "")[:300]}


def render_markdown() -> str:
    """The catalogue as references/error-codes.md. A test keeps them in step."""
    titles = {"stop": "Stops", "block": "Blocks", "note": "Notes", "bug": "Bugs"}
    intro = {
        "stop": "Nothing is built.",
        "block": "The worksheet that owns the item is not migrated.",
        "note": "The item is left out or changed. The worksheet still migrates.",
        "bug": "The skill itself failed. Claude reports it and does not work around it.",
    }
    out = ["# Error codes", "",
           "Generated from `skill/scripts/exitkit/errors.py`. Do not edit by hand.", ""]
    for kind in ("stop", "block", "note", "bug"):
        out += [f"## {titles[kind]}", "", intro[kind], "",
                "| Code | What it means | What to do |", "|---|---|---|"]
        out += [f"| {c.code} | {c.message} | {c.action} |"
                for c in _CODES if c.kind == kind]
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    print(render_markdown(), end="")
