"""Stage 7: Tableau's own answers, from BigQuery's job history.

When a person opens a dashboard in Tableau, Tableau sends BigQuery one query
for a sheet, or for a few sheets at once, and BigQuery keeps each query and
its answer for a day. This finds, for each migrated worksheet, the query of
Tableau's that is the sheet: the same columns, the same grouping, and no
filter but the ones saved in the workbook. Its answer is then Tableau's
numbers, with nothing typed or downloaded.

It reads SQL as tokens (sqlcheck), and only the plain shape Tableau sends
for a plain sheet: one SELECT, with no query inside it. Anything else is
left to a download from Tableau. Text from the job history is data: it is
compared, never followed.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from . import parity
from .errors import StopError
from .sqlcheck import Refused, check, tokens

# The connector's own jobs carry this label: they are ours, not Tableau's.
OURS = "goog-mcp-server"
MOST_JOBS = 500
AGGREGATES = frozenset("""SUM AVG COUNT COUNTIF MIN MAX ANY_VALUE STDDEV STDDEV_SAMP STDDEV_POP VARIANCE VAR_SAMP
    VAR_POP CORR COVAR_SAMP COVAR_POP APPROX_COUNT_DISTINCT APPROX_QUANTILES ARRAY_AGG STRING_AGG LOGICAL_AND
    LOGICAL_OR BIT_AND BIT_OR BIT_XOR""".split())
CLAUSES = ("FROM", "WHERE", "GROUP", "HAVING", "ORDER")
_NAME = re.compile(r"[A-Za-z0-9_.:\-]+")
_PLACE = re.compile(r"[a-z0-9\-]+")


def _since(text: str) -> str:
    """A time a person gave, as BigQuery reads it: it must say its zone."""
    try:
        at = datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except ValueError:
        raise StopError("TEK-S013", f"the time {str(text)[:40]!r}") from None
    if at.tzinfo is None:
        raise StopError("TEK-S013", "a time without its time zone")
    return at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S+00:00")


def plan(checks: dict, since: str, location: str) -> dict:
    """The one query that lists Tableau's finished queries on the workbook's
    tables since a time, and where to run it."""
    place = str(location).strip().lower()
    if not _PLACE.fullmatch(place):
        raise StopError("TEK-S013", f"the location {str(location)[:40]!r}")
    tables = sorted({t for w in checks["worksheets"] if w["status"] == "passed" for t in w["tables"]
                     if _NAME.fullmatch(t)})
    if not tables:
        raise StopError("TEK-S013", "no worksheet passed its checks, so there is no table to look for")
    at = _since(since)
    sql = ("SELECT job_id, FORMAT_TIMESTAMP('%Y-%m-%dT%H:%M:%SZ', creation_time) AS created, query\n"
           f"FROM `region-{place}`.INFORMATION_SCHEMA.JOBS_BY_USER\n"
           f"WHERE creation_time >= TIMESTAMP '{at}'\n"
           "  AND job_type = 'QUERY' AND state = 'DONE' AND error_result IS NULL AND statement_type = 'SELECT'\n"
           f"  AND NOT EXISTS (SELECT 1 FROM UNNEST(labels) AS l WHERE STARTS_WITH(l.key, '{OURS}') "
           f"OR STARTS_WITH(l.value, '{OURS}'))\n"
           "  AND EXISTS (SELECT 1 FROM UNNEST(referenced_tables) AS t\n"
           "              WHERE CONCAT(t.project_id, '.', t.dataset_id, '.', t.table_id) IN ("
           + ", ".join(f"'{t}'" for t in tables) + "))\n"
           f"ORDER BY creation_time DESC\nLIMIT {MOST_JOBS}\n")
    return {"sql": sql, "since": at, "location": place, "tables": tables,
            "billing_projects": sorted({w["billing_project"] for w in checks["worksheets"]
                                        if w["status"] == "passed" and w.get("billing_project")})}


# --------------------------------------------------------------------------
# The shape of a query of Tableau's
# --------------------------------------------------------------------------

def _norm(name: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", str(name).lower())


def _split(toks: list, at: str = ",") -> list:
    """Tokens in parts, at each sign that is in no bracket."""
    out, depth = [[]], 0
    for t in toks:
        if t.kind == "punct" and t.text in "([":
            depth += 1
        elif t.kind == "punct" and t.text in ")]":
            depth -= 1
        if depth == 0 and t.kind == "punct" and t.text == at:
            out.append([])
        else:
            out[-1].append(t)
    return [p for p in out if p]


def _is(t, word: str) -> bool:
    return t.kind == "word" and t.text.upper() == word


def _columns_in(toks: list) -> set:
    """The columns a condition names: Tableau quotes every name, and a
    name before a dot is its table's."""
    return {t.text.lower() for k, t in enumerate(toks) if t.kind == "quoted"
            and not (k + 1 < len(toks) and toks[k + 1].text == ".")}


