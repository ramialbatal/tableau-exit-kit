#!/usr/bin/env python3
"""Stage 6: write the documents of the Claude dashboard for a workbook.

    build_dashboard.py --inventory DIR/inventory.json --metrics DIR/metrics.json --queries DIR/queries.json
                       --checks DIR/checks.json --out DIR
        Writes DIR/dashboard/: one JSON file per document, and writes.json,
        the list to give the Artifact tool's db_write_files call as it is.
        Each query runs and bills in the project stage 5 checked it in.

    build_dashboard.py --record --out DIR --url URL
        After the dashboard is created and filled, records its address in
        DIR/manifest.json, with a hash of each document, so a rerun updates
        the same dashboard instead of making another.

    Add --verify DIR/verify.json once stage 7 has run: the dashboard then
    shows its status in a line under the title (none when verified).

Prints one JSON object on stdout. Exit codes: 0 ok, 2 wrong command line,
3 stop, 4 bug.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from exitkit import build, canon, catalogue, cli  # noqa: E402


def run(args) -> dict:
    out = args.out.resolve()
    manifest_path = out / "manifest.json"
    if args.record:
        plan = cli.read_json(out / "dashboard" / "plan.json", "plan.json")
        manifest = {"tool_version": plan["tool_version"], "title": plan["title"],
                    "url": args.url, "hashes": plan["hashes"], "outcomes": plan["outcomes"]}
        canon.write_json(manifest_path, manifest)
        return {"status": "ok", "manifest": str(manifest_path)}

    inv = cli.read_json(args.inventory, "inventory.json")
    catalogue.check_inventory(inv)
    cat = cli.read_json(args.metrics, "metrics.json")
    catalogue.check_catalogue(cat)
    checked = cli.read_json(args.verify, "verify.json") if args.verify else {}
    plan = build.build(inv, cli.read_json(args.queries, "queries.json"),
                       cli.read_json(args.checks, "checks.json"), args.project, cat,
                       checked.get("status"), checked.get("shown"))
    ddir = out / "dashboard"
    writes = []
    for path, body in sorted(plan["documents"].items()):
        f = ddir / (path.replace("/", "__") + ".json")
        canon.write_json(f, body)
        writes.append({"op": "set", "path": path, "file_path": str(f)})
    previous = cli.read_json(manifest_path, "manifest.json") if manifest_path.exists() else None
    changed = [w["path"] for w in writes
               if not previous or previous["hashes"].get(w["path"]) != plan["hashes"][w["path"]]]
    canon.write_json(ddir / "plan.json", {k: v for k, v in plan.items() if k != "documents"})
    canon.write_json(ddir / "writes.json", writes)
    return {"status": "ok", "title": plan["title"], "writes": str(ddir / "writes.json"),
            "filters": plan["filters"], "kept_at_saved_value": plan["kept_at_saved_value"],
            "billing": plan["billing"], "cost_per_open": plan["cost_per_open"],
            "existing_dashboard": previous["url"] if previous else None,
            "changed": changed, "summary": plan["summary"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--url")
    ap.add_argument("--inventory", type=Path)
    ap.add_argument("--metrics", type=Path)
    ap.add_argument("--queries", type=Path)
    ap.add_argument("--checks", type=Path)
    ap.add_argument("--project", help="only for a checks.json from before 0.3.4, which names no billing project")
    ap.add_argument("--verify", type=Path, help="stage 7's verify.json, for the status line")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    need = ("url",) if args.record else ("inventory", "metrics", "queries", "checks")
    missing = [n for n in need if getattr(args, n) is None]
    if missing:
        ap.error("missing: " + ", ".join("--" + m for m in missing))
    return cli.finish(lambda: run(args))


if __name__ == "__main__":
    sys.exit(main())
