"""Stage 5: check each query before anything is stored (DESIGN.md section 5).

Two steps, with Claude in between because only Claude reaches the connector:

    plan()     the code checks (one read-only SELECT, allowed datasets) and,
               for each query that passes, the SQL to dry-run and run once,
               with every filter blank at its default value.
    judge()    reads what the connector answered for each query and decides.

Each query bills to its own BigQuery project (billing()): by default the
one project that holds its data source's tables, or the billing project the
workbook names. The user confirms or changes these once, per data source.

Claude copies the connector's answers into results.json unchanged. It never
decides a query passed.
"""

from __future__ import annotations

import re

from . import TOOL_VERSION, geo, rules
from .params import MAX_CHOICES, NO_VALUE, choice
from .catalogue import _table_path, connections, stored
from .errors import StopError, reason as _reason
from .parse import _is_bigquery, member
from .query import MAX_PLACES
from .sqlcheck import Refused, check, fill_blanks

CHECKS_SCHEMA_VERSION = 2
# max_bytes: the most a query may scan. Claude reads the dry run's byte count
# and runs a query for real only when it is within this, so nothing over the
# cap is billed. job_timeout_ms: BigQuery stops any real run past it (a page
# waits about two minutes for a query). price_per_tib_usd: BigQuery's
# on-demand list price per TiB scanned, for the cost estimates only; a
# region or a capacity contract can price it differently.
DEFAULT_LIMITS = {"max_bytes": 100 * 10**9, "max_rows": 10_000, "job_timeout_ms": 120_000,
                  "price_per_tib_usd": 6.25}
TIB = 2**40
# On demand, BigQuery bills at least 10 MB for each table a query reads, and
# at least 10 MB for a query.
MIN_BILLED = 10 * 2**20


def is_project_id(text) -> bool:
    return isinstance(text, str) and bool(text) and all(ch.isalnum() or ch in "-_.:" for ch in text)


def billed_bytes(n_bytes: int | None, tables) -> int | None:
    """The least BigQuery bills for a query that scans n_bytes of these
    tables: the dry run gives one count for all of them, so a small table
    beside a large one may add a little more."""
    if n_bytes is None:
        return None
    return max(n_bytes, MIN_BILLED * max(1, len(tables or [])))


def cost_usd(n_bytes: int | None, limits: dict) -> float | None:
    """The estimated on-demand cost of n_bytes billed, in US dollars."""
    if n_bytes is None:
        return None
    price = limits.get("price_per_tib_usd", DEFAULT_LIMITS["price_per_tib_usd"])
    return round(n_bytes / TIB * price, 4)


def size_words(n_bytes: int | None) -> str:
    """A byte count in words: "86 GB", "1.2 GB", "340 MB"."""
    if n_bytes is None:
        return "an unknown amount"
    for unit, size in (("TB", 10**12), ("GB", 10**9), ("MB", 10**6), ("KB", 10**3)):
        if n_bytes >= size:
            v = n_bytes / size
            return f"{v:.1f} {unit}" if v < 10 else f"{v:.0f} {unit}"
    return f"{n_bytes} bytes"


def cost_words(usd: float | None) -> str:
    if usd is None:
        return "an unknown cost"
    return "under $0.01" if usd < 0.01 else f"about ${usd:.2f}"


def _data_projects(ds: dict) -> list:
    """The projects that hold a data source's BigQuery tables."""
    out = set()
    conns = connections(ds)
    for c in conns.values():
        if c.get("class") == "bigquery" and c.get("project"):
            out.add(c["project"])
    for _key, rel, _union in stored(ds["connection"]["relation"]):
        if rel.get("type") == "table":
            path = _table_path(rel, conns.get(rel.get("connection"), {}))
            if path and path.count(".") == 2:
                out.add(path.split(".")[0])
    return sorted(out)


# Google's own public data: anyone reads it, and nobody can run a query there.
PUBLIC_PROJECTS = {"bigquery-public-data"}


