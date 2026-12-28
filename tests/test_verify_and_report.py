"""Stage 7 (parity and verify) and stage 8 (the report)."""

import json
from decimal import Decimal

import pytest

from exitkit import build, catalogue, checks, loader, parity, parse, query, report, verify

from conftest import ROOT

COLS = [{"name": "region", "label": "Region", "role": "dimension", "type": "string"},
        {"name": "sum_of_sales", "label": "Sum of sales", "role": "measure", "type": "real"}]


def answer(rows, fields=("region", "sum_of_sales")):
    return {"schema": {"fields": [{"name": f} for f in fields]}, "jobComplete": True,
            "totalRows": str(len(rows)), "rows": [{"f": [{"v": v} for v in r]} for r in rows]}


OURS = answer([["East", "24004.5"], ["West", "25340.4999999999"], [None, "7"]])


# --- parity: reading Tableau's numbers ----------------------------------------------

@pytest.mark.parametrize("cell,value,half", [
    ("24004.5", Decimal("24004.5"), None),
    ("24,004.5", Decimal("24004.5"), Decimal("0.05")),
    ("$24,004.50", Decimal("24004.50"), Decimal("0.005")),
    ("7.8%", Decimal("0.078"), Decimal("0.0005")),
    ("24K", Decimal("24000"), Decimal("500")),
    ("1.2M", Decimal("1200000"), Decimal("50000")),
    ("(1,234)", Decimal("-1234"), Decimal("0.5")),
    ("-£5", Decimal("-5"), Decimal("0.5")),
])
def test_numbers_as_tableau_shows_them(cell, value, half):
    assert parity.number(cell) == (value, half)


@pytest.mark.parametrize("cell", ["Null", "", "East", "2024-01-01", None, "NaN", "Infinity", "-inf"])
def test_not_numbers(cell):
    assert parity.number(cell) is None


def test_a_utf16_crosstab_is_read():
    raw = "Region\tSum of sales\r\nEast\t24,004.5\r\n".encode("utf-16")
    header, rows = parity.read_export(parity.decode(raw))
    assert header == ["Region", "Sum of sales"] and rows == [["East", "24,004.5"]]


# --- parity: comparing --------------------------------------------------------------

def export(text, **kw):
    return {"kind": "export", "text": text, **kw}


def test_exact_match_is_verified():
    out = parity.check(COLS, OURS, export("Region,SUM(Sales)\nWest,25340.5\nEast,24004.5\nNull,7\n"))
    assert out["outcome"] == parity.VERIFIED, out


def test_rounded_display_matches_as_displayed():
    out = parity.check(COLS, OURS, export('Sales,Region\n"24,005",East\n"25,340",West\n7,\n'))
    assert out["outcome"] == parity.AS_DISPLAYED, out      # columns found by name, not place


def test_a_different_number_fails_and_says_where():
    out = parity.check(COLS, OURS, export("Region,Sales\nEast,24004.5\nWest,25000\nNull,7\n"))
    assert out["outcome"] == parity.FAILED
    assert out["mismatches"] == [{"row": ["West"], "column": "sum_of_sales",
                                  "ours": "25340.4999999999", "tableau": "25000"}]


def test_a_missing_row_fails():
    out = parity.check(COLS, OURS, export("Region,Sales\nEast,24004.5\nWest,25340.5\n"))
    assert out["outcome"] == parity.FAILED
    assert out["mismatches"][0] == {"row": [None], "column": None, "ours": "a row", "tableau": "no row"}


def test_tableau_own_sql_answer():
    theirs = answer([["West", "25340.5"], ["East", "24004.5"], [None, "7.0"]], ("region", "sales_sum"))
    out = parity.check(COLS, OURS, {"kind": "answer", "answer": theirs})
    assert out["outcome"] == parity.VERIFIED


@pytest.mark.parametrize("truth,why", [
    (export("Region\nEast\n"), "column"),
    (export(""), "empty"),
    ({"kind": "answer", "answer": {"error": "x"}}, "no answer"),
])
def test_unreadable_is_not_a_failure(truth, why):
    out = parity.check(COLS, OURS, truth)
    assert out["outcome"] == parity.NOT_READABLE and why in out["detail"]


def test_both_empty_is_nothing_to_compare():
    assert parity.check(COLS, answer([]), export("Region,Sales\n"))["outcome"] == parity.NOTHING


