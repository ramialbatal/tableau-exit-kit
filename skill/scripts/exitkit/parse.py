"""Stage 2: read a workbook into an inventory.

This parser is an allowlist (DESIGN.md principle 2). Every element it accepts
has a handler here. An element or setting with no handler is flagged, and the
flag blocks the worksheets that depend on it. Nothing is guessed.

Three things can happen to a child element:
  handled   a handler reads it
  IGNORE    it only changes how things look, so it is skipped on purpose
  flagged   everything else (TEK-F001)

Secrets: connection settings are read by name from a short list. Usernames,
servers and tokens are never copied, not even into a flag's detail.
"""

from __future__ import annotations

import hashlib
import re
from urllib.parse import unquote

from . import INVENTORY_SCHEMA_VERSION, TOOL_VERSION, formula
from .errors import CATALOGUE, BugError, StopError

USER_NS = "{http://www.tableausoftware.com/xml/user}"
XML_NS = "{http://www.w3.org/XML/1998/namespace}"

# Newer Tableau versions write some elements and attributes twice, once for
# readers that know a feature and once for those that do not, as
# "_.fcp.<Feature>.true...<name>" and "_.fcp.<Feature>.false...<name>".
_FCP = re.compile(r"^_\.fcp\.([A-Za-z0-9_]+)\.(true|false)\.\.\.(.+)$")

IGNORE = object()
WORKBOOK = {"kind": "workbook"}

# Since Tableau 2020.2 each table has a row-count field, written with this
# extra name in front: [datasource].[__tableau_internal_object_id__].[...].
OBJECT_ID = "__tableau_internal_object_id__"
WEEKDAYS = ("sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday")

SUPPORTED_DERIVATIONS = frozenset({
    "None", "Sum", "Avg", "Min", "Max", "Count", "CountD", "User",
    "Year", "Quarter", "Month", "Day",
    "Year-Trunc", "Quarter-Trunc", "Month-Trunc", "Week-Trunc", "Day-Trunc",
    "Attribute",            # ATTR: the value where all rows share it
    "MY", "MDY",            # discrete month and year, discrete exact date
    "Weekday", "Hour", "Week",
    "Stdev", "StdevP", "Var", "VarP", "Median",
    "InOut",                # a set's membership: in or out
})
MEASURE_NAMES_FIELDS = frozenset({":Measure Names", "Multiple Values"})
GENERATED_GEO_FIELDS = frozenset({
    "Latitude (generated)", "Longitude (generated)", "Geometry (generated)",
})
MAP_MARKS = frozenset({"Multipolygon"})
# Geographic roles drawn on a map, by the kind of place they name.
COUNTRY_ROLES = frozenset({"[Country].[ISO3166_2]", "[Country].[Name]"})
STATE_ROLES = frozenset({"[State].[Name]"})
CITY_ROLES = frozenset({"[City].[Name]"})
LATITUDE_ROLES = frozenset({"[Geographical].[Latitude]"})
# Countries whose weeks start on Sunday (Unicode CLDR week data); the
# others start them on Monday.
SUNDAY_FIRST = frozenset(
    "AG AS BD BR BS BT BW BZ CA CN CO DM DO ET GT GU HK HN ID IL IN JM JP KE KH KR LA MH MM MO MT "
    "MX MZ NI NP PA PE PH PK PR PT PY SA SG SV TH TT TW UM US VE VI WS YE ZA ZW".split())


def week_start_of(locale: str | None) -> str | None:
    """The first day of the week in a workbook locale ("en_US", "en-GB",
    "fr_FR"); None when there is no country in it."""
    m = re.match(r"^[A-Za-z]{2,3}[_-](?:[A-Za-z]{4}[_-])?([A-Za-z]{2})\b", locale or "")
    if not m:
        return None
    return "sunday" if m.group(1).upper() in SUNDAY_FIRST else "monday"


def _uses_weeks(root) -> bool:
    """Whether the workbook asks for weeks anywhere: a week on a shelf, a
    week in a formula, a relative week filter."""
    for el in root.iter():
        for k, v in el.attrib.items():
            if (k in ("name", "column", "level") and re.search(r"\[t?wk:", v)) \
                    or (k == "formula" and re.search(r"['\"]week['\"]", v, re.I)) \
                    or (k in ("period-type", "period-type-v2") and v == "week"):
                return True
    return False


LONGITUDE_ROLES = frozenset({"[Geographical].[Longitude]"})
POINT_MARKS = frozenset({"Circle", "Shape", "Square"})
# The aggregations a measure on Measure Values is shown with.
AGGREGATE_DERIVATIONS = frozenset({"Sum", "Avg", "Count", "CountD", "Min", "Max", "Attribute", "User"})
ENCODING_CHANNELS = frozenset({
    "color", "size", "text", "lod", "tooltip", "shape", "path",
    "wedge-size",       # the measure that sizes a pie's slices
})
# The Marks card's names for the channels, as Tableau shows them.
MARKS_SHELVES = {"color": "Color", "size": "Size", "text": "Label", "lod": "Detail",
                 "tooltip": "Tooltip", "shape": "Shape", "path": "Path", "wedge-size": "Angle"}

DATASOURCE_ATTRS = frozenset({
    "name", "caption", "inline", "version", "hasconnection", "formatted-name",
    "source-platform",
})
COLUMN_ATTRS = frozenset({
    "name", "caption", "datatype", "role", "type", "aggregation",
    "default-format", "hidden", "param-domain-type", "value", "semantic-role",
    "datatype-customized",
    "alias",                # a parameter's display text for its current value
    "user:auto-column",     # "numrec": Tableau's own Number of Records field
    "user:unnamed",         # a calculation typed straight onto a shelf
    "aggregate-role-from",  # a geographic role built from another field
    # Settings of the data pane and the editor. None changes a number.
    "folder-name", "auto-hidden", "default-role", "default-type", "approximate-count",
    "user:SplitFieldIndex", "user:SplitFieldOrigin",    # a field made by Split
    "user:agg-type", "user:base-field", "user:ui-builder", "user-datatype",
    "visual-totals", "default-value-field", "source-field",
    "parent-model", "is-adhoc-cluster",                 # read below: a cluster blocks
})
INSTANCE_ATTRS = frozenset({
    "column", "derivation", "name", "pivot", "type",
    "visual-totals", "aggregation-param",
    "forecast-column-base", "forecast-column-type", "is-adhoc-cluster",  # read below: these block
})
RELATION_ATTRS = frozenset({
    "type", "name", "table", "connection", "join",
    "all", "include-siblings", "is-recursive", "path",  # read below: all="true" is a union
})
FILTER_ATTRS = frozenset({
    "class", "column", "context", "filter-group", "included-values",
    "logical-table-scoped",     # a data source filter on one table of a relationship model
    "kind",                 # read below: only "hide" is known
    "first-period", "last-period", "period-type", "period-type-v2",
    "include-future", "include-null",
})
GROUPFILTER_ATTRS = frozenset({
    "function", "level", "member", "from", "to", "count", "end", "units",
    "expression", "user:op",
    "direction",            # the order of a Top N filter's ranking
})
EXTRACT_ATTRS = frozenset({"enabled", "count", "units", "object-id", "id", "user-specific"})

# BigQuery connection settings. The first set is read. The second is known
# and never read. Anything else is reported by name only (TEK-N003).
BQ_READ = frozenset({
    "class", "CATALOG", "EXECCATALOG", "project", "schema",
    "connection-dialect", "one-time-sql",
})
BQ_NEVER_READ = frozenset({
    "authentication", "username", "password", "server", "server-oauth",
    "workgroup-auth-mode", "REDIRECT_URI", "SCOPE",
    "odbc-connect-string-extras", "query-band-spec", "port", "dbname",
    "name", "caption", "table", "sslmode",
})

ZONE_CONTAINERS = frozenset({"layout-basic", "layout-flow"})
ZONE_KNOWN = frozenset({
    "worksheet", "container", "filter", "paramctrl", "text", "title", "empty",
    "color", "size", "shape", "map", "highlighter",
}) | ZONE_CONTAINERS
ZONE_LEFT_OUT = frozenset({"bitmap", "web", "dashboard-object", "extension"})


# --------------------------------------------------------------------------
# Reading names
# --------------------------------------------------------------------------

def _name(raw: str) -> str:
    if raw.startswith(USER_NS):
        return "user:" + raw[len(USER_NS):]
    if raw.startswith(XML_NS):
        return "xml:" + raw[len(XML_NS):]
    return raw


def _split_fcp(raw: str):
    m = _FCP.match(raw)
    return (m.group(3), m.group(2) == "true") if m else (raw, None)


def tag(el) -> str:
    return _split_fcp(_name(el.tag))[0]


def kids(el) -> list:
    """Child elements as (tag, element). Where both forms of a feature-prefixed
    tag are present, the ".true..." form wins."""
    named = [(c, *_split_fcp(_name(c.tag))) for c in el if isinstance(c.tag, str)]
    has_true = {base for _, base, variant in named if variant is True}
    return [(base, c) for c, base, variant in named
            if not (variant is False and base in has_true)]


def attrs(el) -> dict:
    plain, on, off = {}, {}, {}
    for k, v in el.attrib.items():
        base, variant = _split_fcp(_name(k))
        (on if variant is True else off if variant is False else plain)[base] = v
    return {**off, **plain, **on}


def bracket_parts(s: str) -> list:
    """"[a].[b]" -> ["a", "b"]. "]]" inside brackets is a literal "]"."""
    parts, i = [], 0
    while i < len(s or ""):
        if s[i] == "[":
            j, buf = i + 1, []
            while j < len(s):
                if s[j] == "]":
                    if j + 1 < len(s) and s[j + 1] == "]":
                        buf.append("]")
                        j += 2
                        continue
                    break
                buf.append(s[j])
                j += 1
            parts.append("".join(buf))
            i = j + 1
        else:
            i += 1
    return parts


def unbracket(s: str | None) -> str | None:
    if s is None:
        return None
    parts = bracket_parts(s)
    return parts[-1] if parts else s


def _ref(parts: list) -> dict | None:
    if not parts:
        return None
    if len(parts) >= 2 and parts[-2] == OBJECT_ID:
        return {"datasource": parts[-3] if len(parts) >= 3 else None, "name": parts[-1]}
    if len(parts) == 1:
        return {"datasource": None, "name": parts[0]}
    return {"datasource": parts[-2], "name": parts[-1]}


def field_ref(s: str | None) -> dict | None:
    """"[datasource].[instance]" -> {"datasource", "name"}."""
    return _ref(bracket_parts(s or ""))


def _colours(rule) -> list:
    """The colours a style rule gives a field: each value's ("map"), or a
    number's gradient, by Tableau's name for it or colour by colour."""
    out = []
    for t, e in kids(rule):
        a = attrs(e)
        if t != "encoding" or a.get("attr") != "color" or not a.get("field"):
            continue
        ref = field_ref(a["field"])
        one = {"field": ref["name"] if ref else a["field"].strip("[]")}
        if a.get("type") == "palette":
            one["map"] = [[b.text or "", m.get("to")] for m in e.iter() if tag(m) == "map" and m.get("to")
                          for b in m.iter() if tag(b) == "bucket"]
        elif a.get("type") in ("interpolated", "custom-interpolated"):
            stops = [(c.text or "").strip() for c in e.iter() if tag(c) == "color"]
            one["ramp"] = {k: a[k] for k in ("palette", "center", "min", "max", "num-steps", "reverse", "symmetric")
                           if a.get(k)} | ({"stops": stops} if stops else {})
        else:
            continue
        if a.get("include-totals") == "true":
            one["totals"] = True
        out.append(one)
    return out


def _number(x) -> float | None:
    try:
        n = float(x)
    except (TypeError, ValueError):
        return None
    return n if abs(n) < 1e300 else None        # "nan" and "inf" are no numbers either


_DAY = re.compile(r"#(\d{4}-\d\d-\d\d)(?: (\d\d:\d\d:\d\d))?#")


def _axis_of(e) -> dict | None:
    """How a style rule sets an axis: its range, its scale, whether it runs
    backwards, and whether it is drawn over the axis before it ("fold", a
    dual axis). "index": which one, for a field that is on a shelf twice."""
    a = attrs(e)
    ref = field_ref(a.get("field"))
    if a.get("attr") != "space" or not ref or a.get("projection"):
        return None
    out = {"field": ref["name"], "index": int(a["class"]) if (a.get("class") or "").isdigit() else 0}
    out |= {k: True for k, name in (("fold", "fold"), ("sync", "synchronized"), ("reverse", "reverse")) if a.get(name) == "true"}
    if a.get("major-show") == "false":
        out["quiet"] = True             # no tick marks, and so no numbers
    if a.get("scale") == "log":
        out["log"] = True
    if a.get("domain-expand") == "false":
        out["no_zero"] = True
    kind = a.get("range-type") or ""
    if kind == "independent":
        out["alone"] = True
    for k, kinds in (("min", ("fixed", "fixedmin")), ("max", ("fixed", "fixedmax"))):
        end = _day(a.get(k)) or _number(a.get(k))
        if kind in kinds and end is not None:
            out[k] = end
    return out


def _day(x) -> str | None:
    """A date as a workbook has it, #2014-09-30#, with its time if it has one."""
    day = _DAY.fullmatch(x or "")
    return " ".join(filter(None, day.groups())) if day else None


# What a reference line may be worked out with, and over.
_LINES = {"average", "median", "min", "max", "sum", "total", "constant", "stdev", "quantiles"}
_OVER = {"per-cell": "cell", "per-pane": "pane", "per-table": "table"}


def _line_of(e) -> dict | None:
    """A reference line, a side of a band, a distribution or a box plot. None
    for one the page does not draw, as a confidence interval."""
    a = attrs(e)
    axis, value, how = field_ref(a.get("axis-column")), field_ref(a.get("value-column")), a.get("formula")
    if whisker := a.get("boxplot-whisker-type"):
        how = "box"                     # its formula says nothing
    if how not in _LINES | {"box"} or a.get("scope") not in _OVER or not axis or not value:
        return None
    out = {"id": a.get("id") or "", "axis": axis["name"], "value": value, "how": how, "scope": _OVER[a["scope"]],
           "label": a.get("label-type") or "none"}
    part = "percentage" if a.get("percentage-bands") == "true" else "factor"
    steps = [_number(attrs(v).get(part)) for t, v in kids(e) if t == "reference-line-value"]
    if how == "box":
        # Whiskers go to the last mark within 1.5 times the box, or, the one
        # other choice Tableau has, to the last mark.
        out |= {"far": whisker != "standard", "alone": a.get("boxplot-mark-exclusion") == "true", "label": "none"}
        steps = []
    elif how == "constant":
        out["at"] = _day(a.get("value")) or _number(a.get("value"))
    elif how == "quantiles":
        out["tiles"] = _int(a.get("tile-count"))
    elif steps or how == "stdev":
        out["steps"] = sorted(steps) if None not in steps else None
    if None in out.values() or not out.get("steps", True) or not 2 <= out.get("tiles", 2) <= 100 \
            or (steps and (part == "factor") != (how == "stdev")):
        return None
    if out["label"] == "custom":
        out["words"] = a.get("label") or ""
    if a.get("paired-id"):
        out["pair"] = a["paired-id"]
    if a.get("type") == "population":
        out["population"] = True
    return out | {k: True for k, name in (("below", "fill-below"), ("above", "fill-above"), ("symmetric", "symmetric"))
                  if a.get(name) == "true"}


