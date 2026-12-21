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

import re

from . import TOOL_VERSION, geo, rules
from .params import MAX_CHOICES, safe_choice
from .catalogue import _relations, _table_path, connections
from .errors import BugError, reason as _reason
from .parse import member
from .query import MAX_PLACES
from .sqlcheck import Refused, check, fill_blanks

CHECKS_SCHEMA_VERSION = 1
# max_bytes: the most a query may scan. Claude reads the dry run's byte count
# and runs a query for real only when it is within this, so nothing over the
# cap is billed. job_timeout_ms: BigQuery stops any real run past it (a page
# waits about two minutes for a query).
DEFAULT_LIMITS = {"max_bytes": 100 * 10**9, "max_rows": 10_000, "job_timeout_ms": 120_000}


def allowed_datasets(inv: dict) -> set:
    """(project, dataset) pairs the workbook's own BigQuery connections name."""
    out = set()
    for ds in inv["datasources"]:
        conns = connections(ds)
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


_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DATETIME = re.compile(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})(\.\d{1,6})?")


def default_values(inv: dict, cat: dict) -> dict:
    """Filter blank -> the text that goes in the blank for the parameter's
    saved value, as the page fills it.

    The blank already sits inside its SQL: '{{b}}' for text, DATE '{{b}}' for
    a date, ({{b}}) for a number. So the value is the bare text, never a
    literal with its own quotes. A value that cannot be written safely is
    left out, and the query that needs it is refused in plan()."""
    saved = {p["name"]: p for p in inv["parameters"]}
    out = {}
    for p in cat["parameters"]:
        m = member((saved.get(p["name"]) or {}).get("value"))
        kind, v = p["type"], m["value"]
        if m["type"] == "string" and kind == "string":
            out[p["blank"]] = rules.quote_string(v)[1:-1]      # escaped, without the quotes
        elif m["type"] == "number" and kind in rules.NUMERIC:
            out[p["blank"]] = v
        elif m["type"] == "boolean" and kind == "boolean":
            out[p["blank"]] = "TRUE" if v else "FALSE"
        elif m["type"] == "date" and kind == "date":
            d = _DATETIME.fullmatch(v)
            if _DATE.fullmatch(v) or (d and d.group(2) == "00:00:00" and not d.group(3)):
                out[p["blank"]] = v[:10]
        elif m["type"] == "date" and kind == "datetime":
            d = _DATETIME.fullmatch(v)
            if _DATE.fullmatch(v):
                out[p["blank"]] = v + " 00:00:00"
            elif d:
                out[p["blank"]] = f"{d.group(1)} {d.group(2)}{d.group(3) or ''}"
    return out


def control_defaults(queries: dict) -> dict:
    """Filter blank -> the text for its saved choice: a list's picks joined
    by commas, or empty for every value; a range's two ends, empty for none."""
    out = {}
    for w in queries["worksheets"]:
        for c in w.get("controls") or []:
            d = c["default"]
            if c.get("kind") == "range":
                out.update(zip(c["blanks"], d, strict=True))
            else:
                out[c["blank"]] = d if isinstance(d, str) else ",".join(d)
    return out