def billing(inv: dict, project: str | None = None, bill: dict | None = None) -> list:
    """The BigQuery project each data source's queries bill to.

    bill: data source name or caption -> project, the user's own choice.
    project: one project for every data source bill does not name.
    Otherwise the one project that holds the data source's tables, or the
    billing project the workbook's connection names. None where neither
    settles it: plan() stops, and the user is asked."""
    bill = dict(bill or {})
    out = []
    for ds in inv["datasources"]:
        if not _is_bigquery(ds):
            continue
        conns = connections(ds).values()
        data = _data_projects(ds)
        named = sorted({c["billing_project"] for c in conns
                        if c.get("class") == "bigquery" and c.get("billing_project")} - PUBLIC_PROJECTS)
        key = ds["name"] if ds["name"] in bill else ds.get("caption") if ds.get("caption") in bill else None
        if key is not None:
            chosen, why = bill.pop(key), "chosen"
        elif project:
            chosen, why = project, "chosen"
        elif len(data) == 1 and data[0] not in PUBLIC_PROJECTS:
            chosen, why = data[0], "data"
        elif len(named) == 1:
            chosen, why = named[0], "workbook"
        else:
            chosen, why = None, None
        if chosen is not None and not is_project_id(chosen):
            raise StopError("TEK-S011", f"{ds.get('caption') or ds['name']}: not a project id")
        out.append({"datasource": ds["name"], "caption": ds.get("caption") or ds["name"],
                    "data_projects": data, "workbook_billing_project": named[0] if len(named) == 1 else None,
                    "billing_project": chosen, "from": why, "worksheets": []})
    if bill:
        raise StopError("TEK-S012", ", ".join(sorted(bill)))
    if project is not None and not is_project_id(project):
        raise StopError("TEK-S011", "--project: not a project id")
    by = {b["datasource"]: b for b in out}
    for ws in sorted(inv["worksheets"], key=lambda w: w["name"]):
        own = billing_datasource(ws)
        if own in by:
            by[own]["worksheets"].append(ws["name"])
    return out


def billing_datasource(ws: dict) -> str | None:
    """The data source a worksheet's query bills as: a blend's primary."""
    if ws.get("blend"):
        return ws["blend"]["primary"]
    return ws["datasources"][0] if ws.get("datasources") else None


def allowed_datasets(inv: dict) -> set:
    """(project, dataset) pairs the workbook's own BigQuery connections name."""
    out = set()
    for ds in inv["datasources"]:
        conns = connections(ds)
        for c in conns.values():
            if c.get("class") == "bigquery" and c.get("project"):
                out.add((c["project"], c.get("dataset") or None))
        for _key, rel, _union in stored(ds["connection"]["relation"]):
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
    return out | {f["blank"]: "" for c in queries.get("clicks") or [] for f in c["fields"]}


