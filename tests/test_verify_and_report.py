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
    (export("Region,Sales\nEast,1\nEast,2\n"), "two rows"),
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