# --- verify -------------------------------------------------------------------------

@pytest.fixture
def built():
    inv = parse.build_inventory(loader.load(ROOT / "tests" / "workbooks" / "demo_sales.twb"))
    schema = json.loads((ROOT / "tests" / "schemas" / "demo_sales.schema.json").read_text())
    cat = catalogue.build_catalogue(inv, schema)
    q = query.build_queries(inv, cat)
    plan = checks.plan(inv, cat, q, "demo-billing")
    todo = {w["name"]: w["columns"] for w in plan["worksheets"] if w["status"] == "to_check"}
    res = {n: {"dry_run": answer([], cols) | {"totalBytesProcessed": "1"},
               "trial_run": answer([["x"] * len(cols)], cols)} for n, cols in todo.items()}
    chk = checks.judge(plan, res)
    out = build.build(inv, q, chk, "demo-billing", cat)
    answers = {n: answer([["x"] * len(cols)], cols) for n, cols in todo.items()}
    return inv, cat, q, chk, out, answers


def _plan(out):
    return {k: v for k, v in out.items() if k != "documents"}


def test_stored_as_built_and_partial(built):
    inv, cat, q, chk, out, answers = built
    page = verify.page_check(None, None)
    v = verify.judge(_plan(out), q, out["documents"], page, answers, {})
    assert set(v["documents"].values()) == {"same"}
    assert v["status"] == "partial"           # Running Total is a placeholder
    assert page["status"] == "not_done"


def test_a_changed_query_fails(built):
    inv, cat, q, chk, out, answers = built
    stored = dict(out["documents"])
    ds = next(p for p in stored if p.startswith("datasets/"))
    stored[ds] = json.loads(json.dumps(stored[ds]))
    stored[ds]["source"]["args"]["query"] += " -- changed"
    v = verify.judge(_plan(out), q, stored, verify.page_check(None, None), answers, {})
    assert v["status"] == "failed" and v["documents"][ds] == "changed"


def test_a_page_edited_by_hand_is_only_noted(built):
    inv, cat, q, chk, out, answers = built
    stored = dict(out["documents"], **{"files/index.html": {"text": "edited"}})
    v = verify.judge(_plan(out), q, stored, verify.page_check(None, None), answers, {})
    assert v["status"] == "partial" and v["page_edited_by_hand"] == ["files/index.html"]


def test_a_query_that_did_not_run_is_incomplete(built):
    inv, cat, q, chk, out, answers = built
    answers = dict(answers, **{next(iter(answers)): {"error": "timeout"}})
    v = verify.judge(_plan(out), q, out["documents"], verify.page_check(None, None), answers, {})
    assert v["status"] == "incomplete"


def test_a_failed_page_check_fails(built):
    inv, cat, q, chk, out, answers = built
    page = verify.page_check({"status": "failed", "page": [{"message": "labels_cut"}]}, None)
    v = verify.judge(_plan(out), q, out["documents"], page, answers, {})
    assert v["status"] == "failed" and "labels_cut" in page["detail"]


# One answer of Tableau's for two sheets (found in the first live test): the
# columns of both, named as the data names them.
SPREAD = [{"name": "weight_g", "label": "Weight (g)", "role": "dimension", "type": "real", "source": "body_mass_g"},
          {"name": "species", "label": "Species", "role": "dimension", "type": "string", "source": "species"}]
PENGUINS = [["3750", "Adelie"], ["3750", "Adelie"], ["3800", "Adelie"], ["5000", "Gentoo"]]
SHARED = ("body_mass_g", "flipper_length_mm", "species")


def shared(rows):
    return {"kind": "answer", "answer": answer(rows, SHARED)}


def test_a_sheet_is_found_in_an_answer_two_sheets_share():
    theirs = shared([["3750", "181", "Adelie"], ["5000", "230", "Gentoo"], ["3800", "186", "Adelie"], ["3750", "190", "Adelie"]])
    out = parity.check(SPREAD, answer(PENGUINS, ("weight_g", "species")), theirs)
    assert out["outcome"] == parity.VERIFIED, out
    assert out["rows"] == out["rows_tableau"] == 4          # two penguins of one weight are two rows


