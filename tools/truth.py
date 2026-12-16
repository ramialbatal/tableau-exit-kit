#!/usr/bin/env python3
"""The Tableau session: our answers for the truth workbooks, and the
comparison with Tableau's own numbers (truth/README.md).

    python tools/truth.py answers
        Runs the skill's stages 2 to 4 on each truth workbook in truth/, runs
        every query in DuckDB on the sandbox data (tools/sandbox.sql, the
        same rows as in BigQuery), and writes truth/answers.json and
        truth/ANSWERS.md. Needs sqlglot and duckdb (pip install -e .[test]).

    python tools/truth.py compare EXPORTS_FOLDER
        Reads one crosstab per sheet, exported from Tableau Desktop and named
        like the sheet ("L1 SUM of a coarser FIXED.csv"), compares each with
        our answer, and prints and writes EXPORTS_FOLDER/comparison.md.

The answers were also run on BigQuery on 14 December 2026, with the same
numbers. A sheet whose query uses today's date (F3) is worked out on the
day the answers are made. A query whose answer BigQuery gave is in
truth/answers-bigquery.json, and that answer is used.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skill" / "scripts"))

from exitkit import catalogue, checks, loader, parity, parse, query  # noqa: E402

TRUTH = ROOT / "truth"
PROJECT = "tableau-exit-kit"
TYPES = {"orders": {"order_id": "INTEGER", "region": "STRING", "category": "STRING",
                    "customer_id": "INTEGER", "sales": "FLOAT"},
         "sales.orders": {"order_id": "INTEGER", "order_date": "DATE", "region": "STRING",
                          "category": "STRING", "customer_id": "INTEGER", "sales": "FLOAT",
                          "profit": "FLOAT"},
         "customers": {"id": "INTEGER", "segment": "STRING"},
         "ties": {"name": "STRING", "value": "FLOAT"},
         "geo_sales": {"country": "STRING", "state": "STRING", "city": "STRING", "sales": "FLOAT",
                       "profit": "FLOAT"}}


def sandbox():
    """DuckDB with the sandbox's tables, made from tools/sandbox.sql."""
    import duckdb
    import sqlglot
    con = duckdb.connect()
    text = re.sub(r"--[^\n]*", "", (ROOT / "tools" / "sandbox.sql").read_text())
    for st in (s.strip() for s in text.split(";")):
        if not st:
            continue
        if st.upper().startswith("CREATE SCHEMA"):
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {re.search(r'`[^.]+[.]([^`]+)`', st).group(1)}")
            continue
        st = re.sub(r"`tableau-exit-kit[.]([a-z_]+)[.]([a-z_]+)`", r"\1.\2", st)
        con.execute(sqlglot.transpile(st, read="bigquery", write="duckdb")[0])
    # The 400 orders again from their formula, in Python: DuckDB counts list
    # places from 1 where BigQuery's OFFSET counts from 0, so the SQL above
    # would put the regions and categories in the wrong places.
    con.execute("DELETE FROM sales.orders")
    con.executemany("INSERT INTO sales.orders VALUES (?, ?, ?, ?, ?, ?, ?)", sales_orders())
    con.execute("ALTER TABLE sales.orders ALTER order_date TYPE DATE")
    return con


