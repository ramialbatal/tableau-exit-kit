#!/usr/bin/env python3
"""Stage 5: check each query before anything is stored.

    check_sql.py --plan --inventory DIR/inventory.json --metrics DIR/metrics.json
                 --queries DIR/queries.json --project PROJECT --out DIR
        Writes checks-plan.json: for each query that is one read-only SELECT
        on the workbook's datasets, the SQL to dry-run and then run once.

    check_sql.py --judge --plan-file DIR/checks-plan.json --results DIR/results.json
                 [--values DIR/values.json] --out DIR
        results.json holds, for each worksheet, the connector's answers as
        they came: {"<worksheet>": {"dry_run": ..., "trial_run": ...}}.
        values.json holds, for each filter card in the plan's "controls",
        the connector's answer to its values_sql: {"<blank>": ...}.
        Writes checks.json: passed, failed, refused or skipped, with a code,
        and the values each filter card offers.

Prints one JSON object on stdout. Exit codes: 0 ok, 2 wrong command line,
3 stop, 4 bug.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from exitkit import canon, catalogue, checks, cli  # noqa: E402


def run(args) -> dict:
    if args.plan:
        inv = cli.read_json(args.inventory, "inventory.json")
        catalogue.check_inventory(inv)
        cat = cli.read_json(args.metrics, "metrics.json")
        catalogue.check_catalogue(cat)
        queries = cli.read_json(args.queries, "queries.json")
        doc = checks.plan(inv, cat, queries, args.project)
        path = args.out / "checks-plan.json"
        canon.write_json(path, doc)
        todo = [w["name"] for w in doc["worksheets"] if w["status"] == "to_check"]
        return {"status": "ok", "plan": str(path), "to_check": todo,
                "filter_values_to_read": [c["blank"] for c in doc["controls"]]}
    values = cli.read_json(args.values, "values.json") if args.values else {}
    doc = checks.judge(cli.read_json(args.plan_file, "checks-plan.json"),
                       cli.read_json(args.results, "results.json"), values)
    path = args.out / "checks.json"
    canon.write_json(path, doc)
    return {"status": "ok", "checks": str(path), "summary": doc["summary"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--judge", action="store_true")
    ap.add_argument("--inventory", type=Path)
    ap.add_argument("--metrics", type=Path)
    ap.add_argument("--queries", type=Path)
    ap.add_argument("--project", help="the BigQuery project the queries run and bill in")
    ap.add_argument("--plan-file", type=Path)
    ap.add_argument("--results", type=Path)
    ap.add_argument("--values", type=Path, help="the answers to the filter cards' values queries")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    need = ("inventory", "metrics", "queries", "project") if args.plan else ("plan_file", "results")
    missing = [n for n in need if getattr(args, n) is None]
    if missing:
        ap.error("missing: " + ", ".join("--" + m.replace("_", "-") for m in missing))
    return cli.finish(lambda: run(args))


if __name__ == "__main__":
    sys.exit(main())
