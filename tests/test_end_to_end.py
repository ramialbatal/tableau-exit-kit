"""The whole run, stage by stage, through each script's own command line.

BigQuery's answers are made by DuckDB on the sandbox's 400 orders
(tools/sandbox.sql), in the shape the BigQuery connector returns, so every
script reads what it would read in a real run. The Claude dashboard's stored
documents are the files stage 6 wrote, one a line, as db_list gives them.
"""

import contextlib
import datetime
import io
import json

import pytest

import build_dashboard
import check_sql
import compile as compile_cli
import history as history_cli
import inventory
import report as report_cli
import translate
import verify as verify_cli
from conftest import ROOT

sqlglot = pytest.importorskip("sqlglot")
duckdb = pytest.importorskip("duckdb")

PROJECT = "demo-project"


def orders() -> list:
    """sales.orders, as tools/sandbox.sql makes it."""
    out = []
    for i in range(1, 401):
        day = datetime.date(2025, 1, 1) + datetime.timedelta(days=(i * 37) % 365)
        sales = 920.5 if i == 167 else 20 + ((i * 389 - 7 * (i // 7)) % 3600) / 4
        profit = -90.0 if i == 300 else (((i * 107 - 4 * (i // 4) - 2) % 600) + 2) / 2 - 90
        out.append((i, day, ["East", "North", "LATAM", "West", "South"][i % 5],
                    ["Furniture", "Office Supplies", "Technology"][i % 3], 1 + (i * 13) % 40,
                    sales, profit))
    return out


def answer(sql: str, dry: bool = False) -> dict:
    """A query's answer as the BigQuery connector gives it."""
    con = duckdb.connect()
    con.execute("CREATE TABLE orders (order_id BIGINT, order_date DATE, region VARCHAR, "
                "category VARCHAR, customer_id BIGINT, sales DOUBLE, profit DOUBLE)")
    con.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?)", orders())
    duck = sqlglot.transpile(sql.replace(f"`{PROJECT}.sales.orders`", "orders")
                             .replace(f"`{PROJECT}.sales`.`orders`", "orders"),      # as Tableau writes it
                             read="bigquery", write="duckdb")[0]
    cur = con.execute(duck)
    rows = cur.fetchall()
    kinds = {"BIGINT": "INTEGER", "INTEGER": "INTEGER", "DOUBLE": "FLOAT", "DATE": "DATE",
             "VARCHAR": "STRING", "BOOLEAN": "BOOLEAN"}
    fields = [{"name": d[0], "type": kinds.get(str(d[1]).split("(")[0], "FLOAT"), "mode": "NULLABLE"}
              for d in cur.description]
    out = {"schema": {"fields": fields}, "jobComplete": True, "totalBytesProcessed": "20000"}
    if dry:
        return out
    cell = (lambda v: None if v is None else str(v) if not isinstance(v, float) else repr(v))
    return out | {"totalRows": str(len(rows)), "rows": [{"f": [{"v": cell(v)} for v in r]} for r in rows]}


def run(main, *argv) -> dict:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = main([str(a) for a in argv])
    got = json.loads(buf.getvalue())
    assert code == 0, got
    return got


# What Tableau sends BigQuery for "Sales by Region", with its saved filter.
TABLEAU_SQL = (f"SELECT `orders`.`region` AS `region`,\n  SUM(`orders`.`sales`) AS `sum_sales_ok`\n"
               f"FROM `{PROJECT}.sales`.`orders` `orders`\n"
               "WHERE (`orders`.`category` IN ('Furniture', 'Technology'))\nGROUP BY 1")


def job_history(out, answers):
    """Stage 7, step 4: Tableau's own answer for a sheet, from BigQuery's job
    history, added to tableau.json."""
    planned = run(history_cli.main, "--plan", "--out", out, "--since", "2026-12-28T09:00:00+00:00", "--location", "US")
    assert "`region-us`.INFORMATION_SCHEMA.JOBS_BY_USER" in planned["sql"] and f"'{PROJECT}.sales.orders'" in planned["sql"]
    jobs = {"schema": {"fields": [{"name": n} for n in ("job_id", "created", "query")]}, "jobComplete": True, "totalRows": "2",
            "rows": [{"f": [{"v": "job_a"}, {"v": "2026-12-28T09:05:00Z"}, {"v": TABLEAU_SQL}]},
                     {"f": [{"v": "job_b"}, {"v": "2026-12-28T09:06:00Z"}, {"v": "DROP TABLE `x.y.z`"}]}]}
    (out / "jobs.json").write_text(json.dumps(jobs))
    matched = run(history_cli.main, "--match", "--out", out, "--jobs", out / "jobs.json")
    assert list(matched["matched"]) == ["Sales by Region"] and matched["matched"]["Sales by Region"]["job_id"] == "job_a"
    assert "job_b" in matched["jobs_refused"] and "Monthly Sales" in matched["not_matched"] and matched["location"] == "us"
    theirs = answer(json.loads((out / "history.json").read_text())["matched"]["Sales by Region"]["sql"])
    (out / "job-answers.json").write_text(json.dumps({"job_a": {"answer": theirs, "answer_is": "original",
                                                                "read_at": "2026-12-28T09:30:00Z"}}))
    recorded = run(history_cli.main, "--record", "--out", out, "--results", out / "job-answers.json")
    assert recorded["worksheets"] == ["Sales by Region"] and recorded["without"] == {}
    assert len(json.loads((out / "tableau.json").read_text())) == 2          # what was given before is kept


def test_the_whole_run(tmp_path):
    out = tmp_path
    wb = ROOT / "tests" / "workbooks" / "demo_sales.twb"
    run(inventory.main, wb, "--out", out)
    run(translate.main, "--inventory", out / "inventory.json", "--needs", "--out", out)
    (out / "schema.json").write_text((ROOT / "tests" / "schemas" / "demo_sales.schema.json").read_text())
    run(translate.main, "--inventory", out / "inventory.json", "--schema", out / "schema.json", "--out", out)
    run(compile_cli.main, "--inventory", out / "inventory.json", "--metrics", out / "metrics.json",
        "--out", out)

    # Stage 5: every query dry-run and run once; each card's values read.
    # The billing question: each data source's queries bill to the project
    # that holds its data, unless the user changes it.
    bills = run(check_sql.main, "--billing", "--inventory", out / "inventory.json", "--out", out)
    assert [(b["billing_project"], b["from"]) for b in bills["billing"]] == [(PROJECT, "data")]
    assert bills["needs_answer"] == []
    plan = run(check_sql.main, "--plan", "--inventory", out / "inventory.json", "--metrics",
               out / "metrics.json", "--queries", out / "queries.json", "--out", out)
    assert set(plan["billing"].values()) == {PROJECT}
    checks_plan = json.loads((out / "checks-plan.json").read_text())
    results = {w["name"]: {"dry_run": answer(w["run_sql"], dry=True), "trial_run": answer(w["run_sql"])}
               for w in checks_plan["worksheets"] if w["name"] in plan["to_check"]}
    (out / "results.json").write_text(json.dumps(results))
    values = {c["blank"]: answer(c["values_sql"]) for c in checks_plan.get("controls") or []}
    (out / "values.json").write_text(json.dumps(values))
    judged = run(check_sql.main, "--judge", "--plan-file", out / "checks-plan.json", "--results",
                 out / "results.json", "--values", out / "values.json", "--out", out)
    assert judged["summary"]["failed"] == 0 and judged["summary"]["passed"] == len(plan["to_check"])

    # Stage 6: build, then record what was written.
    build = ["--inventory", out / "inventory.json", "--metrics", out / "metrics.json", "--queries",
             out / "queries.json", "--checks", out / "checks.json", "--out", out]
    built = run(build_dashboard.main, *build)
    assert set(built["billing"].values()) == {PROJECT}
    assert built["changed"]
    run(build_dashboard.main, "--record", "--out", out, "--url", "https://claude.ai/artifact/x")

    # Stage 7: read the dashboard back, run each query once more, and give
    # Tableau's numbers for one sheet, equal to the query's.
    vplan = run(verify_cli.main, "--plan", "--out", out)
    stored = {}
    for c in vplan["read"]:
        lines = [json.dumps({"id": f.name.split("__", 1)[1][:-5], "data": json.loads(f.read_text())})
                 for f in sorted((out / "dashboard").glob(f"{c}__*.json"))]
        stored[c] = out / f"stored-{c}.txt"
        stored[c].write_text("\n".join(lines))
    vp = json.loads((out / "verify-plan.json").read_text())
    answers = {q["worksheet"]: answer(q["run_sql"]) for q in vp["run"]}
    (out / "answers.json").write_text(json.dumps(answers))
    first = vp["run"][0]["worksheet"]
    (out / "tableau.json").write_text(json.dumps({first: {"answer": answers[first], "taken_at": "2026-12-14",
                                                          "filters": "as saved"}}))
    job_history(out, answers)
    judge = ["--judge", "--out", out, "--answers", out / "answers.json", "--tableau", out / "tableau.json"]
    for c, f in stored.items():
        judge += ["--stored", f"{c}={f}"]
    verified = run(verify_cli.main, *judge)
    v = json.loads((out / "verify.json").read_text())
    assert set(v["documents"].values()) == {"same"}
    assert v["worksheets"][first]["parity"]["outcome"] in ("verified", "as_displayed")
    assert verified["dashboard_status"] == "partial"       # one sheet is a placeholder
    from_history = v["worksheets"]["Sales by Region"]["parity"]
    assert from_history["outcome"] == "verified" and from_history["answer_is"] == "original" and from_history["job_id"] == "job_a"

    # The status goes on the page; nothing else changes.
    again = run(build_dashboard.main, *build, "--verify", out / "verify.json")
    assert again["changed"] == ["files/index.html"]

    # Stage 8.
    run(report_cli.main, "--out", out)
    text = (out / "migration-report.md").read_text()
    assert "Partial" in text and first in text
    assert "from BigQuery's job history (the answer BigQuery gave Tableau, read 2026-12-28T09:30:00Z)" in text