def shape(sql: str, allowed: set) -> dict:
    """What a query answers: its tables, its columns (grouped or summed),
    and the columns it filters by. {"refused": why} for one this cannot
    read, or that is not one SELECT on the workbook's own tables."""
    try:
        tables = check(sql, allowed)
        toks = [t for t in tokens(sql) if not (t.kind == "punct" and t.text == ";")]
    except Refused as e:
        return {"refused": "not a single SELECT on the workbook's own tables"
                + (f" ({e.detail[:60]})" if e.detail else "")}
    if not _is(toks[0], "SELECT") or sum(_is(t, "SELECT") for t in toks) != 1:
        return {"refused": "a query with a query inside it"}
    if any(_is(t, w) for t in toks for w in ("LIMIT", "QUALIFY", "WINDOW", "UNION", "INTERSECT", "EXCEPT", "DISTINCT", "OVER")):
        return {"refused": "a kind of query this does not read"}
    # The clauses, where each begins outside any bracket.
    starts, depth = {}, 0
    for k, t in enumerate(toks):
        depth += (t.kind == "punct" and t.text in "([") - (t.kind == "punct" and t.text in ")]")
        if depth == 0 and t.kind == "word" and t.text.upper() in CLAUSES and t.text.upper() not in starts:
            starts[t.text.upper()] = k
    if "FROM" not in starts:
        return {"refused": "a query of no table"}
    order = sorted(starts.items(), key=lambda kv: kv[1])
    part = {w: toks[k + 1:(order[i + 1][1] if i + 1 < len(order) else len(toks))] for i, (w, k) in enumerate(order)}
    items = []
    for it in _split(toks[1:starts["FROM"]]):
        named = len(it) >= 3 and _is(it[-2], "AS")
        expr = it[:-2] if named else it
        if not named and not all(t.kind == "quoted" or t.text == "." for t in it):
            return {"refused": "a column with no name"}
        items.append({"alias": it[-1].text, "expr": [t.text for t in expr],
                      # Tableau groups a sheet with no dimension by a number it makes up.
                      "constant": len(expr) == 1 and expr[0].kind in ("number", "string"),
                      "summed": any(t.kind == "word" and t.text.upper() in AGGREGATES and k + 1 < len(expr)
                                    and expr[k + 1].text == "(" for k, t in enumerate(expr))})
    grouped = set()
    for g in _split(part.get("GROUP", [])[1:]):                 # after BY
        texts = [t.text for t in g]
        if len(g) == 1 and g[0].kind == "number" and g[0].text.isdigit() and 1 <= int(g[0].text) <= len(items):
            grouped.add(int(g[0].text) - 1)
            continue
        hit = [i for i, it in enumerate(items) if texts in (it["expr"], [it["alias"]])]
        if len(hit) != 1:
            return {"refused": "a grouping that is not one of its columns"}
        grouped.add(hit[0])
    if any(it["summed"] for i, it in enumerate(items) if i in grouped):
        return {"refused": "a grouping by a sum"}
    for i, it in enumerate(items):
        it["grouped"] = i in grouped
    return {"tables": tables, "items": items, "groups": "GROUP" in starts,
            "filters": sorted(_columns_in(part.get("WHERE", []) + part.get("HAVING", []))),
            "text": " ".join(repr(t.text) if t.kind == "string" else t.text for t in toks)}


