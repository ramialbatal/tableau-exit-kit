"""Stage 3, tier 1: formula to BigQuery expression, by rules.

Each case is a formula, the types of its columns, and the exact SQL expected.
These pin the rules down. They do not prove a rule matches Tableau: that
needs numbers recorded from Tableau itself (DESIGN.md section 15).
"""

import random
import re

import pytest

from exitkit import rules
from exitkit.rules import Column, Context, Parameter, Translator, Untranslatable

TYPES = {"s": "STRING", "s2": "STRING", "n": "INT64", "n2": "INT64", "x": "FLOAT64",
         "m": "NUMERIC", "b": "BOOL", "d": "DATE", "d2": "DATE", "dt": "DATETIME",
         "ts": "TIMESTAMP"}
FORMULAS = {
    "ratio": "SUM([x]) / SUM([n])",
    "double": "[ratio] * 2",
    "plus": "[n] + 1",
    "loop_a": "[loop_b]",
    "loop_b": "[loop_a] + 1",
    "per_s": "{ FIXED [s] : SUM([x]) }",
}
PARAMS = {"Parameter 1": Parameter("p_int", "integer"), "Parameter 2": Parameter("p_str", "string"),
          "Parameter 3": Parameter("p_date", "date"), "Parameter 4": Parameter("p_real", "real")}


def translator(week_start=None):
    columns = {name: Column(f"`{name}`", rules.WAREHOUSE_KINDS[t], t) for name, t in TYPES.items()}
    return Translator(columns, dict(FORMULAS), PARAMS, week_start)


def tr(formula, week_start=None):
    t = translator(week_start)
    t.formulas["_"] = formula
    ctx = Context()
    return t.field("_", ctx), ctx


def fails(formula, week_start=None):
    with pytest.raises(Untranslatable) as e:
        tr(formula, week_start)
    return e.value.code