def plan(inv: dict, cat: dict, queries: dict, project: str, limits: dict | None = None) -> dict:
    if not project or not all(ch.isalnum() or ch in "-_.:" for ch in project):
        raise BugError("TEK-B002", "a project name that is not a project name")
    allowed = allowed_datasets(inv)
    defaults = default_values(inv, cat) | control_defaults(queries)
    out, cards = [], {}
    for w in queries["worksheets"]:
        entry = {"name": w["name"], "status": "skipped", "run_sql": None, "tables": [],
                 "columns": [c["alias"] for c in w["columns"]], "reason": None}
        if w["status"] == "compiled":
            try:
                entry["tables"] = check(w["sql"], allowed)
                run_sql = fill_blanks(w["sql"], defaults)
                # The filled query is what runs, so it is checked again.
                if check(run_sql, allowed) != entry["tables"]:
                    raise Refused("TEK-T201", "a saved parameter value changes what the query reads")
                entry["run_sql"] = run_sql
                # A map: the names it will draw, read to check they are places.
                for c in (w.get("map") or {}).get("checks", []):
                    sql = fill_blanks(c["sql"], defaults)
                    check(sql, allowed)
                    cards[f"map:{w['name']}:{c['alias']}"] = {
                        "blank": f"map:{w['name']}:{c['alias']}", "label": f"{w['name']}: {c['alias']}",
                        "map": {"worksheet": w["name"], "alias": c["alias"], "level": c["level"]},
                        "values_sql": sql}
                for c in w.get("controls") or []:
                    # One read of the values per card, from the first
                    # worksheet (by name) that has it.
                    if c.get("kind") == "list" and c["blank"] not in cards:
                        sql = fill_blanks(c["values_sql"], defaults)
                        check(sql, allowed)
                        cards[c["blank"]] = {"blank": c["blank"], "label": c["label"],
                                             "one": c["one"], "default": c["default"],
                                             "values_sql": sql}
                entry["status"] = "to_check"
            except Refused as e:
                entry.update(status="refused", reason=_reason(e.code, e.detail))
        out.append(entry)
    return {"schema_version": CHECKS_SCHEMA_VERSION, "tool_version": TOOL_VERSION,
            "source": inv["source"], "project": project,
            "limits": dict(DEFAULT_LIMITS, **(limits or {})), "worksheets": out,
            "controls": [cards[b] for b in sorted(cards)]}


def _error_of(answer) -> str | None:
    if answer is None:
        return "no answer was recorded"
    if isinstance(answer, str):
        return answer
    if not isinstance(answer, dict):
        return f"an answer of an unexpected kind: {type(answer).__name__}"
    err = answer.get("error")
    if not err:
        return None
    if isinstance(err, dict):
        return str(err.get("message") or err)
    return str(err)


def _count(value) -> int | None:
    """A count from an answer ("123" or 123; none is 0), or None."""
    if value in (None, ""):
        return 0
    try:
        n = int(str(value))
    except ValueError:
        return None
    return n if n >= 0 else None


def _one_column(answer) -> tuple[list | None, str | None]:
    """The non-empty values of a one-column answer, read in full, or (None,
    why not). Shared by a card's values and a map's place names."""
    err = _error_of(answer)
    if err:
        return None, err
    rows = answer.get("rows")
    if answer.get("jobComplete") is not True or not isinstance(rows, list) \
            or str(answer.get("totalRows")) != str(len(rows)):
        return None, "the values were not read in full"
    out = []
    for row in rows:
        try:
            cells = row["f"]
            if len(cells) != 1:
                raise TypeError
            v = cells[0]["v"]
        except (KeyError, IndexError, TypeError):
            return None, "an answer of an unexpected shape"
        if v is not None:
            out.append(v)
    return out, None


def _values(answer) -> tuple[list | None, str | None]:
    """The values a card offers, from the connector's answer to its values
    query: (values, None), or (None, why not)."""
    out, why = _one_column(answer)
    if out is None:
        return None, why
    if len(out) > MAX_CHOICES:
        return None, f"more than {MAX_CHOICES} values"
    if not out:
        return None, "no values"
    if not all(safe_choice(v) for v in out):
        return None, "a value with a comma, a quote or a sign a list cannot hold"
    return out, None


def judge_maps(plan_doc: dict, values: dict) -> dict:
    """Worksheet -> {"unmatched": [...]} for a map whose places are on the
    map (enough of them), or {"reason": ...} for one that is not drawn."""
    out: dict = {}
    for c in plan_doc.get("controls") or []:
        m = c.get("map")
        if not m:
            continue
        mine = out.setdefault(m["worksheet"], {"unmatched": []})
        if "reason" in mine:
            continue
        names, why = _one_column((values or {}).get(c["blank"]))
        if names is None:
            out[m["worksheet"]] = {"reason": _reason("TEK-T208", f"the names were not read: {why}")}
            continue
        if len(names) > MAX_PLACES:
            out[m["worksheet"]] = {"reason": _reason("TEK-T208", f"more than {MAX_PLACES:,} places")}
            continue
        if m["level"] == "country_usa":
            found, missing = geo.match("country", names)
            others = sorted({str(v) for v in missing} | {v for v, k in found.items() if k != "USA"})
            if others:
                out[m["worksheet"]] = {"reason": _reason(
                    "TEK-T208", "states of a country other than the US: " + ", ".join(others[:10]))}
            continue
        found, missing = geo.match(m["level"], names)
        if names and len(found) < geo.MIN_MATCHED * len(names):
            out[m["worksheet"]] = {"reason": _reason(
                "TEK-T208", f"{len(missing)} of {len(names)} names: " + ", ".join(map(str, missing[:10])))}
            continue
        mine["unmatched"] = sorted(map(str, missing))[:50]
        if m["level"] == "city":
            # The page holds the cities of every country these names are in.
            places, aliases = geo.load("city")["places"], geo.load("city")["aliases"]
            mine["countries"] = sorted({places[k]["cc"] for v in found
                                        for k in aliases[geo.normalize(v)]})
    return out


