#!/usr/bin/env python3
"""Stage 3: translate the workbook's formulas to BigQuery expressions.

    translate.py --inventory DIR/inventory.json --needs --out DIR
        Writes schema-needs.json: the tables and columns whose types must be
        read from the warehouse into schema.json.

    translate.py --inventory DIR/inventory.json --schema DIR/schema.json --out DIR
        Writes metrics.json: one entry per field the migratable worksheets
        use, with its SQL, or the reason it was not translated.

Prints one JSON object on stdout. Exit codes: 0 ok, 2 wrong command line,
3 stop, 4 bug.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from exitkit import canon, catalogue, cli  # noqa: E402
from exitkit.errors import StopError  # noqa: E402


def run(args) -> dict:
    inv = cli.read_json(args.inventory, "inventory.json")
    catalogue.check_inventory(inv)
    if args.needs:
        out_path = args.out / "schema-needs.json"
        canon.write_json(out_path, catalogue.schema_needs(inv))
        return {"status": "ok", "schema_needs": str(out_path)}
    if args.schema is None:
        raise StopError("TEK-S010", "schema.json was not given")
    schema = cli.read_json(args.schema, "schema.json")
    cat = catalogue.build_catalogue(inv, schema)
    out_path = args.out / "metrics.json"
    canon.write_json(out_path, cat)
    return {"status": "ok", "metrics": str(out_path), "summary": cat["summary"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--inventory", type=Path, required=True)
    ap.add_argument("--schema", type=Path)
    ap.add_argument("--needs", action="store_true",
                    help="only list what schema.json has to describe")
    ap.add_argument("--out", type=Path, required=True, help="output directory")
    args = ap.parse_args(argv)
    return cli.finish(lambda: run(args))


if __name__ == "__main__":
    sys.exit(main())
