#!/usr/bin/env python3
"""How many worksheets of a set compile (stages 2 to 4) if their data were
in BigQuery with the types the workbook records for each column. Stricter
than coverage.py, which stops at stage 2: table calculations and
relationships are decided at stage 4.
Usage: coverage_compiled.py SKILL_SCRIPTS_DIR NAME FILES..."""
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from exitkit import catalogue, loader, parse, query  # noqa: E402
from exitkit.errors import StopError  # noqa: E402

IGNORE = {"TEK-F010", "TEK-F011"}          # not BigQuery / published source missing
BQ = {"integer": "INT64", "real": "FLOAT64", "string": "STRING", "date": "DATE",
      "datetime": "DATETIME", "boolean": "BOOL"}


def schema(inv):
    out = {"schema_version": 1, "datasources": {}}
    needs = catalogue.schema_needs(inv)
    for ds in inv["datasources"]:
        if ds["name"] not in needs["datasources"]:
            continue
        kinds = {(m.get("parent_name"), m.get("remote_name")): BQ.get(m.get("local_type"))
                 for m in ds["metadata"]}
        tables = {}
        for t, body in needs["datasources"][ds["name"]]["tables"].items():
            tables[t] = {"columns": {c: kinds.get((t, c)) or kinds.get((t.rpartition("/")[0], c)) or "STRING" for c in body["columns"]}}
        out["datasources"][ds["name"]] = {"tables": tables}
    return out


stats, reasons, books = collections.Counter(), collections.Counter(), []
for f in sys.argv[3:]:
    try:
        inv = parse.build_inventory(loader.load(Path(f)))
        # As if every data source were BigQuery, as coverage.py counts.
        for ds in inv["datasources"]:
            for c in ds["connection"]["connections"]:
                c["class"] = "bigquery"
                c.setdefault("dataset", "d") if not c.get("dataset") else None
                c["project"] = c.get("project") or "p"
        for w in inv["worksheets"]:
            w["blocking"] = [b for b in w["blocking"] if b not in IGNORE]
            if w["parse_status"] == "flagged" and not w["blocking"]:
                w["parse_status"] = "ok"
        q = query.build_queries(inv, catalogue.build_catalogue(inv, schema(inv)))
    except StopError:
        stats["stopped"] += 1
        continue
    except Exception as e:  # noqa: BLE001
        stats["crash " + type(e).__name__] += 1
        continue
    ok = total = 0
    empty = {w["name"] for w in inv["worksheets"] if w["parse_status"] == "empty"}
    for w in q["worksheets"]:
        if w["name"] in empty:
            continue            # nothing on it to migrate
        total += 1
        if w["status"] == "compiled":
            ok += 1
        elif w.get("reason"):
            reasons[w["reason"]["code"]] += 1
    stats["compiled"] += ok
    stats["sheets"] += total
    books.append((ok, total))
print(json.dumps({"set": sys.argv[2], "workbooks": len(books), "sheets": stats["sheets"],
                  "compiled": stats["compiled"],
                  "share": round(stats["compiled"] / max(1, stats["sheets"]), 3),
                  "whole_workbooks": sum(1 for ok, t in books if t and ok == t),
                  "other": {k: v for k, v in stats.items() if k not in ("compiled", "sheets")},
                  "not_compiled_by": dict(reasons.most_common(15))}, indent=1))
