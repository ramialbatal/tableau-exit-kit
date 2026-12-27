"""Forms of sets, combined fields, calendars and filters that hold a sheet
back when one small thing in them is not read. The numbers are worked out by
hand from ORDERS in test_query.py."""

import pytest
from exitkit import loader, parse, rules

from test_query import COLUMNS, INSTANCES, ORDERS_SCHEMA, compile_book, run

SET_INST = INSTANCES + ("<column-instance column='[S]' derivation='InOut' name='[io:S:nk]' "
                        "pivot='key' type='nominal'/>")
ALL = "<groupfilter function='level-members' level='[region]'/>"


def ok(w):
    assert w["status"] == "compiled", w["reason"]
    return w


def group(name, body):
    return f"<group name='[{name}]' name-style='unqualified' user:ui-builder='filter-group'>{body}</group>"


@pytest.mark.parametrize("body,expected", [
    (ALL, {(True, 189.0)}),
    ("<groupfilter function='empty-level' member='[region]'/>", {(False, 189.0)}),
    # East to Q holds East (27) and O'Neil (0); West and Null are out.
    ("<groupfilter from='&quot;East&quot;' to='&quot;Q&quot;' function='range' level='[region]'/>",
     {(True, 27.0), (False, 162.0)}),
])
def test_a_set_of_everything_nothing_or_a_range(tmp_path, body, expected):
    _, w = compile_book(tmp_path, rows="[ds].[io:S:nk]", cols="[ds].[sum:sales:qk]",
                        ds_extra=group("S", body), instances=SET_INST)
    assert set(run(ok(w)["sql"])) == expected


COMBINED = ("<group auto-hidden='true' hidden='true' name='[Both]' name-style='unqualified'>"
            "<groupfilter function='crossjoin'><groupfilter function='level-members' level='[{}]'/>"
            "<groupfilter function='level-members' level='[category]'/></groupfilter></group>")
BOTH_INST = INSTANCES + ("<column-instance column='[Both]' derivation='None' name='[none:Both:nk]' "
                         "pivot='key' type='nominal'/>")


def test_a_combined_field_joins_its_values(tmp_path):
    _, w = compile_book(tmp_path, rows="[ds].[none:Both:nk]", cols="[ds].[sum:sales:qk]",
                        ds_extra=COMBINED.format("region"), instances=BOTH_INST)
    got = dict(run(ok(w)["sql"]))
    assert got["East, A"] == 7.0 and got["West, B"] == 5.0 and got["Null, B"] == 50.0


def test_a_combined_field_of_a_number_stays_blocked(tmp_path):
    inv, _ = compile_book(tmp_path, rows="[ds].[none:Both:nk]", cols="[ds].[sum:sales:qk]",
                          ds_extra=COMBINED.format("order_id"), instances=BOTH_INST)
    assert "TEK-F025" in inv["worksheets"][0]["blocking"]


def test_a_group_of_combined_values(tmp_path):
    cols = COLUMNS + ("<column name='[G]' datatype='string' role='dimension' type='nominal'>"
                      "<calculation class='categorical-bin' column='[Both]' default='&quot;Other&quot;'>"
                      "<bin value='&quot;mine&quot;'><value>(&quot;East&quot;,&quot;A&quot;)</value></bin>"
                      "</calculation></column>")
    inst = INSTANCES + ("<column-instance column='[G]' derivation='None' name='[none:G:nk]' "
                        "pivot='key' type='nominal'/>")
    _, w = compile_book(tmp_path, rows="[ds].[none:G:nk]", cols="[ds].[sum:sales:qk]", columns=cols,
                        ds_extra=COMBINED.format("region"), instances=inst)
    assert dict(run(ok(w)["sql"])) == {"mine": 7.0, "Other": 182.0}


def dated(tmp_path, derivation, prefix, calendar="ISO8601", filters="", kind="date"):
    cols = COLUMNS + f"<column name='[d]' datatype='{kind}' role='dimension' type='ordinal'/>"
    inst = INSTANCES + (f"<column-instance column='[d]' derivation='{derivation}' "
                        f"name='[{prefix}:d:ok]' pivot='key' type='ordinal'/>")
    return compile_book(tmp_path, rows=f"[ds].[{prefix}:d:ok]", cols="[ds].[sum:sales:qk]", columns=cols,
                        instances=inst, filters=filters,
                        ds_extra=f"<date-options start-of-week='monday'/>"
                                 f"<default-calendar-type>{calendar}</default-calendar-type>",
                        tables={"orders": {"columns": ORDERS_SCHEMA | {"d": kind.upper()}}})


@pytest.mark.parametrize("derivation,prefix,expected", [
    ("Year", "yr", "EXTRACT(ISOYEAR FROM `d`)"),
    ("Week", "wk", "EXTRACT(ISOWEEK FROM `d`)"),
    ("Quarter", "qr", "LEAST(4, DIV(EXTRACT(ISOWEEK FROM `d`) - 1, 13) + 1)"),
    ("Year-Trunc", "tyr", "DATE_TRUNC(`d`, ISOYEAR)"),
    ("Week-Trunc", "twk", "DATE_TRUNC(`d`, ISOWEEK)"),
])
def test_dates_follow_the_iso_calendar(tmp_path, derivation, prefix, expected):
    assert expected in ok(dated(tmp_path, derivation, prefix)[1])["sql"]


def test_a_month_on_the_iso_calendar_is_not_guessed(tmp_path):
    w = dated(tmp_path, "Month", "mn")[1]
    assert w["status"] == "not_compiled" and "ISO 8601" in w["reason"]["detail"]