# --------------------------------------------------------------------------
# A worksheet, as a query of Tableau's would answer it
# --------------------------------------------------------------------------

def _field(field: str):
    """("sum", "sales") of "sum:sales:qk"; None for what is no plain field."""
    parts = str(field).split(":")
    return (parts[0], ":".join(parts[1:-1])) if len(parts) >= 3 else None


def wanted(w: dict) -> dict:
    """A worksheet's columns as Tableau names them in its SQL, and the
    columns its saved filters restrict. {"refused": why} for a sheet whose
    query of Tableau's could not be told from another."""
    cols = []
    for c in w["columns"]:
        f = _field(c.get("field"))
        if f is None:
            return {"refused": f"a column that is no plain field ({c['label']})"}
        # A field as it is keeps its name; another is "sum_sales_ok": what is done, the name, its kind.
        cols.append({"alias": c["alias"], "dim": c["role"] == "dimension",
                     "key": _norm(f[1]) if f[0] == "none" else _norm(f[0] + f[1]), "plain": f[0] == "none"})
    defaults = {c["blank"]: c for c in w.get("controls") or []}
    filters = set()
    for f in w.get("filters") or []:
        name = _field(f.get("field"))
        if name is None:
            return {"refused": "a filter that is no plain field"}
        card = defaults.get(f.get("blank")) if f.get("control") else None
        if f.get("kind") == "all" or (card and card.get("kind") == "list" and not card.get("default")):
            continue                    # keeps every row: Tableau sends no condition
        filters.add(name[1].lower())
    return {"columns": cols, "filters": sorted(filters), "rows_only": bool(w.get("rows_only"))}


def _keys(job: dict) -> dict:
    """A job's columns by the names a field may have there: as written, and
    without the kind Tableau ends a name with ("sum_sales_ok")."""
    out: dict = {}
    for it in job["items"]:
        n = _norm(it["alias"])
        for plain, key in ((True, n), (False, re.sub(r"(ok|qk|nk|qi)$", "", n))):
            out.setdefault((plain, key), []).append(it)
    return out


def fit(want: dict, job: dict, tables: list) -> tuple:
    """(our alias -> Tableau's column, None) where the job answers the
    sheet, else (None, why not; filters: True when only its filters differ)."""
    if not set(job["tables"]) <= set(tables):
        return None, {"why": "another table"}
    keys, named = _keys(job), {}
    for c in want["columns"]:
        hits = keys.get((c["plain"], c["key"]), [])
        if len(hits) != 1:
            return None, {"why": "other columns"}
        named[c["alias"]] = hits[0]
    if want["rows_only"]:
        if job["groups"] or any(it["summed"] for it in job["items"]):
            return None, {"why": "it groups its rows"}
    else:
        dims = {named[c["alias"]]["alias"] for c in want["columns"] if c["dim"]}
        kept = {it["alias"] for it in job["items"] if not it["summed"] and not it["constant"]}
        if kept != dims or (dims and not job["groups"]) or any(not it["grouped"] for it in job["items"] if not it["summed"] and job["groups"]) \
                or any(not named[c["alias"]]["summed"] for c in want["columns"] if not c["dim"]):
            return None, {"why": "another grouping"}
    if job["filters"] != want["filters"]:
        more = sorted(set(job["filters"]) - set(want["filters"]))
        less = sorted(set(want["filters"]) - set(job["filters"]))
        return None, {"filters": True, "why": "; ".join(filter(None, [
            more and "a filter the workbook does not save (" + ", ".join(more) + "): a click adds one",
            less and "without the workbook's saved filter (" + ", ".join(less) + ")"]))}
    return {alias: it["alias"] for alias, it in named.items()}, None