def test_a_real_difference_in_a_shared_answer_is_found():
    theirs = shared([["3750", "181", "Adelie"], ["5000", "230", "Gentoo"], ["3800", "186", "Adelie"], ["3900", "190", "Adelie"]])
    out = parity.check(SPREAD, answer(PENGUINS, ("weight_g", "species")), theirs)
    assert out["outcome"] == parity.FAILED and out["mismatch_count"] == 2, out
    # A row too few is a difference too.
    assert parity.check(SPREAD, answer(PENGUINS, ("weight_g", "species")), shared(theirs["answer"] and [
        ["3750", "181", "Adelie"], ["5000", "230", "Gentoo"], ["3800", "186", "Adelie"]]))["outcome"] == parity.FAILED


def test_an_extra_column_and_a_name_not_found_is_never_guessed():
    theirs = shared([["3750", "181", "Adelie"]])
    for cols in ([{**c, "source": None} for c in SPREAD],                                  # a query that groups has no source
                 [SPREAD[0] | {"source": "body_mass"}, SPREAD[1]]):                        # another column of the data
        out = parity.check(cols, answer(PENGUINS[:1], ("weight_g", "species")), theirs)
        assert out["outcome"] == parity.NOT_READABLE and "not every one of the query's found by name" in out["detail"], out
    # As many columns, and one not found by name: still by its place, as before.
    two = {"kind": "answer", "answer": answer([["3750", "Adelie"]], ("f0_", "species"))}
    assert parity.check([{**c, "source": None} for c in SPREAD], answer(PENGUINS[:1], ("weight_g", "species")), two)["outcome"] == parity.VERIFIED


def test_only_a_field_as_it_is_in_a_query_of_rows_goes_by_its_source(built):
    assert verify._source("none:body_mass_g:qk") == "body_mass_g" and verify._source("none:a:b:nk") == "a:b"
    assert verify._source("sum:sales:qk") is None and verify._source("region") is None
    inv, cat, q, chk, out, answers = built
    seen = {}
    real = parity.check

    def spy(cols, *a, **k):
        seen[tuple(c["name"] for c in cols)] = [c["source"] for c in cols]
        return real(cols, *a, **k)
    grouped = next(w for w in q["worksheets"] if w["name"] in answers and not w.get("rows_only")
                   and any(c["field"].startswith("none:") for c in w["columns"]))
    key = tuple(c["alias"] for c in grouped["columns"])
    rows = q | {"worksheets": [w | {"rows_only": True} if w is grouped else w for w in q["worksheets"]]}
    truth = {grouped["name"]: {"kind": "answer", "answer": answers[grouped["name"]]}}
    try:
        parity.check = spy
        verify.judge(_plan(out), q, out["documents"], verify.page_check(None, None), answers, truth)
        assert set(seen.pop(key)) == {None}
        verify.judge(_plan(out), rows, out["documents"], verify.page_check(None, None), answers, truth)
        assert [s for s in seen[key] if s]
    finally:
        parity.check = real


def test_the_status_says_how_many_sheets_match(built):
    inv, cat, q, chk, out, answers = built
    page = verify.page_check(None, None)
    names = sorted(answers)[:2]
    v = verify.judge(_plan(out), q, out["documents"], page, answers, {n: {"kind": "answer", "answer": answers[n]} for n in names})
    assert v["matched"] == 2 and v["migrated"] == len(answers)
    assert verify.shown("unverified", 3, 7) == "3 of 7 sheets match Tableau. The others have not been compared with it."
    assert verify.shown("unverified") == verify.SHOWN["unverified"] and verify.shown("verified", 7, 7) is None
    assert verify.shown("failed", 3, 7) == verify.SHOWN["failed"]
    # With no placeholder, that is the dashboard's status: on the page and in the report.
    plan = _all_migrated(out)
    v = verify.judge(plan, q, out["documents"], page, answers, {n: {"kind": "answer", "answer": answers[n]} for n in names})
    said = f"2 of {len(answers)} sheets match Tableau"
    assert v["status"] == "unverified" and v["shown"].startswith(said)
    text = report.render(inv, cat, q, chk, plan, v)
    assert f"Unverified: the dashboard is built and its queries run. {said}; the others" in text
    assert "have not been compared with Tableau's" not in text
    html_ = build.build(inv, q, chk, "demo-billing", cat, v["status"], v["shown"])["documents"]["files/index.html"]["text"]
    assert said in html_ and "not yet been checked" not in html_
    none = verify.judge(plan, q, out["documents"], page, answers, {})
    assert none["matched"] == 0 and "have not been compared with Tableau's" in report.render(inv, cat, q, chk, plan, none)