_FITS = {"linear", "log", "exp", "power", "polynomial"}


def _trend_of(e) -> dict | None:
    """A trend line, or None for one the page does not draw."""
    a = attrs(e)
    fit, degree = a.get("fit"), _int(a.get("degree"))
    if fit not in _FITS or fit == "polynomial" and not 2 <= (degree or 0) <= 8:
        return None
    out = {"fit": fit} | ({"degree": degree} if fit == "polynomial" else {})
    # One line for all colours; through zero; the range it is likely to be in.
    out |= {k: True for k, name in (("one", "exclude-color"), ("zero", "exclude-intercept"), ("likely", "enable-confidence-bands"))
            if a.get(name) == "true"}
    apart = [r["name"] for t, x in kids(e) if t == "excluded-factors" for _t, c in kids(x) if (r := field_ref((c.text or "").strip()))]
    return out | ({"without": apart} if apart else {})


_LINK = re.compile(r"[?&](%5B[^=]*?)~s0=<(.*?)~na>")


def _names(text: str | None) -> list:
    """The names in a list with commas between; a comma in one is escaped."""
    return [x.replace("\\,", ",") for x in re.findall(r"(?:\\,|[^,])+", text or "")]


def _action_of(e) -> dict | None:
    """A "filter" or "highlight" action from a dashboard's sheets, or None
    for any other. links, fields: those its author named, or None for all."""
    parts = dict(kids(e))
    src, cmd = attrs(parts["source"]) if "source" in parts else {}, parts.get("command")
    does = {"tsc:tsl-filter": "filter", "tsc:brush": "highlight"}.get(attrs(cmd).get("command")) if cmd is not None else None
    if not does or src.get("type") != "sheet":
        return None
    ps = {attrs(x).get("name"): attrs(x).get("value") for t, x in kids(cmd) if t == "param"}
    starts = attrs(parts["activation"]) if "activation" in parts else {}
    out = {"dashboard": src.get("dashboard"), "sheet": src.get("worksheet"), "target": ps.get("target"),
           "except": [attrs(x).get("name") for t, x in kids(parts["source"]) if t == "exclude-sheet"],
           "without": _names(ps.get("exclude"))}
    if does == "highlight":
        special = ps.get("special-fields")
        fields = None if special == "all" else _names(ps.get("field-captions"))
        if not ps.get("target") or special not in (None, "all", "date-time") or not (special or fields):
            return None
        return {"does": does, **out, "on": "hover" if starts.get("type") == "on-hover" else "select",
                "fields": fields, **({"dates": True} if special == "date-time" else {})}
    links = None
    if ps.get("special-fields") != "all":
        said = attrs(parts["link"]).get("expression", "") if "link" in parts else ""
        links = [{"to": to["name"], "from": (field_ref(of) or {}).get("name") or of}
                 for x, of in _LINK.findall(said) if (to := field_ref(unquote(x)))]
    if not ps.get("target") or links == []:
        return None
    return {"does": does, **out, "links": links, "clear": "none" if ps.get("on-empty") == "none"
            else "all" if starts.get("auto-clear") == "true" else "keep"}


def _is_chosen(el) -> bool:
    """Whether a click had chosen something when the workbook was saved."""
    return any(attrs(g).get("function") not in ("level-members", "crossjoin", "union")
               for g in el.iter() if tag(g) == "groupfilter")


_SIZE = re.compile(r"[1-9]\d{0,2}(?:\.\d+)?")


def _runs(el, sizes: bool = False) -> list:
    """Formatted text: its pieces, with what is bold or italic."""
    out = []
    for r in el.iter():
        if tag(r) != "run" or not r.text:
            continue
        a = attrs(r)
        text = r.text.replace("\u00c6\n", "\n").replace("\u00c6", "\n")       # Tableau's mark for a line's end
        out.append({"text": text, **{k: True for k in ("bold", "italic") if a.get(k) == "true"},
                    **({"size": float(a["fontsize"])} if sizes and _SIZE.fullmatch(a.get("fontsize") or "") else {}),
                    **({"align": a["fontalignment"]} if a.get("fontalignment") else {})})
    return out


def _sort(s) -> dict:
    out = {"kind": tag(s), "settings": {k: v for k, v in sorted(attrs(s).items())},
           "order": [b.text or "" for b in s.iter("bucket")]}
    if any(tag(x) == "sort-filter-info" for x in s.iter()):
        out["filtered"] = True          # by one column of a crosstab only
    return out


def shelf(text: str) -> dict:
    """A rows or cols shelf: its fields in order, and the operators between them."""
    text = text or ""
    fields, operators, chain = [], set(), []
    joined, i = False, 0

    def flush():
        if chain:
            fields.append(_ref(list(chain)))
            chain.clear()

    while i < len(text):
        c = text[i]
        if c == "[":
            j = i + 1
            while j < len(text):
                if text[j] == "]":
                    if text[j + 1:j + 2] == "]":
                        j += 2
                        continue
                    break
                j += 1
            name = bracket_parts(text[i:j + 1])[0] if j < len(text) else text[i + 1:]
            if not joined:
                flush()
            chain.append(name)
            joined = False
            i = j + 1
        elif c == "." and chain and text[i + 1:i + 2] == "[":
            joined = True
            i += 1
        else:
            if c in "/*+":
                operators.add(c)
            flush()
            joined = False
            i += 1
    flush()
    return {"text": text, "fields": fields, "operators": sorted(operators)}


_MEMBER_NUMBER = re.compile(r"-?\d+(\.\d*)?([eE][+-]?\d+)?")


def member(raw: str | None) -> dict:
    """A filter value as Tableau writes it. Numbers stay text, to keep every digit."""
    raw = raw or ""
    if raw == "%null%":
        return {"raw": raw, "type": "null", "value": None}
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        # Tableau escapes characters inside the quotes with a backslash, as
        # in "P\#LE3008" for P#LE3008. The value is the text without them.
        return {"raw": raw, "type": "string", "value": re.sub(r"\\(.)", r"\1", raw[1:-1])}
    if len(raw) >= 3 and raw[0] == "#" and raw[-1] == "#":
        return {"raw": raw, "type": "date", "value": raw[1:-1]}
    if raw in ("true", "false"):
        return {"raw": raw, "type": "boolean", "value": raw == "true"}
    if _MEMBER_NUMBER.fullmatch(raw):
        # Tableau writes a whole real number with a bare point ("3."):
        # the value is "3.0", a literal every reader takes.
        value = re.sub(r"\.(?=[eE]|$)", ".0", raw)
        return {"raw": raw, "type": "number", "value": value}
    return {"raw": raw, "type": "unknown", "value": raw}


def _map_of(ws: dict, refs: list, instances: dict, datasources: dict) -> tuple[dict | None, str | None]:
    """A worksheet drawn as a map -> ({kind, level, geo, mark}, None); a map
    this version cannot draw -> (None, why); not a map -> (None, None).

    Tableau draws a map when its generated Latitude and Longitude are on the
    rows and columns, with the places on Detail (or colour, or labels), and
    from real latitude and longitude columns in the same way."""
    def role(ref):
        inst = instances.get((ref["datasource"], ref["name"]))
        ds = datasources.get(ref["datasource"]) or {}
        name = inst["column"] if inst else ref["name"]
        col = next((c for c in ds.get("columns", []) if c["name"] == name), None)
        return (col or {}).get("semantic_role"), (inst or {}).get("derivation")

    shelves = [r for r in ws["rows"]["fields"] + ws["cols"]["fields"] if r]
    generated = {r["name"] for r in refs if r and r["name"] in GENERATED_GEO_FIELDS}
    # Tableau 2020 and later keep a filled map's outlines as a geometry
    # encoding of "Geometry (generated)": a filled map, whatever the mark.
    outlines = any(pane.get("geometry") for pane in ws["panes"])
    marks = {"Multipolygon" if pane.get("geometry") else pane["mark"] for pane in ws["panes"]}
    on_shelves = [role(r)[0] for r in shelves]
    real = set(on_shelves) & (LATITUDE_ROLES | LONGITUDE_ROLES)
    if not generated and not real and not marks & MAP_MARKS and not outlines:
        return None, None
    generated.discard("Geometry (generated)")
    if len(ws["panes"]) > 1 and len(marks) > 1:
        return None, "a map with layers of different marks"
    mark = marks.pop() if len(marks) == 1 else None
    if mark not in MAP_MARKS | POINT_MARKS | {"Automatic"}:
        return None, f"a map with {(mark or 'mixed').lower()} marks"
    if real:
        # Real latitude and longitude: points where the data says.
        lat = [r for r, ro in zip(shelves, on_shelves, strict=True) if ro in LATITUDE_ROLES]
        lon = [r for r, ro in zip(shelves, on_shelves, strict=True) if ro in LONGITUDE_ROLES]
        if len(lat) != 1 or len(lon) != 1 or len(shelves) != 2 or generated:
            return None, "a map with other fields on rows or columns"
        return {"kind": "points", "level": "xy", "geo": [], "lat": lat[0], "lon": lon[0], "mark": mark}, None
    if {r["name"] for r in shelves} != {"Latitude (generated)", "Longitude (generated)"}:
        return None, "a map with other fields on rows or columns"
    if any(r and (r["name"].startswith("clct:") or role(r)[1] == "Collect") for r in refs):
        return None, "a map of shapes from a spatial file"
    geo, other = [], set()
    for r in refs:
        if not r or r["name"] in GENERATED_GEO_FIELDS:
            continue
        ro, derivation = role(r)
        if ro in COUNTRY_ROLES | STATE_ROLES | CITY_ROLES and derivation in (None, "None"):
            if r not in geo:
                geo.append(r)
        elif ro and ro.startswith("[") and ro not in LATITUDE_ROLES | LONGITUDE_ROLES:
            other.add(ro.split("]")[0].strip("["))
    if other:
        return None, f"a map of places of kind {', '.join(sorted(other))}"
    cities = [r for r in geo if role(r)[0] in CITY_ROLES]
    states = [r for r in geo if role(r)[0] in STATE_ROLES]
    countries = [r for r in geo if role(r)[0] in COUNTRY_ROLES]
    if len(cities) > 1 or len(states) > 1 or len(countries) > 1 or not geo:
        return None, ("a map with several countries, states or cities fields" if geo
                      else "a map whose places have no geographic role (country, state or city)")
    # The finest place is drawn; the others say where to look for it.
    level = "city" if cities else "us_state" if states else "country"
    levels = ["city"] * len(cities) + ["us_state"] * len(states) + ["country"] * len(countries)
    return {"kind": "places", "level": level, "geo": cities + states + countries, "levels": levels,
            "mark": mark}, None


def _draws(ws: dict) -> bool:
    """Whether a worksheet has anything on its shelves. One with filters
    alone is a blank sheet in Tableau."""
    return bool(ws["rows"]["fields"] or ws["cols"]["fields"]
                or any(pane["encodings"] or pane.get("geometry") for pane in ws["panes"]))


def _combined_value(raw: str | None) -> dict | None:
    """A value of a combined field, ("House","Private room"), as the text
    Tableau shows for it: House, Private room. None for any other value."""
    if not re.fullmatch(r'\("[^"]*"(,"[^"]*")+\)', raw or ""):
        return None
    return {"raw": raw, "type": "string", "value": ", ".join(re.findall(r'"([^"]*)"', raw))}


def _formula_text(value: str) -> str:
    """Text as a Tableau formula writes it: a quote inside is written twice."""
    return '"' + value.replace('"', '""') + '"'


def _int(s):
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# The parser
# --------------------------------------------------------------------------

