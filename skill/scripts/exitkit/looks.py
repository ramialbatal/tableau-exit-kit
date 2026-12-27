"""How a sheet's values look: number formats, renamed values and the order
of its categories (DESIGN.md section 12).

None of it changes a number or a query: the page writes and orders the rows
it already has. Only what is certain is read. A format this does not know
leaves the number as it was, and an order the page cannot work out from its
own rows is told to the reader, on the card.
"""

from __future__ import annotations

import re

from . import MEASURE_NAMES, MEASURE_VALUES, inks
from .parse import field_ref, member

NUMBERS = frozenset({"integer", "real", "decimal"})
PERCENT = "p0.00%"
# Tableau writes its own percentages of a total and differences this way.
PERCENT_PREFIXES = frozenset({"pcto", "pcdf"})
# A number of rows has no currency, whatever its field's format.
PLAIN_PREFIXES = frozenset({"cnt", "ctd", "rank"})
PREFIXES = PERCENT_PREFIXES | PLAIN_PREFIXES | {
    "none", "attr", "sum", "avg", "min", "max", "usr", "cum", "win", "diff", "yr", "qr", "mn", "dy", "wk",
    "wd", "hr", "md", "my", "mdy", "tyr", "tqr", "tmn", "twk", "tdy", "thr", "io", "std", "stp", "var", "vrp", "med"}
# How to add up a measure over the rows of one category.
ADD_UP = {"sum": "sum", "cnt": "sum", "min": "min", "max": "max"}
NAMES = MEASURE_NAMES
BY_ITSELF = frozenset({"natural-sort", "alphabetic-sort"})


# --------------------------------------------------------------------------
# Number formats
# --------------------------------------------------------------------------

_DIGITS = re.compile(r"[0#][0#,]*(?:\.[0#]*)?,*|\.[0#]+,*")
_LOCALES = {"C1033%": 'c"$"#,##0.00;("$"#,##0.00)'}     # US dollars, "standard"


def _sections(body: str) -> list:
    """Split on ";" outside quotes."""
    out, quoted, i = [""], False, 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body) and not quoted:
            out[-1] += body[i:i + 2]
            i += 2
            continue
        if ch == '"':
            quoted = not quoted
        if ch == ";" and not quoted:
            out.append("")
        else:
            out[-1] += ch
        i += 1
    return out


def _section(text: str) -> dict | None:
    """One section: what is written before and after the number, and the
    number's own shape. None for anything not certain."""
    pre, post, shape, i, percent = "", "", None, 0, 0
    while i < len(text):
        ch = text[i]
        lit = None
        if ch == '"':
            end = text.find('"', i + 1)
            if end < 0:
                return None
            lit, i = text[i + 1:end], end + 1
        elif ch == "\\":
            if i + 1 >= len(text):
                return None
            lit, i = text[i + 1], i + 2
        elif ch in "[]?_*@/":           # colours, conditions, fractions, padding
            return None
        elif ch in "0#." and (m := _DIGITS.match(text, i)):
            if shape is not None:
                return None             # two runs of digits: a phone number
            shape, i = m.group(), m.end()
            if re.match(r"[eE][+-]", text[i:]):
                return None
            continue
        else:
            percent += ch == "%"
            lit, i = ch, i + 1
        if shape is None:
            pre += lit
        else:
            post += lit
    if shape is None:
        return {"pre": pre}
    whole, _, part = shape.partition(".")
    cut = len(whole) - len(whole.rstrip(",")) + len(part) - len(part.rstrip(","))
    whole, part = whole.rstrip(","), part.rstrip(",")
    return {"pre": pre, "post": post, "int": max(1, whole.count("0")), "lo": part.count("0"),
            "hi": len(part), "group": "," in whole, "scale": 2 * percent - 3 * cut}


def number_format(text: str | None) -> list | None:
    """A Tableau number format -> its sections (for numbers, below zero, and
    zero), or None when it is automatic, for dates, or not known.

    The first letter is Tableau's kind (c currency, n number, p percentage,
    * custom); the rest is written as in Excel. "scale" is the power of ten a
    number is moved by: 2 for "%", -3 for each comma that ends the digits."""
    text = _LOCALES.get(text or "", text or "")
    if text[:1] not in ("c", "n", "p", "*") or len(text) < 2:
        return None
    out = []
    for s in _sections(text[1:])[:3]:
        if not s.strip():
            break                       # an empty section would hide the number
        got = _section(s)
        if got is None:
            return None
        out.append(got)
    return out if out and "int" in out[0] else None