def _all_migrated(out):
    """The plan with no placeholder: every sheet left is a migrated one."""
    return _plan(out) | {"outcomes": {n: o for n, o in out["outcomes"].items() if o == "migrated"},
                         "sections": [s | {"worksheets": [n for n in s["worksheets"] if out["outcomes"][n] == "migrated"]}
                                      for s in out["sections"]]}


EMPTY = {"kind": "empty", "seen_at": "2026-12-28 10:00 CET", "note": "No rows for this quarter yet"}


def test_a_sheet_empty_in_tableau_is_neither_a_match_nor_a_failure(built):
    inv, cat, q, chk, out, answers = built
    plan, page = _all_migrated(out), verify.page_check(None, None)
    one, *rest = sorted(answers)
    truth = {n: {"kind": "answer", "answer": answers[n]} for n in rest} | {one: EMPTY}
    v = verify.judge(plan, q, out["documents"], page, answers, truth)
    p = v["worksheets"][one]["parity"]
    assert p["outcome"] == parity.EMPTY_IN_TABLEAU and p["seen_at"] == EMPTY["seen_at"] and p["note"] == EMPTY["note"]
    assert v["matched"] == len(rest) and v["empty_in_tableau"] == [one]
    said = f"Verified, except 1 sheet that is empty in Tableau: {one}."
    assert v["status"] == verify.EXCEPT_EMPTY != "verified" and v["shown"] == said
    # On the page, and in the report.
    html_ = build.build(inv, q, chk, "demo-billing", cat, v["status"], v["shown"])["documents"]["files/index.html"]["text"]
    assert 'id="status"' in html_ and said.split(":")[0] in html_
    text = report.render(inv, cat, q, chk, plan, v)
    assert said in text and "Verified: every migrated chart matched" not in text
    assert "| Empty in Tableau |" in text and "No rows for this quarter yet" in text and EMPTY["seen_at"] in text
    assert "Viewers see this status in a line under the dashboard's title." in text
    # Two of them: both named, in the plural.
    two, *others = rest
    v2 = verify.judge(plan, q, out["documents"], page, answers,
                      {n: {"kind": "answer", "answer": answers[n]} for n in others} | {one: EMPTY, two: EMPTY})
    assert v2["shown"] == f"Verified, except 2 sheets that are empty in Tableau: {', '.join(v2['empty_in_tableau'])}."
    assert sorted(v2["empty_in_tableau"]) == sorted([one, two])


def test_a_failure_wins_over_a_sheet_empty_in_tableau(built):
    inv, cat, q, chk, out, answers = built
    plan, page = _all_migrated(out), verify.page_check(None, None)
    one, bad, *rest = sorted(answers)
    wrong = json.loads(json.dumps(answers[bad]))
    wrong["rows"][0]["f"][-1]["v"] = "123456789"
    truth = {n: {"kind": "answer", "answer": answers[n]} for n in rest} | {one: EMPTY, bad: {"kind": "answer", "answer": wrong}}
    v = verify.judge(plan, q, out["documents"], page, answers, truth)
    assert v["worksheets"][bad]["parity"]["outcome"] == parity.FAILED
    assert v["status"] == "failed" and v["shown"] == verify.SHOWN["failed"] and v["empty_in_tableau"] == [one]
    # And a sheet not compared at all keeps it unverified, with the count of those that match.
    v = verify.judge(plan, q, out["documents"], page, answers,
                     {n: {"kind": "answer", "answer": answers[n]} for n in rest} | {one: EMPTY})
    assert v["status"] == "unverified" and v["shown"].startswith(f"{len(rest)} of {len(answers)} sheets match Tableau")


def test_all_sheets_empty_in_tableau_stays_unverified(built):
    inv, cat, q, chk, out, answers = built
    plan = _all_migrated(out)
    v = verify.judge(plan, q, out["documents"], verify.page_check(None, None), answers, {n: EMPTY for n in answers})
    assert v["status"] == "unverified" and v["matched"] == 0 and v["shown"] == verify.SHOWN["unverified"]
    assert sorted(v["empty_in_tableau"]) == sorted(answers)
    assert "Unverified" in report.render(inv, cat, q, chk, plan, v)


