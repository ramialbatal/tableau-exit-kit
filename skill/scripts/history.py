#!/usr/bin/env python3
"""Stage 7: Tableau's numbers from BigQuery's job history.

    history.py --plan --out DIR --since TIME [--location us]
        TIME: when the user refreshed the dashboards in Tableau, with its
        time zone. Writes DIR/history-plan.json and prints its "sql": one
        SELECT on INFORMATION_SCHEMA.JOBS_BY_USER that lists Tableau's
        finished queries on the workbook's tables since then.

    history.py --match --out DIR --jobs FILE
        FILE: the connector's answer to that query, as it came. Writes
        DIR/history.json: each worksheet with the job that answers it
        ("matched"), or why it has none ("not_matched"), and each job.

    history.py --record --out DIR --results FILE
        FILE: {"<job id>": {"answer": <the connector's answer>,
        "answer_is": "original" or "rerun", "read_at": TIME,
        "dry_run_bytes": N for a rerun}}. Writes DIR/tableau.json for
        verify.py --judge, keeping what the user gave for a sheet.

Reads only. Prints one JSON object on stdout. Exit codes: 0 ok, 2 wrong
command line, 3 stop, 4 bug.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from exitkit import canon, checks, cli, history  # noqa: E402


def run(args) -> dict:
    out = args.out.resolve()
    checked = cli.read_json(out / "checks.json", "checks.json")
    if args.plan:
        doc = history.plan(checked, args.since, args.location)
        canon.write_json(out / "history-plan.json", doc)
        return {"status": "ok", "plan": str(out / "history-plan.json")} | doc
    if args.match:
        allowed = checks.allowed_datasets(cli.read_json(out / "inventory.json", "inventory.json"))
        doc = history.match(cli.read_json(out / "queries.json", "queries.json"), checked, allowed,
                            cli.read_json(args.jobs, "the job history"))
        place = cli.read_json(out / "history-plan.json", "history-plan.json")["location"]
        doc["location"] = place
        doc["limits"] = {k: checked["limits"][k] for k in ("max_bytes", "job_timeout_ms")}
        canon.write_json(out / "history.json", doc)
        return {"status": "ok", "history": str(out / "history.json"), "location": place,
                "matched": {n: {"job_id": m["job_id"], "created": m["created"], "shared_with": m["shared_with"]}
                            for n, m in doc["matched"].items()},
                "not_matched": doc["not_matched"],
                "jobs_refused": {j["job_id"]: j["refused"] for j in doc["jobs"] if j["refused"]}}
    found = cli.read_json(out / "history.json", "history.json")
    path = out / "tableau.json"
    doc, without = history.record(found, cli.read_json(args.results, "the jobs' answers"), checked["limits"],
                                  cli.read_json(path, "tableau.json") if path.exists() else None)
    canon.write_json(path, doc)
    return {"status": "ok", "tableau": str(path), "worksheets": sorted(n for n, t in doc.items() if t.get("job_id")),
            "without": without}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--match", action="store_true")
    mode.add_argument("--record", action="store_true")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--since")
    ap.add_argument("--location", default="us")
    ap.add_argument("--jobs", type=Path)
    ap.add_argument("--results", type=Path)
    args = ap.parse_args(argv)
    if (args.plan and not args.since) or (args.match and not args.jobs) or (args.record and not args.results):
        ap.error("--plan needs --since, --match needs --jobs, --record needs --results")
    return cli.finish(lambda: run(args))


if __name__ == "__main__":
    sys.exit(main())
