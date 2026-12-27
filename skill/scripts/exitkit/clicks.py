"""Click to filter, and highlighting: a dashboard's actions (DESIGN.md 19, v0.46
and v0.47).

A click on a mark of one sheet keeps, on the others, the rows with that
mark's values. Each field of the clicked sheet has a blank of its own in the
other sheets' queries, empty until something is chosen. The page writes text
in it as hexadecimal, so any name can be sent and none can end the string it
is in.

As in Tableau's own workbooks: a sheet never filters itself; "All fields"
is every dimension of the clicked sheet that the other sheet's data has; a
choice on one dashboard changes the sheets that dashboard's action names.

A highlight changes no query: the page makes faint what does not have the
values pointed at. Here is only which of a sheet's columns are the same field
as which of another's.
"""

from __future__ import annotations

import hashlib
import re

from .looks import base_of

KINDS = {"string": "text", "integer": "number", "real": "number", "decimal": "number", "boolean": "bool",
         "date": "date", "datetime": "time", "timestamp": "time"}
# What each blank may hold: nothing, "null" for an empty value, or a value.
PATTERNS = {
    "text": r"^(|null|=([0-9a-f]{2})*)$",
    "number": r"^(|null|-?[0-9]{1,40}(\.[0-9]{1,40})?(e[+-]?[0-9]{1,3})?)$",
    "bool": r"^(|null|true|false)$",
    "date": r"^(|null|[0-9]{4}-[0-9]{2}-[0-9]{2})$",
    "time": r"^(|null|[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?)$",
}


def condition(x: str, kind: str, blank: str) -> str:
    """The rows a choice keeps: all of them while the blank is empty."""
    b = f"'{{{{{blank}}}}}'"
    same = {
        "string": f"CONCAT('=', TO_HEX(CAST({x} AS BYTES))) = {b}",
        "integer": f"CAST({x} AS STRING) = {b}",
        "boolean": f"CAST({x} AS STRING) = {b}",
        "real": f"{x} = SAFE_CAST({b} AS FLOAT64)",
        "decimal": f"CAST({x} AS FLOAT64) = SAFE_CAST({b} AS FLOAT64)",
        "date": f"{x} = SAFE_CAST({b} AS DATE)",
        "datetime": f"{x} = SAFE_CAST({b} AS DATETIME)",
        "timestamp": f"{x} = TIMESTAMP(SAFE_CAST({b} AS DATETIME))",
    }[kind]
    return f"{b} = '' OR ({b} = 'null' AND {x} IS NULL) OR COALESCE({same}, FALSE)"


def _linked(link: dict, dims: list) -> dict | None:
    """The clicked sheet's column that a named field of an action stands for."""
    for name in (link["from"], link["to"]):
        for c in dims:
            if name in (c["field"], base_of(c["field"]), c["label"]):
                return c
    return None


def _ends(inv: dict, a: dict) -> tuple[list, list]:
    """An action's own sheets, and those it names to be filtered."""
    boards = {d["name"]: list(dict.fromkeys(z["name"] for z in d["zones"] if z["type"] == "worksheet" and z.get("name")))
              for d in inv["dashboards"]}
    return ([a["sheet"]] if a["sheet"] else [s for s in boards.get(a["dashboard"], []) if s not in a["except"]],
            [t for t in boards.get(a["target"], [a["target"]]) if t not in a["without"]])


def far_fields(inv: dict) -> set:
    """(data source, column) that a click may filter, though no sheet shows
    it: fields of the clicked sheet, in another sheet's own data."""
    sheets = {w["name"]: w for w in inv["worksheets"]}
    out = set()
    for a in inv.get("actions") or []:
        clicked, targets = ([sheets[s] for s in names if s in sheets] for names in _ends(inv, a))
        columns = {base_of(x["to"]) for x in a["links"]} if a["links"] is not None else {
            f["column"] for w in clicked for f in w["fields_used"]}
        out |= {(ds, c) for w in targets for ds in w["datasources"] for c in columns}
    return out


def plan(inv: dict, compiled: dict, source_of) -> list:
    """What a click on each sheet of each dashboard does:
    {dashboard, sheet, fields: [{alias, blank, type}], wants: {sheet: [...]}}.
    compiled: sheet -> its compiled query. source_of(sheet, field) -> the data
    source of one of its fields."""
    boards = {d["name"] for d in inv["dashboards"]}
    out: dict = {}
    for a in inv.get("actions") or []:
        clicked, targets = _ends(inv, a)
        for sheet in clicked:
            if sheet not in compiled:
                continue
            dims = [c for c in compiled[sheet]["columns"] if c["role"] == "dimension" and c["type"] in KINDS]
            pairs = [(c, c["field"]) for c in dims] if a["links"] is None else \
                [(c, link["to"]) for link in a["links"] if (c := _linked(link, dims))]
            one = out.setdefault((a["dashboard"], sheet), {
                "dashboard": a["dashboard"], "sheet": sheet, "fields": {}, "wants": {}, "empty": []})
            if a["clear"] == "keep":
                one["keep"] = True
            if a["target"] in boards and a["target"] != a["dashboard"]:
                one["to"] = a["target"]
            for c, name in pairs:
                tag = hashlib.sha256(f"{a['dashboard']}|{sheet}|{c['field']}".encode()).hexdigest()[:8]
                blank = f"c_{re.sub(r'[^a-z0-9]+', '_', c['alias'].lower())[:30].strip('_')}_{tag}"
                one["fields"][c["alias"]] = {"alias": c["alias"], "blank": blank, "type": KINDS[c["type"]]}
                for t in targets:
                    want = {"blank": blank, "datasource": source_of(sheet, c["field"]), "name": name}
                    if t != sheet and want not in one["wants"].setdefault(t, []):
                        one["wants"][t].append(want)
            if a["clear"] == "none":
                one["empty"] += [t for t in targets if t != sheet and t not in one["empty"]]
    return [out[k] for k in sorted(out, key=lambda k: (k[0] or "", k[1]))]


