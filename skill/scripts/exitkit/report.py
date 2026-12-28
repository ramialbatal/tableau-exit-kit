"""Stage 8: the migration report (DESIGN.md sections 6 and 10).

One Markdown file, written by code from the files of the earlier stages, so
the same run always gives the same report. It says, in plain words: the
dashboard's status, what migrated, what did not and why, what each filter
lets a viewer ask for, whose access each query runs with, and what was
checked.
"""

from __future__ import annotations

import re

from . import TOOL_VERSION, parity
from . import verify as verify_mod
from .errors import CATALOGUE
from .build import billing_words, left_out
from .checks import DEFAULT_LIMITS, billed_bytes, cost_usd, cost_words, size_words

STATUS_WORDS = {
    "verified": "Verified: every migrated chart matched Tableau's numbers.",
    verify_mod.EXCEPT_EMPTY: "Verified, except the sheets that are empty in Tableau.",
    "unverified": "Unverified: the dashboard is built and its queries run, but its numbers "
                  "have not been compared with Tableau's.",
    "partial": "Partial: the dashboard is built, but some charts are placeholders.",
    "failed": "Failed: a check failed. The details are below.",
    "incomplete": "Incomplete: a check did not finish. Running the checks again picks it up.",
}
PARITY_WORDS = {
    parity.VERIFIED: "Matched",
    parity.AS_DISPLAYED: "Matched as displayed",
    parity.FAILED: "Different",
    parity.NOTHING: "Both empty",
    parity.NOT_READABLE: "Could not compare",
    parity.EMPTY_IN_TABLEAU: "Empty in Tableau",
    "none": "Not given",
}
OUTCOME_WORDS = {"migrated": "Migrated", "placeholder": "Not migrated", "skipped": "Not shown"}


def _cell(text) -> str:
    """Text for a Markdown table cell."""
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ").strip()