OK = [
    # --- a one-word field without its brackets, as Tableau takes it --------------
    ("SUM(n)", "SUM(`n`)", "integer"),
    ("{ FIXED s : SUM(n) }", "`__fixed_1`", "integer"),
    # --- a backslash is a character like any other ------------------------------
    ("REPLACE([s], '\\n', '')", "REPLACE(`s`, '\\\\n', '')", "string"),
    # --- aggregates -------------------------------------------------------------
    ("SUM([n])", "SUM(`n`)", "integer"),
    ("SUM([x])", "SUM(`x`)", "real"),
    ("AVG([n])", "AVG(`n`)", "real"),
    ("AVG([m])", "AVG(`m`)", "decimal"),
    ("MIN([d])", "MIN(`d`)", "date"),
    ("MAX([s])", "MAX(`s`)", "string"),
    ("COUNT([s])", "COUNT(`s`)", "integer"),
    ("COUNTD([s])", "COUNT(DISTINCT `s`)", "integer"),
    ("countd([s])", "COUNT(DISTINCT `s`)", "integer"),
    ("MIN([n], [x])", "LEAST(`n`, `x`)", "real"),
    ("MAX([d], [ts])", "GREATEST(TIMESTAMP(`d`), `ts`)", "timestamp"),
    ("SUM([n]) + 1", "SUM(`n`) + 1", "integer"),
    ("COUNT([__tableau_internal_object_id__].[t_ABC])", "COUNT(*)", "integer"),
    # --- arithmetic ---------------------------------------------------------------
    ("[n] + [x]", "`n` + `x`", "real"),
    ("[n] * [n2]", "`n` * `n2`", "integer"),
    ("[n] + [m]", "`n` + `m`", "decimal"),
    ("[n] / [n2]", "SAFE_DIVIDE(`n`, `n2`)", "real"),
    ("[m] / [n]", "SAFE_DIVIDE(`m`, `n`)", "decimal"),
    ("SUM([x]) / SUM([n])", "SAFE_DIVIDE(SUM(`x`), SUM(`n`))", "real"),
    ("([n] + 1) * 2", "(`n` + 1) * 2", "integer"),
    ("[n] + 1 * 2", "`n` + (1 * 2)", "integer"),
    ("[n] - [n2] - 1", "(`n` - `n2`) - 1", "integer"),
    ("-[n]", "-`n`", "integer"),
    ("-5", "-5", "integer"),
    ("[n] - -1", "`n` - -1", "integer"),
    ("1.5 * [n]", "1.5 * `n`", "real"),
    ("[s] + [s2]", "CONCAT(`s`, `s2`)", "string"),
    ("[s] + ' - ' + [s2]", "CONCAT(CONCAT(`s`, ' - '), `s2`)", "string"),
    ("[d] + 1", "DATE_ADD(`d`, INTERVAL 1 DAY)", "date"),
    ("[d] - 7", "DATE_SUB(`d`, INTERVAL 7 DAY)", "date"),
    ("[n] + [ts]", "TIMESTAMP_ADD(`ts`, INTERVAL `n` DAY)", "timestamp"),
    ("[d2] - [d]", "DATE_DIFF(`d2`, `d`, DAY)", "integer"),
    # --- comparison and logic --------------------------------------------------------
    ("[n] >= 10 AND [s] = 'a'", "(`n` >= 10) AND (`s` = 'a')", "boolean"),
    ("[b] OR NOT [b]", "`b` OR (NOT `b`)", "boolean"),
    ("[s] <> 'x'", "`s` != 'x'", "boolean"),
    ("[s] == 'x'", "`s` = 'x'", "boolean"),
    ("[n] != [x]", "`n` != `x`", "boolean"),
    ("[d] >= [ts]", "TIMESTAMP(`d`) >= `ts`", "boolean"),
    ("[dt] < [d]", "`dt` < DATETIME(`d`)", "boolean"),
    ("[d] = #2025-01-31#", "`d` = DATE '2025-01-31'", "boolean"),
    ("[ts] > #2025-01-31#", "`ts` > TIMESTAMP(DATE '2025-01-31')", "boolean"),
    ("[dt] > #2025-01-31 10:30:00#", "`dt` > DATETIME '2025-01-31 10:30:00'", "boolean"),
    ("[s] IN ('a', 'b')", "`s` IN ('a', 'b')", "boolean"),
    ("[n] IN (1, 2, 3)", "`n` IN (1, 2, 3)", "boolean"),
    ("[s] = NULL", "`s` = NULL", "boolean"),
    ("IF [n] > 1 THEN 'a' ELSEIF [n] > 0 THEN 'b' ELSE 'c' END",
     "CASE WHEN `n` > 1 THEN 'a' WHEN `n` > 0 THEN 'b' ELSE 'c' END", "string"),
    ("IF [b] THEN [n] END", "CASE WHEN `b` THEN `n` END", "integer"),
    ("IF [b] THEN [n] ELSE [x] END", "CASE WHEN `b` THEN `n` ELSE `x` END", "real"),
    ("IF [b] THEN [d] ELSE [ts] END", "CASE WHEN `b` THEN TIMESTAMP(`d`) ELSE `ts` END", "timestamp"),
    ("IF [b] THEN NULL ELSE [s] END", "CASE WHEN `b` THEN NULL ELSE `s` END", "string"),
    ("CASE [s] WHEN 'a' THEN 1 WHEN 'b' THEN 2 ELSE 0 END",
     "CASE `s` WHEN 'a' THEN 1 WHEN 'b' THEN 2 ELSE 0 END", "integer"),
    ("CASE [n] + 1 WHEN 2 THEN 'two' END", "CASE (`n` + 1) WHEN 2 THEN 'two' END", "string"),
    # IIF keeps Tableau's third state: a NULL test gives NULL, not the "else" value.
    ("IIF([n] > 0, 'p', 'q')", "CASE WHEN `n` > 0 THEN 'p' WHEN NOT (`n` > 0) THEN 'q' END", "string"),
    ("IIF([b], 1, 2, 3)", "CASE WHEN `b` THEN 1 WHEN NOT `b` THEN 2 ELSE 3 END", "integer"),
    ("IFNULL([s], 'x')", "IFNULL(`s`, 'x')", "string"),
    # --- more functions (v0.22) ----------------------------------------------------------
    ("[n] % 3", "IF(3 = 0, NULL, MOD(`n`, 3))", "integer"),
    ("STR([n])", "CAST(`n` AS STRING)", "string"),
    ("STR([d])", "CAST(`d` AS STRING)", "string"),
    ("STR([s])", "`s`", "string"),
    ("STR([x])", "CAST(`x` AS STRING)", "string"),           # "1.5", "2" for 2.0 (Tableau, 2026-12-16)
    ("STR([n] = 1)", "CAST(`n` = 1 AS STRING)", "string"),   # "true"
    ("DATENAME('quarter', [d])", "CAST(EXTRACT(QUARTER FROM `d`) AS STRING)", "string"),
    ("MID([s], FIND([s], '-') + 1)", "SUBSTR(`s`, GREATEST(STRPOS(`s`, '-') + 1, 1))", "string"),
    ("LEFT([s], LEN([s]) - 2)", "LEFT(`s`, GREATEST(LENGTH(`s`) - 2, 0))", "string"),
    ("MID([s], 0, 3)", "SUBSTR(`s`, 1, 3)", "string"),
    ("FIND([s], 'a', 3)", "INSTR(`s`, 'a', 3)", "integer"),
    ("FINDNTH([s], '/', 2)", "INSTR(`s`, '/', 1, 2)", "integer"),
    ("STARTSWITH([s], 'a')", "STARTS_WITH(`s`, 'a')", "boolean"),
    ("SPLIT([s], ',', 2)", "IF(`s` IS NULL, NULL, IFNULL(SPLIT(`s`, ',')[SAFE_OFFSET(1)], ''))", "string"),
    ("SPLIT([s], ',', -1)",
     "IF(`s` IS NULL, NULL, IFNULL(ARRAY_REVERSE(SPLIT(`s`, ','))[SAFE_OFFSET(0)], ''))", "string"),
    ("DATEPARSE('yyyy-MM-dd', [s])", "SAFE.PARSE_DATETIME('%Y-%m-%d', `s`)", "datetime"),
    ("DATEPARSE('MMM yyyy', [s])", "SAFE.PARSE_DATETIME('%b %Y', `s`)", "datetime"),
    ("DATENAME('month', [d])", "FORMAT_DATE('%B', `d`)", "string"),
    ("MAKEDATE([n], 1, 1)", "SAFE.DATE(`n`, 1, 1)", "date"),
    ("SQRT([x])", "SAFE.SQRT(`x`)", "real"),
    ("POWER([n], 2)", "SAFE.POW(`n`, 2)", "real"),
    ("LOG([x])", "SAFE.LOG10(`x`)", "real"),
    ("IFNULL([d], [ts])", "IFNULL(TIMESTAMP(`d`), `ts`)", "timestamp"),
    ("ZN([x])", "IFNULL(`x`, 0)", "real"),
    ("ZN(SUM([x]))", "IFNULL(SUM(`x`), 0)", "real"),
    ("ISNULL([s])", "(`s` IS NULL)", "boolean"),
    ("NOT ISNULL([n] + 1)", "NOT ((`n` + 1) IS NULL)", "boolean"),
    # --- dates ---------------------------------------------------------------------
    ("COUNTD(IF [d] >= DATEADD('day', -30, TODAY()) THEN [n] END)",
     "COUNT(DISTINCT CASE WHEN `d` >= DATE_ADD(CURRENT_DATE(), INTERVAL -30 DAY) THEN `n` END)", "integer"),
    # The same formula on a TIMESTAMP column needs a different expression.
    ("COUNTD(IF [ts] >= DATEADD('day', -30, TODAY()) THEN [n] END)",
     "COUNT(DISTINCT CASE WHEN `ts` >= TIMESTAMP(DATE_ADD(CURRENT_DATE(), INTERVAL -30 DAY)) THEN `n` END)",
     "integer"),
    ("DATETRUNC('month', [d])", "DATE_TRUNC(`d`, MONTH)", "date"),
    ("DATETRUNC('quarter', [dt])", "DATETIME_TRUNC(`dt`, QUARTER)", "datetime"),
    ("DATETRUNC('year', [ts])", "TIMESTAMP_TRUNC(`ts`, YEAR)", "timestamp"),
    ("DATETRUNC('hour', [ts])", "TIMESTAMP_TRUNC(`ts`, HOUR)", "timestamp"),
    ("DATETRUNC('hour', [d])", "`d`", "date"),
    ("DATETRUNC('week', [d], 'sunday')", "DATE_TRUNC(`d`, WEEK(SUNDAY))", "date"),
    ("DATEPART('year', [d])", "EXTRACT(YEAR FROM `d`)", "integer"),
    ("DATEPART('hour', [ts])", "EXTRACT(HOUR FROM `ts`)", "integer"),
    ("YEAR([ts])", "EXTRACT(YEAR FROM `ts`)", "integer"),
    ("QUARTER([d])", "EXTRACT(QUARTER FROM `d`)", "integer"),
    ("MONTH([dt])", "EXTRACT(MONTH FROM `dt`)", "integer"),
    ("DAY([d])", "EXTRACT(DAY FROM `d`)", "integer"),
    ("DATEADD('month', 1, [d])", "DATE_ADD(`d`, INTERVAL 1 MONTH)", "date"),
    ("DATEADD('year', -1, [dt])", "DATETIME_ADD(`dt`, INTERVAL -1 YEAR)", "datetime"),
    ("DATEADD('hour', 2, [d])", "DATETIME_ADD(DATETIME(`d`), INTERVAL 2 HOUR)", "datetime"),
    ("DATEADD('day', [n], [ts])", "TIMESTAMP_ADD(`ts`, INTERVAL `n` DAY)", "timestamp"),
    ("DATEADD('month', 1, [ts])",
     "TIMESTAMP(DATETIME_ADD(DATETIME(`ts`), INTERVAL 1 MONTH))", "timestamp"),
    ("DATEADD('day', [n] + 1, [d])", "DATE_ADD(`d`, INTERVAL (`n` + 1) DAY)", "date"),
    # DATEDIFF(part, start, end): the end comes first in BigQuery.
    ("DATEDIFF('day', [d], [d2])", "DATE_DIFF(`d2`, `d`, DAY)", "integer"),
    ("DATEDIFF('month', [dt], NOW())", "DATETIME_DIFF(CURRENT_DATETIME(), `dt`, MONTH)", "integer"),
    ("DATEDIFF('hour', [d], [d2])", "DATETIME_DIFF(DATETIME(`d2`), DATETIME(`d`), HOUR)", "integer"),
    ("DATEDIFF('day', [ts], [d])",
     "DATETIME_DIFF(DATETIME(TIMESTAMP(`d`)), DATETIME(`ts`), DAY)", "integer"),
    ("DATEDIFF('week', [d], [d2], 'monday')", "DATE_DIFF(`d2`, `d`, WEEK(MONDAY))", "integer"),
    ("TODAY()", "CURRENT_DATE()", "date"),
    ("NOW()", "CURRENT_DATETIME()", "datetime"),
    ("DATE([ts])", "DATE(`ts`)", "date"),
    ("DATE([d])", "`d`", "date"),
    # --- strings ---------------------------------------------------------------------
    ("CONTAINS([s], 'a')", "STRPOS(`s`, 'a') > 0", "boolean"),
    ("LEFT([s], 3)", "LEFT(`s`, 3)", "string"),
    ("RIGHT([s], 0)", "RIGHT(`s`, 0)", "string"),
    ("MID([s], 2)", "SUBSTR(`s`, 2)", "string"),
    ("MID([s], 2, 3)", "SUBSTR(`s`, 2, 3)", "string"),
    ("LEN([s])", "LENGTH(`s`)", "integer"),
    ("UPPER(TRIM([s]))", "UPPER(TRIM(`s`))", "string"),
    ("LOWER([s])", "LOWER(`s`)", "string"),
    ("REPLACE([s], 'a', 'b')", "REPLACE(`s`, 'a', 'b')", "string"),
    ('"it\'s"', "'it\\'s'", "string"),
    ("'say \"hi\"'", "'say \"hi\"'", "string"),
    # --- numbers ---------------------------------------------------------------------
    ("ROUND([x])", "ROUND(`x`)", "real"),
    ("ROUND([x], 2)", "ROUND(`x`, 2)", "real"),
    ("ROUND(SUM([x]) / SUM([n]), 1)", "ROUND(SAFE_DIVIDE(SUM(`x`), SUM(`n`)), 1)", "real"),
    ("ABS([n])", "ABS(`n`)", "integer"),
    ("CEILING([x])", "SAFE_CAST(CEIL(`x`) AS INT64)", "integer"),
    ("FLOOR([x])", "SAFE_CAST(FLOOR(`x`) AS INT64)", "integer"),
    ("FLOOR([n])", "`n`", "integer"),
    ("DIV([n], [n2])", "IF(`n2` = 0, NULL, DIV(`n`, `n2`))", "integer"),
    ("DIV([n], [n2] - 1)", "IF((`n2` - 1) = 0, NULL, DIV(`n`, `n2` - 1))", "integer"),
    # INT cuts the decimals off. A plain cast in BigQuery would round.
    ("INT([x])", "SAFE_CAST(TRUNC(`x`) AS INT64)", "integer"),
    ("INT([s])", "SAFE_CAST(TRUNC(SAFE_CAST(`s` AS FLOAT64)) AS INT64)", "integer"),
    ("INT([b])", "CAST(`b` AS INT64)", "integer"),
    ("SUM(INT([b])) / COUNT([s])", "SAFE_DIVIDE(SUM(CAST(`b` AS INT64)), COUNT(`s`))", "real"),
    ("FLOAT([n])", "CAST(`n` AS FLOAT64)", "real"),
    ("FLOAT([s])", "SAFE_CAST(`s` AS FLOAT64)", "real"),
    # --- other fields and parameters ----------------------------------------------------
    ("[ratio]", "SAFE_DIVIDE(SUM(`x`), SUM(`n`))", "real"),
    ("[double] + 1", "(SAFE_DIVIDE(SUM(`x`), SUM(`n`)) * 2) + 1", "real"),
    ("[plus] * 2", "(`n` + 1) * 2", "integer"),
    ("[n] > [Parameters].[Parameter 1]", "`n` > SAFE_CAST(TRUNC({{p_int}}) AS INT64)", "boolean"),
    ("[n] - [Parameters].[Parameter 1]", "`n` - SAFE_CAST(TRUNC({{p_int}}) AS INT64)", "integer"),
    ("[s] = [Parameters].[Parameter 2]", "`s` = '{{p_str}}'", "boolean"),
    ("[ts] >= [Parameters].[Parameter 3]", "`ts` >= TIMESTAMP(DATE '{{p_date}}')", "boolean"),
    ("[x] * [Parameters].[Parameter 4]", "`x` * ({{p_real}})", "real"),
    # --- powers, angles, spreads and the value rows share ------------------------------------
    ("[n] ^ 2 + 1", "SAFE.POW(`n`, 2) + 1", "real"),
    ("SIN([x]) + ACOS([x])", "SIN(`x`) + SAFE.ACOS(`x`)", "real"),
    ("RADIANS([x])", "(`x` * ACOS(-1) / 180)", "real"),
    ("STDEV([x])", "STDDEV_SAMP(`x`)", "real"),
    ("VARP([x])", "VAR_POP(`x`)", "real"),
    ("ATTR([s])", "CASE WHEN MIN(`s`) = MAX(`s`) THEN MIN(`s`) END", "string"),
    # --- comments ------------------------------------------------------------------------
    ("// a note\nSUM([n]) /* inline */ + 1", "SUM(`n`) + 1", "integer"),
]

