"""Stage 5: check each query before anything is stored (DESIGN.md section 5).

Two steps, with Claude in between because only Claude reaches the connector:

    plan()     the code checks (one read-only SELECT, allowed datasets) and,
               for each query that passes, the SQL to dry-run and run once,
               with every filter blank at its default value.
    judge()    reads what the connector answered for each query and decides.

Claude copies the connector's answers into results.json unchanged. It never
decides a query passed.
"""

from __future__ import annotations

from . import TOOL_VERSION, rules
from .catalogue import _relations, _table_path
from .errors import CATALOGUE, BugError
from .parse import member
from .sqlcheck import Refused, check, fill_blanks

CHECKS_SCHEMA_VERSION = 1
DEFAULT_LIMITS = {"max_bytes": 100 * 10**9, "max_rows": 10_000}


def allowed_datasets(inv: dict) -> set:
    """(project, dataset) pairs the workbook's own BigQuery connections name."""
    out = set()
    for ds in inv["datasources"]:
        conns = {c.get("name"): c for c in ds["connection"]["connections"]}
        for c in conns.values():
            if c.get("class") == "bigquery" and c.get("project"):
                out.add((c["project"], c.get("dataset") or None))
        for rel in _relations(ds["connection"]["relation"]):
            if rel.get("type") == "table":
                path = _table_path(rel, conns.get(rel.get("connection"), {}))
                if path and path.count(".") == 2:
                    project, dataset, _ = path.split(".")
                    out.add((project, dataset))
    return out


def default_values(inv: dict, cat: dict) -> dict:
    """Filter blank -> SQL literal of the parameter's value saved in the workbook."""
    saved = {p["name"]: p for p in inv["parameters"]}
    out = {}
    for p in cat["parameters"]:
        raw = (saved.get(p["name"]) or {}).get("value")
        m = member(raw)
        kind = p["type"]
        if m["type"] == "string" and kind == "string":
            out[p["blank"]] = rules.quote_string(m["value"])
        elif m["type"] == "number" and kind in rules.NUMERIC:
            out[p["blank"]] = m["value"]
        elif m["type"] == "boolean" and kind == "boolean":
            out[p["blank"]] = "TRUE" if m["value"] else "FALSE"
        elif m["type"] == "date" and kind in ("date", "datetime"):
            out[p["blank"]] = f"{kind.upper()} '{m['value']}'"
    return out


def _reason(code: str, detail: str = "") -> dict:
    c = CATALOGUE[code]
    return {"code": code, "message": c.message, "action": c.action, "detail": detail[:300]}


def plan(inv: dict, cat: dict, queries: dict, project: str, limits: dict | None = None) -> dict:
    if not project or not all(ch.isalnum() or ch in "-_.:" for ch in project):
        raise BugError("TEK-B002", "a project name that is not a project name")
    allowed = allowed_datasets(inv)
    defaults = default_values(inv, cat)
    out = []
    for w in queries["worksheets"]:
        entry = {"name": w["name"], "status": "skipped", "run_sql": None, "tables": [],
                 "columns": [c["alias"] for c in w["columns"]], "reason": None}
        if w["status"] == "compiled":
            try:
                entry["tables"] = check(w["sql"], allowed)
                entry["run_sql"] = fill_blanks(w["sql"], defaults)
                entry["status"] = "to_check"
            except Refused as e:
                entry.update(status="refused", reason=_reason(e.code, e.detail))
        out.append(entry)
    return {"schema_version": CHECKS_SCHEMA_VERSION, "tool_version": TOOL_VERSION,
            "source": inv["source"], "project": project,
            "limits": dict(DEFAULT_LIMITS, **(limits or {})), "worksheets": out}


def _error_of(answer) -> str | None:
    if answer is None:
        return "no answer was recorded"
    if isinstance(answer, str):
        return answer
    if isinstance(answer, dict):
        err = answer.get("error")
        if err:
            return err if isinstance(err, str) else str(err.get("message") or err)
    return None


def judge(plan_doc: dict, results: dict) -> dict:
    """results: worksheet name -> {"dry_run": answer, "trial_run": answer},
    each the connector's answer as it came, or its error text."""
    lim = plan_doc["limits"]
    out = []
    for w in plan_doc["worksheets"]:
        entry = {"name": w["name"], "status": w["status"], "reason": w["reason"],
                 "bytes": None, "rows": None, "tables": w["tables"], "run_sql": w["run_sql"]}
        if w["status"] != "to_check":
            entry["status"] = "refused" if w["status"] == "refused" else "skipped"
            out.append(entry)
            continue
        r = results.get(w["name"]) or {}
        dry, trial = r.get("dry_run"), r.get("trial_run")
        err = _error_of(dry)
        if err:
            entry.update(status="failed", reason=_reason("TEK-T203", err))
            out.append(entry)
            continue
        names = [f.get("name") for f in (dry.get("schema") or {}).get("fields", [])]
        if names != w["columns"]:
            entry.update(status="failed", reason=_reason("TEK-T206", f"{names} != {w['columns']}"))
            out.append(entry)
            continue
        entry["bytes"] = int(dry.get("totalBytesProcessed") or 0)
        if entry["bytes"] > lim["max_bytes"]:
            entry.update(status="failed", reason=_reason("TEK-T204", f"{entry['bytes']} bytes"))
            out.append(entry)
            continue
        err = _error_of(trial)
        if err:
            entry.update(status="failed", reason=_reason("TEK-T205", err))
            out.append(entry)
            continue
        if trial.get("jobComplete") is not True:
            entry.update(status="failed", reason=_reason("TEK-T205", "did not finish in the time allowed"))
            out.append(entry)
            continue
        entry["rows"] = int(trial.get("totalRows") or 0)
        if entry["rows"] > lim["max_rows"]:
            entry.update(status="failed", reason=_reason("TEK-T205", f"{entry['rows']} rows"))
            out.append(entry)
            continue
        entry["status"] = "passed"
        out.append(entry)
    statuses = [w["status"] for w in out]
    return {"schema_version": CHECKS_SCHEMA_VERSION, "tool_version": TOOL_VERSION,
            "source": plan_doc["source"], "project": plan_doc["project"],
            "limits": lim, "worksheets": out,
            "summary": {k: statuses.count(k) for k in ("passed", "failed", "refused", "skipped")}
                       | {"total": len(out)}}