def judge_controls(plan_doc: dict, values: dict) -> dict:
    """values: filter blank -> the connector's answer to its values query.
    Returns blank -> {"values": [...]} or {"reason": ...}: a card with no
    values stays at its saved picks."""
    out = {}
    for c in plan_doc.get("controls") or []:
        if c.get("map"):
            continue
        got, why = _values((values or {}).get(c["blank"]))
        if got is not None:
            saved = [c["default"]] if isinstance(c["default"], str) else c["default"]
            missing = [v for v in saved if v and v not in got]
            if missing:
                got, why = None, "a saved pick is no longer in the data"
        out[c["blank"]] = ({"values": got} if got is not None
                           else {"reason": _reason("TEK-N013", why)})
    return out


def judge(plan_doc: dict, results: dict, values: dict | None = None) -> dict:
    """results: worksheet name -> {"dry_run": answer, "trial_run": answer},
    each the connector's answer as it came, or its error text. values:
    filter blank -> the answer to its values query, the same way."""
    lim = plan_doc["limits"]
    maps = judge_maps(plan_doc, values)
    out = []
    for w in plan_doc["worksheets"]:
        entry = {"name": w["name"], "status": w["status"], "reason": w["reason"],
                 "bytes": None, "rows": None, "tables": w["tables"], "run_sql": w["run_sql"]}
        if w["status"] != "to_check":
            entry["status"] = "refused" if w["status"] == "refused" else "skipped"
            out.append(entry)
            continue
        r = results.get(w["name"])
        dry, trial = (r.get("dry_run"), r.get("trial_run")) if isinstance(r, dict) else (None, None)
        err = _error_of(dry)
        if err:
            entry.update(status="failed", reason=_reason("TEK-T203", err))
            out.append(entry)
            continue
        schema = dry.get("schema") if isinstance(dry.get("schema"), dict) else {}
        names = [f.get("name") if isinstance(f, dict) else None for f in schema.get("fields") or []]
        if names != w["columns"]:
            entry.update(status="failed", reason=_reason("TEK-T206", f"{names} != {w['columns']}"))
            out.append(entry)
            continue
        entry["bytes"] = _count(dry.get("totalBytesProcessed"))
        if entry["bytes"] is None:
            entry.update(status="failed", reason=_reason("TEK-T203", "a byte count that is not a number"))
            out.append(entry)
            continue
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
        entry["rows"] = _count(trial.get("totalRows"))
        if entry["rows"] is None:
            entry.update(status="failed", reason=_reason("TEK-T205", "a row count that is not a number"))
            out.append(entry)
            continue
        if entry["rows"] > lim["max_rows"]:
            entry.update(status="failed", reason=_reason("TEK-T205", f"{entry['rows']} rows"))
            out.append(entry)
            continue
        if w["name"] in maps and "reason" in maps[w["name"]]:
            entry.update(status="failed", reason=maps[w["name"]]["reason"])
            out.append(entry)
            continue
        if w["name"] in maps:
            entry["map_unmatched"] = maps[w["name"]]["unmatched"]
            if "countries" in maps[w["name"]]:
                entry["map_countries"] = maps[w["name"]]["countries"]
        entry["status"] = "passed"
        out.append(entry)
    statuses = [w["status"] for w in out]
    return {"schema_version": CHECKS_SCHEMA_VERSION, "tool_version": TOOL_VERSION,
            "source": plan_doc["source"], "project": plan_doc["project"],
            "limits": lim, "worksheets": out,
            "controls": judge_controls(plan_doc, values),
            "summary": {k: statuses.count(k) for k in ("passed", "failed", "refused", "skipped")}
                       | {"total": len(out)}}