FAIL = [
    # outside the rules
    ("REGEXP_EXTRACT_NTH([s], '(a)', 1)", "TEK-T001"),
    ("WINDOW_MEDIAN(SUM([n]), -1, 0)", "TEK-T005"),
    ("PERCENTILE([n], [x])", "TEK-T002"),
    ("PERCENTILE([n], 2)", "TEK-T002"),
    ("[x] % 2", "TEK-T003"),                 # modulo of a number with decimals
    ("[s] ^ 2", "TEK-T003"),
    # cannot be read
    ("", "TEK-T002"),
    ("SUM(", "TEK-T002"),
    ("[n] [n]", "TEK-T002"),
    ("region", "TEK-T004"),               # a field without brackets, and there is none
    ("IF [b] THEN 1", "TEK-T002"),
    ("CASE [s] ELSE 1 END", "TEK-T002"),
    ("'unclosed", "TEK-T002"),
    ("1e5", "TEK-T002"),
    ("SUM([n], [n])", "TEK-T002"),
    ("[loop_a]", "TEK-T002"),
    ("(" * 300 + "1" + ")" * 300, "TEK-T002"),
    # types that do not fit
    ("[s] + [n]", "TEK-T003"),
    ("[n] = 'a'", "TEK-T003"),
    ("[d] = [s]", "TEK-T003"),
    ("IF [b] THEN 1 ELSE 'a' END", "TEK-T003"),
    ("IF [n] THEN 1 END", "TEK-T003"),
    ("SUM([s])", "TEK-T003"),
    ("UPPER([n])", "TEK-T003"),
    ("DATEADD('day', 1.5, [d])", "TEK-T003"),
    ("DATEADD('day', 1, [s])", "TEK-T003"),
    ("DATEPART('hour', [d])", "TEK-T003"),
    ("[dt] - [dt]", "TEK-T003"),
    ("NOT [n]", "TEK-T003"),
    ("DATE([s])", "TEK-T003"),
    # a column that is not there
    ("[missing] + 1", "TEK-T004"),
    ("[Parameters].[Nope]", "TEK-T004"),
    # constructs not migrated
    ("SUM(SUM([n]))", "TEK-T005"),
    ("SUM([n]) + [n]", "TEK-T005"),
    ("IF SUM([n]) > 1 THEN [s] END", "TEK-T005"),
    ("{ INCLUDE [s] : [x] }", "TEK-T005"),             # no total inside
    ("{ EXCLUDE SUM([x]) : SUM([x]) }", "TEK-T005"),    # a total as a dimension
    ("{ FIXED [s] : { INCLUDE [s] : SUM([x]) } }", "TEK-T005"),
    ("{ FIXED [s] : [x] }", "TEK-T005"),
    ("{ FIXED [s] : SUM({ INCLUDE [s2] : SUM([x]) }) }", "TEK-T005"),
    ("{ FIXED SUM([n]) : SUM([x]) }", "TEK-T005"),
    ("DATETRUNC('week', [d])", "TEK-T005"),           # no week start set
    ("DATEPART('week', [d])", "TEK-T005"),            # weeks are numbered differently
    ("DATEPART('weekday', [d])", "TEK-T005"),
    ("DATETRUNC([n], [d])", "TEK-T003"),
    ("DATETRUNC([s], [d])", "TEK-T005"),               # no week start for the week's branch
    ("DATENAME([s], [d])", "TEK-T005"),                # the week's name is not confirmed
    ("DATETRUNC([s], { FIXED [s] : MIN([d]) })", "TEK-T005"),
    ("DATETRUNC('week', [d], 'someday')", "TEK-T005"),
    ("#1/2/2025#", "TEK-T005"),                       # day first or month first?
    ("SPLIT([s], ',', [n])", "TEK-T005"),
    ("DATEPARSE('yyyyQQQ', [s])", "TEK-T005"),
    ("DATEPARSE([s], [s2])", "TEK-T005"),
    ("ROUND([x], [n])", "TEK-T005"),
    ("[other].[field]", "TEK-T005"),
    ("[__tableau_internal_object_id__].[t_ABC]", "TEK-T005"),
]