def _n(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def _span(text) -> str:
    """Inline code that may itself hold backticks. A line break shows as ⏎,
    so a // comment does not seem to swallow the rest of the formula."""
    if not text:
        return ""
    return "`` " + _cell(" ⏎ ".join(ln.strip() for ln in str(text).strip().splitlines())) + " ``"


def _sql_of(field: dict) -> str | None:
    """A field's SQL, with each named step written out as what it computes."""
    sql = field.get("sql")
    if sql is None:
        return None
    local = {fx["id"]: fx for fx in field.get("fixed") or []}

    def what(fx: dict) -> str:
        if fx.get("kind") == "top":
            return f"(in the {'top' if fx['highest_first'] else 'bottom'} {fx['n']} of {fx['key']} by {fx['by']})"
        if fx.get("kind") == "condition":
            return f"(the values of {fx['key']} where {fx['condition']})"
        lod = fx.get("lod")
        if lod == "total":
            return f"({fx['template'].format(expand(fx['arg']))}, one value per level of detail)"
        dims, fx = ", ".join(fx["dimensions"]), fx | {"expression": expand(fx["expression"])}
        if lod == "include":
            return f"({fx['expression']} per the view's dimensions" + (f" and {dims})" if dims else ")")
        if lod == "exclude":
            return f"({fx['expression']} per the view's dimensions" + (f" without {dims})" if dims else ")")
        return f"({fx['expression']} per {dims or 'the whole table'})"

    def expand(text: str) -> str:
        return re.sub(r"`(__fixed_\d+)`", lambda m: what(local[m.group(1)]) if m.group(1) in local
                      else m.group(0), text)

    return expand(sql)


def _code(code: str) -> str:
    c = CATALOGUE.get(code)
    return f"{code}: {c.message}" if c else code


def _reason_of(name: str, queries: dict, checks: dict, metrics: dict, inv: dict) -> dict | None:
    for doc in (checks, queries):
        for w in doc.get("worksheets", []):
            if w["name"] == name and w.get("reason"):
                return w["reason"]
    for w in metrics.get("worksheets", []):
        if w["name"] == name and w.get("reasons"):
            r = w["reasons"][0]
            code = r.get("code") if isinstance(r, dict) else str(r)
            c = CATALOGUE.get(code)
            return {"code": code, "message": c.message if c else "", "action": c.action if c else "",
                    "detail": r.get("detail", "") if isinstance(r, dict) else ""}
    for w in inv["worksheets"]:
        if w["name"] == name and w.get("blocking"):
            code = w["blocking"][0]
            return {"code": code, "message": CATALOGUE[code].message,
                    "action": CATALOGUE[code].action, "detail": ""}
    return None


def _rule_words(f: dict) -> str:
    rule = f["rule"]
    if rule.get("type") == "array":
        vals = f.get("names") or rule["items"]["enum"]
        if rule.get("description"):
            return f"Every value, or all but any of these {len(vals)}: " + ", ".join(vals) + "."
        return f"Any of these {len(vals)} values, or all of them: " + ", ".join(vals) + "."
    if "enum" in rule:
        vals = f.get("names") or [v for v in rule["enum"] if v != ""]
        extra = ", or all of them" if "" in rule["enum"] else ""
        return "One of: " + ", ".join(str(v) for v in vals) + extra + "."
    if rule.get("type") == "number":
        lo, hi = rule.get("minimum"), rule.get("maximum")
        if lo is not None and hi is not None:
            return f"Any number from {lo} to {hi}."
        if lo is not None:
            return f"Any number from {lo}."
        if hi is not None:
            return f"Any number up to {hi}."
        return "Any number."
    if rule.get("type") == "boolean":
        return "True or false."
    if "pattern" in rule:
        return (rule.get("description") or "Text of a fixed form") + "."
    return "See the rule in the dashboard's sources."


def _migrated(inv, metrics, queries, checks, outcomes, vws) -> list:
    """What migrated: the count, then each worksheet with its result."""
    out = []
    counts = {k: list(outcomes.values()).count(k) for k in OUTCOME_WORDS}
    out += ["## What migrated", "",
            f"{counts['migrated']} of {_n(len(outcomes), 'worksheet')} migrated. "
            f"Placeholders that say why: {counts['placeholder']}. "
            f"Hidden and on no dashboard, so not shown: {counts['skipped']}.", ""]
    out += ["| Worksheet | Result | Compared with Tableau | Why not, or notes |", "|---|---|---|---|"]
    for name in sorted(outcomes):
        o = outcomes[name]
        par = (vws.get(name) or {}).get("parity", {}).get("outcome", "none") if o == "migrated" else ""
        why = ""
        if o != "migrated":
            r = _reason_of(name, queries, checks, metrics, inv)
            why = f"{r['code']}: {r['message']}" if r else ""
        else:
            w = vws.get(name) or {}
            if w.get("runs") == "no":
                why = "Did not run in the check: " + w.get("run_error", "")
            missing = next((c.get("map_unmatched") for c in checks["worksheets"] if c["name"] == name), None)
            if missing:
                why = (why + " " if why else "") + "Not on the map: " + ", ".join(missing[:10]) \
                    + (", …" if len(missing) > 10 else "") + "."
            summed = next((q.get("totals_left_out") for q in queries["worksheets"] if q["name"] == name), None)
            if summed:
                why = (why + " " if why else "") + f"Totals left out (TEK-N011): {summed}."
            gone = left_out(inv, name)
            if gone:
                why = (why + " " if why else "") + "Not drawn (TEK-N016): " + ", ".join(gone) + "."
        out.append(f"| {_cell(name)} | {OUTCOME_WORDS[o]} | {PARITY_WORDS.get(par, '') if par else ''} | {_cell(why)} |")
    out += [""]
    return out


def _differences(vws) -> list:
    """Where the numbers differ from Tableau's, and what each match covers."""
    out = []
    diffs = {n: w["parity"] for n, w in vws.items()
             if w.get("parity", {}).get("outcome") in (parity.FAILED, parity.NOT_READABLE)}
    if diffs:
        out += ["## Differences from Tableau", ""]
        for n, p in sorted(diffs.items()):
            out += [f"### {n}", ""]
            if p["outcome"] == parity.NOT_READABLE:
                out += [f"Could not compare: {p.get('detail')}.", ""]
                continue
            out += [f"{p['mismatch_count']} differences, at the filter values "
                    f"{p.get('filters') or 'the export was taken with'}, Tableau's numbers taken "
                    f"{p.get('taken_at') or 'at a time not given'}.", "",
                    "| Row | Column | Migrated | Tableau |", "|---|---|---|---|"]
            for m in p["mismatches"]:
                row = ", ".join("Null" if k is None else str(k) for k in m["row"]) or "(the one row)"
                out.append(f"| {_cell(row)} | {_cell(m['column'] or '(row)')} | {_cell(m['ours'])} | {_cell(m['tableau'])} |")
            out += [""]
    matched = {n: w["parity"] for n, w in vws.items()
               if w.get("parity", {}).get("outcome") in (parity.VERIFIED, parity.AS_DISPLAYED)}
    if matched:
        out += ["A match covers the filter values Tableau's numbers were taken with, and no others:", ""]
        out += [f"- {n}: {p.get('filters') or 'the saved filter values'}, taken "
                f"{p.get('taken_at') or 'at a time not given'}{_answer_words(p)}." for n, p in sorted(matched.items())]
        out += [""]
    empty = {n: w["parity"] for n, w in vws.items() if w.get("parity", {}).get("outcome") == parity.EMPTY_IN_TABLEAU}
    if empty:
        out += ["Empty in Tableau, as the person who checked said, so there was nothing to compare. "
                "This is neither a match nor a difference:", ""]
        out += [f"- {n}: seen {p.get('seen_at') or 'at a time not given'}"
                + (f"; the migrated chart has {p['rows']} rows" if p.get("rows") else "")
                + (f". {_cell(p['note'])}" if p.get("note") else "") + ("" if str(p.get("note") or "").endswith(".") else ".")
                for n, p in sorted(empty.items())]
        out += [""]
    return out


def _answer_words(p: dict) -> str:
    """Where an answer of Tableau's came from, when BigQuery's job history gave it."""
    if not p.get("answer_is"):
        return ""
    how = {"original": "the answer BigQuery gave Tableau", "rerun": "Tableau's query, run again"}.get(p["answer_is"], "Tableau's query")
    return f", from BigQuery's job history ({how}" + (f", read {p['read_at']}" if p.get("read_at") else "") + ")"


def _not_migrated(inv, metrics, queries, checks, outcomes) -> list:
    """The placeholders, by reason, with what to do."""
    out = []
    reasons: dict = {}
    for name, o in outcomes.items():
        if o == "placeholder":
            r = _reason_of(name, queries, checks, metrics, inv)
            if r:
                reasons.setdefault(r["code"], {"r": r, "names": []})["names"].append(name)
    if reasons:
        out += ["## Not migrated, and what to do", ""]
        for code in sorted(reasons):
            r = reasons[code]["r"]
            out += [f"**{code}: {r['message']}** {r.get('action') or ''}", "",
                    "Worksheets: " + ", ".join(sorted(reasons[code]["names"])) + ".", ""]
    return out


def _filters(build_plan) -> list:
    """What a viewer can ask for, and what stays as saved."""
    out = []
    out += ["## Filters", ""]
    if build_plan.get("filters"):
        out += ["Anyone who can open the dashboard can ask for any value its filter allows, "
                "even without the page's controls:", ""]
        out += [f"- **{_cell(f['caption'])}**: {_rule_words(f)}" for f in build_plan["filters"]]
        out += [""]
    else:
        out += ["The dashboard has no filters a viewer can change.", ""]
    kept = build_plan.get("kept_at_saved_value") or {}
    if kept:
        out += ["These stay at the value saved in the workbook:", ""]
        out += [f"- {_cell(b)}: {_cell(why)}" for b, why in sorted(kept.items())]
        out += [""]
    out += ["Tableau's other filters are written into each query at the values saved in the workbook.", ""]
    return out


def _access(checks) -> list:
    """Whose access each query runs with."""
    out = []
    tables = sorted({t for w in checks["worksheets"] for t in w.get("tables") or []})
    out += ["## Who sees the data", "",
            "Each chart runs its query on BigQuery live, with the access of the person viewing it. "
            "Someone without access to these tables sees no numbers:", ""]
    out += [f"- `{t}`" for t in tables] + [""]
    out += ["If the dashboard's owner shares their BigQuery connector, every viewer sees what the "
            "owner can see, and BigQuery's rules about each viewer stop applying. The skill never "
            "shares a connector.", "",
            "People outside the owner's organization get no live data.", ""]
    return out


def _billing(checks, outcomes) -> list:
    """Where each query bills, and what a run scans and costs."""
    out = []
    cost = checks.get("cost_per_open") or {}
    limits = checks.get("limits") or DEFAULT_LIMITS
    billed = [w for w in checks["worksheets"] if w.get("billing_project") and w["name"] in outcomes]
    if billed:
        out += ["## Billing", "",
                "Each query runs and bills in its own BigQuery project. A viewer needs permission "
                "to run queries in that project.", ""]
        if cost.get("projects"):
            out += [billing_words(cost), ""]
        out += ["| Worksheet | Billing project | Scanned per run | Billed per run | Estimated cost per run |",
                "|---|---|---|---|---|"]
        for w in sorted(billed, key=lambda w: w["name"]):
            least = billed_bytes(w.get("bytes"), w.get("tables"))
            out.append(f"| {_cell(w['name'])} | `{_cell(w['billing_project'])}` | "
                       f"{size_words(w.get('bytes')) if w.get('bytes') is not None else 'not measured'} | "
                       f"{size_words(least) if least is not None else ''} | "
                       f"{cost_words(cost_usd(least, limits)) if least is not None else ''} |")
        out += ["", "Scans are BigQuery's dry-run estimates at the saved filter values; other "
                "filter values scan more or less. On demand, BigQuery bills at least 10 MB for each "
                "table a query reads and at least 10 MB for a query: \"Billed\" is the scan or that "
                "minimum, whichever is more. Costs use the on-demand list price of "
                f"${limits.get('price_per_tib_usd', DEFAULT_LIMITS['price_per_tib_usd']):g} per TiB; "
                "a region or a capacity contract can price them differently. Reading the filter "
                "cards' values and map places, once at build time, bills to the same project as the "
                "worksheet that reads them.", ""]
        sources = [b for b in checks.get("billing") or [] if b.get("worksheets")]
        if sources:
            words = {"chosen": "chosen at the run", "data": "the project that holds its data",
                     "workbook": "the billing project the workbook names"}
            out += ["By data source:", ""]
            out += [f"- {_cell(b['caption'])}: `{_cell(b['billing_project'])}`, "
                    f"{words.get(b['from'], 'not set')}." for b in sources]
            out += [""]
    return out


def _checks(checks, verify, vws) -> list:
    """What was checked, and what no check proves."""
    out = []
    out += ["## The checks", ""]
    v = verify or {}
    if verify:
        docs = v.get("documents") or {}
        bad = [p for p, s in docs.items() if s != "same" and not p.startswith("files/")]
        out.append("- Stored as built: " + ("yes, every query and setting." if not bad else
                   "no. Changed or missing since the build: " + ", ".join(sorted(bad)) + "."))
        if v.get("page_edited_by_hand"):
            out.append("- The page was edited after the build: " + ", ".join(v["page_edited_by_hand"])
                       + ". Its queries were still checked.")
        pc = v.get("page_check") or {}
        out.append({"passed": "- The page's own check: passed.",
                    "failed": f"- The page's own check: failed. {pc.get('detail', '')}",
                    }.get(pc.get("status"), "- The page's own check: not done. " + (pc.get("detail") or "")))
        mig = [w for w in vws.values() if w.get("outcome") == "migrated"]
        ran = sum(1 for w in mig if w.get("runs") == "yes")
        out.append(f"- Each query run again on BigQuery: {ran} of {len(mig)} ran.")
    else:
        out.append("- Stage 7 has not run.")
    s5 = checks.get("summary") or {}
    out.append(f"- Before the build, each query was checked: {s5.get('passed', 0)} passed, "
               f"{s5.get('failed', 0)} failed, {s5.get('refused', 0)} refused.")
    out += ["- No check proves a number right except a comparison with Tableau's own numbers.", ""]
    return out


def _notes(inv) -> list:
    """Each note of the inventory, once."""
    out = []
    notes: dict = {}
    for f in inv["flags"]:
        if f["severity"] == "note":
            notes[f["code"]] = notes.get(f["code"], 0) + 1
    if notes:
        out += ["## Notes", ""]
        for code in sorted(notes):
            c = CATALOGUE[code]
            out.append(f"- {c.message} {c.action} ({_n(notes[code], 'time')}, {code})")
        out += [""]
    return out


def _formulas(metrics) -> list:
    """Each calculated field with its SQL, or why it has none."""
    out = []
    fields = [f for f in metrics.get("fields", []) if f.get("tableau_formula")]
    if fields:
        out += ["## Calculated fields", "",
                "| Field | Tableau formula | BigQuery | Result |", "|---|---|---|---|"]
        for f in sorted(fields, key=lambda f: (f["label"] or "").lower()):
            res = "Translated" if f["status"] == "translated" else \
                (_code(f["reason"]["code"]) if isinstance(f.get("reason"), dict) else "Not translated")
            out.append(f"| {_cell(f['label'])} | {_span(f['tableau_formula'])} | "
                       f"{_span(_sql_of(f))} | {_cell(res)} |")
        out += [""]
    return out


def render(inv: dict, metrics: dict, queries: dict, checks: dict, build_plan: dict,
           verify: dict | None = None, url: str | None = None) -> str:
    v = verify or {}
    status = v.get("status") or "unverified"
    out = [f"# Migration report: {build_plan['title']}", ""]
    out += [f"Workbook: {inv['source'].get('file') or ''}  ",
            f"Dashboard: {url or 'not recorded yet'}  ",
            f"Tableau Exit Kit {TOOL_VERSION}", ""]
    out += ["## Status", ""]
    words = STATUS_WORDS[status]
    if status == "unverified" and v.get("matched"):
        words = (f"Unverified: the dashboard is built and its queries run. {v['matched']} of {v['migrated']} "
                 "sheets match Tableau; the others have not been compared with it.")
    if status == verify_mod.EXCEPT_EMPTY and v.get("empty_in_tableau"):
        words = verify_mod.except_empty(v["empty_in_tableau"]) + ". Every other migrated chart matched Tableau's numbers."
    out += [words if verify else "Not checked yet: the checks of stage 7 have not run.", ""]
    if build_plan.get("sections") and v.get("sections"):
        out += ["| Tableau dashboard | Status |", "|---|---|"]
        out += [f"| {_cell(s['name'])} | {s['status'].capitalize().replace('_', ' ')} |" for s in v["sections"]]
        out += [""]
    if verify and status != "verified":
        out += ["Viewers see this status in a line under the dashboard's title.", ""]
    outcomes, vws = build_plan["outcomes"], v.get("worksheets") or {}
    out += _migrated(inv, metrics, queries, checks, outcomes, vws)
    out += _differences(vws)
    out += _not_migrated(inv, metrics, queries, checks, outcomes)
    out += _filters(build_plan)
    out += _access(checks)
    out += _billing(checks, outcomes)
    out += _checks(checks, verify, vws)
    out += _notes(inv)
    out += _formulas(metrics)
    return "\n".join(out).rstrip() + "\n"
