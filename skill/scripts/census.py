#!/usr/bin/env python3
"""Count what real workbooks use (DESIGN.md open question 2).

    census.py PATH [PATH ...] --out DIR

Each PATH is a workbook or a folder of workbooks. Writes census.json: counts
only. No workbook, sheet or field name is written, so the file can be shared
to decide what the next version should support.

The most useful number is "sole_blocker": how many worksheets would migrate
if that one code were handled.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from exitkit import TOOL_VERSION, canon, loader, parse  # noqa: E402
from exitkit.errors import StopError  # noqa: E402

# Codes whose detail is a part of the file format (a tag, a setting, a class
# name), never a name or a value from the workbook.
DETAIL_IS_FORMAT = {"TEK-F001", "TEK-F002", "TEK-F010", "TEK-F016", "TEK-F021",
                    "TEK-F022", "TEK-N002", "TEK-N003"}


def find(paths) -> list:
    out = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            out += [f for f in p.rglob("*") if f.suffix.lower() in (".twb", ".twbx")]
        else:
            out.append(p)
    return sorted(set(out))


def census(files) -> dict:
    c = {k: Counter() for k in (
        "stops", "worksheets", "blocked_by", "sole_blocker", "notes", "details",
        "derivations", "marks", "filter_kinds", "functions", "lod",
        "connection_classes", "zone_types", "datasource_traits")}
    read = 0
    for f in files:
        try:
            inv = parse.build_inventory(loader.load(f))
        except StopError as e:
            c["stops"][e.code] += 1
            continue
        read += 1
        used = set()
        for w in inv["worksheets"]:
            c["worksheets"][w["parse_status"]] += 1
            c["blocked_by"].update(w["blocking"])
            c["notes"].update(w["notes"])
            if len(w["blocking"]) == 1:
                c["sole_blocker"][w["blocking"][0]] += 1
            c["derivations"].update(str(i["derivation"]) for i in w["instances"])
            c["marks"].update(str(p["mark"]) for p in w["panes"])
            c["filter_kinds"].update(x["kind"] for x in w["filters"] + w["shared_filters"])
            used |= {(x["datasource"], x["column"]) for x in w["fields_used"]}
        for fl in inv["flags"]:
            if fl["code"] in DETAIL_IS_FORMAT and fl["detail"]:
                c["details"][f"{fl['code']} {fl['detail']}"] += 1
        for ds in inv["datasources"]:
            c["connection_classes"].update(
                [x["class"] for x in ds["connection"]["connections"]]
                or [ds["connection"]["class"] or "none"])
            traits = c["datasource_traits"]
            traits["total"] += 1
            traits["bigquery"] += bool(ds["is_bigquery"])
            traits["published"] += ds["connection"]["published"] is not None
            traits["extract"] += bool(ds["extract"] and ds["extract"]["enabled"])
            traits["relationships"] += bool(
                ds["object_graph"] and (len(ds["object_graph"]["objects"]) > 1
                                        or ds["object_graph"]["relationships"]))
            rel = ds["connection"]["relation"] or {}
            traits["custom_sql"] += rel.get("type") == "text"
            traits["join"] += rel.get("type") == "join"
            for col in ds["columns"]:
                if (ds["name"], col["name"]) in used:
                    c["functions"].update(col["functions"])
                    c["lod"].update(col["lod"])
        for db in inv["dashboards"]:
            c["zone_types"].update(z["type"] for z in db["zones"])
    return {
        "tool_version": TOOL_VERSION,
        "workbooks": {"total": len(files), "read": read, "stopped": len(files) - read},
        **{k: dict(sorted(v.items(), key=lambda kv: (-kv[1], kv[0]))) for k, v in c.items()},
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True, help="output directory")
    args = ap.parse_args(argv)
    result = census(find(args.paths))
    out_path = args.out / "census.json"
    canon.write_json(out_path, result)
    print(json.dumps({"status": "ok", "census": str(out_path),
                      "workbooks": result["workbooks"],
                      "worksheets": result["worksheets"],
                      "sole_blocker": result["sole_blocker"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