@pytest.mark.parametrize("formula, sql, kind", OK, ids=[c[0][:50] for c in OK])
def test_rule(formula, sql, kind):
    out, _ = tr(formula)
    assert (out.text, out.kind) == (sql, kind)


@pytest.mark.parametrize("formula, code", FAIL, ids=[c[0][:50] or "empty" for c in FAIL])
def test_not_translated(formula, code):
    assert fails(formula) == code


def test_week_uses_the_data_source_setting():
    out, _ = tr("DATETRUNC('week', [d])", week_start="monday")
    assert out.text == "DATE_TRUNC(`d`, WEEK(MONDAY))"
    out, _ = tr("DATEDIFF('week', [d], [d2])", week_start="monday")
    assert out.text == "DATE_DIFF(`d2`, `d`, WEEK(MONDAY))"
    # An argument in the formula wins over the setting.
    out, _ = tr("DATETRUNC('week', [d], 'sunday')", week_start="monday")
    assert out.text == "DATE_TRUNC(`d`, WEEK(SUNDAY))"


def test_aggregate_flag():
    assert tr("SUM([n]) / COUNT([s])")[0].agg is True
    assert tr("[n] + 1")[0].agg is False
    assert tr("AVG([per_s])")[0].agg is True
    assert tr("[per_s]")[0].agg is False       # a FIXED value is a row value