def settle(plans: list, queries: dict) -> list:
    """The plans as the finished queries have them: the fields some query
    reads, and the sheets none of a click's fields could reach."""
    out = []
    for p in plans:
        reads = {t: [w["blank"] for w in want if f"{{{{{w['blank']}}}}}" in queries[t]["sql"]]
                 for t, want in p["wants"].items() if t in queries}
        used = {b for bs in reads.values() for b in bs}
        lost = sorted(t for t, bs in reads.items() if not bs)
        if used or lost:
            out.append({k: p[k] for k in ("dashboard", "sheet", "keep", "to") if k in p}
                       | {"fields": [f for f in p["fields"].values() if f["blank"] in used],
                          "targets": sorted(t for t in reads if reads[t]), "lost": lost,
                          "empty": sorted(t for t in p["empty"] if reads.get(t))})
    return out


def filters(queries: dict) -> dict:
    """The blanks as the page's filters: no control, a rule, and no choice."""
    return {f["blank"]: {"blank": f["blank"], "name": f"{f['alias']}, from a click on {c['sheet']}",
                         "caption": f["alias"], "type": "click", "default": "", "control": {"kind": "click"},
                         "rule": {"pattern": PATTERNS[f["type"]],
                                  "description": "What a click on another chart chose, or nothing"}}
            for c in queries.get("clicks") or [] for f in c["fields"]}


def picks(queries: dict, dashboard: str | None, sheet: str, sections: dict) -> dict | None:
    """What the page needs to know of a click on this sheet, here."""
    for c in queries.get("clicks") or []:
        if (c["dashboard"], c["sheet"]) == (dashboard, sheet) and c["fields"]:
            return {"fields": {f["alias"]: [f["blank"], f["type"]] for f in c["fields"]},
                    **({"keep": True} if c.get("keep") else {}),
                    **({"go": sections[c["to"]]} if c.get("to") in sections else {})}
    return None


# A date's part, as Tableau names it in an action: "MONTH(Order Date)".
_PARTS = {p: name for ps, name in (("yr tyr", "YEAR"), ("qr tqr", "QUARTER"), ("mn tmn", "MONTH"), ("wk twk", "WEEK"),
                                   ("dy tdy", "DAY"), ("hr thr", "HOUR"), ("wd", "WEEKDAY"), ("my", "MY"), ("md", "MD"),
                                   ("mdy", "MDY")) for p in ps.split()}
NAMES = ("Measure Names", "tek:name")       # and what the page calls it (charts.js, N)


def _called(columns: list, captions: dict) -> dict:
    """A sheet's dimensions by the name an action has for each:
    name -> (the column, whether it is a date or a time)."""
    out = {}
    for c in columns:
        if c["role"] == "dimension":
            name = captions.get(base_of(c["field"])) or base_of(c["field"])
            part = _PARTS.get(c["field"].split(":")[0]) if c["field"].count(":") >= 2 else None
            out.setdefault(f"{part}({name})" if part else name,
                           (c["alias"], bool(part) or c["type"] in ("date", "datetime", "timestamp")))
    if sum(c["role"] == "measure" for c in columns) > 1:
        out[NAMES[0]] = (NAMES[1], False)
    return out


def lights(inv: dict, queries: dict, cards: dict) -> dict:
    """What pointing at, or a click on, each chart highlights:
    card -> {"hover" or "select": {other card: [[its column, the other's]]}}.
    cards: (dashboard or None, sheet) -> its place on the page. A sheet that
    does not have the field is left as it is, as in Tableau."""
    captions = {c["name"]: c.get("caption") for ds in inv["datasources"] for c in ds["columns"]}
    called = {w["name"]: _called(w["columns"], captions) for w in queries["worksheets"] if w["status"] == "compiled"}
    out: dict = {}
    for a in inv.get("highlights") or []:
        clicked, targets = _ends(inv, a)
        for sheet in clicked:
            here = cards.get((a["dashboard"], sheet))
            for t in targets if here else ():
                there = cards.get((a["dashboard"], t))
                pairs = [[mine, called[t][name][0]] for name, (mine, date) in called[sheet].items()
                         if name in called[t] and (date if a.get("dates") else a["fields"] is None or name in a["fields"])] \
                    if there else []
                have = out.setdefault(here, {}).setdefault(a["on"], {}).setdefault(there, []) if pairs else []
                have += [p for p in pairs if p not in have]
    return out


def notes(queries: dict, sheet: str, dashboard: str | None) -> list:
    """Where a sheet does not follow a click as it does in Tableau."""
    out = []
    for c in queries.get("clicks") or []:
        if c["dashboard"] == dashboard and sheet in c["lost"]:
            out.append(f"In Tableau a click on “{c['sheet']}” filters this chart. Here it does not.")
        if c["dashboard"] == dashboard and sheet in c["empty"]:
            out.append(f"In Tableau this chart is empty until something is chosen in “{c['sheet']}”.")
    return out
