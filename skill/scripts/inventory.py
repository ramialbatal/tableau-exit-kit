#!/usr/bin/env python3
"""Stage 2: read a Tableau workbook and write inventory.json.

    inventory.py WORKBOOK [--datasource FILE ...] --out DIR

Prints one JSON object on stdout. Exit codes:
    0  the inventory was written
    2  the command line was wrong
    3  stop: nothing can be migrated; the object says why and what to do
    4  bug: the skill failed; report it, do not work around it
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from exitkit import canon, loader, parse  # noqa: E402
from exitkit.errors import BugError, StopError, describe  # noqa: E402

EXIT_STOP = 3
EXIT_BUG = 4


def run(workbook: Path, datasource_files: list, out_dir: Path) -> dict:
    loaded = loader.load(workbook)
    if loaded.kind != "workbook":
        raise StopError("TEK-S002", "this is a data source file; give the workbook first")
    provided = []
    for f in datasource_files:
        item = loader.load(f)
        if item.kind != "datasource":
            raise StopError("TEK-S002", f"{Path(f).name} is not a data source file")
        provided.append(item)

    inventory = parse.build_inventory(loaded, provided)
    out_path = out_dir / "inventory.json"
    canon.write_json(out_path, inventory)

    if inventory["summary"]["datasources"]["bigquery"] == 0:
        # The inventory is still written: it lists the sources that were found.
        raise StopError("TEK-S009")
    return {"status": "ok", "inventory": str(out_path), "summary": inventory["summary"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("workbook", type=Path)
    ap.add_argument("--datasource", type=Path, action="append", default=[],
                    help="a .tds or .tdsx downloaded from Tableau Server; may repeat")
    ap.add_argument("--out", type=Path, required=True, help="output directory")
    args = ap.parse_args(argv)

    try:
        result, code = run(args.workbook, args.datasource, args.out), 0
    except StopError as e:
        result, code = {"status": "stop", **describe(e.code, e.detail)}, EXIT_STOP
    except BugError as e:
        result, code = {"status": "bug", **describe(e.code, e.detail)}, EXIT_BUG
    except Exception as e:  # noqa: BLE001 - anything unexpected is a bug in the skill
        traceback.print_exc(file=sys.stderr)
        result, code = {"status": "bug", **describe("TEK-B001", type(e).__name__)}, EXIT_BUG
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