def test_only_the_person_s_word_makes_a_sheet_empty_in_tableau(built, tmp_path):
    import verify as verify_cli
    inv, cat, q, chk, out, answers = built
    (tmp_path / "t.json").write_text(json.dumps({
        "Said": {"empty_in_tableau": True, "seen_at": "today", "note": "blank"},
        "Not said": {"empty_in_tableau": "yes"}, "Nor this": {"empty_in_tableau": False}}))
    got = verify_cli._tableau(tmp_path / "t.json")
    assert got["Said"] == {"kind": "empty", "seen_at": "today", "note": "blank"}
    assert "unreadable" in got["Not said"] and "unreadable" in got["Nor this"]
    # A sheet with nothing given for it, or an answer of no rows, is never taken for one.
    plan, one = _all_migrated(out), sorted(answers)[0]
    v = verify.judge(plan, q, out["documents"], verify.page_check(None, None), answers,
                     {one: {"kind": "answer", "answer": answers[one] | {"rows": [], "totalRows": "0"}}})
    assert v["empty_in_tableau"] == [] and v["worksheets"][one]["parity"]["outcome"] == parity.FAILED


def test_status_line_on_the_page(built):
    inv, cat, q, chk, out, answers = built
    page = lambda status: build.build(inv, q, chk, "demo-billing", cat, status)["documents"]["files/index.html"]["text"]
    assert 'id="status"' in page(None) and "not yet been checked" in page(None)
    assert 'id="status"' not in page("verified")
    assert "could not be migrated" in page("partial")


# --- report -------------------------------------------------------------------------

def test_report(built):
    inv, cat, q, chk, out, answers = built
    v = verify.judge(_plan(out), q, out["documents"], verify.page_check(None, None), answers, {})
    text = report.render(inv, cat, q, chk, _plan(out), v, "https://claude.ai/artifact/x")
    assert text == report.render(inv, cat, q, chk, _plan(out), v, "https://claude.ai/artifact/x")
    assert "Partial: " in text and "TEK-F020" in text and "Running Total" in text
    assert "with the access of the person viewing it" in text
    assert "—" not in text                  # no em dashes
    assert "`__fixed_" not in text


def test_report_before_verify(built):
    inv, cat, q, chk, out, answers = built
    text = report.render(inv, cat, q, chk, _plan(out))
    assert "Not checked yet" in text


# --- the report, part by part ---------------------------------------------------

def test_the_report_writes_out_every_kind_of_step():
    f = {"sql": "`__fixed_4` - `__fixed_5` + IF(`__fixed_2`, 1, 0) + `__fixed_3`", "fixed": [
        {"id": "__fixed_1", "lod": "include", "dimensions": ["`c`"], "expression": "SUM(`s`)"},
        {"id": "__fixed_2", "kind": "top", "highest_first": True, "n": "5", "key": "`r`", "by": "SUM(`s`)"},
        {"id": "__fixed_3", "kind": "condition", "key": "`r`", "condition": "SUM(`s`) > 0"},
        {"id": "__fixed_4", "lod": "total", "template": "AVG({})", "arg": "`__fixed_1`"},
        {"id": "__fixed_5", "lod": "exclude", "dimensions": [], "expression": "SUM(`s`)"}]}
    text = report._sql_of(f)
    assert "(AVG((SUM(`s`) per the view's dimensions and `c`)), one value per level of detail)" in text
    assert "(SUM(`s`) per the view's dimensions)" in text
    assert "(in the top 5 of `r` by SUM(`s`))" in text and "(the values of `r` where SUM(`s`) > 0)" in text
    assert report._sql_of({"sql": None}) is None
    assert report._sql_of({"sql": "`__fixed_1`", "fixed": [
        {"id": "__fixed_1", "dimensions": [], "expression": "MAX(`d`)"}]}) == "(MAX(`d`) per the whole table)"


