#!/usr/bin/env python3
"""What would block each worksheet if its data were in BigQuery.
Usage: coverage.py SKILL_SCRIPTS_DIR NAME FILES..."""
import sys, collections, json
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from exitkit import parse, loader
from exitkit.errors import StopError
IGNORE = {"TEK-F010", "TEK-F011"}          # not BigQuery / published source missing
stats = collections.Counter(); blockers = collections.Counter(); sole = collections.Counter()
unknown = collections.Counter(); stops = collections.Counter(); per_book = []
for f in sys.argv[3:]:
    try:
        inv = parse.build_inventory(loader.load(Path(f)))
    except StopError as e:
        stops[e.code] += 1; continue
    except Exception as e:
        stops["CRASH " + type(e).__name__] += 1; continue
    ok = 0; total = 0
    for w in inv["worksheets"]:
        if w["parse_status"] == "empty":
            stats["empty"] += 1; continue
        total += 1
        b = [c for c in w["blocking"] if c not in IGNORE]
        if not b:
            stats["would migrate"] += 1; ok += 1
        else:
            stats["blocked"] += 1
            for c in b: blockers[c] += 1
            if len(b) == 1: sole[b[0]] += 1
    for fl in inv["flags"]:
        if fl["code"] == "TEK-F001": unknown[fl["detail"]] += 1
    per_book.append((ok, total))
books = len(per_book)
print(json.dumps({"set": sys.argv[2], "workbooks_read": books, "stopped": dict(stops),
    "worksheets": dict(stats),
    "share_migratable": round(stats["would migrate"] / max(1, stats["would migrate"] + stats["blocked"]), 3),
    "books_fully_migratable": sum(1 for ok, t in per_book if t and ok == t),
    "blocked_by": dict(blockers.most_common()), "sole_blocker": dict(sole.most_common()),
    "unknown_parts": dict(unknown.most_common(25))}, indent=1))