def test_fixed_becomes_a_named_step():
    out, ctx = tr("{ FIXED [s], [d] : SUM([x]) }")
    assert out.text == "`__fixed_1`" and out.kind == "real"
    assert ctx.fixed == [{"id": "__fixed_1", "dimensions": ["`s`", "`d`"],
                          "expression": "SUM(`x`)", "type": "real"}]


def test_fixed_over_the_whole_table_and_two_steps():
    out, ctx = tr("[x] / { SUM([x]) } - [per_s]")
    assert out.text == "SAFE_DIVIDE(`x`, `__fixed_1`) - `__fixed_2`"
    assert [s["dimensions"] for s in ctx.fixed] == [[], ["`s`"]]


def test_a_total_and_a_row_value_do_not_mix():
    """Tableau refuses these too. A FIXED value is a row value."""
    assert fails("{ SUM([x]) } - AVG([per_s])") == "TEK-T005"
    assert fails("IF [d] > TODAY() THEN SUM([n]) END") == "TEK-T005"


def test_what_an_entry_gathers():
    _, ctx = tr("IF MAX([d]) > TODAY() THEN [double] + [Parameters].[Parameter 1] END")
    assert ctx.uses_clock is True
    assert ctx.parameters == {"Parameter 1"}
    assert sorted(ctx.columns) == ["d", "n", "x"]
    assert ctx.functions == {"MAX", "SUM", "TODAY"}