# --------------------------------------------------------------------------
# Columns
# --------------------------------------------------------------------------

def _parts(field: str) -> list:
    """The prefixes of an instance name: "pcto:sum:Sales:qk" -> [pcto, sum]."""
    parts, out = field.split(":"), []
    while len(parts) > 2 and parts[0] in PREFIXES:
        out.append(parts.pop(0))
    return out


def _column(ws: dict, field: str, datasources: list) -> dict | None:
    """The data source's column behind a field on a sheet."""
    inst = next((i for i in ws.get("instances") or [] if i["name"] == field), None)
    name = inst["column"] if inst else field
    for ds in datasources:
        if ds["name"] in (ws.get("datasources") or []):
            for c in ds["columns"]:
                if c["name"] == name:
                    return c
    return None


def _key(raw: str | None, kind: str) -> str | None:
    """A saved value as the page's own key for it (keyOf in charts.js). None
    when it is of a kind the page may write in another way."""
    m = member(raw)
    if m["type"] == "null":
        return "\0"
    if m["type"] == "number" and kind in NUMBERS:
        v = float(m["value"])
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v) if "e" not in repr(v) else None
    if m["type"] == "boolean":
        return "true" if m["value"] else "false"
    if m["type"] == "string" and kind == "string":
        return m["value"]
    if m["type"] == "date" and kind in ("date", "datetime", "timestamp"):
        return re.sub(r" 00:00:00(\.0+)?$", "", m["value"].replace("T", " "))
    return None


def names_of(ws: dict, c: dict, datasources: list) -> list | None:
    """The names an author gave a field's values: [[key, name]]."""
    parts = _parts(c["field"])
    if parts and parts[0] == "io":
        return [["true", "In"], ["false", "Out"]]       # a set's members
    if parts and parts[0] not in ("none", "attr"):
        return None                     # a part of a date, a total
    col = _column(ws, c["field"], datasources)
    out = [[_key(a["key"], c["type"]), a["value"]] for a in (col or {}).get("aliases") or []]
    out = [x for x in out if x[0] is not None and x[1] not in (None, "")]
    if c["type"] == "boolean":
        out += [x for x in (["true", "True"], ["false", "False"]) if x[0] not in {k for k, _ in out}]
    return out or None


def _measure_names(ws: dict, datasources: list) -> dict | None:
    """field -> the name given it in Measure Names; None when the sheet does
    not show Measure Names."""
    on = [f["name"] for s in ("rows", "cols") for f in ws[s]["fields"] if f]
    on += [e["field"]["name"] for p in ws["panes"] for e in p["encodings"] if e["field"]]
    if NAMES not in on:
        return None
    out = {}
    for ds in datasources:
        if ds["name"] in (ws.get("datasources") or []):
            for a in next((c["aliases"] for c in ds["columns"] if c["name"] == NAMES), []):
                ref = field_ref((a["key"] or "").strip('"'))
                if ref and a["value"]:
                    out[ref["name"]] = a["value"]
    return out


# --------------------------------------------------------------------------
# Colours and titles
# --------------------------------------------------------------------------

_HEX = re.compile(r"#[0-9a-fA-F]{6}")


def _hex(x: str | None) -> str | None:
    """A colour a workbook gives, #rrggbb; nothing else reaches the page."""
    m = _HEX.match(x or "")
    return m.group(0).lower() if m else None


def ground_of(ws: dict) -> str | None:
    """The sheet's own background; None for none, or one that is mostly
    see-through (#rrggbbaa)."""
    x = ws.get("ground") or ""
    if re.fullmatch(r"#[0-9a-fA-F]{8}", x) and int(x[7:], 16) < 128:
        return None
    return _hex(x)


def base_of(field: str) -> str:
    """The field an instance is of: "Sales" for "sum:Sales:qk"."""
    parts = field.split(":")
    return parts[-2] if len(parts) > 2 else parts[-1] or field


def on_colour(ws: dict) -> set:
    return {e["field"]["name"] for p in ws["panes"] for e in p["encodings"]
            if e["channel"] == "color" and e["field"]}