class Parser:
    def __init__(self):
        self.flags: list = []

    # -- flags and the allowlist --------------------------------------------

    def flag(self, code: str, scope: dict, path: str, detail: str = "") -> None:
        self.flags.append({"code": code, "severity": CATALOGUE[code].kind,
                           "scope": dict(scope), "path": path, "detail": detail})

    def take(self, el, known, scope, path, also=()) -> dict:
        """The element's settings. One this parser does not know is flagged."""
        a = attrs(el)
        for k in sorted(a):
            if k not in known and k not in also and not k.startswith("xml:"):
                self.flag("TEK-F002", scope, path, f"{tag(el)}@{k}")
        return a

    def each(self, el, spec: dict, scope, path) -> None:
        """Run the handler for each child. A child with no handler is flagged."""
        for t, child in kids(el):
            handler = spec.get(t)
            if handler is None:
                self.flag("TEK-F001", scope, path, t)
            elif handler is not IGNORE:
                handler(child)

    # -- workbook -------------------------------------------------------------

    def workbook(self, root) -> dict:
        a = attrs(root)
        st = {
            "workbook": {
                "version": a.get("version"),
                "original_version": a.get("original-version"),
                "source_build": a.get("source-build"),
                "source_platform": a.get("source-platform"),
                "features": [],
            },
            "datasources": [], "parameters": [], "worksheets": [],
            "dashboards": [], "shared_views": [], "hidden_sheets": [], "cards": {}, "tabs": [], "current_pages": {},
            "blend_links": [], "actions": [], "highlights": [],
        }
        p = "workbook"

        def manifest(el):
            st["workbook"]["features"] = sorted({t for t, _ in kids(el)})

        def datasources(el):
            self.each(el, {"datasource": lambda d: self._datasource(d, st, p + "/datasources")},
                      WORKBOOK, p + "/datasources")

        def worksheets(el):
            self.each(el, {"worksheet": lambda w: st["worksheets"].append(
                self._worksheet(w, p + "/worksheets"))}, WORKBOOK, p + "/worksheets")

        def dashboards(el):
            self.each(el, {"dashboard": lambda d: st["dashboards"].append(
                self._dashboard(d, p + "/dashboards"))}, WORKBOOK, p + "/dashboards")

        def windows(el):
            for t, w in kids(el):
                if t != "window":
                    self.flag("TEK-F001", WORKBOOK, p + "/windows", t)
                    continue
                wa = attrs(w)
                if wa.get("name"):
                    st["tabs"].append(wa["name"])       # the tabs, from the left
                if wa.get("hidden") == "true" and wa.get("name"):
                    st["hidden_sheets"].append(wa["name"])
                # The filters and parameters shown beside a sheet, in order.
                st["cards"][wa.get("name")] = [ref["name"] for c in w.iter() if tag(c) == "card"
                                               and attrs(c).get("type") in ("filter", "parameter")
                                               and (ref := field_ref(attrs(c).get("param")))]
                # The page a worksheet with pages showed when it was saved.
                buckets = [b.text for vp in w.findall("viewpoint") for cp in vp.findall("current-page")
                           for mb in cp.findall("multibucket") for b in mb.findall("bucket")]
                if wa.get("name") and len(buckets) == 1:
                    st["current_pages"][wa["name"]] = buckets[0]

        def datagraph(el):
            # Tableau's wiring of a value to a part of the page: an axis
            # title written from a parameter (look only), or a dashboard
            # zone shown or hidden by one (TEK-N014). Other kinds of node
            # are not known.
            for node in el.iter():
                kind = node.tag.split("...")[-1]
                if kind.endswith("-node") and kind not in ("single-value-field-node", "axis-title-node"):
                    if kind == "dashboard-zone-visibility-node":
                        self.flag("TEK-N014", WORKBOOK, p + "/datagraph", "dynamic zone visibility")
                    else:
                        self.flag("TEK-F001", WORKBOOK, p + "/datagraph", kind)

        def blend_links(el):
            # Blend links the author drew between fields of different names
            # (Data > Edit Blend Relationships). Fields of one name link
            # without one.
            for r in el.findall("datasource-relationship"):
                ra = attrs(r)
                for m in r.iter("map"):
                    ma = attrs(m)
                    src, tgt = field_ref(ma.get("key")), field_ref(ma.get("value"))
                    if src and tgt:
                        st["blend_links"].append({"source": ra.get("source"), "target": ra.get("target"),
                                                  "from": src, "to": tgt})

        def actions(el):
            left: dict = {}
            for t, x in kids(el):
                if not t.endswith("action"):
                    continue            # the fields the actions name
                one = _action_of(x) if t == "action" else None
                if one:
                    st["highlights" if one.pop("does") == "highlight" else "actions"].append(one)
                else:
                    cmd = next((attrs(c).get("command") for k, c in kids(x) if k == "command"), None)
                    what = {"nav-action": "go to a sheet", "edit-parameter-action": "change a parameter",
                            "edit-group-action": "change a set"}.get(t) or (
                        "highlight" if cmd == "tsc:brush" else "filter from a data source"
                        if cmd == "tsc:tsl-filter" else "open a web page")
                    left[what] = left.get(what, 0) + 1
            if left:
                self.flag("TEK-N008", WORKBOOK, p + "/actions",
                          ", ".join(f"{what} ({n})" for what, n in sorted(left.items())))

        def shared_views(el):
            self.each(el, {"shared-view": lambda v: st["shared_views"].append(
                self._shared_view(v, p + "/shared-views"))}, WORKBOOK, p + "/shared-views")

        self.each(root, {
            "document-format-change-manifest": manifest,
            "preferences": IGNORE, "repository-location": IGNORE,
            "thumbnails": IGNORE, "mapsources": IGNORE, "style": IGNORE,
            "style-theme": IGNORE,      # the workbook's colour theme
            "external": IGNORE,         # embedded custom shape images
            # Blends are read worksheet by worksheet, extensions
            # zone by zone (TEK-N002); device layouts and the execution graph
            # change no query.
            "datasource-relationships": blend_links, "referenced-extensions": IGNORE,
            "data-orientation": IGNORE, "datagraph": datagraph,
            "datasources": datasources, "worksheets": worksheets,
            "dashboards": dashboards, "windows": windows, "actions": actions,
            "shared-views": shared_views,
        }, WORKBOOK, p)
        self._week_starts(st, a.get("locale"), root)
        return st

    def _week_starts(self, st, locale, root) -> None:
        """A data source with no week start of its own starts the week as
        Tableau then does: by the workbook's locale, else the computer's
        (help: Date Properties for a Data Source). The computer's is not in
        the file: Sunday, Tableau's English (US) default, with a note
        (TEK-N015) when the workbook uses weeks."""
        start = week_start_of(locale)
        assumed = False
        for ds in st["datasources"]:
            if not ds["date_options"].get("start_of_week"):
                ds["date_options"]["start_of_week"] = start or "sunday"
                assumed = assumed or start is None
        if assumed and _uses_weeks(root):
            self.flag("TEK-N015", WORKBOOK, "workbook", "Sunday")

    # -- data sources -----------------------------------------------------------

    def _datasource(self, el, st: dict, path: str, provided_file: str | None = None):
        a0 = attrs(el)
        name = a0.get("name") or a0.get("formatted-name") or ""
        scope = {"kind": "datasource", "name": name}
        p = f"{path}/datasource[{name}]"
        a = self.take(el, DATASOURCE_ATTRS, scope, p)

        if name == "Parameters" and a.get("hasconnection") == "false":
            self.each(el, {
                "column": lambda c: st["parameters"].append(self._parameter(c, p)),
                "aliases": IGNORE, "layout": IGNORE, "style": IGNORE,
                "semantic-values": IGNORE, "folders-common": IGNORE,
            }, scope, p)
            return None

        ds = {
            "name": name, "caption": a.get("caption"),
            "connection": {"class": None, "connections": [], "relation": None,
                           "published": None, "calculations": []},
            "columns": [], "metadata": [], "column_map": [],
            "extract": None, "filters": [], "object_graph": None,
            "date_options": {}, "groups": [], "action_fields": [],
            "geo_defaults": {}, "default_sorts": [], "colours": [],
            "provided_file": provided_file,
            "repository_id": None,
        }

        def group(g):
            ga = attrs(g)
            gname = unbracket(ga.get("name")) or ""
            if ga.get("user:auto-column") == "sheet_link":
                # Not a set or a group the author made. Tableau adds one of
                # these for each dashboard action and tooltip link.
                ds["action_fields"].append(gname)
                return
            if ga.get("user:auto-column") in ("exclude", "include"):
                # "Exclude" or "Keep Only" on marks: the combinations are in
                # the sheet's filter, which is read there (DESIGN.md v0.10).
                # The group itself only names the fields.
                return
            formula = self._combined_formula(g, ds)
            if formula is not None:
                self._group_column(ds, gname, ga, formula, p, "string")
                return
            formula = self._set_formula(g, {"kind": "column", "datasource": name, "name": gname}, p + "/group")
            if formula is not None:
                # A set that lists its members: membership is a formula.
                self._group_column(ds, gname, ga, formula, p, "boolean")
                return
            ds["groups"].append(gname)
            self.flag("TEK-F025", {"kind": "column", "datasource": name, "name": gname},
                      p + "/group", "group or set")

        def calendar(c):
            # "Gregorian" (the usual one) or "ISO8601", whose years hold
            # whole weeks.
            kind = (c.text or "").strip().lower()
            if kind == "iso8601":
                ds["date_options"]["calendar"] = kind
            elif kind != "gregorian":
                self.flag("TEK-F001", scope, p, "default-calendar-type")

        def date_options(d):
            da = self.take(d, {"start-of-week", "fiscal-year-start"}, scope, p + "/date-options")
            ds["date_options"].update({k.replace("-", "_"): v for k, v in sorted(da.items())})
            # The week start goes into SQL as WEEK(SUNDAY): only a day's name.
            start = (ds["date_options"].get("start_of_week") or "").lower()
            if start in WEEKDAYS:
                ds["date_options"]["start_of_week"] = start
            else:
                ds["date_options"].pop("start_of_week", None)

        def default_sort(s):
            # A field's own order, on every sheet that does not sort it.
            ds["default_sorts"].append(_sort(s))

        def semantic_values(sv):
            # Edit Locations' fixed country and state: the place a city
            # map's names are looked for in when the view does not say.
            def one(v):
                va = self.take(v, {"key", "value"}, scope, p + "/semantic-values")
                key = (va.get("key") or "")
                if key in ("[Country].[Name]", "[State].[Name]"):
                    val = va.get("value")
                    ds["geo_defaults"][key[1:key.index("]")].lower()] = (
                        None if val in (None, "%null%") else val.strip('"'))
            self.each(sv, {"semantic-value": one}, scope, p + "/semantic-values")

        def repository(r):
            # Only the published name. The server address is never read.
            ds["repository_id"] = attrs(r).get("id")

        self.each(el, {
            "connection": lambda c: self._connection(c, ds, scope, p + "/connection"),
            "column": lambda c: ds["columns"].append(self._column(c, name, p)),
            "extract": lambda x: self._extract(x, ds, scope, p + "/extract"),
            "filter": lambda f: ds["filters"].append(self._filter(f, scope, p + "/filter")),
            "group": group,
            "object-graph": lambda g: self._object_graph(g, ds, scope, p + "/object-graph"),
            "date-options": date_options,
            "default-calendar-type": calendar,
            "repository-location": repository,
            "aliases": IGNORE, "layout": IGNORE,
            "style": lambda st: ds["colours"].extend(x for _t, rule in kids(st) for x in _colours(rule)),
            "semantic-values": semantic_values, "folders-common": IGNORE, "folder": IGNORE,
            "drill-paths": IGNORE, "sort": default_sort,
            "default-sorts": lambda ss: [default_sort(c) for _t, c in kids(ss)],
            "field-sort-info": IGNORE,  # the order of fields in the data pane
            "mapped-images": IGNORE,    # pictures used as mark shapes
            "analytic-model": IGNORE,   # a cluster's model: its field blocks where used
            "document-format-change-manifest": IGNORE,  # in data source files
            "datasource-dependencies": IGNORE, "column-instance": IGNORE,
        }, scope, p)

        # A data source filter "scoped" to one logical table filters that
        # table only. With one table that is the whole data source; with
        # several it would need the relationships' own way of filtering.
        objects = (ds["object_graph"] or {}).get("objects") or []
        if len(objects) > 1 and any(attrs(f).get("logical-table-scoped") == "true" for f in el.findall("filter")):
            self.flag("TEK-F012", scope, p + "/filter", "a data source filter on one table of several")
        st["datasources"].append(ds)
        return ds

    def _connection(self, el, ds: dict, scope, p: str) -> None:
        a = attrs(el)
        cls = a.get("class", "")
        conn = ds["connection"]
        conn["class"] = cls
        body = {
            "relation": lambda r: conn.update(relation=self._relation(r, scope, p + "/relation")),
            "metadata-records": lambda m: self._metadata(m, ds, scope, p + "/metadata-records"),
            "cols": lambda c: self._column_map(c, ds, scope, p + "/cols"),
            "calculations": lambda c: self._connection_calculations(c, ds, scope, p + "/calculations"),
            "refresh": IGNORE,          # the history of extract refreshes
        }
        if cls == "federated":
            def named(ncs):
                for t, nc in kids(ncs):
                    if t != "named-connection":
                        self.flag("TEK-F001", scope, p + "/named-connections", t)
                        continue
                    nc_name = attrs(nc).get("name")
                    for t2, inner in kids(nc):
                        if t2 != "connection":
                            self.flag("TEK-F001", scope, p + "/named-connections", t2)
                            continue
                        conn["connections"].append(self._inner_connection(inner, nc_name, scope, p))
            self.each(el, {"named-connections": named, **body}, scope, p)
        elif cls == "bigquery":
            conn["connections"].append(self._inner_connection(el, None, scope, p))
            self.each(el, body, scope, p)
        elif cls == "sqlproxy":
            conn["published"] = {"name": a.get("dbname"),
                                 "friendly_name": a.get("server-ds-friendly-name")}
        else:
            conn["connections"].append({"name": None, "class": cls})
            self.flag("TEK-F010", scope, p, cls)

    def _inner_connection(self, el, nc_name, scope, p: str) -> dict:
        a = attrs(el)
        cls = a.get("class", "")
        out = {"name": nc_name, "class": cls}
        if cls != "bigquery":
            self.flag("TEK-F010", scope, p, cls)
            return out
        unknown = sorted(k for k in a if k not in BQ_READ and k not in BQ_NEVER_READ)
        if unknown:
            self.flag("TEK-N003", scope, p, ", ".join(unknown))
        out.update({
            "project": a.get("CATALOG") or a.get("project"),
            "billing_project": a.get("EXECCATALOG"),
            "dataset": a.get("schema"),
            "dialect": a.get("connection-dialect"),
        })
        if (a.get("one-time-sql") or "").strip():
            self.flag("TEK-F014", scope, p)
        if a.get("connection-dialect") not in (None, "", "google-sql"):
            self.flag("TEK-F015", scope, p, a.get("connection-dialect"))
        return out

    def _relation(self, el, scope, p: str) -> dict:
        a = self.take(el, RELATION_ATTRS, scope, p)
        if a.get("all") == "true":
            self.flag("TEK-F016", scope, p, "all the files in a folder")
        typ = a.get("type", "")
        r = {"type": typ, "name": a.get("name")}
        if typ == "table":
            r.update(table=a.get("table"), table_parts=bracket_parts(a.get("table") or ""),
                     connection=a.get("connection"))
            self.each(el, {"columns": IGNORE}, scope, p)
        elif typ == "text":
            # Kept exactly as stored. Tableau writes "<<" and ">>" for literal
            # angle brackets here; stage 4 decodes them.
            sql = el.text or ""
            # Read as stage 4 reads it: "<<" is a literal "<", not the start
            # of a parameter.
            params = sorted({f"[Parameters].[{m.group(1)}]" for m in re.finditer(
                r"<<|>>|<\[Parameters\]\.\[([^\]]+)\]>", sql) if m.group(1)})
            r.update(sql_raw=sql, connection=a.get("connection"), parameters=params)
            if params:
                self.flag("TEK-N007", scope, p, str(len(params)))
            self.each(el, {"columns": IGNORE}, scope, p)
        elif typ == "join":
            r.update(join=a.get("join"), clauses=[], relations=[])
            self.each(el, {
                "clause": lambda c: r["clauses"].append(self._clause(c, scope, p + "/clause")),
                "relation": lambda c: r["relations"].append(self._relation(c, scope, p + "/relation")),
            }, scope, p)
        elif typ == "collection":
            r["relations"] = []
            self.each(el, {"relation": lambda c: r["relations"].append(
                self._relation(c, scope, p + "/relation"))}, scope, p)
        elif typ == "pivot":
            r.update(self._pivot(el, scope, p))
        else:
            self.flag("TEK-F016", scope, p, typ)
        return r

    def _pivot(self, el, scope, p: str) -> dict:
        """A pivot (columns to rows): the column that names each turned
        column, the column that holds its value, and the columns turned, in
        the order Tableau lists them, each as (table, column, label).
        Anything not read here flags TEK-F016, so the sheet stays blocked."""
        out = {"names_column": None, "values_column": None, "values_type": None,
               "pivoted": [], "relations": []}
        declared, labels, fields = {}, None, None
        ok = True

        def columns(c):
            for t, col in kids(c):
                a = self.take(col, {"name", "datatype"}, scope, p + "/columns")
                if t == "column" and a.get("name"):
                    declared[a["name"]] = a.get("datatype")

        def tag(c):
            nonlocal labels
            a = self.take(c, {"name"}, scope, p + "/tag")
            out["names_column"] = a.get("name")
            labels = [unbracket(attrs(v).get("name") or "") for t, v in kids(c) if t == "value"]

        def groups(c):
            nonlocal fields, ok
            found = [g for t, g in kids(c) if t == "group"]
            if len(found) != 1:
                ok = False
                return
            out["values_column"] = attrs(found[0]).get("name")
            fields = [bracket_parts(attrs(f).get("name") or "") for t, f in kids(found[0]) if t == "field"]

        self.each(el, {
            "columns": columns, "tag": tag, "groups": groups,
            "relation": lambda c: out["relations"].append(self._relation(c, scope, p + "/relation")),
        }, scope, p)
        if not ok or labels is None or fields is None or len(labels) != len(fields) or not fields \
                or out["names_column"] not in declared or out["values_column"] not in declared \
                or out["names_column"] == out["values_column"] or len(out["relations"]) != 1 \
                or any(len(f) != 2 or not label for f, label in zip(fields, labels, strict=True)):
            self.flag("TEK-F016", scope, p, "pivot")
            return out
        out["values_type"] = declared[out["values_column"]]
        out["pivoted"] = [{"table": f[0], "column": f[1], "label": label}
                          for f, label in zip(fields, labels, strict=True)]
        return out

    def _clause(self, el, scope, p: str) -> dict:
        a = self.take(el, {"type"}, scope, p)
        out = {"type": a.get("type"), "expressions": []}
        self.each(el, {"expression": lambda e: out["expressions"].append(
            self._expression(e, scope, p))}, scope, p)
        return out

    def _expression(self, el, scope, p: str) -> dict:
        a = self.take(el, {"op"}, scope, p + "/expression")
        out = {"op": a.get("op"), "args": []}
        self.each(el, {"expression": lambda e: out["args"].append(
            self._expression(e, scope, p))}, scope, p + "/expression")
        return out

    def _metadata(self, el, ds: dict, scope, p: str) -> None:
        keep = {"remote-name", "local-name", "parent-name", "local-type", "object-id"}
        for t, rec in kids(el):
            if t != "metadata-record":
                self.flag("TEK-F001", scope, p, t)
                continue
            if attrs(rec).get("class") != "column":
                continue
            row = {k.replace("-", "_"): (c.text or "").strip()
                   for k, c in kids(rec) if k in keep}
            for k in ("local_name", "parent_name", "object_id"):
                if k in row:
                    row[k] = unbracket(row[k])
            ds["metadata"].append(row)

    def _column_map(self, el, ds: dict, scope, p: str) -> None:
        def one(m):
            a = self.take(m, {"key", "value"}, scope, p + "/map")
            ds["column_map"].append({"column": unbracket(a.get("key")),
                                     "source": bracket_parts(a.get("value") or "")})
        self.each(el, {"map": one}, scope, p)

    def _connection_calculations(self, el, ds: dict, scope, p: str) -> None:
        def one(c):
            a = self.take(c, {"column", "formula"}, scope, p)
            ds["connection"]["calculations"].append(
                {"column": unbracket(a.get("column")), "formula": a.get("formula")})
        self.each(el, {"calculation": one}, scope, p)

    def _extract(self, el, ds: dict, scope, p: str) -> None:
        a = self.take(el, EXTRACT_ATTRS, scope, p)
        if a.get("user-specific") not in (None, "false"):
            self.flag("TEK-F002", scope, p, "extract@user-specific")
        ex = {"enabled": a.get("enabled") == "true", "filters": []}
        # The extract's own connection points at the embedded data file. It is
        # never opened and nothing about it is read.
        self.each(el, {
            "connection": IGNORE, "refresh": IGNORE,
            "filter": lambda f: ex["filters"].append(self._filter(f, scope, p + "/filter")),
        }, scope, p)
        ds["extract"] = ex

    def _object_graph(self, el, ds: dict, scope, p: str) -> None:
        """Tableau's relationships (2020.2 and later): the tables, and how
        each pair is related. Stage 4 builds them (DESIGN.md 7.5); anything
        not read here blocks every worksheet on the data source."""
        objects, relationships = [], []
        readable = True

        def read_objects(o):
            nonlocal readable
            for t, c in kids(o):
                if t != "object":
                    self.flag("TEK-F001", scope, p + "/objects", t)
                    continue
                ca = attrs(c)
                # The live table; an extract's copy has a properties of its own.
                live = [props for _t, props in kids(c)
                        if _t == "properties" and attrs(props).get("context") in (None, "")]
                rels = [attrs(r).get("name") for props in live for tt, r in kids(props) if tt == "relation"]
                if len(rels) != 1 or any(_t != "properties" for _t, _ in kids(c)):
                    readable = False
                objects.append({"id": ca.get("id"), "caption": ca.get("caption"),
                                "relation": rels[0] if len(rels) == 1 else None})

        def read_relationships(r):
            nonlocal readable
            for t, c in kids(r):
                if t != "relationship":
                    self.flag("TEK-F001", scope, p + "/relationships", t)
                    continue
                rel = {"first": None, "second": None, "expression": None}
                for tt, x in kids(c):
                    if tt == "expression":
                        rel["expression"] = self._expression(x, scope, p + "/relationships")
                    elif tt == "first-end-point":
                        rel["first"] = attrs(x).get("object-id")
                    elif tt == "second-end-point":
                        rel["second"] = attrs(x).get("object-id")
                    else:
                        readable = False    # performance options and the like: not read yet
                if None in rel.values() or attrs(c):
                    readable = False
                relationships.append(rel)

        self.each(el, {"objects": read_objects, "relationships": read_relationships}, scope, p)
        ds["object_graph"] = {
            "objects": sorted(objects, key=lambda o: (o["id"] or "", o["caption"] or "")),
            "relationships": relationships,
        }
        if (len(objects) > 1 or relationships) and not readable:
            self.flag("TEK-F012", scope, p, f"{len(objects)} tables, in a form not read")

    # -- columns and parameters ---------------------------------------------------

    def _group_column(self, ds: dict, name: str, a: dict, formula: str, p: str, datatype: str) -> None:
        """A set or a combined field, as the calculated field it stands for."""
        col = {"name": name, "caption": a.get("caption"), "datatype": datatype,
               "role": "dimension", "type": "nominal", "aggregation": None,
               "default_format": None, "hidden": False, "semantic_role": None,
               "auto_column": None, "formula": formula, "functions": [], "references": [],
               "lod": [], "aliases": [], "set": datatype == "boolean", "table_calcs": []}
        self._scan_formula(col, {"kind": "column", "datasource": ds["name"], "name": name}, p + "/group")
        ds["columns"].append(col)

    @staticmethod
    def _combined_formula(g, ds: dict) -> str | None:
        """A combined field (Create > Combined Field): its fields' values with
        ", " between them. None for anything else, and for fields that are
        not text, whose values Tableau writes in their own formats."""
        roots = [c for t, c in kids(g) if t == "groupfilter"]
        if len(roots) != 1 or attrs(roots[0]).get("function") != "crossjoin":
            return None
        parts = [attrs(c) for _t, c in kids(roots[0])]
        levels = [a.get("level") or "" for a in parts]
        kinds = {f"[{c['name']}]": c["datatype"] for c in ds["columns"]} \
            | {f"[{m.get('local_name')}]": m.get("local_type") for m in ds["metadata"]}
        if any(a.get("function") != "level-members" for a in parts) or len(parts) < 2 \
                or any(kinds.get(x) != "string" for x in levels):
            return None
        return " + \", \" + ".join(f"IFNULL({x}, \"Null\")" for x in levels)

    def _set_formula(self, g, scope, p: str) -> str | None:
        """A set that lists the values in it (or the ones left out) as the
        formula for its membership: TRUE in, FALSE out, as Tableau's In/Out.
        None for any other set (Top N, a condition, a combination of sets)."""
        roots = [c for t, c in kids(g) if t == "groupfilter"]
        if len(roots) != 1 or any(t != "groupfilter" for t, _ in kids(g)):
            return None
        root = roots[0]
        levels = {attrs(e).get("level") for e in root.iter() if attrs(e).get("level")}
        fns = {attrs(e).get("function") for e in root.iter()}
        if fns == {"empty-level"} and len(levels) <= 1:
            # A set with nothing in it, as a set action starts with. Its
            # field is written as the "member".
            field = levels.pop() if levels else attrs(root).get("member") or ""
            return f"NOT ISNULL({field}) AND ISNULL({field})" if field.startswith("[") else None
        field = levels.pop() if len(levels) == 1 else None
        top_fn = attrs(root).get("function")
        if top_fn in ("union", "intersection", "except") and fns <= {top_fn, "reference"}:
            # A set made of other sets: in A or B, in A and B, in A and not B.
            refs = [attrs(c).get("field") for t, c in kids(root) if t == "groupfilter"]
            if len(refs) < 2 or not all(r and r.startswith("[") for r in refs) \
                    or (top_fn == "except" and len(refs) != 2):
                return None
            joiner = {"union": " OR ", "intersection": " AND "}.get(top_fn)
            return joiner.join(refs) if joiner else f"{refs[0]} AND NOT {refs[1]}"
        if top_fn == "filter" and field and attrs(root).get("expression"):
            # A set by a condition on a total: the values for which it holds.
            inner = [c for t, c in kids(root) if t == "groupfilter"]
            if len(inner) != 1:
                return None
            rule = self._groupfilter(inner[0], scope, p)
            null_out = rule.get("kind") == "exclude" and not rule.get("ranges") \
                and [m["type"] for m in rule.get("members", [])] == ["null"]
            if rule.get("kind") != "all" and not null_out:
                return None
            return f"__CONDSET({field}, {attrs(root)['expression']}, {1 if null_out else 0})"
        if fns == {"level-members"} and field:
            return f"ISNULL({field}) OR NOT ISNULL({field})"       # every value is in it
        if fns <= {"end", "order", "level-members"} and field:
            # A Top N set: the top values of the field by an expression,
            # worked out after context filters, as a Top N filter is.
            rule = self._groupfilter(roots[0], scope, p)
            if rule.get("kind") != "top" or rule.get("within"):
                return None
            n = f"[Parameters].[{rule['count_parameter']}]" if rule.get("count_parameter") else str(rule["count"])
            highest = 1 if (rule["direction"] == "DESC") == (rule["end"] == "top") else 0
            return f"__TOPSET({field}, {rule['expression']}, {n}, {highest})"
        if field is None or not fns <= {"member", "union", "except", "level-members", "range"}:
            return None
        rule = self._groupfilter(roots[0], scope, p)
        if rule.get("kind") not in ("include", "exclude") or not (rule.get("members") or rule.get("ranges")):
            return None
        tests = []
        for rg in rule.get("ranges") or []:
            ends = [(op, self._formula_value(rg[side])) for side, op in (("from", ">="), ("to", "<="))
                    if rg.get(side)]
            if any(v is None for _op, v in ends):
                return None
            tests.append("(" + " AND ".join(f"{field} {op} {v}" for op, v in ends) + ")")
        values, null = [], False
        for m in rule["members"]:
            if m["type"] == "null":
                null = True
            else:
                values.append(self._formula_value(m))
        if None in values:
            return None
        if values:
            tests.append(f"{field} IN ({', '.join(values)})")
        listed = " OR ".join(tests) or "FALSE"
        inside = rule["kind"] == "include"
        # A Null value is in the set when it is listed (included) or not
        # listed (excluded).
        null_in = "TRUE" if null == inside else "FALSE"
        return (f"IF ISNULL({field}) THEN {null_in} ELSE "
                f"{listed if inside else f'NOT ({listed})'} END")

    @staticmethod
    def _formula_value(m: dict) -> str | None:
        """A saved value as a formula writes it, or None."""
        if m["type"] == "string":
            return _formula_text(m["value"])
        return {"number": m["value"], "date": f"#{m['value']}#"}.get(m["type"])

    def _group_formula(self, c, scope, p: str) -> str | None:
        """A group (Tableau's "categorical bin") as the formula it stands
        for: each group's members get the group's name, and every other value
        keeps its own, or gets the "Other" name if the group has one.
        None when it cannot be written as a formula."""
        a = attrs(c)
        field = a.get("column") or ""
        if not field.startswith("[") or not field.endswith("]"):
            return None
        bins = []
        for tag, b in kids(c):
            if tag != "bin":
                self.flag("TEK-F001", scope, p, tag)
                return None
            ba = attrs(b)
            name = member(ba.get("value"))
            if name["type"] != "string":
                return None
            values, null = [], False
            for vt, v in kids(b):
                if vt != "value":
                    self.flag("TEK-F001", scope, p, vt)
                    return None
                m = _combined_value(v.text) or member(v.text)
                if m["type"] == "null":
                    null = True
                else:
                    values.append(self._formula_value(m))
            if None in values:
                return None
            tests = ([f"{field} IN ({', '.join(values)})"] if values else []) \
                + ([f"ISNULL({field})"] if null else [])
            if tests:
                bins.append((" OR ".join(tests), _formula_text(name["value"])))
        if not bins:
            return None
        other = a.get("default")
        if other is not None:
            m = member(other)
            if m["type"] != "string":
                return None
            other = _formula_text(m["value"])
        parts = [f"{'IF' if i == 0 else 'ELSEIF'} {t} THEN {lab}" for i, (t, lab) in enumerate(bins)]
        return "\n".join(parts) + f"\nELSE {other if a.get('default') is not None else field}\nEND"

    def _column(self, el, ds_name: str, p: str) -> dict:
        name = unbracket(attrs(el).get("name")) or ""
        scope = {"kind": "column", "datasource": ds_name, "name": name}
        pp = f"{p}/column[{name}]"
        a = self.take(el, COLUMN_ATTRS, scope, pp)
        col = {
            "name": name, "caption": a.get("caption"), "datatype": a.get("datatype"),
            "role": a.get("role"), "type": a.get("type"),
            "aggregation": a.get("aggregation"), "default_format": a.get("default-format"),
            "hidden": a.get("hidden") == "true", "semantic_role": a.get("semantic-role"),
            "auto_column": a.get("user:auto-column"),
            "formula": None, "functions": [], "references": [], "lod": [], "table_calcs": [],
            "aliases": [],
        }

        def calculation(c):
            cls = attrs(c).get("class", "")
            if cls == "bin":
                # A numeric bin is an ordinary formula: each value goes to the
                # lower edge of its bin, counted from the peg. The size is a
                # number or a parameter.
                ba = self.take(c, {"class", "formula", "size", "size-parameter", "peg", "decimals"},
                               scope, pp + "/calculation")
                size = ba.get("size-parameter") or ba.get("size")
                peg = ba.get("peg") or "0"
                field = ba.get("formula") or ""
                number = re.compile(r"-?\d+(\.\d+)?")
                if not field or not size or not (number.fullmatch(size) or size.startswith("[Parameters].")) \
                        or not number.fullmatch(peg):
                    self.flag("TEK-F025", scope, pp + "/calculation", "bin")
                    return
                col["formula"] = f"FLOOR(({field} - ({peg})) / ({size})) * ({size}) + ({peg})"
                col["bin"] = float(size) if number.fullmatch(size) else size
                self._scan_formula(col, scope, pp)
                return
            if cls == "categorical-bin":
                formula = self._group_formula(c, scope, pp + "/calculation")
                if formula is None:
                    self.flag("TEK-F025", scope, pp + "/calculation", cls)
                    return
                col["formula"] = formula
                col["group"] = True
                self._scan_formula(col, scope, pp)
                return
            if cls != "tableau":
                self.flag("TEK-F001", scope, pp + "/calculation", f"calculation class {cls}")
                return
            ca = self.take(c, {"class", "formula", "scope-isolation"}, scope, pp + "/calculation")
            if ca.get("scope-isolation") not in (None, "false"):
                # Only "false" has been seen, on ordinary calculations.
                self.flag("TEK-F002", scope, pp + "/calculation", "calculation@scope-isolation")
            col["formula"] = ca.get("formula") or ""
            self._scan_formula(col, scope, pp)
            self.each(c, {"table-calc": lambda t: col["table_calcs"].append(
                self.table_calc(t, scope, pp + "/calculation/table-calc"))},
                scope, pp + "/calculation")

        def aliases(al):
            def one(x):
                xa = self.take(x, {"key", "value"}, scope, pp + "/aliases")
                col["aliases"].append({"key": xa.get("key"), "value": xa.get("value")})
            self.each(al, {"alias": one}, scope, pp + "/aliases")
            col["aliases"].sort(key=lambda x: (x["key"] or "", x["value"] or ""))

        if a.get("is-adhoc-cluster") == "true":
            self.flag("TEK-F025", scope, pp, "a cluster")
        spec = {"calculation": calculation, "aliases": aliases, "desc": IGNORE,
                "semantic-values": IGNORE}      # place names for maps
        if "param-domain-type" in attrs(el):
            # A worksheet's copy of a parameter repeats the parameter's range or
            # list of values. The parameter itself is read from the workbook.
            spec.update({"range": IGNORE, "members": IGNORE})
        self.each(el, spec, scope, pp)
        return col

    def table_calc(self, t, scope, path: str) -> dict:
        """How a table calculation is worked out: the settings stage 4 reads
        (DESIGN.md 7.4). Whether they can be built is decided there."""
        a = self.take(t, {"ordering-type", "ordering-field", "type", "aggregation", "rank-options",
                          "diff-options", "field", "from", "to", "window-options",
                          "level-address"}, scope, path)
        tc = {"ordering": a.get("ordering-type"), "ordering_field": field_ref(a.get("ordering-field")),
              "type": a.get("type"), "aggregation": a.get("aggregation"),
              "rank": a.get("rank-options"), "diff": a.get("diff-options"),
              "nested": a.get("field"),
              "other": sorted(k for k in ("from", "to", "window-options", "level-address") if k in a),
              "from": a.get("from"), "to": a.get("to"), "window": a.get("window-options"),
              "level": field_ref(a.get("level-address")), "order": [], "address": []}

        def order(o):
            tc["order"].append(field_ref(self.take(o, {"field"}, scope, path + "/order").get("field")))

        def address(ad):
            def value(v):
                self.take(v, set(), scope, path + "/address/value")
                tc["address"].append((v.text or "").strip())
            self.each(ad, {"value": value}, scope, path + "/address")
        self.each(t, {"order": order, "address": address}, scope, path)
        return tc

    def _scan_formula(self, col: dict, scope, pp: str) -> None:
        s = formula.scan(col["formula"])
        col["functions"] = list(s.functions)
        col["references"] = [{"qualifier": q, "name": n} for q, n in s.fields]
        col["lod"] = list(s.lod)
        fns = set(s.functions)
        hit = sorted(fns & (formula.TABLE_CALC_FUNCTIONS - formula.TABLE_CALC_BUILT))
        if hit:
            self.flag("TEK-F020", scope, pp, ", ".join(hit))
        hit = sorted(fns & formula.USER_FUNCTIONS)
        if hit:
            self.flag("TEK-F026", scope, pp, ", ".join(hit))
        hit = sorted(f for f in fns if f.startswith("RAWSQL"))
        if hit:
            self.flag("TEK-F027", scope, pp, ", ".join(hit))

    def _parameter(self, el, p: str) -> dict:
        name = unbracket(attrs(el).get("name")) or ""
        scope = {"kind": "column", "datasource": "Parameters", "name": name}
        pp = f"{p}/column[{name}]"
        a = self.take(el, COLUMN_ATTRS, scope, pp)
        par = {"name": name, "caption": a.get("caption"), "datatype": a.get("datatype"),
               "domain": a.get("param-domain-type"), "value": a.get("value"),
               "default_format": a.get("default-format"), "range": None, "members": []}

        def rng(r):
            ra = self.take(r, {"min", "max", "granularity"}, scope, pp + "/range")
            par["range"] = {k: ra.get(k) for k in ("min", "max", "granularity")}

        def members(ms):
            def one(m):
                ma = self.take(m, {"value", "alias"}, scope, pp + "/members")
                par["members"].append({"value": member(ma.get("value")), "alias": ma.get("alias")})
            self.each(ms, {"member": one}, scope, pp + "/members")

        # A parameter's "calculation" only repeats its current value.
        self.each(el, {"calculation": IGNORE, "range": rng, "members": members,
                       "aliases": IGNORE, "desc": IGNORE}, scope, pp)
        return par

    # -- filters ------------------------------------------------------------------

    def _filter(self, el, scope, p: str) -> dict:
        a = attrs(el)
        ui = {k: a[k] for k in sorted(a) if k.startswith("user:ui-")}
        self.take(el, FILTER_ATTRS, scope, p, also=ui)
        cls = a.get("class", "")
        f = {"class": cls, "column": a.get("column"), "field": field_ref(a.get("column")),
             "context": a.get("context") == "true", "group": a.get("filter-group"),
             "ui": ui, "kind": "unsupported"}
        if (f["field"] or {}).get("name", "").startswith("Action ("):
            # A field Tableau made for a dashboard action: set by a click.
            if _is_chosen(el):
                self.flag("TEK-N010", scope, p)
            f["kind"] = "action"
            return f
        if cls == "categorical":
            roots = []

            def preset(ps):
                kind = self.take(ps, {"type"}, scope, p + "/preset").get("type")
                if kind == "last-values":
                    # The saved value is replaced by the latest one when the
                    # workbook opens: the query keeps the latest value instead.
                    f["latest"] = True
                else:
                    self.flag("TEK-F002", scope, p, f"preset@type={kind}")

            self.each(el, {"groupfilter": roots.append, "preset": preset, "target": IGNORE}, scope, p)
            if len(roots) == 1:
                f.update(self._groupfilter(roots[0], scope, p + "/groupfilter"))
            elif not roots and f["field"]:
                # A filter with no rule: a set on the Filters shelf, keeping
                # its members ("Show members in set"). Stage 4 refuses it on
                # anything but a set.
                f["kind"] = "in_set"
            else:
                self.flag("TEK-F021", scope, p, f"{len(roots)} rules in one filter")
        elif cls == "quantitative":
            f.update(kind="range", included_values=a.get("included-values"), min=None, max=None)
            self.each(el, {"target": IGNORE,
                           "min": lambda m: f.update(min=(m.text or "").strip()),
                           "max": lambda m: f.update(max=(m.text or "").strip())}, scope, p)
        elif cls == "relative-date":
            f.update(kind="relative_date",
                     period_type=a.get("period-type-v2") or a.get("period-type"),
                     first_period=a.get("first-period"), last_period=a.get("last-period"),
                     include_future=a.get("include-future"), include_null=a.get("include-null"))
            self.each(el, {"target": IGNORE}, scope, p)
        else:
            self.flag("TEK-F021", scope, p, f"filter class {cls}")
        kind = a.get("kind")
        if kind == "hide":
            # Hide removes marks without changing other numbers: here, the
            # same rows as excluding the values.
            if f["kind"] != "exclude":
                self.flag("TEK-F021", scope, p, "hide on a filter that is not an exclusion")
        elif kind is not None:
            self.flag("TEK-F002", scope, p, f"filter@kind={kind}")
        return f

    def _tuples(self, el, scope, p: str) -> dict | None:
        """Combinations of values of several fields -> {levels, boxes}: each
        box is {level: [members]} (or None for any value of that field), and
        a row is in the set when some box holds all its values. None when the
        rule is another kind."""
        def boxes(e):
            a = attrs(e)
            self.take(e, GROUPFILTER_ATTRS, scope, p, also={k for k in a if k.startswith("user:ui-")})
            fn, lvl = a.get("function"), a.get("level")
            ch = [c for t, c in kids(e) if t == "groupfilter"]
            if fn == "member" and not ch and lvl:
                m = member(a.get("member"))
                return None if m["type"] == "unknown" else [{unbracket(lvl): [m]}]
            if fn == "level-members" and not ch and lvl:
                return [{unbracket(lvl): None}]
            if fn in ("union", "crossjoin") and ch:
                parts = [boxes(c) for c in ch]
                if any(x is None for x in parts):
                    return None
                if fn == "union":
                    return [b for x in parts for b in x]
                out = [{}]
                for x in parts:
                    if any(set(r) & set(b) for r in out for b in x):
                        return None         # the same field twice in one combination
                    out = [r | b for r in out for b in x]
                return out
            return None

        got = boxes(el)
        if not got:
            return None
        levels = sorted({lvl for b in got for lvl in b})
        if len(levels) < 2:
            return None
        return {"levels": levels, "boxes": got}

    def _top(self, end, order, scope, p: str) -> dict | None:
        """Top or bottom N of a field's values, ranked by an expression:
        the one form of Top N filter this version migrates."""
        a, o = attrs(end), attrs(order)
        self.take(order, GROUPFILTER_ATTRS, scope, p,
                  also={k for k in o if k.startswith("user:ui-")})
        inner = [c for t, c in kids(order) if t == "groupfilter"]
        for t, _ in kids(order):
            if t != "groupfilter":
                self.flag("TEK-F001", scope, p, t)
        if len(inner) != 1:
            return None
        within = None
        if attrs(inner[0]).get("function") == "level-members" and not kids(inner[0]):
            self.take(inner[0], GROUPFILTER_ATTRS, scope, p,
                      also={k for k in attrs(inner[0]) if k.startswith("user:ui-")})
        else:
            # The top values among those chosen on the General tab.
            chosen = self._groupfilter(inner[0], scope, p)
            if chosen.get("kind") not in ("include", "exclude") or chosen.get("ranges") \
                    or not chosen.get("members"):
                return None
            within = {"kind": chosen["kind"], "members": chosen["members"]}
        count = a.get("count") or ""
        count_parameter = None
        if count.startswith("[Parameters].["):
            count_parameter = unbracket(bracket_parts(count)[-1])
        elif not re.fullmatch(r"\d+", count):
            return None
        if a.get("units") != "records" or a.get("end") not in ("top", "bottom") \
                or o.get("direction") not in ("ASC", "DESC") or not o.get("expression"):
            return None
        return {"kind": "top", "end": a["end"], "direction": o["direction"],
                "count": int(count) if count_parameter is None else None,
                "count_parameter": count_parameter, "expression": o["expression"],
                "within": within}

    def _groupfilter(self, el, scope, p: str) -> dict:
        a = attrs(el)
        ui = {k for k in a if k.startswith("user:ui-")}
        self.take(el, GROUPFILTER_ATTRS, scope, p, also=ui)
        fn = a.get("function", "")
        children = [c for t, c in kids(el) if t == "groupfilter"]
        for t, _ in kids(el):
            if t != "groupfilter":
                self.flag("TEK-F001", scope, p, t)

        if "user:ui-action-filter" in a:
            if _is_chosen(el):
                self.flag("TEK-N010", scope, p)
            return {"kind": "action"}
        if fn == "member" and not children:
            m = member(a.get("member"))
            if m["type"] == "unknown":
                self.flag("TEK-F021", scope, p, "a filter value in a form not understood")
            return {"kind": "include", "members": [m], "ranges": []}
        if fn == "range" and not children:
            # Values from one to another, both kept, on a discrete field.
            lo, hi = member(a.get("from")) if "from" in a else None, member(a.get("to")) if "to" in a else None
            if (lo and lo["type"] == "unknown") or (hi and hi["type"] == "unknown") or not (lo or hi):
                self.flag("TEK-F021", scope, p, "a range in a form not understood")
                return {"kind": "unsupported", "function": fn}
            return {"kind": "include", "members": [], "ranges": [{"from": lo, "to": hi}]}
        if fn == "empty-level" and not children:
            # The field's Null: "exclude Null" is except(all, empty-level).
            return {"kind": "include", "members": [member("%null%")], "ranges": []}
        if fn == "level-members" and not children:
            return {"kind": "all"}
        if fn == "crossjoin" and children and all(
                attrs(c).get("function") == "level-members" and not kids(c) for c in children):
            # Every value of each field, in every combination: no limit.
            return {"kind": "all"}
        if fn in ("crossjoin", "union") and any(attrs(c).get("function") == "crossjoin" or
                                                 attrs(c).get("level") != attrs(children[0]).get("level")
                                                 for c in children):
            # Combinations of values of several fields, as "Keep Only" on
            # marks of a chart with two dimensions makes them.
            tuples = self._tuples(el, scope, p)
            if tuples is not None:
                return {"kind": "tuples", "mode": "include", **tuples}
        if fn == "filter" and a.get("expression") and len(children) == 1:
            # Keep the values for which a formula holds (the Condition tab),
            # among those chosen on the General tab, if any were.
            inner = self._groupfilter(children[0], scope, p)
            if inner.get("kind") == "all":
                return {"kind": "condition", "expression": a["expression"]}
            if inner.get("kind") in ("include", "exclude"):
                return {"kind": "condition", "expression": a["expression"],
                        "within": {"kind": inner["kind"], "members": inner["members"],
                                   "ranges": inner.get("ranges", [])}}
        if fn == "union" and children:
            members, ranges = [], []
            for c in children:
                inner = self._groupfilter(c, scope, p)
                if inner.get("kind") != "include":
                    return {"kind": "unsupported", "function": fn}
                members.extend(inner["members"])
                ranges.extend(inner.get("ranges", []))
            return {"kind": "include",
                    "members": sorted(members, key=lambda m: m["raw"]), "ranges": ranges}
        if fn == "except" and len(children) == 2 \
                and attrs(children[0]).get("function") == "crossjoin":
            # "Exclude" on marks of a chart with several dimensions: every
            # combination except the ones listed.
            every = self._tuples(children[0], scope, p)
            gone = self._tuples(children[1], scope, p)
            if every is not None and gone is not None \
                    and all(v is None for box in every["boxes"] for v in box.values()) \
                    and set(gone["levels"]) <= set(every["levels"]):
                return {"kind": "tuples", "mode": "exclude", "levels": every["levels"],
                        "boxes": gone["boxes"]}
            self.flag("TEK-F021", scope, p, "an exclusion of combinations in a form not understood")
            return {"kind": "unsupported", "function": fn}
        if fn == "except" and len(children) == 2 \
                and attrs(children[0]).get("function") == "level-members":
            self.take(children[0], GROUPFILTER_ATTRS, scope, p,
                      also={k for k in attrs(children[0]) if k.startswith("user:ui-")})
            inner = self._groupfilter(children[1], scope, p)
            if inner.get("kind") == "include":
                return {"kind": "exclude", "members": inner["members"], "ranges": inner.get("ranges", [])}
            return {"kind": "unsupported", "function": fn}
        if fn == "end" and len(children) == 1 \
                and attrs(children[0]).get("function") == "order":
            top = self._top(el, children[0], scope, p)
            if top is not None:
                return top
        self.flag("TEK-F021", scope, p, f"filter rule {fn}")
        return {"kind": "unsupported", "function": fn}

    # -- worksheets ---------------------------------------------------------------

    def _view(self, el, scope, p: str) -> dict:
        view = {"datasources": [], "instances": [], "dependency_columns": [],
                "filters": [], "slices": [], "aggregated": None, "sorts": []}

        def datasources(d):
            def one(x):
                xa = self.take(x, {"name", "caption"}, scope, p + "/datasources")
                view["datasources"].append(xa.get("name"))
            self.each(d, {"datasource": one}, scope, p + "/datasources")

        def dependencies(d):
            ds_name = self.take(d, {"datasource"}, scope, p + "/datasource-dependencies").get("datasource")
            dp = p + "/datasource-dependencies"

            def instance(ci):
                ca = self.take(ci, INSTANCE_ATTRS, scope, dp + "/column-instance")
                if ca.get("forecast-column-type") or ca.get("forecast-column-base"):
                    self.flag("TEK-F032", scope, dp + "/column-instance")
                if ca.get("is-adhoc-cluster") == "true":
                    self.flag("TEK-F025", scope, dp + "/column-instance", "a cluster")
                inst = {"datasource": ds_name, "name": unbracket(ca.get("name")),
                        "column": unbracket(ca.get("column")),
                        "derivation": ca.get("derivation"), "type": ca.get("type"),
                        "pivot": ca.get("pivot")}
                if ca.get("visual-totals"):
                    inst["total_using"] = ca["visual-totals"]       # "Total using": of the marks, not the rows
                inst["table_calcs"] = []
                self.each(ci, {"table-calc": lambda t: inst["table_calcs"].append(
                    self.table_calc(t, scope, dp + "/column-instance/table-calc"))},
                    scope, dp + "/column-instance")
                if inst["derivation"] not in SUPPORTED_DERIVATIONS:
                    self.flag("TEK-F022", scope, dp + "/column-instance",
                              str(inst["derivation"]))
                view["instances"].append(inst)

            self.each(d, {
                "column": lambda c: view["dependency_columns"].append(
                    (ds_name, self._column(c, ds_name or "", "workbook/datasources/datasource[%s]" % ds_name))),
                "column-instance": instance,
                "style": IGNORE,
            }, scope, dp)

        def slices(s):
            self.each(s, {"column": lambda c: view["slices"].append(field_ref(c.text or ""))},
                      scope, p + "/slices")

        def aggregation(g):
            view["aggregated"] = self.take(g, {"value"}, scope, p + "/aggregation").get("value") == "true"

        def sort(s):
            # Sorting changes the order of what is shown, never a number.
            view["sorts"].append(_sort(s))

        def shelf_sorts(ss):
            for _t, c in kids(ss):
                sort(c)

        self.each(el, {
            "datasources": datasources, "datasource-dependencies": dependencies,
            "filter": lambda f: view["filters"].append(self._filter(f, scope, p + "/filter")),
            "slices": slices, "aggregation": aggregation,
            "sort": sort, "manual-sort": sort, "computed-sort": sort,
            "shelf-sorts": shelf_sorts,
            "mapsources": IGNORE,
            "natural-sort": sort, "alphabetic-sort": sort,
            "single-value-per-nest-shelf-sorts": shelf_sorts, "hide-sort-controls": IGNORE,
            "calcs-on-densified-marks": IGNORE,     # only table calculations read it
        }, scope, p)
        return view

    def _shared_view(self, el, path: str) -> dict:
        name = attrs(el).get("name") or ""
        scope = {"kind": "datasource", "name": name}
        p = f"{path}/shared-view[{name}]"
        self.take(el, {"name"}, scope, p)
        view = self._view(el, scope, p)
        view["datasource"] = name
        return view

    def _worksheet(self, el, path: str) -> dict:
        name = attrs(el).get("name") or ""
        scope = {"kind": "worksheet", "name": name}
        p = f"{path}/worksheet[{name}]"
        self.take(el, {"name", "lock-updates", "lock-quick-filters", "tab-color"}, scope, p)
        ws = {"name": name, "title": None, "view": None, "rows": shelf(""),
              "cols": shelf(""), "panes": [], "pages": [], "formats": [], "colours": [],
              "axis_titles": [], "control_titles": [], "title_runs": [], "axes": [], "shapes": [],
              "unlabelled": [], "unheaded": [], "ground": None}

        def style(st):
            # The sheet's own number formats: of the marks ("cell") and of
            # the axes and headers ("label"); its colours, and the titles
            # its author gave an axis or a filter. The rest is fonts.
            for t, rule in kids(st):
                element = attrs(rule).get("element")
                ws["colours"] += _colours(rule)
                for t2, e in kids(rule):
                    ea = attrs(e)
                    if element in ("refline", "refband", "refboxplot", "trendline") and ea.get("attr") and ea.get("value"):
                        ws.setdefault("line_styles", []).append({"of": element, "id": ea.get("id") or "", "scope": ea.get("scope"),
                                                                 "attr": ea["attr"], "value": ea["value"]})
                    if element == "table" and ea.get("attr") == "background-color" and not ea.get("scope"):
                        ws["ground"] = ea.get("value")
                    if element == "worksheet" and ea.get("attr") == "display-field-labels" and ea.get("value") == "false" \
                            and ea.get("scope") in ("rows", "cols"):
                        ws["unlabelled"].append(ea["scope"])    # no field names over its headers
                    if element in ("header", "label") and ea.get("attr") == "display" and ea.get("value") == "false" \
                            and field_ref(ea.get("field")):
                        ws["unheaded"].append(field_ref(ea["field"])["name"])       # its values are not written
                    if ea.get("attr") == "total-label" and field_ref(ea.get("field")) and ea.get("value"):
                        ws.setdefault("total_labels", []).append(
                            [ea.get("data-class"), field_ref(ea["field"])["name"], ea["value"]])
                    if t2 == "encoding" and element == "axis" and (axis := _axis_of(e)):
                        ws["axes"].append(axis)
                    elif t2 == "encoding" and attrs(e).get("attr") == "shape" and field_ref(attrs(e).get("field")):
                        ws["shapes"].append({"field": field_ref(attrs(e)["field"])["name"], "map": [
                            [b.text or "", m.get("to")] for m in e.iter() if tag(m) == "map" and m.get("to")
                            for b in m.iter() if tag(b) == "bucket"]})
                if element in ("axis", "quick-filter", "parameter-ctrl"):
                    for _t, f in kids(rule):
                        fa = attrs(f)
                        ref = field_ref(fa.get("field"))
                        if ref and fa.get("attr") == "title" and fa.get("value") is not None:
                            ws["axis_titles" if element == "axis" else "control_titles"].append(
                                {"field": ref, "value": fa["value"]})
                        elif ref and element == "axis" and fa.get("attr") == "display" and fa.get("value") == "false":
                            ws["axis_titles"].append({"field": ref, "hidden": True})
                if t != "style-rule" or element not in ("cell", "label"):
                    continue
                for _t, f in kids(rule):
                    fa = attrs(f)
                    if fa.get("attr") == "text-format" and fa.get("value") and field_ref(fa.get("field")) \
                            and not {"scope", "data-class", "id"} & set(fa):
                        ws["formats"].append({"element": element, "field": field_ref(fa["field"]),
                                              "value": fa["value"]})

        def totals(e, side):
            # A grand total after the names on this shelf.
            if attrs(e).get("total") == "true":
                ws.setdefault("totals", {})[side] = True

        def table(t):
            tp = p + "/table"
            self.each(t, {
                "view": lambda v: ws.update(view=self._view(v, scope, tp + "/view")),
                "style": style,
                "panes": lambda ps: self._panes(ps, ws, scope, tp + "/panes"),
                "rows": lambda r: (ws.update(rows=shelf(r.text or "")), totals(r, "rows")),
                "cols": lambda c: (ws.update(cols=shelf(c.text or "")), totals(c, "cols")),
                # A total under each value of these fields.
                "subtotals": lambda t: ws.setdefault("totals", {}).update(within=[
                    f["name"] for c in t if (f := field_ref((c.text or "").strip()))]),
                # The pages shelf: one page at a time, chosen by the viewer.
                "pages": lambda pg: ws.update(pages=[field_ref((c.text or "").strip())
                                                     for t, c in kids(pg) if t == "column"]),
                "page-trail-options": IGNORE,
                # How marks, labels and tooltips look. No number changes.
                "tooltip-style": lambda t: ws.update(no_tooltip=True) if attrs(t).get("tooltip-mode") == "none" else None,
                "mark-labels": IGNORE, "annotations": IGNORE,
                "table-calculations": IGNORE,   # only table calculations read it
                # "Percentage of" in the Analysis menu: a table calculation.
                # "Percentage of" in the Analysis menu: each total as a share
                # of the row's, column's or table's (stage 4).
                "percentages": lambda pc: ws.update(percentages=(
                    attrs(pc).get("mode") if attrs(pc).get("enabled") == "true" else None)),
                # A blend's links switched on or off by hand, by the
                # secondary source's field (DESIGN.md 7.6).
                "join-lod-include-overrides": lambda j: ws.setdefault("link_overrides", {}).setdefault(
                    "include", []).extend(field_ref(c.text) for c in j.findall("column") if c.text),
                "join-lod-exclude-overrides": lambda j: ws.setdefault("link_overrides", {}).setdefault(
                    "exclude", []).extend(field_ref(c.text) for c in j.findall("column") if c.text),
                # Shows empty bins or dates on an axis. No number changes.
                "show-full-range": IGNORE,
                "forecast-specification": lambda f: forecast(f, tp),
            }, scope, tp)

        def forecast(f, tp):
            # Tableau writes these settings even when the forecast is off.
            if attrs(f).get("enabled") != "false":
                self.flag("TEK-F032", scope, tp)

        def layout_options(lo):
            text = "".join(r.text or "" for r in lo.iter("run")).strip()
            ws["title"] = text or None
            for t, c in kids(lo):
                if t == "title":
                    ws["title_runs"] = _runs(c)

        self.each(el, {"table": table, "layout-options": layout_options,
                       "simple-id": IGNORE, "repository-location": IGNORE}, scope, p)
        return ws

    def _panes(self, el, ws: dict, scope, p: str) -> None:
        # Several panes: one per measure axis. Each measure is its own column
        # of the query, so the numbers do not depend on how they are drawn.
        panes = []
        self.each(el, {"pane": panes.append}, scope, p)
        for pane in panes:
            ws["panes"].append(self._pane(pane, scope, p + "/pane"))

    def _pane(self, el, scope, p: str) -> dict:
        out = {"mark": None, "encodings": [], "geometry": None}
        a = attrs(el)
        axis = field_ref(a.get("y-axis-name")) or field_ref(a.get("x-axis-name"))
        if axis:
            out["axis"] = axis["name"]          # the measure whose axis this pane is on
            index = a.get("y-index" if a.get("y-axis-name") else "x-index") or ""
            if index.isdigit() and int(index):
                out["index"] = int(index)       # ... the second time it is on the shelf

        def style(st):
            for t, rule in kids(st):
                if t != "style-rule":
                    continue
                if found := _colours(rule):
                    out.setdefault("colours", []).extend(found)
                if attrs(rule).get("element") == "trendline":
                    out["trend_style"] = {a["attr"]: a["value"] for _t, x in kids(rule)
                                          if (a := attrs(x)).get("attr") and a.get("value")}
                for _t, f in kids(rule):
                    fa = attrs(f)
                    if attrs(rule).get("element") == "mark" and fa.get("attr") == "mark-color" and fa.get("value"):
                        out["colour"] = fa["value"]
                    elif attrs(rule).get("element") == "mark" and fa.get("attr") == "size" and _number(fa.get("value")):
                        out["size"] = _number(fa["value"])
                    elif attrs(rule).get("element") == "mark" and fa.get("attr") == "mark-transparency" \
                            and (fa.get("value") or "").isdigit():
                        out["alpha"] = min(255, int(fa["value"]))
                    elif attrs(rule).get("element") == "mark" and fa.get("attr") == "shape" and fa.get("value"):
                        out["shape"] = fa["value"]
                    elif attrs(rule).get("element") == "mark" and fa.get("attr") == "mark-markers-mode":
                        out["markers"] = fa.get("value")
                    elif str(fa.get("attr")).startswith("mark-labels-") and fa.get("value"):
                        out.setdefault("labels", {})[fa["attr"][len("mark-labels-"):]] = fa["value"]

        def mark(m):
            out["mark"] = self.take(m, {"class"}, scope, p + "/mark").get("class")

        def view(v):
            for t, b in kids(v):
                if t == "breakdown" and attrs(b).get("value") in ("on", "off"):
                    out["stack"] = attrs(b)["value"]        # Stack Marks, set by hand

        def encodings(e):
            for t, c in kids(e):
                if t == "geometry":
                    # A filled map: Tableau's own outlines ("Geometry
                    # (generated)", read in _map_of), or shapes from a
                    # spatial file, which this version does not draw.
                    ref = field_ref(self.take(c, {"column"}, scope, p + "/encodings").get("column"))
                    if ref and ref["name"] == "Geometry (generated)":
                        out["geometry"] = ref
                    else:
                        self.flag("TEK-F024", scope, p + "/encodings", "a map of shapes from a spatial file")
                    continue
                if t not in ENCODING_CHANNELS:
                    self.flag("TEK-F001", scope, p + "/encodings", t)
                    continue
                ca = self.take(c, {"column"}, scope, p + "/encodings")
                out["encodings"].append({"channel": t, "field": field_ref(ca.get("column"))})

        def line(r):
            if one := _line_of(r):
                out.setdefault("lines", []).append(one)
            else:
                self.flag("TEK-N004", scope, p)

        def trend(t):
            if attrs(t).get("enabled") == "false":
                return
            if one := _trend_of(t):
                out["trend"] = one
            else:
                self.flag("TEK-N012", scope, p)

        self.each(el, {
            "view": view, "style": style,
            # The author's own words for a mark's tooltip and its label.
            "customized-tooltip": lambda c: out.update(tooltip_runs=_runs(c)),
            "customized-label": lambda c: out.update(label_runs=_runs(c, sizes=True)),
             "mark": mark, "encodings": encodings,
            # Mark size and which field labels a mark: how it looks, not a number.
            "mark-sizing": lambda z: out.update(as_sized=attrs(z).get("mark-sizing-setting") == "marks-scaling-off"),
            "label-data": IGNORE,
            "reference-line": line,
            "trendline": trend,
            "dropline": IGNORE,         # lines from a mark to the axis on hover
        }, scope, p)
        return out

    # -- dashboards -----------------------------------------------------------------
    # A dashboard is layout. Its zones do not change any number, so zone
    # settings are read by name and the rest is skipped without a flag.

    def _dashboard(self, el, path: str) -> dict:
        a = attrs(el)
        name = a.get("name") or ""
        scope = {"kind": "dashboard", "name": name}
        p = f"{path}/dashboard[{name}]"
        db = {"name": name, "type": a.get("type"), "size": {}, "zones": [], "title_runs": []}
        if a.get("type") == "storyboard":
            self.flag("TEK-N009", scope, p)

        def size(s):
            sa = attrs(s)
            db["size"] = {k: sa[k] for k in sorted(sa)
                          if k in ("minwidth", "minheight", "maxwidth", "maxheight", "sizing-mode")}

        def zones(z):
            for t, c in kids(z):
                if t == "zone":
                    self._zone(c, db, scope, p, 0, None)

        self.each(el, {
            "size": size, "zones": zones,
            "devicelayouts": lambda _d: self.flag("TEK-N001", scope, p),
            "style": IGNORE, "simple-id": IGNORE, "datasources": IGNORE,
            "datasource-dependencies": IGNORE,
            "layout-options": lambda lo: db.update(title_runs=next(
                (_runs(c) for t, c in kids(lo) if t == "title"), [])),
            "repository-location": IGNORE,
        }, scope, p)
        return db

    def _zone(self, el, db: dict, scope, p: str, depth: int, parent) -> None:
        a = attrs(el)
        ztype = a.get("type-v2") or a.get("type")
        if not ztype:
            ztype = "worksheet" if a.get("name") else "container"
        zone = {"id": a.get("id"), "type": ztype, "name": a.get("name"),
                "x": _int(a.get("x")), "y": _int(a.get("y")),
                "w": _int(a.get("w")), "h": _int(a.get("h")),
                "depth": depth, "parent": parent}
        if a.get("show-title") == "false":
            zone["untitled"] = True
        if ztype in ("filter", "paramctrl"):
            zone["field"] = field_ref(a.get("param"))
            zone["mode"] = a.get("mode")
        elif ztype == "layout-flow":
            zone["direction"] = a.get("param")
        elif ztype == "text":
            zone["text"] = "".join(r.text or "" for r in el.iter("run")).strip()
            zone["runs"] = _runs(el)
        if ztype in ZONE_LEFT_OUT or ztype not in ZONE_KNOWN:
            self.flag("TEK-N002", scope, p, ztype)
        db["zones"].append(zone)
        for t, c in kids(el):
            if t == "zone":
                self._zone(c, db, scope, p, depth + 1, a.get("id"))