def test_identifier_and_text_quoting():
    assert rules.quote_identifier("order id") == "`order id`"
    with pytest.raises(Untranslatable):
        rules.quote_identifier("bad`name")
    assert rules.quote_string("a'b\\c\nd") == "'a\\'b\\\\c\\nd'"


def test_the_rule_list_matches_the_design():
    assert set(rules.SUPPORTED_FUNCTIONS) == {
        "SUM", "AVG", "MIN", "MAX", "COUNT", "COUNTD",
        "IIF", "IFNULL", "ZN", "ISNULL",
        "DATEADD", "DATEDIFF", "DATETRUNC", "DATEPART", "TODAY", "NOW",
        "YEAR", "QUARTER", "MONTH", "DAY", "DATE",
        "CONTAINS", "LEFT", "RIGHT", "MID", "LEN", "UPPER", "LOWER", "TRIM", "REPLACE",
        "ROUND", "ABS", "CEILING", "FLOOR", "DIV", "INT", "FLOAT",
        # table calculations (DESIGN.md 7.4)
        "RUNNING_SUM", "RUNNING_AVG", "RUNNING_MIN", "RUNNING_MAX", "RUNNING_COUNT",
        "WINDOW_SUM", "WINDOW_AVG", "WINDOW_MIN", "WINDOW_MAX", "WINDOW_COUNT",
        "TOTAL", "RANK", "RANK_DENSE", "RANK_MODIFIED", "INDEX", "SIZE", "FIRST", "LAST", "LOOKUP",
        "RANK_UNIQUE", "RANK_PERCENTILE",       # v0.29
        # v0.22
        "ASCII", "CHAR", "PROPER", "REGEXP_MATCH", "REGEXP_EXTRACT", "REGEXP_REPLACE",      # v0.50
        "MAKETIME", "MAKEDATETIME", "ISOYEAR", "ISOQUARTER", "ISOWEEK", "ISOWEEKDAY",
        "RANDOM", "CORR", "COVAR", "COVARP",
        "STR", "FIND", "FINDNTH", "STARTSWITH", "ENDSWITH", "LTRIM", "RTRIM", "SPACE", "SPLIT",
        "POWER", "SQRT", "SQUARE", "LN", "EXP", "LOG", "SIGN", "PI", "MAKEDATE", "WEEK",
        "DATENAME", "DATEPARSE",
        # v0.48
        "MEDIAN", "PERCENTILE", "STDEV", "STDEVP", "VAR", "VARP", "ATTR",
        "SIN", "COS", "TAN", "COT", "ASIN", "ACOS", "ATAN", "ATAN2", "RADIANS", "DEGREES",
        "WINDOW_MEDIAN", "WINDOW_PERCENTILE", "WINDOW_STDEV", "WINDOW_STDEVP", "WINDOW_VAR", "WINDOW_VARP",
        "WINDOW_CORR", "WINDOW_COVAR", "WINDOW_COVARP",
    }


