"""Stage 7: verify each migrated dashboard (DESIGN.md section 10).

Three checks, each done by code on what Claude read and copied in unchanged:

    stored      the documents in the Claude dashboard are the ones stage 6
                built: a changed query fails, a page edited by hand is noted
    loads       the dashboard's own page check, where someone had it open;
                and each stored query, run once more now
    parity      where the person gave Tableau's numbers for a worksheet, the
                query's answer compared with them (parity.py)

Then one status for the dashboard and for each of its sections:

    verified     every migrated worksheet matched Tableau's numbers
    unverified   it loads, but Tableau's numbers were not given for all
    partial      it loads, but one or more worksheets are placeholders
    failed       a stored, page or parity check failed
    incomplete   a call did not finish: run again to pick it up
"""

from __future__ import annotations

import hashlib
import json

from . import TOOL_VERSION, parity
from .errors import StopError

VERIFY_SCHEMA_VERSION = 1
MATCHED = (parity.VERIFIED, parity.AS_DISPLAYED)
EXCEPT_EMPTY = "verified_except_empty"
SHOWN = {
    "unverified": "These numbers have not yet been checked against Tableau's.",
    EXCEPT_EMPTY: "These numbers match Tableau's, except on the sheets that are empty in Tableau.",
    "partial": "Some of the workbook's charts could not be migrated. They show why below.",
    "failed": "A check of these numbers failed. See the migration report before relying on them.",
    "incomplete": "The checks of these numbers did not finish.",
}


def except_empty(empty: list) -> str:
    """ "Verified, except 2 sheets that are empty in Tableau: A, B" """
    n = len(empty)
    return (f"Verified, except {n} sheet{'s' if n != 1 else ''} that {'are' if n != 1 else 'is'} "
            f"empty in Tableau: {', '.join(empty)}")


def shown(status: str, matched: int = 0, migrated: int = 0, empty: tuple = ()) -> str | None:
    """The line under the dashboard's title: none when verified. Where some
    sheets were compared and match, it says how many; where the rest are
    empty in Tableau, which."""
    if status == EXCEPT_EMPTY and empty:
        return except_empty(list(empty)) + "."
    if status == "unverified" and matched:
        return f"{matched} of {migrated} sheets match Tableau. The others have not been compared with it."
    return SHOWN.get(status)


def _source(field: str) -> str | None:
    """The column of the data a field is, as it is: "none:body_mass_g:qk" is body_mass_g."""
    parts = field.split(":")
    return ":".join(parts[1:-1]) if len(parts) >= 3 and parts[0] == "none" else None


def _hash(data) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def plan(build_plan: dict, checks: dict) -> dict:
    """What Claude reads and runs for the checks: the documents to read and,
    for each migrated worksheet, its query at the page's starting values."""
    run = {w["name"]: w["run_sql"] for w in checks["worksheets"]}
    bills = build_plan.get("billing") or {}
    queries = [{"worksheet": n, "dataset": ds, "run_sql": run[n], "billing_project": bills.get(n)}
               for n, ds in sorted(build_plan["datasets"].items())]
    collections = sorted({p.split("/")[0] for p in build_plan["hashes"]})
    return {"schema_version": VERIFY_SCHEMA_VERSION, "tool_version": TOOL_VERSION,
            "title": build_plan["title"], "read": collections, "run": queries}


def stored_documents(lists: dict) -> dict:
    """lists: collection -> the lines of db_list's file for it.
    Returns path -> data."""
    out = {}
    for collection, lines in lists.items():
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                doc = json.loads(line)
            except json.JSONDecodeError:
                raise StopError("TEK-S010", f"the {collection} documents: a line that is not JSON") from None
            if not isinstance(doc, dict) or not isinstance(doc.get("id"), str):
                raise StopError("TEK-S010", f"the {collection} documents: a line with no id")
            out[f"{collection}/{doc['id']}"] = doc.get("data")
    return out


def check_stored(build_plan: dict, stored: dict) -> dict:
    """Each built document as stored: same, missing, or changed since."""
    out = {}
    for path, want in sorted(build_plan["hashes"].items()):
        if path not in stored:
            out[path] = "missing"
        elif _hash(stored[path]) != want:
            out[path] = "changed"
        else:
            out[path] = "same"
    return out


def page_check(check_doc, runs_doc) -> dict:
    """The page's own report, as the dashboard wrote it for this person."""
    if not isinstance(check_doc, dict) and not isinstance(runs_doc, dict):
        return {"status": "not_done",
                "detail": "Nobody had the dashboard open since it was built, so its page did not check itself."}
    st = (check_doc or {}).get("status") if isinstance(check_doc, dict) else None
    problems = []
    if isinstance(check_doc, dict):
        problems += [str(p.get("message") or p)[:200] if isinstance(p, dict) else str(p)[:200]
                     for p in check_doc.get("page") or []]
    if isinstance(runs_doc, dict) and runs_doc:
        problems.append("the page reported a query or a number that did not match: "
                        + json.dumps(runs_doc, sort_keys=True)[:300])
    if st == "failed" or problems:
        return {"status": "failed", "detail": "; ".join(problems) or "the page check failed"}
    if st == "passed":
        return {"status": "passed", "at": check_doc.get("at")}
    return {"status": "not_done", "detail": f"the page check was {st or 'not finished'}"}