# --------------------------------------------------------------------------
# Putting the inventory together
# --------------------------------------------------------------------------

def _scope_key(scope: dict) -> tuple:
    return (scope["kind"], scope.get("datasource", ""), scope.get("name", ""))


def _is_bigquery(ds: dict) -> bool:
    classes = [c.get("class") for c in ds["connection"]["connections"]]
    return bool(classes) and all(c == "bigquery" for c in classes)


def build_inventory(loaded, provided=()) -> dict:
    """The inventory for one workbook, plus any data source files given with it."""
    if loaded.kind != "workbook":
        raise BugError("TEK-B001", "build_inventory needs a workbook")
    parser = Parser()
    st = parser.workbook(loaded.root)

    # Data source files downloaded from Tableau Server.
    provided_ds = []
    for item in sorted(provided, key=lambda x: x.file_name):
        holder = {"datasources": [], "parameters": []}
        ds = parser._datasource(item.root, holder, "datasource-file", provided_file=item.file_name)
        if ds is not None:
            ds["sha256"] = item.sha256
            provided_ds.append(ds)

    # Tableau keeps these names unique. Two of the same name means the file
    # is damaged, and every later stage looks things up by name.
    for kind, items in (("data sources", st["datasources"]),
                        ("worksheets", st["worksheets"]),
                        ("dashboards", st["dashboards"])):
        names = [x["name"] for x in items]
        if len(names) != len(set(names)):
            raise StopError("TEK-S005", f"two {kind} share a name")

    datasources = {ds["name"]: ds for ds in st["datasources"]}

    # Columns that only appear in a worksheet's own copy.
    views = [ws["view"] for ws in st["worksheets"] if ws["view"]] + st["shared_views"]
    for view in views:
        for ds_name, col in view.pop("dependency_columns"):
            ds = datasources.get(ds_name)
            if ds is not None and all(c["name"] != col["name"] for c in ds["columns"]):
                ds["columns"].append(col)

    # Published sources: matched to a provided file by their published name.
    for ds in st["datasources"]:
        pub = ds["connection"]["published"]
        if pub is None:
            continue
        matches = [p for p in provided_ds
                   if p["repository_id"] and p["repository_id"] == pub["name"]]
        if len(matches) == 1:
            pub["provided_file"] = matches[0]["provided_file"]
        else:
            pub["provided_file"] = None
            parser.flag("TEK-F011", {"kind": "datasource", "name": ds["name"]},
                        f"workbook/datasources/datasource[{ds['name']}]",
                        pub["name"] or "")

    # A calculation written on the connection gives a field its formula. In
    # real files the field itself often carries none (Number of Records = 1).
    # If both carry one and they disagree, this parser does not know which holds.
    for ds in st["datasources"]:
        for calc in ds["connection"]["calculations"]:
            scope = {"kind": "column", "datasource": ds["name"], "name": calc["column"] or ""}
            path = f"workbook/datasources/datasource[{ds['name']}]/connection/calculations"
            col = next((c for c in ds["columns"] if c["name"] == calc["column"]), None)
            if col is None:
                col = {"name": calc["column"] or "", "caption": None, "datatype": None,
                       "role": None, "type": None, "aggregation": None,
                       "default_format": None, "hidden": False, "semantic_role": None,
                       "auto_column": None, "formula": None, "functions": [],
                       "references": [], "lod": [], "aliases": [], "table_calcs": []}
                ds["columns"].append(col)
            if col["formula"] is None:
                col["formula"] = calc["formula"] or ""
                parser._scan_formula(col, scope, path)
            elif col["formula"].strip() != (calc["formula"] or "").strip():
                parser.flag("TEK-F002", scope, path, "connection calculation")

    for ds in st["datasources"]:
        ds["is_bigquery"] = _is_bigquery(ds) or bool(
            ds["connection"]["published"] and ds["connection"]["published"]["provided_file"])
        if ds["extract"] and ds["extract"]["enabled"] and ds["is_bigquery"]:
            parser.flag("TEK-N005", {"kind": "datasource", "name": ds["name"]},
                        f"workbook/datasources/datasource[{ds['name']}]/extract")

    # Which dashboards show each worksheet.
    shown_on: dict = {}
    for db in st["dashboards"]:
        for z in db["zones"]:
            if z["type"] == "worksheet" and z["name"]:
                shown_on.setdefault(z["name"], set()).add(db["name"])

    # Worksheets: the fields each one depends on, then the flags that reach it.
    used_columns: set = set()
    worksheets = []
    for ws in st["worksheets"]:
        view = ws["view"] or {"datasources": [], "instances": [], "filters": [],
                              "slices": [], "aggregated": None, "sorts": []}
        scope = {"kind": "worksheet", "name": ws["name"]}
        path = f"workbook/worksheets/worksheet[{ws['name']}]"
        in_order = [n for n in view["datasources"] if n and n != "Parameters"]
        ds_names = sorted(in_order)
        blend = None
        if len(ds_names) > 1:
            # A blend: Tableau lists the primary data source first.
            blend = {"primary": in_order[0], "secondaries": in_order[1:],
                     "links": [lk for lk in st["blend_links"]
                               if lk["source"] in ds_names and lk["target"] in ds_names]}
        for n in ds_names:
            if n not in datasources:
                parser.flag("TEK-F030", scope, path, "data source")

        shared_filters = [f for sv in st["shared_views"] if sv["datasource"] in ds_names
                          for f in sv["filters"]]
        shared_instances = [i for sv in st["shared_views"] if sv["datasource"] in ds_names
                            for i in sv["instances"]]
        instances = {(i["datasource"], i["name"]): i
                     for i in view["instances"] + shared_instances}

        # A Top N filter ranks by an expression: it becomes a calculated
        # field of the data source, so it is translated like any other.
        for f in view["filters"] + shared_filters:
            if f.get("kind") not in ("top", "condition") or not f["field"] or "by" in f:
                continue
            ds = datasources.get(f["field"]["datasource"])
            if ds is None:
                continue
            top = f["kind"] == "top"
            name = ("__top_" if top else "__cond_") + hashlib.sha256(f["expression"].encode()).hexdigest()[:12]
            if not any(c["name"] == name for c in ds["columns"]):
                col = {"name": name, "caption": "Top N order" if top else "Filter condition",
                       "datatype": "real" if top else "boolean", "role": "measure",
                       "type": "quantitative", "aggregation": None, "default_format": None,
                       "hidden": True, "semantic_role": None, "auto_column": None,
                       "formula": f["expression"], "functions": [], "references": [], "lod": [],
                       "aliases": [], "table_calcs": []}
                parser._scan_formula(col, {"kind": "column", "datasource": ds["name"], "name": name},
                                     f"{path}/filter")
                ds["columns"].append(col)
            f["by"] = {"datasource": ds["name"], "name": name}

        # A parameter on the Marks card is one value for every mark: it does
        # not split the marks or change a number, only what a mark draws or
        # shows (one color, one label, one line of the tooltip). It is left
        # out of the query, and the report says so (TEK-N016).
        captions = {p["name"]: p["caption"] or p["name"] for p in st["parameters"]}
        panes = []
        for pane in ws["panes"]:
            keep = []
            for e in pane["encodings"]:
                if (e["field"] or {}).get("datasource") == "Parameters":
                    name = e["field"]["name"]
                    parser.flag("TEK-N016", scope, path + "/encodings",
                                f"{captions.get(name, name)} on {MARKS_SHELVES.get(e['channel'], e['channel'])}")
                else:
                    keep.append(e)
            panes.append(dict(pane, encodings=keep))
        ws = dict(ws, panes=panes)

        refs = list(ws["rows"]["fields"]) + list(ws["cols"]["fields"])
        refs += [e["field"] for pane in ws["panes"] for e in pane["encodings"] if e["field"]]
        for f in view["filters"] + shared_filters:
            if f.get("kind") in ("top", "condition"):
                if f.get("by"):
                    refs.append(f["by"])
                if f.get("count_parameter"):
                    refs.append({"datasource": "Parameters", "name": f["count_parameter"]})

        # Measure Values: the measures it shows are the ones the Measure
        # Names filter keeps, in the order of its manual sort if it has one.
        measure_values = None
        names_filter = [f for f in view["filters"] if (f["field"] or {}).get("name") == ":Measure Names"]
        values_wanted = any(r and r["name"] == "Multiple Values" for r in refs)
        # Measures hidden (right-click, Hide) or excluded: a filter of their
        # own beside the one that lists what to show. Tableau shows the
        # list without them, so the list loses them here too.
        # A measure is named by its instance ([sum:x:qk]) or, for a
        # parameter, by the parameter itself.
        gone: set = set()
        hidden = [f for f in names_filter if f["kind"] == "exclude"]
        listing = [f for f in names_filter if f["kind"] != "exclude"]
        if hidden and len(listing) == 1:
            refs_gone = [field_ref(m["value"]) for f in hidden for m in f["members"] if m["type"] == "string"]
            if all(refs_gone):
                gone = {(r["datasource"], r["name"]) for r in refs_gone}
                names_filter = listing

        def shown(r):
            return (r["datasource"], r["name"]) not in gone
        if len(names_filter) == 1 and names_filter[0]["kind"] == "all":
            # "All" keeps every measure: nothing hidden. With Measure Values,
            # those are the measures the view depends on, as Tableau lists them.
            names_filter = []
            if values_wanted:
                filtered = {(f["field"] or {}).get("name") for f in view["filters"]}
                listed = [{"datasource": i["datasource"], "name": i["name"]} for i in view["instances"]
                          if i.get("derivation") in AGGREGATE_DERIVATIONS and i["name"] not in filtered]
                listed = [r for r in listed if shown(r)]
                if listed:
                    measure_values = listed
                    refs += listed
        elif len(names_filter) == 1 and names_filter[0]["kind"] == "include":
            listed = [field_ref(m["value"]) for m in names_filter[0]["members"] if m["type"] == "string"]
            order = next((s["order"] for s in view["sorts"] if s["kind"] == "manual-sort"
                          and field_ref(s["settings"].get("column")) == names_filter[0]["field"]), None)
            if order:
                rank = {field_ref(b.strip('"')).get("name") if field_ref(b.strip('"')) else b: i
                        for i, b in enumerate(order)}
                listed.sort(key=lambda r: rank.get(r["name"] if r else "", len(rank)))
            if listed and all(listed):
                listed = [r for r in listed if shown(r)]
            if listed and all(listed):
                measure_values = listed
                refs += listed
        for f in view["filters"] + shared_filters:
            if f.get("kind") == "tuples" and f["field"]:
                # The filter's own field ("Exclusions (A,B)") is made up by
                # Tableau; the fields it combines are the real ones.
                refs += [{"datasource": f["field"]["datasource"], "name": lvl} for lvl in f["levels"]]
            elif f["field"]:
                refs.append(f["field"])
        refs += [s for s in view["slices"] if s]

        # Pages: one page at a time. Migrated as a choice of one value,
        # starting at the page the workbook was saved on.
        page = None
        if ws["pages"]:
            current = st["current_pages"].get(ws["name"])
            if len(ws["pages"]) == 1 and ws["pages"][0] and current is not None:
                page = {"field": ws["pages"][0], "current": member(current)}
                refs.append(ws["pages"][0])
            else:
                parser.flag("TEK-F031", scope, path, "pages with no saved page" if current is None
                            else "pages of several fields")

        # Measure Names needs a list only with Measure Values. Alone, it tells
        # apart measures already on the shelves (by colour, say), and adds
        # nothing to the query, unless a Measure Names filter hides some of
        # them, which this version does not migrate.
        values_used = any(r and r["name"] == "Multiple Values" for r in refs)
        # Without Measure Values, a Measure Names filter that lists the
        # measures to show hides the others on the shelves (stage 4 drops them).
        names_ok = measure_values is not None if (values_used or names_filter) else True
        fields, params = set(), set()
        for ref in refs:
            if ref["name"] in MEASURE_NAMES_FIELDS:
                if not names_ok:
                    parser.flag("TEK-F023", scope, path, ref["name"])
                continue
            if ref["name"] in GENERATED_GEO_FIELDS:
                continue        # a map: read below
            if ref["datasource"] == "Parameters":
                params.add(ref["name"])
                continue
            owner = datasources.get(ref["datasource"])
            if owner is not None and ref["name"] in owner["action_fields"]:
                continue        # a dashboard action's link, left out (TEK-N010)
            inst = instances.get((ref["datasource"], ref["name"]))
            fields.add((ref["datasource"], inst["column"] if inst else ref["name"]))
        the_map, why = _map_of(ws, refs, instances, datasources)
        if why:
            parser.flag("TEK-F024", scope, path, why)
        if blend:
            blend["overrides"] = {k: [r for r in v if r] for k, v in sorted((ws.get("link_overrides") or {}).items())}
            blend["pairs"] = _blend_pairs(ws, blend, instances, datasources)
            for pr in blend["pairs"]:
                fields.add((pr["secondary"]["datasource"], pr["secondary"]["column"]))

        if the_map and the_map["kind"] == "places":
            # Tableau's "hide unknown places": a filter of its own generated
            # coordinates. A place with none is never drawn here either.
            view["filters"] = [f for f in view["filters"] if not (
                (f.get("field") or {}).get("name") in GENERATED_GEO_FIELDS
                and f.get("included_values") == "non-null")]

        # Follow calculated fields to the fields they use. A field that is
        # neither defined in the data source nor a column of its tables is
        # something this parser did not understand.
        todo = list(fields)
        checked = set()
        while todo:
            ds_name, col_name = todo.pop()
            ds = datasources.get(ds_name)
            col = next((c for c in ds["columns"] if c["name"] == col_name), None) if ds else None
            if (ds_name, col_name) not in checked:
                checked.add((ds_name, col_name))
                known = col is not None or (ds is not None and (
                    col_name in ds["groups"] or any(
                        m.get("local_name") == col_name for m in ds["metadata"])))
                if not known:
                    parser.flag("TEK-F030", scope, path, "field")
            for r in (col["references"] if col else []):
                if r["qualifier"] == "Parameters":
                    params.add(r["name"])
                    continue
                same = r["qualifier"] in (None, OBJECT_ID)
                nxt = (ds_name if same else r["qualifier"], r["name"])
                if nxt not in fields:
                    fields.add(nxt)
                    todo.append(nxt)
        used_columns |= fields
        # A parameter that a data source's custom SQL uses is used by every
        # sheet of that data source: Tableau puts its value in the query.
        for ds_name in ds_names:
            for r in _all_relations((datasources.get(ds_name) or {}).get("connection", {}).get("relation")):
                params.update(bracket_parts(x)[1] for x in r.get("parameters") or [])

        worksheets.append({
            "name": ws["name"], "title": ws["title"], "datasources": ds_names, "blend": blend,
            "rows": ws["rows"], "cols": ws["cols"], "panes": ws["panes"],
            "instances": sorted(view["instances"], key=lambda i: (i["datasource"] or "", i["name"] or "")),
            "filters": view["filters"], "shared_filters": shared_filters,
            "slices": view["slices"], "aggregated": view["aggregated"],
            "sorts": view["sorts"], "formats": ws["formats"], "percentages": ws.get("percentages"),
            "title_runs": ws["title_runs"], "colours": ws["colours"], "axis_titles": ws["axis_titles"], "axes": ws["axes"], "shapes": ws["shapes"],
            "ground": ws["ground"], "unlabelled": sorted(set(ws["unlabelled"])), "unheaded": sorted(set(ws["unheaded"])),
            "control_titles": ws["control_titles"], "cards": st["cards"].get(ws["name"], []),
            "fields_used": [{"datasource": d, "column": c} for d, c in sorted(
                fields, key=lambda x: (x[0] or "", x[1] or ""))],
            "parameters_used": sorted(params),
            "measure_values": measure_values,
            "page": page,
            "map": the_map,
            **{k: ws[k] for k in ("totals", "total_labels") if k in ws},
            **({"line_styles": ws["line_styles"]} if "line_styles" in ws and any(p.get("lines") or p.get("trend") for p in ws["panes"]) else {}),
            "dashboards": sorted(shown_on.get(ws["name"], ())),
            "hidden": ws["name"] in st["hidden_sheets"],
        })

    # Calculated fields nobody uses are not anyone's problem.
    for ds in st["datasources"]:
        for col in ds["columns"]:
            if col["formula"] is not None and (ds["name"], col["name"]) not in used_columns:
                parser.flag("TEK-N006", {"kind": "column", "datasource": ds["name"], "name": col["name"]},
                            f"workbook/datasources/datasource[{ds['name']}]/column[{col['name']}]")

    # One copy of each flag, in a stable order.
    seen, flags = set(), []
    for f in sorted(parser.flags, key=lambda f: (_scope_key(f["scope"]), f["code"], f["detail"], f["path"])):
        key = (_scope_key(f["scope"]), f["code"], f["detail"])
        if key not in seen:
            seen.add(key)
            flags.append(f)

    # Which flags reach which worksheet.
    for ws in worksheets:
        used = {(f["datasource"], f["column"]) for f in ws["fields_used"]}
        blocking, notes = set(), set()
        for f in flags:
            s = f["scope"]
            reaches = (
                s["kind"] == "workbook"
                or (s["kind"] == "worksheet" and s["name"] == ws["name"])
                or (s["kind"] == "datasource" and s["name"] in ws["datasources"])
                or (s["kind"] == "column" and (s["datasource"], s["name"]) in used)
                or (s["kind"] == "column" and s["datasource"] == "Parameters"
                    and s["name"] in ws["parameters_used"])
            )
            if reaches:
                (blocking if f["severity"] == "block" else notes).add(f["code"])
        ws["blocking"] = sorted(blocking)
        ws["notes"] = sorted(notes)
        ws["row_level_rules"] = "TEK-F026" in blocking
        ws["parse_status"] = ("empty" if not ws["datasources"] or not _draws(ws)
                              else "flagged" if blocking else "ok")

    for ds in st["datasources"]:
        ds["columns"].sort(key=lambda c: c["name"])
        ds["metadata"].sort(key=lambda m: (m.get("parent_name", ""), m.get("local_name", "")))
        ds["column_map"].sort(key=lambda m: m["column"] or "")
        ds["groups"].sort()
        ds["action_fields"].sort()
    for ds in provided_ds:
        ds["columns"].sort(key=lambda c: c["name"])
        ds["metadata"].sort(key=lambda m: (m.get("parent_name", ""), m.get("local_name", "")))
        ds["column_map"].sort(key=lambda m: m["column"] or "")
        ds["groups"].sort()
        ds["action_fields"].sort()
        ds["is_bigquery"] = _is_bigquery(ds)

    worksheets.sort(key=lambda w: w["name"])
    statuses = [w["parse_status"] for w in worksheets]
    inventory = {
        "schema_version": INVENTORY_SCHEMA_VERSION,
        "tool_version": TOOL_VERSION,
        "source": {"file": loaded.file_name, "sha256": loaded.sha256,
                   "packaged": loaded.packaged},
        "workbook": st["workbook"],
        "embedded_files": loaded.embedded_files,
        "parameters": sorted(st["parameters"], key=lambda x: x["name"]),
        "datasources": sorted(st["datasources"], key=lambda d: d["name"]),
        "provided_datasources": provided_ds,
        "worksheets": worksheets,
        "dashboards": sorted(st["dashboards"], key=lambda d: d["name"]),
        "tabs": st["tabs"],
        **{k: st[k] for k in ("actions", "highlights") if st[k]},
        "flags": flags,
        "summary": {
            "worksheets": {"total": len(worksheets),
                           "ok": statuses.count("ok"),
                           "flagged": statuses.count("flagged"),
                           "empty": statuses.count("empty")},
            "dashboards": len(st["dashboards"]),
            "datasources": {"total": len(st["datasources"]),
                            "bigquery": sum(1 for d in st["datasources"] if d["is_bigquery"])},
            "flags": {"block": sum(1 for f in flags if f["severity"] == "block"),
                      "note": sum(1 for f in flags if f["severity"] == "note")},
        },
    }
    validate_inventory(inventory)
    return inventory