# --- every expected expression must be SQL that BigQuery's grammar accepts ------------

def test_expected_sql_parses_as_bigquery():
    sqlglot = pytest.importorskip("sqlglot")
    for _formula, sql, _kind in OK:
        runnable = re.sub(r"\{\{\w+\}\}", "1", sql)      # fill the filter blanks
        try:
            tree = sqlglot.parse_one(f"SELECT {runnable} AS v FROM t", read="bigquery")
        except Exception as e:  # noqa: BLE001
            pytest.fail(f"{sql!r} does not parse: {e}")
        assert tree is not None


# --- whatever the formula, the translator translates or explains -----------------------

PIECES = ["[n]", "[s]", "[d]", "[ts]", "[x]", "[b]", "[missing]", "[Parameters].[Parameter 1]",
          "SUM(", "COUNTD(", "IF", "THEN", "ELSE", "ELSEIF", "END", "CASE", "WHEN", "AND", "OR",
          "NOT", "IN", "(", ")", "{", "}", ":", ",", "+", "-", "*", "/", "%", "^", "=", "<>",
          ">=", "1", "2.5", "'a'", '"b"', "#2025-01-01#", "#junk#", "NULL", "TRUE", "FIXED",
          "INCLUDE", "DATEADD(", "'day'", "'week'", "TODAY()", "LEFT(", "IIF(", "ZN(", "INT(",
          "[double]", "[per_s]", "[loop_a]", "//", "/*", "'", "[", "]", "#", "\\", "\n", "."]