def _colour_rule(ws: dict, field: str, datasources: list) -> dict | None:
    """The colours a field was given: the marks' own, the sheet's, or its
    data source's, which Tableau uses on every sheet."""
    rules = [r for p in ws["panes"] for r in p.get("colours") or []] + list(ws.get("colours") or [])
    for ds in datasources:
        if ds["name"] in (ws.get("datasources") or [ds["name"]]):
            rules += ds.get("colours") or []
    base = base_of(field)
    return next((r for r in rules if r["field"] == field), None) \
        or next((r for r in rules if r["field"] == base), None)


def ramp_of(rule: dict | None) -> tuple[dict, str | None]:
    """A gradient for the page, and the name of one this does not know. With
    none chosen, Tableau's own: blues, or orange to blue across zero."""
    auto = {"stops": inks.RAMPS["blue_10_0"], "across": inks.RAMPS["orange_blue_diverging_10_0"]}
    given = (rule or {}).get("ramp") or {}
    stops = [h for h in map(_hex, given.get("stops") or []) if h]
    name = given.get("palette") or ""
    if len(stops) < 2:
        stops = list(inks.RAMPS.get(name) or ())
    out = {"stops": stops, "two": "center" in given or "diverging" in name or name.startswith("tableau-")} \
        if stops else dict(auto)
    if given.get("reverse") == "true":
        out = {k: v[::-1] if isinstance(v, (list, tuple)) else v for k, v in out.items()}
    for k, to in (("center", "center"), ("min", "min"), ("max", "max"), ("num-steps", "steps")):
        try:
            out[to] = float(given[k])
        except (KeyError, ValueError):
            pass
    if given.get("symmetric") == "false":
        out["whole"] = True             # each side of the centre uses its full colour
    return out, name if name and not stops else None


def colour_of(ws: dict, c: dict, datasources: list) -> dict:
    """What colours a column on Color: "inks", each value's, or "ramp"."""
    rule = _colour_rule(ws, c["field"], datasources)
    if c["role"] == "measure" and c["type"] in NUMBERS:
        return {"ramp": ramp_of(rule)[0]}
    pairs = [[_key(k, c["type"]), _hex(h)] for k, h in (rule or {}).get("map") or []]
    return {"inks": [p for p in pairs if None not in p]}


def paint_of(ws: dict, m: dict, measures: list, datasources: list) -> str:
    """The one colour of a measure's marks: its own under Measure Names, else
    the colour set for its pane, else Tableau's blue."""
    if NAMES in on_colour(ws):
        rule = _colour_rule(ws, NAMES, datasources) or {}
        for k, h in rule.get("map") or []:
            if (field_ref(k.strip('"')) or {}).get("name") == m["field"] and _hex(h):
                return _hex(h)
        names = sorted((c["label"] for c in measures), key=str.lower)
        return inks.TABLEAU10[names.index(m["label"]) % 10] if m["label"] in names else inks.TABLEAU10[0]
    panes = [p for p in ws["panes"] if p.get("axis") == m["field"]] or ws["panes"]
    return next((h for p in panes if (h := _hex(p.get("colour")))), inks.TABLEAU10[0])


_TOKEN = re.compile(r"<(Sheet Name|Page Name|Workbook Name|(?:\[(?:[^\]]|\]\])*\]\.)*\[(?:[^\]]|\]\])*\])>")


def words(runs: list) -> list:
    """Formatted text as pieces: {"text"} or {"token"}, each with its bold
    and italic. A token ("<Sheet Name>", "<[Parameters].[Parameter 1]>") may
    lie across several runs."""
    whole = "".join(r["text"] for r in runs)
    ends, at = [], 0
    for r in runs:
        at += len(r["text"])
        ends.append((at, {k: v for k, v in r.items() if k != "text"}))
    out = []

    def plain(a, b):
        for end, how in ends:
            if a < min(end, b):
                out.append(how | {"text": whole[a:min(end, b)]})
                a = min(end, b)
    last = 0
    for m in _TOKEN.finditer(whole):
        plain(last, m.start())
        out.append(next(how for end, how in ends if m.start() + 1 < end) | {"token": m.group(1)})
        last = m.end()
    plain(last, len(whole))
    return out


_SHEET = re.compile(r'<Sheet name="([^"]*)"(?:[^<>]|<[^<>]*>)*>')


# "<SUM(Sales)>": a value named in a way this version does not read.
_UNREAD = re.compile(r"<\w+\([^<>]*\)>|<\[[^<>]*>")