def test_the_usual_calendar_changes_nothing_and_another_is_flagged(tmp_path):
    assert "EXTRACT(YEAR FROM `d`)" in ok(dated(tmp_path, "Year", "yr", "Gregorian")[1])["sql"]
    inv, _ = dated(tmp_path, "Year", "yr", "Other")
    assert "TEK-F001" in inv["worksheets"][0]["blocking"]


def test_a_range_of_whole_days_saved_as_numbers(tmp_path):
    flt = ("<filter class='categorical' column='[ds].[md:d:ok]'><groupfilter function='range' "
           "level='[md:d:ok]' from='20200130' to='20201007'/></filter>")
    sql = ok(dated(tmp_path, "MDY", "md", "Gregorian", flt)[1])["sql"]
    assert "`d` >= DATE '2020-01-30' AND `d` <= DATE '2020-10-07'" in sql


@pytest.mark.parametrize("low,expected", [("00:00:00", "`d` >= DATE '2020-01-30'"),
                                          ("08:00:00", "`d` > DATE '2020-01-30'")])
def test_a_time_of_day_in_a_range_on_a_date(tmp_path, low, expected):
    """A date is its midnight: the last day is kept whatever the time, the
    first only from midnight."""
    flt = (f"<filter class='quantitative' column='[ds].[d]' included-values='in-range'>"
           f"<min>#2020-01-30 {low}#</min><max>#2020-06-30 23:59:59#</max></filter>")
    sql = ok(dated(tmp_path, "Year", "yr", "Gregorian", flt)[1])["sql"]
    assert f"{expected} AND `d` <= DATE '2020-06-30'" in sql


def test_a_formula_of_constants_is_one_value(tmp_path):
    cols = COLUMNS + ("<column name='[Note]' datatype='string' role='dimension' type='nominal'>"
                      "<calculation class='tableau' formula='&quot;Read me&quot;'/></column>")
    inst = INSTANCES + ("<column-instance column='[Note]' derivation='User' name='[usr:Note:nk]' "
                        "pivot='key' type='nominal'/>")
    _, w = compile_book(tmp_path, rows="", cols="", columns=cols, instances=inst,
                        pane="<mark class='Text'/><encodings><text column='[ds].[usr:Note:nk]'/></encodings>")
    assert run(ok(w)["sql"]) == [("Read me",)]


def test_a_sheet_with_filters_alone_is_blank(tmp_path):
    flt = f"<filter class='categorical' column='[ds].[none:region:nk]'>{ALL}</filter>"
    inv, w = compile_book(tmp_path, rows="", cols="", filters=flt)
    assert inv["worksheets"][0]["parse_status"] == "empty" and w["status"] == "skipped"


def test_hiding_unknown_places_does_not_hold_a_map_back(tmp_path):
    cols = COLUMNS.replace("name='[region]' datatype='string'",
                           "name='[region]' datatype='string' semantic-role='[Country].[Name]'")
    hide = "".join(f"<filter class='quantitative' column='[ds].[{c} (generated)]' included-values='non-null'/>"
                   for c in ("Latitude", "Longitude"))
    _, w = compile_book(tmp_path, rows="[ds].[Latitude (generated)]", cols="[ds].[Longitude (generated)]",
                        columns=cols, filters=hide,
                        pane="<mark class='Automatic'/><encodings><lod column='[ds].[none:region:nk]'/>"
                             "<size column='[ds].[sum:sales:qk]'/></encodings>")
    assert ok(w)["map"]["level"] == "country"


# --- found by review before 0.6.0 ----------------------------------------------------------

@pytest.mark.parametrize("formula,sql", [
    ("-[n] ^ 2", "SAFE.POW(-`n`, 2)"),                  # Tableau negates first
    ("2 ^ 3 ^ 2", "SAFE.POW(SAFE.POW(2, 3), 2)"),       # and reads powers left to right
    ("[n] ^ -2", "SAFE.POW(`n`, -2)"),
])
def test_powers_as_tableau_reads_them(formula, sql):
    tr = rules.Translator({"n": rules.Column("`n`", "integer", "INT64")}, {"f": formula}, {})
    assert tr.field("f", rules.Context()).text == sql


def test_a_title_emptied_by_its_author_is_empty(tmp_path):
    inv, _ = compile_book(tmp_path, rows="[ds].[none:region:nk]", cols="[ds].[sum:sales:qk]")
    assert inv["worksheets"][0]["title"] is None            # no title element: the sheet's name
    xml = (tmp_path / "w.twb").read_text().replace("<table>", "<layout-options><title><formatted-text/></title>"
                                                   "</layout-options><table>", 1)
    (tmp_path / "w.twb").write_text(xml)
    assert parse.build_inventory(loader.load(tmp_path / "w.twb"))["worksheets"][0]["title"] == ""


def test_a_fiscal_year_not_from_january_is_noted(tmp_path):
    """Years are counted from January, so the report says the fiscal ones differ."""
    cols = COLUMNS + "<column name='[d]' datatype='date' role='dimension' type='ordinal'/>"
    inst = INSTANCES + "<column-instance column='[d]' derivation='Year' name='[yr:d:ok]' pivot='key' type='ordinal'/>"
    for month, noted in (("april", ["april"]), ("january", [])):
        inv, _ = compile_book(tmp_path, rows="[ds].[yr:d:ok]", cols="[ds].[sum:sales:qk]", columns=cols, instances=inst,
                              ds_extra=f"<date-options fiscal-year-start='{month}' start-of-week='monday'/>",
                              tables={"orders": {"columns": ORDERS_SCHEMA | {"d": "DATE"}}})
        assert [f["detail"] for f in inv["flags"] if f["code"] == "TEK-N017"] == noted