def test_translator_never_crashes():
    t = translator("monday")
    outcomes = set()
    for seed in range(3000):
        rng = random.Random(f"formula-{seed}")
        t.formulas["_"] = " ".join(rng.choice(PIECES) for _ in range(rng.randint(1, 14)))
        try:
            t.field("_", Context())
            outcomes.add("ok")
        except Untranslatable as e:
            assert e.code.startswith("TEK-T")
            outcomes.add(e.code)
    assert "ok" in outcomes and len(outcomes) >= 4


@pytest.mark.parametrize("sent,expect", [("500", 500), ("2.7", 2), ("-2.7", -2), ("1e30", None)])
def test_a_whole_number_parameter_stays_whole(sent, expect):
    """A viewer can send any number the rule allows; a whole-number
    parameter cuts the decimals off, as Tableau would never send them."""
    import duckdb
    import sqlglot
    sql, _ = tr("[Parameters].[Parameter 1]")
    filled = "SELECT " + sql.text.replace("{{p_int}}", sent)
    duck = sqlglot.transpile(filled, read="bigquery", write="duckdb")[0]
    assert duckdb.connect().execute(duck).fetchone()[0] == expect


def test_a_number_with_a_trailing_dot():
    """Tableau writes "50." in a set's condition: it is 50.0."""
    sql, _ = tr("[n] >= 50.")
    assert sql.text == "`n` >= 50.0" and sql.kind == "boolean"


def test_a_week_number_needs_a_week_start_and_counts_from_1_january():
    with pytest.raises(rules.Untranslatable):
        tr("DATEPART('week', [d])")
    sql, _ = tr("DATEPART('week', [d], 'monday')")
    assert sql.kind == "integer"
    assert sql.text == ("(EXTRACT(WEEK(MONDAY) FROM `d`) + "
                        "IF(EXTRACT(WEEK(MONDAY) FROM DATE_TRUNC(`d`, YEAR)) = 1, 0, 1))")


def test_a_quote_written_twice_is_one_quote():
    # Tableau's help: "The quote character itself can be included in a
    # string by repeating it", as in 'O''Hanrahan'.
    sql, _ = tr("[s] = 'O''Hanrahan'")
    assert sql.text == "`s` = 'O\\'Hanrahan'"
    sql, _ = tr('[s] = "say ""hi"""')
    assert sql.text == "`s` = 'say \"hi\"'"


def test_a_date_part_from_a_parameter_has_a_branch_for_each():
    sql, _ = tr("DATETRUNC([Parameters].[Parameter 2], [d])", "monday")
    assert sql.kind == "date" and sql.text == (
        "CASE LOWER(TRIM('{{p_str}}')) WHEN 'year' THEN DATE_TRUNC(`d`, YEAR) "
        "WHEN 'quarter' THEN DATE_TRUNC(`d`, QUARTER) WHEN 'month' THEN DATE_TRUNC(`d`, MONTH) "
        "WHEN 'week' THEN DATE_TRUNC(`d`, WEEK(MONDAY)) WHEN 'day' THEN DATE_TRUNC(`d`, DAY) "
        "WHEN 'hour' THEN `d` WHEN 'minute' THEN `d` WHEN 'second' THEN `d` END")