def _said(runs: list, by_field: dict, here: set, page: str | None = None) -> list | None:
    """An author's words about one mark, as pieces: "t" a text, "c" a column's
    value, "v"/"n" the number drawn and its name (Measure Values, Measure
    Names), "param", "page" and "token" for the caller. None where a value the sheet
    shows is not in its query: the page then uses its own words."""
    out = []
    if _UNREAD.search(_TOKEN.sub("", "".join(r["text"] for r in runs))):
        return None
    for p in words(runs):
        how = {k[0]: True for k in ("bold", "italic") if p.get(k)} | ({"size": p["size"]} if "size" in p else {})
        if "token" not in p:
            out.append(how | {"t": p["text"]})
            continue
        ref = field_ref(p["token"]) or {}
        name = ref.get("name") or p["token"].strip("[]")
        if page and name in (page, "Page Name"):
            out.append(how | {"page": page})        # one value for the whole sheet: the page shown
        elif "[" not in p["token"]:
            out.append(how | {"token": p["token"]})
        elif ref.get("datasource") == "Parameters":
            out.append(how | {"param": name})
        elif name in by_field:
            out.append(how | {"c": by_field[name]})
        elif name in (MEASURE_VALUES, NAMES):
            out.append(how | {"v" if name != NAMES else "n": True})
        elif name in here:
            return None
        # A field the author has since taken off the sheet: Tableau has
        # nothing to write for it.
    while out and not str(out[-1].get("t", "x")).strip():
        out.pop()
    if out and "t" in out[-1]:
        out[-1] = out[-1] | {"t": out[-1]["t"].rstrip()}
    return out


def page_of(ws: dict) -> str | None:
    """The field on the Pages shelf."""
    return ((ws.get("page") or {}).get("field") or {}).get("name")


def told_of(ws: dict, m: str | None, columns: dict) -> dict:
    """What a chart's marks say, from the pane of the measure m. "tip": the
    tooltip's words, or False for none; "says": the label's words; "labels":
    whether marks are labelled; "only": which of them. columns: field name ->
    the column as the page reads it."""
    panes = [p for p in ws["panes"] if p.get("axis") == m] or ws["panes"]
    pane = panes[-1] if m is None else panes[0]
    here = {f["name"] for s in ("rows", "cols") for f in ws[s]["fields"] if f} | \
        {e["field"]["name"] for p in ws["panes"] for e in p["encodings"] if e["field"]}
    out = {}
    if ws.get("no_tooltip"):
        out["tip"] = False
    elif "tooltip_runs" in pane:
        runs = pane["tooltip_runs"]
        whole = "".join(r["text"] for r in runs)
        inside = sorted({x.group(1) for x in _SHEET.finditer(whole)})
        if inside:
            runs = [{"text": _SHEET.sub("", whole)}]
            out["inside"] = inside
        tip = _said(runs, columns, here, page_of(ws))
        if tip is not None:
            out["tip"] = tip or False
    how = pane.get("labels") or {}
    texts = [e["field"]["name"] for e in pane["encodings"] if e["channel"] == "text" and e["field"]]
    out["labels"] = how.get("show", "true" if texts else "false") == "true"
    mode = how.get("mode")
    if mode in ("selection", "highlight"):
        out["labels"] = False
    elif mode in ("line-ends", "most-recent"):
        out["only"] = {"first": mode == "line-ends" and how.get("line-first") != "false",
                       "last": how.get("line-last") != "false"}
    elif mode == "range":
        out["only"] = {"min": how.get("range-min") != "false", "max": how.get("range-max") != "false"}
    if out["labels"]:
        if pane.get("label_runs"):
            says = _said(pane["label_runs"], columns, here, page_of(ws))
        else:
            known = [columns[t] for t in texts if t in columns]
            says = [x for c in known for x in ({"t": "\n"}, {"c": c})][1:] if len(known) == len(texts) else None
        if says:
            out["says"] = says
    return out