def _field_names(ds: dict) -> dict:
    """A data source's fields by the name a person sees (caption, else
    name), lower case -> the field's name."""
    out = {}
    for m in ds["metadata"]:
        if m.get("local_name"):
            out.setdefault(m["local_name"].lower(), m["local_name"])
    for c in ds["columns"]:
        out[(c["caption"] or c["name"]).lower()] = c["name"]
    return out


def _blend_pairs(ws: dict, blend: dict, instances: dict, datasources: dict) -> list:
    """The links a blend could use: for each field of the primary data
    source shown on the sheet, the secondary field it links to, by a blend
    relationship the author drew or by the same name (Tableau: "If the
    linking field in the primary and secondary data sources have the same
    name, Tableau automatically creates the relationship"). Stage 4 keeps
    those whose primary field is a dimension of the view: a link is active
    when its primary field is in the view."""
    primary = blend["primary"]
    shown = list(ws["rows"]["fields"]) + list(ws["cols"]["fields"]) + [
        e["field"] for pane in ws["panes"] for e in pane["encodings"]]
    pds = datasources.get(primary)
    if pds is None:
        return []
    p_names = {v: k for k, v in _field_names(pds).items()}
    out, seen = [], set()
    for ref in shown:
        if not ref or ref.get("datasource") != primary or (primary, ref["name"]) in seen:
            continue
        seen.add((primary, ref["name"]))
        inst = instances.get((primary, ref["name"]))
        if inst is None or inst.get("derivation") in AGGREGATE_DERIVATIONS:
            continue
        col = inst["column"]
        parts = ref["name"].split(":")
        for other in sorted(set(ws_ds for ws_ds in blend["secondaries"])):
            sds = datasources.get(other)
            if sds is None:
                continue
            target = None
            for lk in blend["links"]:
                for a, b in (("from", "to"), ("to", "from")):
                    if lk[a]["datasource"] == primary and lk[b]["datasource"] == other:
                        a_inst = instances.get((primary, lk[a]["name"]))
                        a_col = a_inst["column"] if a_inst else lk[a]["name"].split(":")[1:-1]
                        if lk[a]["name"] == ref["name"] or a_col == col or a_col == [col]:
                            target = lk[b]["name"].split(":")
                            target = ":".join(target[1:-1]) if len(target) >= 3 else target[0]
            if target is None:
                target = _field_names(sds).get((p_names.get(col) or col).lower())
            if target is None:
                continue
            name = ":".join([parts[0], target, parts[-1]]) if len(parts) >= 3 else target
            out.append({"primary": ref["name"],
                        "secondary": {"datasource": other, "name": name, "column": target,
                                      "derivation": inst.get("derivation")}})
    return out