def plan(inv: dict, cat: dict, queries: dict, project: str | None = None,
         limits: dict | None = None, bill: dict | None = None) -> dict:
    """project: one billing project for every query; bill: data source ->
    billing project. Each query bills to its data source's (billing())."""
    bills = billing(inv, project, bill)
    bp_of = {b["datasource"]: b["billing_project"] for b in bills}
    ds_of = {w["name"]: billing_datasource(w) for w in inv["worksheets"]}
    unset = sorted({next(b["caption"] for b in bills if b["datasource"] == ds_of.get(w["name"]))
                    for w in queries["worksheets"] if w["status"] == "compiled"
                    and ds_of.get(w["name"]) in bp_of and bp_of[ds_of[w["name"]]] is None})
    if unset:
        raise StopError("TEK-S011", ", ".join(unset))
    allowed = allowed_datasets(inv)
    defaults = default_values(inv, cat) | control_defaults(queries)
    out, cards = [], {}
    for w in queries["worksheets"]:
        bp = bp_of.get(ds_of.get(w["name"]))
        entry = {"name": w["name"], "status": "skipped", "run_sql": None, "tables": [],
                 "columns": [c["alias"] for c in w["columns"] + w.get("sorters", [])]
                 + ([w["totals"]["name"]] if w.get("totals") else []), "reason": None,
                 "billing_project": bp if w["status"] == "compiled" else None}
        if w["status"] == "compiled":
            try:
                if bp is None:
                    raise Refused("TEK-T202", "a data source that is not BigQuery")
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
                        "values_sql": sql, "billing_project": bp}
                for c in w.get("controls") or []:
                    # One read of the values per card, from the first
                    # worksheet (by name) that has it.
                    if c.get("kind") == "list" and c["blank"] not in cards:
                        sql = fill_blanks(c["values_sql"], defaults)
                        check(sql, allowed)
                        cards[c["blank"]] = {"blank": c["blank"], "label": c["label"],
                                             "one": c["one"], "default": c["default"],
                                             **({"exclude": True} if c.get("exclude") else {}),
                                             "values_sql": sql, "billing_project": bp}
                entry["status"] = "to_check"
            except Refused as e:
                entry.update(status="refused", reason=_reason(e.code, e.detail))
        out.append(entry)
    return {"schema_version": CHECKS_SCHEMA_VERSION, "tool_version": TOOL_VERSION,
            "source": inv["source"], "billing": bills,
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


def _one_column(answer, empty: bool = False) -> tuple[list | None, str | None]:
    """The non-empty values of a one-column answer, read in full, or (None,
    why not); with `empty`, a None too where a row has no value. Shared by
    a card's values and a map's place names."""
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
        if v is not None or empty:
            out.append(v)
    return out, None


def _values(answer) -> tuple[list | None, str | None]:
    """The values a card offers, from the connector's answer to its values
    query: (values, None), or (None, why not)."""
    out, why = _one_column(answer, empty=True)
    if out is None:
        return None, why
    if sum(v is not None for v in out) > MAX_CHOICES:
        return None, f"more than {MAX_CHOICES} values"
    if not out:
        return None, "no values"
    if not all(v is None or isinstance(v, str) for v in out):
        return None, "an answer of an unexpected shape"
    # The rows with no value are a pick of their own; a text may be too long for one.
    out = [NO_VALUE if v is None else choice(v) for v in out]
    if None in out:
        return None, "a value of more than 100 characters"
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
        mine["unmatched"] = sorted({*mine["unmatched"], *map(str, missing)})[:50]
        if m["level"] == "city":
            # The page holds the cities of every country these names are in.
            places, aliases = geo.load("city")["places"], geo.load("city")["aliases"]
            mine["countries"] = sorted({*mine.get("countries", []), *(places[k]["cc"] for v in found
                                                                     for k in aliases[geo.normalize(v)])})
        if m["level"] == "zip":
            # And the ZIP codes near these: those with the same first digit.
            mine["zips"] = sorted({*mine.get("zips", []), *(k[0] for k in found.values())})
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
                 "bytes": None, "billed_bytes": None, "cost_usd": None, "rows": None, "tables": w["tables"],
                 "run_sql": w["run_sql"], "billing_project": w.get("billing_project")}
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
        entry["billed_bytes"] = billed_bytes(entry["bytes"], entry["tables"])
        entry["cost_usd"] = cost_usd(entry["billed_bytes"], lim)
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
            if "zips" in maps[w["name"]]:
                entry["map_zips"] = maps[w["name"]]["zips"]
        entry["status"] = "passed"
        out.append(entry)
    statuses = [w["status"] for w in out]
    return {"schema_version": CHECKS_SCHEMA_VERSION, "tool_version": TOOL_VERSION,
            "source": plan_doc["source"], "billing": plan_doc.get("billing") or [],
            "cost_per_open": cost_per_open(out, lim),
            "limits": lim, "worksheets": out,
            "controls": judge_controls(plan_doc, values),
            "summary": {k: statuses.count(k) for k in ("passed", "failed", "refused", "skipped")}
                       | {"total": len(out)}}


def cost_per_open(worksheets: list, limits: dict) -> dict:
    """What one opening of the dashboard scans, is billed and costs, at the
    saved filter values, per billing project: one run of each passed query."""
    by: dict = {}
    for w in worksheets:
        if w["status"] == "passed" and w.get("billing_project"):
            p = by.setdefault(w["billing_project"], {"project": w["billing_project"],
                                                     "worksheets": [], "bytes": 0, "billed_bytes": 0})
            p["worksheets"].append(w["name"])
            p["bytes"] += w["bytes"] or 0
            p["billed_bytes"] += billed_bytes(w["bytes"] or 0, w.get("tables"))
    projects = [p | {"cost_usd": cost_usd(p["billed_bytes"], limits)} for _, p in sorted(by.items())]
    total, billed = (sum(p[k] for p in projects) for k in ("bytes", "billed_bytes"))
    return {"price_per_tib_usd": limits.get("price_per_tib_usd", DEFAULT_LIMITS["price_per_tib_usd"]),
            "projects": projects, "bytes": total, "billed_bytes": billed, "cost_usd": cost_usd(billed, limits)}
