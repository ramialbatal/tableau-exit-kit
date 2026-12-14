#!/usr/bin/env python3
"""Stage 4: build one BigQuery query for each worksheet.

    compile.py --inventory DIR/inventory.json --metrics DIR/metrics.json --out DIR
        Writes queries.json, and queries/<worksheet>.sql for each worksheet
        that could be written.

Prints one JSON object on stdout. Exit codes: 0 ok, 2 wrong command line,
3 stop, 4 bug.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from exitkit import canon, catalogue, cli, query  # noqa: E402


def run(args) -> dict:
    inv = cli.read_json(args.inventory, "inventory.json")
    catalogue.check_inventory(inv)
    cat = cli.read_json(args.metrics, "metrics.json")
    catalogue.check_catalogue(cat)
    built = query.build_queries(inv, cat)
    qdir = args.out / "queries"
    for w in built["worksheets"]:
        if w["status"] == "compiled":
            qdir.mkdir(parents=True, exist_ok=True)
            (qdir / w["file"]).write_text(w["sql"], encoding="utf-8")
    out_path = args.out / "queries.json"
    canon.write_json(out_path, built)
    return {"status": "ok", "queries": str(out_path), "summary": built["summary"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--inventory", type=Path, required=True)
    ap.add_argument("--metrics", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True, help="output directory")
    args = ap.parse_args(argv)
    return cli.finish(lambda: run(args))


if __name__ == "__main__":
    sys.exit(main())