def validate_inventory(inv: dict) -> None:
    """The inventory's own checks. A failure here is a bug in the skill."""
    def need(cond, what):
        if not cond:
            raise BugError("TEK-B002", what)

    need(isinstance(inv, dict), "inventory is not an object")
    need(inv.get("schema_version") == INVENTORY_SCHEMA_VERSION, "schema_version")
    for key, typ in (("tool_version", str), ("source", dict), ("workbook", dict),
                     ("embedded_files", list), ("parameters", list),
                     ("datasources", list), ("provided_datasources", list),
                     ("worksheets", list), ("dashboards", list), ("flags", list),
                     ("summary", dict)):
        need(isinstance(inv.get(key), typ), key)
    for f in inv["flags"]:
        need(f.get("code") in CATALOGUE, "flag code")
        need(CATALOGUE[f["code"]].kind == f.get("severity"), "flag severity")
        need(f["severity"] in ("block", "note"), "flag kind")
    names = [w.get("name") for w in inv["worksheets"]]
    need(len(names) == len(set(names)), "worksheet names are not unique")
    for w in inv["worksheets"]:
        need(w.get("parse_status") in ("ok", "flagged", "empty"), "parse_status")
        need((w["parse_status"] == "flagged") == bool(w["blocking"]) or w["parse_status"] == "empty",
             "parse_status does not match blocking flags")
        need(all(CATALOGUE[c].kind == "block" for c in w["blocking"]), "blocking code")
    # Nothing vanishes: every worksheet has exactly one outcome.
    counts = inv["summary"]["worksheets"]
    need(counts["total"] == len(inv["worksheets"]), "worksheet count")
    need(counts["ok"] + counts["flagged"] + counts["empty"] == counts["total"],
         "worksheet outcomes do not add up")


def _all_relations(rel: dict | None) -> list:
    """Every relation in a source, nested ones too."""
    if not rel:
        return []
    return [rel] + [x for r in rel.get("relations") or [] for x in _all_relations(r)]
