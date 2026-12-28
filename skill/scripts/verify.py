#!/usr/bin/env python3
"""Stage 7: verify the Claude dashboard.

    verify.py --plan --out DIR
        Reads DIR/dashboard/plan.json and DIR/checks.json. Writes
        DIR/verify-plan.json: the collections to read from the dashboard and,
        for each migrated worksheet, the query to run once more.

    verify.py --judge --out DIR --stored COLLECTION=FILE ... --answers FILE
              [--check FILE] [--runs FILE] [--tableau FILE]
        --stored   for each collection in the plan's "read", the file that
                   db_list wrote for it with as_file (one document a line)
        --answers  {"<worksheet>": <the connector's answer>}, rows included
        --check, --runs  the files db_get wrote for the page's own check and
                   runs documents, where they exist
        --tableau  {"<worksheet>": {"file": "export.csv"} or {"answer": ...},
                   with "taken_at" and "filters"}: Tableau's numbers; or
                   {"empty_in_tableau": true, "seen_at": ..., "note": ...}
                   where the user says the sheet is empty in Tableau
        Writes DIR/verify.json: a status for the dashboard and each section.

Prints one JSON object on stdout. Exit codes: 0 ok, 2 wrong command line,
3 stop, 4 bug.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from exitkit import canon, cli, parity, verify  # noqa: E402
from exitkit.errors import StopError  # noqa: E402


def _lines(path: Path, what: str) -> list:
    try:
        return Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as e:
        raise StopError("TEK-S010", f"{what}: {type(e).__name__}") from None


def _one(path, what):
    """The data of the one document in a db_get file, or None."""
    if path is None:
        return None
    for line in _lines(path, what):
        if line.strip():
            try:
                doc = json.loads(line)
            except json.JSONDecodeError:
                raise StopError("TEK-S010", f"{what}: a line that is not JSON") from None
            return doc.get("data") if isinstance(doc, dict) else None
    return None


def _tableau(path: Path) -> dict:
    if path is None:
        return {}
    given = cli.read_json(path, "tableau.json")
    if not isinstance(given, dict) or not all(isinstance(t, dict) for t in given.values()):
        raise StopError("TEK-S010", "tableau.json: not {worksheet: {file or answer}}")
    out = {}
    for name, t in given.items():
        base = {"taken_at": t.get("taken_at"), "filters": t.get("filters")} \
            | {k: t[k] for k in ("job_id", "answer_is", "read_at") if isinstance(t.get(k), str)} \
            | ({"columns": t["columns"]} if isinstance(t.get("columns"), dict) else {})
        if t.get("empty_in_tableau") is True:
            # Only the person can say so: it is never worked out from a missing query.
            out[name] = {"kind": "empty", "seen_at": t.get("seen_at"), "note": t.get("note")}
        elif "file" in t:
            f = (path.parent / t["file"]) if not Path(t["file"]).is_absolute() else Path(t["file"])
            try:
                out[name] = base | {"kind": "export", "text": parity.decode(f.read_bytes())}
            except (OSError, parity.NotReadable) as e:
                out[name] = base | {"kind": "export", "text": "", "unreadable": str(e)}
        elif "answer" in t:
            out[name] = base | {"kind": "answer", "answer": t["answer"]}
        else:
            out[name] = base | {"kind": "answer", "unreadable": "neither a file nor an answer was given"}
    return out


def run(args) -> dict:
    out = args.out.resolve()
    build_plan = cli.read_json(out / "dashboard" / "plan.json", "plan.json")
    if args.plan:
        doc = verify.plan(build_plan, cli.read_json(out / "checks.json", "checks.json"))
        canon.write_json(out / "verify-plan.json", doc)
        return {"status": "ok", "plan": str(out / "verify-plan.json"), "read": doc["read"],
                "run": [q["worksheet"] for q in doc["run"]]}
    lists = {}
    for item in args.stored or []:
        collection, _, file = item.partition("=")
        lists[collection] = _lines(Path(file), f"the {collection} documents")
    stored = verify.stored_documents(lists)
    page = verify.page_check(_one(args.check, "check"), _one(args.runs, "runs"))
    answers = cli.read_json(args.answers, "answers") if args.answers else {}
    doc = verify.judge(build_plan, cli.read_json(out / "queries.json", "queries.json"),
                       stored, page, answers, _tableau(args.tableau))
    canon.write_json(out / "verify.json", doc)
    return {"status": "ok", "verify": str(out / "verify.json"), "dashboard_status": doc["status"],
            "sections": doc["sections"], "page_check": page["status"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--judge", action="store_true")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--stored", action="append", help="COLLECTION=FILE, from db_list with as_file")
    ap.add_argument("--answers", type=Path)
    ap.add_argument("--check", type=Path)
    ap.add_argument("--runs", type=Path)
    ap.add_argument("--tableau", type=Path)
    args = ap.parse_args(argv)
    if args.judge and (not args.stored or not args.answers):
        ap.error("--judge needs --stored for each collection to read, and --answers")
    return cli.finish(lambda: run(args))


if __name__ == "__main__":
    sys.exit(main())
