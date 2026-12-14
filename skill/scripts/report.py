#!/usr/bin/env python3
"""Stage 8: write the migration report.

    report.py --out DIR
        Reads DIR/inventory.json, metrics.json, queries.json, checks.json,
        dashboard/plan.json and, where they exist, verify.json and
        manifest.json. Writes DIR/migration-report.md.

Prints one JSON object on stdout. Exit codes: 0 ok, 2 wrong command line,
3 stop, 4 bug.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from exitkit import cli, report  # noqa: E402


def run(args) -> dict:
    out = args.out.resolve()

    def read(name, optional=False):
        path = out / name
        return cli.read_json(path, name) if path.exists() or not optional else None

    verify = read("verify.json", optional=True)
    manifest = read("manifest.json", optional=True)
    text = report.render(read("inventory.json"), read("metrics.json"), read("queries.json"),
                         read("checks.json"), read("dashboard/plan.json"), verify,
                         (manifest or {}).get("url"))
    path = out / "migration-report.md"
    path.write_text(text, encoding="utf-8")
    return {"status": "ok", "report": str(path),
            "dashboard_status": (verify or {}).get("status", "unverified")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    return cli.finish(lambda: run(ap.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