def dress(ws: dict, columns: list, datasources: list) -> list:
    """The query's columns, each with how its values are written: "fmt" for
    a number, "axis" where its axis has a format of its own, "names" for
    renamed values; and the measures by the names and in the order the
    sheet's Measure Names has them."""
    given = {(f["element"], f["field"]["name"]): f["value"] for f in ws.get("formats") or []}
    named = _measure_names(ws, datasources)
    coloured = on_colour(ws)
    titles = {}
    for t in ws.get("axis_titles") or []:
        titles.setdefault(t["field"]["name"], {}).update(
            {"bare": True} if t.get("hidden") else {"title": t["value"].strip()})
    out = []
    for c in columns:
        c = dict(c)
        parts = _parts(c["field"])
        if c["type"] in NUMBERS:
            usual = None
            if set(parts) & PERCENT_PREFIXES or (ws.get("percentages") and c["role"] == "measure"):
                usual = PERCENT
            elif not set(parts) & PLAIN_PREFIXES:
                usual = (_column(ws, c["field"], datasources) or {}).get("default_format")
            cell, label = (given.get((e, c["field"])) for e in ("cell", "label"))
            if c["role"] == "dimension":
                cell, label = label or cell, None       # its names are a header
            fmt = number_format(cell) or number_format(usual)
            if fmt:
                c["fmt"] = fmt
            if number_format(label):
                c["axis"] = number_format(label)
        names = names_of(ws, c, datasources)
        if names:
            c["names"] = names
        if named and c["role"] == "measure" and c["field"] in named:
            c["label"] = named[c["field"]]
        if c["field"] in coloured:
            c.update(colour_of(ws, c, datasources))
        c.update(titles.get(c["field"]) or {})
        if c["role"] == "dimension" and c["field"].endswith(":qk") \
                and (size := (_column(ws, c["field"], datasources) or {}).get("bin")):
            c["bin"] = size             # a histogram's, along an axis
        out.append(c)
    order = next((s["order"] for s in reversed(ws.get("sorts") or []) if s["order"] and
                  (field_ref(s["settings"].get("column")) or {}).get("name") == NAMES), None)
    if named is not None and order:
        rank = {(field_ref(b.strip('"')) or {}).get("name"): i for i, b in enumerate(order)}
        places = [i for i, c in enumerate(out) if c["role"] == "measure"]
        moved = sorted((out[i] for i in places), key=lambda c: rank.get(c["field"], len(rank)))
        for i, c in zip(places, moved, strict=True):
            out[i] = c
    return out


# --------------------------------------------------------------------------
# Order
# --------------------------------------------------------------------------

def _sorted_field(s: dict) -> str | None:
    st = s["settings"]
    return (field_ref(st.get("column") or st.get("dimension-to-sort")) or {}).get("name")


def _by(s: dict) -> dict | None:
    """The field a sort goes by; None for one that goes by its own values."""
    ref = field_ref(s["settings"].get("using") or s["settings"].get("measure-to-sort-by"))
    return None if not ref or ref["name"] == _sorted_field(s) else ref


def sort_of(ws: dict, field: str, datasources: list) -> dict | None:
    """The sort a field has: the sheet's own, else the field's default order
    in its data source."""
    mine = [s for s in ws.get("sorts") or [] if _sorted_field(s) == field]
    for ds in datasources:
        if not mine and ds["name"] in (ws.get("datasources") or [ds["name"]]):
            mine = [s for s in ds.get("default_sorts") or [] if _sorted_field(s) == field]
    return mine[-1] if mine else None


def reorders(s: dict | None) -> bool:
    """Whether a sort gives another order than the values' own, upwards."""
    return bool(s) and not (not s["order"] and _by(s) is None
                            and (s["kind"] in BY_ITSELF or s["kind"].endswith("shelf-sort-v2")
                                 or s["kind"].endswith("shelf-sort"))
                            and s["settings"].get("direction") != "DESC")


def _by_measure(ws: dict, columns: list, c: dict, s: dict, rows_only: bool) -> tuple[dict | None, list]:
    """(how the page can sort a field by a measure from its own rows, or
    None, the fields within whose values it is sorted)."""
    by, dims = _by(s), [d for d in columns if d["role"] == "dimension"]
    hits = [m for m in columns if m["field"] == by["name"] and m["role"] == "measure" and not m.get("sorts")]
    shelf = next((x for x in ([f["name"] for f in ws[side]["fields"] if f] for side in ("rows", "cols"))
                  if c["field"] in x), [])
    within = [d["alias"] for d in dims[:dims.index(c)] if "shelf-sort" in s["kind"] and d["field"] in shelf]
    whole = {c["alias"], *within} == {d["alias"] for d in dims} and not rows_only
    agg = "sum" if whole else None if ws.get("percentages") or rows_only else \
        ADD_UP.get((_parts(by["name"]) or [""])[0])
    if len(hits) != 1 or not agg or s.get("filtered") or hits[0]["type"] not in NUMBERS:
        return None, within
    return {"by": hits[0]["alias"], "agg": agg}, within