@pytest.mark.parametrize("rule,words", [
    ({"type": "array", "items": {"enum": ["A", "B"]}}, "Any of these 2 values, or all of them: A, B."),
    ({"enum": ["", "A"]}, "One of: A, or all of them."),
    ({"type": "number", "minimum": 1, "maximum": 5}, "Any number from 1 to 5."),
    ({"type": "number", "minimum": 1}, "Any number from 1."),
    ({"type": "number", "maximum": 5}, "Any number up to 5."),
    ({"type": "number"}, "Any number."),
    ({"type": "boolean"}, "True or false."),
    ({"pattern": "x", "description": "Any date"}, "Any date."),
    ({"pattern": "x"}, "Text of a fixed form."),
    ({"other": 1}, "See the rule in the dashboard's sources."),
])
def test_rule_words(rule, words):
    assert report._rule_words({"rule": rule}) == words


def test_a_parameter_s_values_are_told_as_they_are():
    """"=" and "==" are values a parameter may have, not a card's coded picks. Found by review, after 0.6.2."""
    assert report._rule_words({"rule": {"enum": ["=", "==", ">", "~"]}}) == "One of: =, ==, >, ~."
    # A card's picks go by the names the page shows.
    assert report._rule_words({"rule": {"enum": ["", "=4f27", "~"]}, "names": ["O'", "Null"]}) == "One of: O', Null, or all of them."


def test_why_a_sheet_did_not_migrate_comes_from_the_first_stage_that_said_so():
    inv = {"worksheets": [{"name": "W", "blocking": ["TEK-F020"]}, {"name": "V", "blocking": []}]}
    metrics = {"worksheets": [{"name": "M", "reasons": [{"code": "TEK-T001", "detail": "SPLIT"}]}]}
    assert report._reason_of("W", {}, {}, {}, inv)["code"] == "TEK-F020"
    assert report._reason_of("M", {}, {}, metrics, inv) | {} == {
        "code": "TEK-T001", "message": report.CATALOGUE["TEK-T001"].message,
        "action": report.CATALOGUE["TEK-T001"].action, "detail": "SPLIT"}
    assert report._reason_of("V", {}, {}, {}, inv) is None


def test_the_report_tells_every_outcome(built):
    inv, cat, q, chk, out, answers = built
    names = sorted(out["outcomes"])
    mig = [n for n in names if out["outcomes"][n] == "migrated"]
    v = {"status": "failed", "sections": [], "documents": {"datasets/x": "changed", "files/index.html": "changed"},
         "page_edited_by_hand": ["files/index.html"],
         "page_check": {"status": "failed", "detail": "a chart did not draw"},
         "worksheets": {n: {"outcome": "migrated", "runs": "yes", "parity": {"outcome": "none"}} for n in mig}}
    v["worksheets"][mig[0]] = {"outcome": "migrated", "runs": "no", "run_error": "quota",
                               "parity": {"outcome": parity.NOT_READABLE, "detail": "no header"}}
    v["worksheets"][mig[1]] = {"outcome": "migrated", "runs": "yes", "parity": {
        "outcome": parity.FAILED, "mismatch_count": 1, "filters": "Region = East", "taken_at": "today",
        "mismatches": [{"row": [None], "column": "sales", "ours": "1", "tableau": "2"}]}}
    plan = _plan(out) | {"kept_at_saved_value": {"p": "a list that does not hold its saved value"}}
    text = report.render(inv | {"flags": inv["flags"] + [{"code": "TEK-N013", "severity": "note"}]},
                         cat, q, chk, plan, v)
    for words in ("Failed: a check failed.", "Did not run in the check: quota", "## Differences from Tableau",
                  "Could not compare: no header.", "| Null | sales | 1 | 2 |", "Region = East",
                  "These stay at the value saved in the workbook:", "changed or missing since the build",
                  "The page was edited after the build", "The page's own check: failed. a chart did not draw",
                  "## Notes"):
        assert words.lower() in text.lower(), words


@pytest.mark.parametrize("lines", [["not json"], ['{"data": 1}'], ['[1, 2]']])
def test_a_stored_file_of_the_wrong_shape_stops_with_a_reason(lines):
    from exitkit.errors import StopError
    with pytest.raises(StopError) as e:
        verify.stored_documents({"datasets": lines})
    assert e.value.code == "TEK-S010"