def sales_orders() -> list:
    """sales.orders, as tools/sandbox.sql makes it in BigQuery."""
    import datetime
    out = []
    for i in range(1, 401):
        day = datetime.date(2025, 1, 1) + datetime.timedelta(days=(i * 37) % 365)
        sales = 920.5 if i == 167 else 20 + ((i * 389 - 7 * (i // 7)) % 3600) / 4
        profit = -90.0 if i == 300 else (((i * 107 - 4 * (i // 4) - 2) % 600) + 2) / 2 - 90
        out.append((i, day, ["East", "North", "LATAM", "West", "South"][i % 5],
                    ["Furniture", "Office Supplies", "Technology"][i % 3], 1 + (i * 13) % 40,
                    sales, profit))
    return out


def run(con, sql: str) -> dict:
    """A query's answer, in the shape the BigQuery connector gives it."""
    import sqlglot
    if "SAFE." in sql or "INSTR(" in sql or "ARRAY_REVERSE(" in sql:
        # Functions DuckDB has not, or has with another meaning (sqlglot
        # drops INSTR's occurrence): BigQuery answers these.
        raise ValueError("needs BigQuery")
    sql = re.sub(r"`tableau-exit-kit[.]([a-z_]+)[.]([a-z_]+)`", r"\1.\2", sql)
    cur = con.execute(sqlglot.transpile(sql, read="bigquery", write="duckdb")[0])
    rows = cur.fetchall()

    def cell(v):
        if v is None:
            return None
        if isinstance(v, bool):
            return "true" if v else "false"
        return repr(v) if isinstance(v, float) else str(v)
    return {"schema": {"fields": [{"name": d[0]} for d in cur.description]}, "jobComplete": True,
            "totalRows": str(len(rows)), "rows": [{"f": [{"v": cell(v)} for v in r]} for r in rows]}


def schema_for(needs: dict) -> dict:
    out = {"schema_version": 1, "datasources": {}}
    for ds, d in needs["datasources"].items():
        tables = {}
        for name, t in d["tables"].items():
            path = t["table"] or ""
            key = "sales.orders" if path.endswith("sales.orders") else path.split(".")[-1]
            tables[name] = {"columns": TYPES[key]}
        out["datasources"][ds] = {"tables": tables}
    return out


BIGQUERY = TRUTH / "answers-bigquery.json"


def our_answers() -> tuple[dict, list]:
    """For each truth workbook, each migrated sheet's columns and answer,
    and the same as Markdown lines. A query DuckDB cannot run is answered
    from truth/answers-bigquery.json, BigQuery's own answer to it."""
    con = sandbox()
    from_bigquery = json.loads(BIGQUERY.read_text()) if BIGQUERY.exists() else {}
    missing = []
    out, md = {}, ["# Our answers for the truth workbooks", "",
                   "Made by `python tools/truth.py answers`. Each is what the migrated query "
                   "returns on the sandbox data. Tableau's numbers should be the same.", ""]
    for wb in sorted(TRUTH.glob("truth-*.twb")):
        inv = parse.build_inventory(loader.load(wb))
        cat = catalogue.build_catalogue(inv, schema_for(catalogue.schema_needs(inv)))
        q = query.build_queries(inv, cat)
        # Each query as stage 5 runs it: checked, with every filter at its saved value.
        run_sql = {w["name"]: w["run_sql"] for w in checks.plan(inv, cat, q, PROJECT)["worksheets"]}
        md += [f"## {wb.name}", ""]
        sheets = {}
        for w in q["worksheets"]:
            if w["status"] != "compiled":
                md += [f"**{w['name']}**: not migrated in this version. Tableau's numbers are what "
                       "is needed to build it.", ""]
                continue
            # BigQuery's own answer, stored with the query it ran, comes
            # first: DuckDB writes some values otherwise (2.0 as text is
            # "2.0" in DuckDB, "2" in BigQuery and Tableau).
            got = from_bigquery.get(f"{wb.name}/{w['name']}")
            if got and got["sql"] == run_sql[w["name"]]:
                ans = got["answer"]
            else:
                try:
                    ans = run(con, run_sql[w["name"]])
                except Exception:          # noqa: BLE001 - SQL DuckDB cannot run (SAFE.)
                    missing.append((wb.name, w["name"], run_sql[w["name"]]))
                    continue
            cols = [{"name": c["alias"], "label": c["label"], "role": c["role"], "type": c["type"]}
                    for c in w["columns"]]
            sheets[w["name"]] = {"columns": cols, "answer": ans}
            _, rows = parity.read_answer(ans)
            md += [f"**{w['name']}**", "", "| " + " | ".join(c["label"] for c in cols) + " |",
                   "|" + "---|" * len(cols)]
            md += ["| " + " | ".join("Null" if v is None else v for v in r) + " |" for r in rows]
            md += [""]
        out[wb.name] = sheets
    if missing:
        (TRUTH / "to-run-on-bigquery.json").write_text(json.dumps(
            [{"key": f"{a}/{b}", "sql": c} for a, b, c in missing], indent=1) + "\n")
        raise SystemExit(f"{len(missing)} queries need BigQuery's answer: truth/to-run-on-bigquery.json")
    return out, md


def answers() -> None:
    out, md = our_answers()
    (TRUTH / "answers.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    (TRUTH / "ANSWERS.md").write_text("\n".join(md).rstrip() + "\n")
    print(TRUTH / "ANSWERS.md")


def sheet_of(f: Path) -> str:
    """The sheet an export is of. Tableau's View Data download adds
    "_Summary" (or "_Full Data") to the name it suggests."""
    for tail in ("_Summary", "_Full Data"):
        if f.stem.endswith(tail):
            return f.stem[: -len(tail)]
    return f.stem


def compare(folder: Path) -> None:
    ours = json.loads((TRUTH / "answers.json").read_text())
    by_sheet = {name: s for sheets in ours.values() for name, s in sheets.items()}
    lines = ["# Tableau against the migrated queries", "",
             "| Sheet | Outcome | Rows | Differences |", "|---|---|---|---|"]
    found = 0
    for f in sorted(folder.glob("*.csv")):
        name = sheet_of(f)
        if name not in by_sheet:
            lines.append(f"| {name} | Not one of ours | | |")
            continue
        found += 1
        try:
            text = parity.decode(f.read_bytes())
            truth = {"kind": "export", "text": text}
        except parity.NotReadable as e:
            truth = {"kind": "export", "text": "", "unreadable": str(e)}
        got = parity.check(by_sheet[name]["columns"], by_sheet[name]["answer"], truth)
        diffs = "; ".join(f"{m['row']} {m['column'] or 'row'}: ours {m['ours']}, Tableau {m['tableau']}"
                          for m in got.get("mismatches", [])[:5]) or got.get("detail", "")
        lines.append(f"| {name} | {got['outcome']} | {got.get('rows', '')} | {diffs} |")
    missing = sorted(set(by_sheet) - {sheet_of(f) for f in folder.glob('*.csv')})
    if missing:
        lines += ["", "No export for: " + ", ".join(missing) + "."]
    text = "\n".join(lines) + "\n"
    (folder / "comparison.md").write_text(text)
    print(text)
    print(f"{found} sheets compared; written to {folder / 'comparison.md'}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("answers")
    c = sub.add_parser("compare")
    c.add_argument("folder", type=Path)
    args = ap.parse_args()
    answers() if args.cmd == "answers" else compare(args.folder)


if __name__ == "__main__":
    main()