def _by_hand(s: dict) -> bool:
    return bool(s["order"]) or "manual" in (s["kind"], s["settings"].get("class")) or s["kind"] == "manual-sort"


def unsorted(ws: dict, columns: list, datasources: list, rows_only: bool = False) -> list:
    """The fields sorted by a number that is not on the sheet, or that its
    marks do not add up to: (column, the number's field, within)."""
    out = []
    for c in columns:
        if c["role"] != "dimension" or c["field"].rsplit(":", 1)[-1] in ("qk", "qi") or rows_only:
            continue
        s = sort_of(ws, c["field"], datasources)
        if not reorders(s) or _by_hand(s) or not _by(s) or s.get("filtered"):
            continue
        entry, within = _by_measure(ws, columns, c, s, rows_only)
        if entry is None:
            out.append((c, _by(s), within))
    return out


def order_of(ws: dict, columns: list, datasources: list, rows_only: bool = False,
             sorters: list = ()) -> tuple[list | None, list]:
    """(the order of the rows, notes). One entry per dimension, the outermost
    first, as the query orders them:

        list    the values' keys, in the author's order
        by      a measure's column: its total ("agg") for each value, within
                each value of the "within" columns
        desc    downwards
        shown   by the names given to the values

    sorters: the query's hidden columns, each the number a field is sorted
    by. None when the query's order is already the sheet's. A sort the page
    cannot do from its own rows leaves that field in its own order, and a
    note says so."""
    out, notes, moved = [], [], False
    for c in (c for c in columns if c["role"] == "dimension"):
        entry = {"name": c["alias"]}
        out.append(entry)
        if c["field"].rsplit(":", 1)[-1] in ("qk", "qi"):
            continue                    # an axis has its own order
        s = sort_of(ws, c["field"], datasources)
        down = bool(s) and s["settings"].get("direction") == "DESC"
        why = None
        if reorders(s):
            by = _by(s)
            if _by_hand(s):
                keys = [_key(b, c["type"]) for b in s["order"] if b != "%all%"]     # "%all%": the total
                if down or not keys or None in keys:
                    why = "in an order set by hand, which could not be read"
                else:
                    entry["list"] = keys
            elif by:
                how, within = _by_measure(ws, columns, c, s, rows_only)
                if hidden := next((x for x in sorters if x["sorts"] == c["alias"]), None):
                    how = {"by": hidden["alias"], "agg": "max"}     # the same on each of its marks
                if how:
                    entry.update(how, within=within, desc=down)
                else:
                    col = _column(ws, by["name"], datasources) or {}
                    why = f"by {col.get('caption') or col.get('name') or 'another field'}"
            elif down:
                entry["desc"] = True
            else:
                why = "in a way this version does not read"
        if why:
            notes.append(f"{c['label']} is in its own order here. Tableau sorts it {why}.")
        if c.get("names") and c["type"] == "string" and not {"list", "by"} & set(entry):
            entry["shown"] = True
        moved = moved or len(entry) > 1
    return (out if moved else None), notes


def filter_names(ws: dict, field: str, datasources: list) -> list:
    """The names given to the values a filter offers, by the value as text."""
    if (_parts(field) or ["none"])[0] != "none":
        return []
    col = _column(ws, field, datasources) or {}
    aliases = [(member(a["key"]), a["value"]) for a in col.get("aliases") or [] if a["value"]]
    if col.get("datatype") == "boolean":
        # As Tableau writes them: True and False, or a set's In and Out.
        given = {bool(m["value"]): name for m, name in aliases if m["type"] == "boolean"}
        words = ("In", "Out") if col.get("set") else ("True", "False")
        return [[key, given.get(is_it, word)] for key, is_it, word in zip(("true", "false"), (True, False), words, strict=True)]
    return [[str(m["value"]), name] for m, name in aliases if m["type"] in ("string", "number")]


def renamed(ws: dict, columns: list, datasources: list) -> dict:
    """What verification needs to line Tableau's own numbers up with the
    query's: column -> the names of its values, and its own new name."""
    out, given = {}, _measure_names(ws, datasources) or {}
    for c in columns:
        names = [x for x in names_of(ws, c, datasources) or [] if x[0] != "\0"]
        label = given.get(c["field"])
        if names or label:
            out[c["alias"]] = {"names": names, "label": label}
    return out