def test_tableau_numbers_from_a_file(tmp_path):
    import verify as verify_cli
    (tmp_path / "w.csv").write_text("Region,Sales\nEast,27\n", encoding="utf-8")
    (tmp_path / "t.json").write_text(json.dumps({
        "W": {"file": "w.csv", "taken_at": "today", "filters": "none"},
        "M": {"file": "missing.csv"},
        "A": {"answer": {"rows": []}}}))
    got = verify_cli._tableau(tmp_path / "t.json")
    assert got["W"]["kind"] == "export" and "East" in got["W"]["text"]
    assert got["M"]["unreadable"] and got["A"]["kind"] == "answer"
    (tmp_path / "bad.json").write_text("[1]")
    from exitkit.errors import StopError
    with pytest.raises(StopError):
        verify_cli._tableau(tmp_path / "bad.json")


def test_a_crosstab_number_is_compared_to_the_places_it_shows():
    cols = [{"name": "c", "label": "Category", "role": "dimension", "type": "string"},
            {"name": "v", "label": "Value", "role": "measure", "type": "real"}]
    ours = {"schema": {"fields": [{"name": "c"}, {"name": "v"}]}, "jobComplete": True, "totalRows": "1",
            "rows": [{"f": [{"v": "A"}, {"v": "46.333333333333336"}]}]}
    shown = parity.check(cols, ours, export("Category,Value\nA,46.33\n"))
    assert shown["outcome"] == parity.AS_DISPLAYED
    # Tableau's own query answer is not rounded for display: 46.33 is a difference there.
    raw = {"schema": {"fields": [{"name": "Category"}, {"name": "Value"}]}, "jobComplete": True,
           "totalRows": "1", "rows": [{"f": [{"v": "A"}, {"v": "46.33"}]}]}
    assert parity.check(cols, ours, {"kind": "answer", "answer": raw})["outcome"] == parity.FAILED
    assert parity.check(cols, ours, export("Category,Value\nA,46.34\n"))["outcome"] == parity.FAILED


def test_a_one_column_export_is_read():
    from exitkit import parity
    assert parity.read_export("Distinct count of Customer Id\n40\n") == (["Distinct count of Customer Id"], [["40"]])


def test_an_english_month_in_an_export_meets_our_date():
    from exitkit import parity
    col = {"type": "date"}
    for shown, iso in [("January 2025", "2025-01-01"), ("Sep 2025", "2025-09-01"),
                       ("15 March 2025", "2025-03-15"), ("March 15, 2025", "2025-03-15")]:
        assert parity._key(shown, col) == iso
    for left in ("1/2/2025", "Mayhem 2025", "2025"):
        assert parity._key(left, col) == left


def test_a_set_shown_as_in_and_out_meets_our_true_and_false():
    from exitkit import parity
    col = {"type": "boolean"}
    assert [parity._key(v, col) for v in ("In", "Out", "True", "false")] == ["true", "false", "true", "false"]


def test_tableau_s_star_for_attr_meets_our_null():
    from exitkit import parity
    cols = [{"name": "r", "role": "dimension", "type": "string", "label": "R"},
            {"name": "m", "role": "measure", "type": "real", "label": "M"}]
    r = parity.compare(cols, (["r", "m"], [["East", None]]), (["R", "M"], [["East", "*"]]))
    assert r["outcome"] == "verified", r


def test_an_export_with_a_column_the_view_hides():
    from exitkit import parity
    cols = [{"name": "c", "role": "dimension", "type": "string", "label": "Category"},
            {"name": "s", "role": "measure", "type": "real", "label": "Sum of Sales"}]
    r = parity.compare(cols, (["c", "s"], [["A", "114"]]),
                       (["Category", "Count of Order Id", "Sales"], [["A", "5", "114"]]))
    assert r["outcome"] == "verified"
    with pytest.raises(parity.NotReadable):
        parity.compare(cols, (["c", "s"], [["A", "114"]]), (["Category", "X", "Y"], [["A", "5", "114"]]))


def test_rows_that_repeat_their_dimensions_are_compared_as_rows():
    from exitkit import parity
    cols = [{"name": "c", "role": "dimension", "type": "string", "label": "Category"},
            {"name": "s", "role": "measure", "type": "real", "label": "Sales"}]
    ours = (["c", "s"], [["A", "1.5"], ["A", "2"], ["B", "3"]])
    assert parity.compare(cols, ours, (["Category", "Sales"], [["A", "2"], ["B", "3"], ["A", "1.5"]]))["outcome"] == "verified"
    assert parity.compare(cols, ours, (["Category", "Sales"], [["A", "2"], ["B", "3"], ["A", "1.6"]]))["outcome"] == "failed"