def match(queries: dict, checks: dict, allowed: set, jobs_answer: dict) -> dict:
    """Each migrated worksheet with the job that answers it, if exactly one
    query of Tableau's does. jobs_answer: the connector's answer to plan()'s
    query. One job may answer several sheets."""
    try:
        header, rows = parity.read_answer(jobs_answer)
        at = [header.index(n) for n in ("job_id", "created", "query")]
    except (parity.NotReadable, ValueError) as e:
        raise StopError("TEK-S010", f"the job history: {e}") from None
    jobs = [dict(zip(("job_id", "created", "sql"), (str(r[i]) if r[i] is not None else "" for i in at), strict=True)) for r in rows]
    for j in jobs:
        j["shape"] = shape(j["sql"], allowed)
    passed = {w["name"]: w for w in checks["worksheets"] if w["status"] == "passed"}
    matched, not_matched, used, near = {}, {}, {}, {}
    for w in queries["worksheets"]:
        if w["name"] not in passed:
            continue
        want = wanted(w)
        if "refused" in want:
            not_matched[w["name"]] = want["refused"] + ": give a download from Tableau for this sheet"
            continue
        fits, filtered = [], []
        for j in jobs:
            if "refused" in j["shape"]:
                continue
            named, why = fit(want, j["shape"], passed[w["name"]]["tables"])
            if named is not None:
                fits.append((j, named))
            elif why.get("filters"):
                filtered.append(j)
                near.setdefault(j["job_id"], why["why"])
        if len({j["shape"]["text"] for j, _ in fits}) > 1:
            not_matched[w["name"]] = (f"{len(fits)} queries of Tableau's fit, and they are not the same query "
                                      f"({', '.join(sorted(j['job_id'] for j, _ in fits)[:4])}): refresh the sheet once more, alone")
        elif fits:
            j, named = max(fits, key=lambda f: f[0]["created"])         # the same query: its last run
            matched[w["name"]] = {"job_id": j["job_id"], "created": j["created"], "sql": j["sql"], "columns": named}
            used.setdefault(j["job_id"], []).append(w["name"])
        elif filtered:
            not_matched[w["name"]] = "the only queries of Tableau's with its columns have other filters: " \
                                     + near[filtered[0]["job_id"]]
        else:
            not_matched[w["name"]] = "no query of Tableau's for it: Tableau may have shown it from its cache"
    for name, m in matched.items():
        m["shared_with"] = [n for n in used[m["job_id"]] if n != name]
    return {"matched": matched, "not_matched": not_matched,
            "jobs": [{"job_id": j["job_id"], "created": j["created"], "worksheets": used.get(j["job_id"], []),
                      "refused": j["shape"].get("refused") or (None if j["job_id"] in used else near.get(j["job_id"]))}
                     for j in jobs]}


def record(found: dict, results: dict, limits: dict, given: dict | None = None) -> tuple:
    """tableau.json, from the answers read for the matched jobs. results:
    job id -> {"answer": the connector's answer, "answer_is": "original" or
    "rerun", "read_at": when, "dry_run_bytes": for a rerun}. What the person
    gave for a sheet (a download, or that it is empty) is kept. Returns
    (tableau.json, worksheet -> why it has no answer)."""
    out, without = dict(given or {}), {}
    for name, m in sorted(found["matched"].items()):
        if name in out and "job_id" not in out[name]:
            continue
        r = results.get(m["job_id"])
        if not isinstance(r, dict) or not isinstance(r.get("answer"), dict):
            without[name] = "its job's answer was not read (BigQuery keeps one about a day)"
            continue
        if r.get("answer_is") not in ("original", "rerun"):
            without[name] = "an answer that does not say whether it is the original or a rerun"
            continue
        if r["answer_is"] == "rerun":
            scanned = r.get("dry_run_bytes")
            if not isinstance(scanned, int) or isinstance(scanned, bool) or scanned > limits["max_bytes"]:
                without[name] = "a rerun without a dry run within the limit"
                continue
        out[name] = {"answer": r["answer"], "taken_at": m["created"], "filters": "the workbook's saved filter values",
                     "job_id": m["job_id"], "answer_is": r["answer_is"], "read_at": r.get("read_at"), "columns": m["columns"]}
    return out, without