def judge(build_plan: dict, queries: dict, stored: dict,
          page: dict, answers: dict, tableau: dict) -> dict:
    """answers: worksheet -> the connector's answer to its query, run now.
    tableau: worksheet -> Tableau's numbers ({"kind": "export", "text"} or
    {"kind": "answer", "answer"}, with "taken_at" and "filters")."""
    # One row per row of the data: Tableau may name a column as the data does,
    # and answer two such sheets with one query (parity.line_up).
    cols = {w["name"]: [{"name": c["alias"], "label": c["label"], "role": c["role"], "type": c["type"],
                         "source": _source(c.get("field") or "") if w.get("rows_only") else None}
                        for c in w["columns"]]
            for w in queries["worksheets"]}
    summed = {w["name"]: w["totals"] for w in queries["worksheets"] if w.get("totals")}
    hidden = {w["name"]: tuple(c["alias"] for c in w.get("sorters") or []) for w in queries["worksheets"]}
    for n, given in (build_plan.get("renamed") or {}).items():
        for c in cols.get(n, []):
            c["renamed"] = given.get(c["name"]) or {}
    docs = check_stored(build_plan, stored)
    worksheets = {}
    for n, outcome in sorted(build_plan["outcomes"].items()):
        w = {"outcome": outcome}
        if outcome == "migrated":
            ds = build_plan["datasets"][n]
            w["stored"] = docs.get(f"datasets/{ds}", "missing")
            ans = answers.get(n)
            err = None if isinstance(ans, dict) and not ans.get("error") else \
                (ans.get("error") if isinstance(ans, dict) else "no answer was recorded")
            if err is None and ans.get("jobComplete") is not True:
                err = "did not finish"
            w["runs"] = "yes" if err is None else "no"
            if err:
                w["run_error"] = str(err)[:300]
            if n in tableau:
                w["parity"] = parity.check(cols[n], ans or {}, tableau[n], summed.get(n), hidden.get(n, ())) if err is None else \
                    {"outcome": parity.NOT_READABLE, "detail": "the query did not run", "mismatches": []}
            else:
                w["parity"] = {"outcome": "none"}
        worksheets[n] = w

    def status_of(names: list) -> str:
        ws = [worksheets[n] for n in names if n in worksheets]
        mig = [w for w in ws if w["outcome"] == "migrated"]
        if any(w.get("stored") in ("changed", "missing") for w in mig) \
                or any(w["parity"]["outcome"] == parity.FAILED for w in mig) \
                or page["status"] == "failed":
            return "failed"
        if any(w["runs"] == "no" for w in mig):
            return "incomplete"
        if any(w["outcome"] == "placeholder" for w in ws):
            return "partial"
        if mig and all(w["parity"]["outcome"] in MATCHED for w in mig):
            return "verified"
        # A sheet empty in Tableau has nothing to compare: the others can all
        # match, and the status says so, never plainly "verified".
        full = [w for w in mig if w["parity"]["outcome"] != parity.EMPTY_IN_TABLEAU]
        if full and len(full) < len(mig) and all(w["parity"]["outcome"] in MATCHED for w in full):
            return EXCEPT_EMPTY
        return "unverified"

    page_edited = [p for p, s in docs.items() if p.startswith("files/") and s != "same"]
    sections = [{"name": s["name"], "status": status_of(s["worksheets"])}
                for s in build_plan["sections"]]
    every = sorted({n for s in build_plan["sections"] for n in s["worksheets"]})
    status = status_of(every)
    if status in ("verified", EXCEPT_EMPTY, "unverified", "partial") and docs.get("dash/params") not in (None, "same") \
            and "dash/params" in build_plan["hashes"]:
        status = "failed"          # the filters' starting values changed
    migrated = [worksheets[n] for n in every if n in worksheets and worksheets[n]["outcome"] == "migrated"]
    matched = sum(w["parity"]["outcome"] in MATCHED for w in migrated)
    empty = [n for n in every if n in worksheets and worksheets[n].get("parity", {}).get("outcome") == parity.EMPTY_IN_TABLEAU]
    return {"schema_version": VERIFY_SCHEMA_VERSION, "tool_version": TOOL_VERSION,
            "title": build_plan["title"], "status": status, "shown": shown(status, matched, len(migrated), empty),
            "matched": matched, "migrated": len(migrated), "empty_in_tableau": empty,
            "sections": sections, "page_check": page, "documents": docs,
            "page_edited_by_hand": page_edited, "worksheets": worksheets}