def test_repeated_rows_against_ours_are_a_difference():
    from exitkit import parity
    out = parity.check(COLS, OURS, export("Region,Sales\nEast,1\nEast,2\n"))
    assert out["outcome"] == parity.FAILED


def test_parity_tells_columns_apart_by_aggregation():
    """Tableau's View Data of a public Superstore sheet: the same field twice,
    averaged and summed, and Avg. Sales twice, in another order than the
    query's (16 December 2026)."""
    from exitkit import parity
    cols = [{"name": "a", "label": "Avg of Sales"}, {"name": "b", "label": "Avg of INCLUDE LOD"},
            {"name": "c", "label": "Avg of Sales"}, {"name": "d", "label": "Sum of INCLUDE LOD"}]
    header = ["Avg. INCLUDE LOD", "Avg. Sales", "Avg. Sales", "INCLUDE LOD"]
    assert parity.line_up(cols, header) == [1, 0, 2, 3]


def test_parity_allows_float_error_at_the_rounding_edge():
    """149.685 summed in floating point is 149.68499999999997; Tableau shows
    149.69. Within half a cent, as shown."""
    from exitkit import parity
    cols = [{"name": "v", "label": "Avg of Sales", "role": "measure", "type": "real"}]
    ans = {"schema": {"fields": [{"name": "v"}]}, "rows": [{"f": [{"v": "149.68499999999997"}]}], "totalRows": "1",
           "jobComplete": True}
    res = parity.compare(cols, parity.read_answer(ans), (["Avg. Sales"], [["$149.69"]]))
    assert res["outcome"] == parity.AS_DISPLAYED, res


def test_a_sheet_s_totals_are_not_compared_as_marks():
    """Our query returns them beside the marks; a crosstab's export may too."""
    from exitkit import parity
    ours = {"schema": {"fields": [{"name": "region"}, {"name": "sum_of_sales"}, {"name": "total_level"}]},
            "rows": [{"f": [{"v": "East"}, {"v": "1"}, {"v": "0"}]}, {"f": [{"v": None}, {"v": "1"}, {"v": "1"}]}],
            "totalRows": "2", "jobComplete": True}
    level = {"name": "total_level", "called": ["All of it"]}
    for text in ("Region,Sales\nEast,1\n", "Region,Sales\nEast,1\nGrand Total,1\n", "Region,Sales\nEast,1\nAll of it,1\n"):
        assert parity.check(COLS, ours, export(text), level)["outcome"] == parity.VERIFIED
    assert parity.check(COLS, ours, export("Region,Sales\nEast,2\n"), level)["outcome"] == parity.FAILED
    long = export("Region,Measure Names,Measure Values\nEast,Sum of Sales,1\nEast,Grand Total,1\n")
    assert parity.check(COLS, ours, long, level)["outcome"] == parity.VERIFIED
    ours["rows"][0]["f"][0]["v"] = "Total"      # a region of this name is a region
    assert parity.check(COLS, ours, export("Region,Sales\nTotal,1\nGrand Total,1\n"), level)["outcome"] == parity.VERIFIED
    assert parity.check(COLS, ours, export("Region,Sales\nTotal,2\nGrand Total,2\n"), level)["outcome"] == parity.FAILED


def test_parity_reads_a_quarter_as_tableau_exports_it():
    from exitkit import parity
    assert parity._date("2023 Q1") == "2023-01-01" and parity._date("2025 Q4") == "2025-10-01"


def test_a_hidden_column_is_left_out_of_the_comparison():
    ours = {"jobComplete": True, "schema": {"fields": [{"name": c["name"]} for c in COLS] + [{"name": "sort"}]},
            "rows": [{"f": [*r["f"], {"v": "1"}]} for r in OURS["rows"]], "totalRows": OURS.get("totalRows")}
    text = "Region,Sales\nEast,24004.5\nWest,25340.5\nNull,7\n"
    assert parity.check(COLS, ours, export(text))["outcome"] == parity.NOT_READABLE
    assert parity.check(COLS, ours, export(text), hidden=("sort",))["outcome"] == parity.check(COLS, OURS, export(text))["outcome"]
