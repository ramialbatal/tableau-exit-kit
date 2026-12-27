"""A sheet described as Tableau builds it, for every sheet the simpler kinds of
chart in build.py do not cover: a grid of panes, made by the fields that are
names on Rows and Columns; in each pane an axis or a band of names each way;
and on them layers of marks, one for each measure's axis.

Drawn by viz() in charts.js. None where part of the sheet could not be shown
as it is, or a number would be wrong: the sheet is then a table."""

import re

from . import MEASURE_VALUES, inks, looks, reflines
from .parse import field_ref

VALUES, NAMES = MEASURE_VALUES, looks.NAMES
# The page's own columns for Measure Values and Measure Names.
V, N = "tek:value", "tek:name"
CONTINUOUS = ("qk", "qi")
DATED = {"yr", "qr", "mn", "wk", "dy", "wd", "hr", "tyr", "tqr", "tmn", "twk", "tdy", "my", "md"}
ADD, LEAST = {"sum", "cnt"}, {"min", "max"}
SYMBOLS = {"Circle", "Square", "Shape"}
AXIS_MARKS = {"Bar", "Line", "Area", "GanttBar", "Polygon", "Text", "Pie"} | SYMBOLS


def is_continuous(f: str) -> bool:
    return f == VALUES or f.rsplit(":", 1)[-1] in CONTINUOUS


def spec_of(ws: dict, cols: list, datasources: list, axis_col, told, raw: bool = False,
            constants: frozenset = frozenset()) -> dict | None:
    """raw: a mark for each row of the data (Aggregate Measures off). axis_col: a column as the page reads it. told: a layer's tooltip and
    labels, from its pane."""
    by = {c["field"]: c for c in cols}
    known = {f: axis_col(c) for f, c in by.items()}
    for f, c in known.items():
        if c["type"] == "text" or (f.endswith(("nk", "ok")) and not c.get("ramp")):
            c["dim"] = True         # one name for each mark, whatever it is worked out from
    shelves = {s: [f["name"] for f in ws[s]["fields"] if f] for s in ("rows", "cols")}
    if any(f is None for s in ("rows", "cols") for f in ws[s]["fields"]):
        return None
    marks_on = {e["field"]["name"] for p in ws["panes"] for e in p["encodings"] if e["field"]}
    on = set(shelves["rows"]) | set(shelves["cols"])
    out = {"kind": "viz"}
    axis_fields = [f for f in dict.fromkeys(shelves["rows"] + shelves["cols"]) if f in by and by[f]["role"] == "measure"]
    many = []
    if VALUES in on | marks_on or NAMES in on:
        # Measure Values: a row for each of its measures.
        listed = [f["name"] for f in ws.get("measure_values") or []]
        many = [by[f] for f in by if f in listed]
        if not many or len(many) != len(set(listed)):
            return None
        out["melt"] = [axis_col(c) for c in many]
        known[VALUES] = {"name": V, "label": "Value", "type": "number", "unit": None, "dim": False,
                         **{k: out["melt"][0][k] for k in ("fmt", "axis")
                            if len(many) == 1 and k in out["melt"][0]}}
    if NAMES in on | marks_on:
        # Each measure's own colour, wherever it is drawn.
        named = many + [by[f] for f in axis_fields if by[f] not in many]
        if not named:
            return None
        labels = sorted((c["label"] for c in named), key=str.lower)
        rule = dict((looks._colour_rule(ws, NAMES, datasources) or {}).get("map") or [])
        own = {(field_ref(k.strip('"')) or {}).get("name"): looks._hex(h) for k, h in rule.items()}
        known[NAMES] = {"name": N, "label": "Measure Names", "type": "text", "unit": None, "dim": True,
                        "names": [[c["alias"], c["label"]] for c in named],
                        "inks": [[c["alias"], own.get(c["field"]) or inks.TABLEAU10[labels.index(c["label"]) % 10]]
                                 for c in named]}

    def continuous(f):
        return is_continuous(f) or (
            f in by and by[f]["role"] == "measure" and re.fullmatch(r".*:qk:\d+", f) is not None)

    axes = {}
    for side, fields in shelves.items():
        if any(f not in known for f in fields):
            return None
        heads = [f for f in fields if not continuous(f)]
        lines = fields[len(heads):]
        if fields[:len(heads)] != heads or len(set(heads)) != len(heads) \
                or any(known[f]["type"] not in ("number", "date") for f in lines):
            return None             # a header inside an axis, or an axis of words
        blocks, seen = [], {}
        for f in lines:
            index = seen[f] = seen.get(f, -1) + 1
            how = next((a for a in ws.get("axes") or [] if a["field"] == f and a["index"] == index), {})
            axis = {"field": f, "index": index, "col": known[f],
                    **{k: how[k] for k in ("reverse", "log", "no_zero", "alone", "sync", "quiet") if k in how},
                    **{k: how[k] for k in ("min", "max") if k in how
                       and isinstance(how[k], str) == (known[f]["type"] == "date")}}
            if how.get("fold") and blocks and len(blocks[-1]) == 1:
                blocks[-1].append(axis)     # a dual axis: drawn over the one before
            else:
                blocks.append([axis])
        axes[side] = blocks
        out["down" if side == "rows" else "across"] = [known[f] for f in heads]
    if any(len(b) > 1 for b in axes["rows"]) and any(len(b) > 1 for b in axes["cols"]):
        return None

    layers, placed = [], []
    several = "rows" if sum(map(len, axes["rows"])) >= sum(map(len, axes["cols"])) else "cols"
    dims = {f for f, c in by.items() if c["role"] == "dimension"}
    for yi, yb in enumerate(axes["rows"] or [[None]]):
        for xi, xb in enumerate(axes["cols"] or [[None]]):
            for ya, y in enumerate(yb):
                for xa, x in enumerate(xb):
                    a = y if several == "rows" else x
                    pane = next((p for p in ws["panes"] if a and p.get("axis") == a["field"]
                                 and p.get("index", 0) == a["index"]), ws["panes"][0])
                    layer = _layer(ws, pane, y, x, a, on, known, by, dims, datasources, told, bool(out.get("melt")), raw, constants)
                    if layer is None:
                        return None
                    layers.append(layer | {"y": [yi, ya] if y else None, "x": [xi, xa] if x else None})
                    placed.append((layers[-1], pane, y, x))
    if not any(axes.values()) and all(x["mark"] == "Text" for x in layers):
        return None                 # written out: a table
    for side, name in (("rows", "ys"), ("cols", "xs")):
        out[name] = [[{k: v for k, v in a.items() if k not in ("field", "index")} for a in b] for b in axes[side]]
    out["layers"] = layers
    if ground := looks.ground_of(ws):
        out["ground"] = ground          # a mark in the sheet's own colour is a hole in it
    if ws.get("unlabelled"):
        out["unlabelled"] = ws["unlabelled"]
    if hidden := [known[f]["name"] for f in ws.get("unheaded") or [] if f in known]:
        out["unheaded"] = hidden
    notes = sorted({n for x in layers for n in x.pop("notes", [])} | reflines.add(ws, placed, known))
    return out | ({"notes": notes} if notes else {})


def _mark(pane: dict, y: dict | None, x: dict | None, on: set, ws: dict, known: dict, has: set) -> str:
    """What Tableau's Automatic draws on these shelves."""
    if pane["mark"] != "Automatic":
        return pane["mark"]
    if y and x:
        kinds = {a["col"]["dim"] for a in (y, x)}
        if kinds == {False}:
            return "Shape"          # open circles
        if any(a["col"].get("bin") for a in (y, x)):
            return "Bar"            # a histogram
        return "Line" if kinds == {True, False} else "Circle"
    if y or x:
        a = y or x
        if a["col"]["dim"]:
            return "GanttBar"
        other = [f["name"] for f in ws["cols" if y else "rows"]["fields"] if f and f["name"] in known]
        inner = known[other[-1]] if other else None
        dated = inner and (inner["type"] == "date" or other[-1].split(":", 1)[0] in DATED)
        return "Line" if dated and y else "Bar"
    return "Square" if "size" in has or ("color" in has and "text" not in has) else "Text"


def _layer(ws, pane, y, x, own, on, known, by, dims, datasources, told, melted, raw, constants) -> dict | None:
    channels = {}
    for e in pane["encodings"]:
        if e["field"] and e["field"]["name"] in known:
            channels.setdefault(e["channel"], []).append(e["field"]["name"])
    mark = _mark(pane, y, x, on, ws, known, set(channels))
    axis = {a["field"] for a in (y, x) if a}
    # The one measure these marks show: of the layer's own axis first.
    named = next((a["field"] for a in (own, y, x) if a and a["field"] in by and by[a["field"]]["role"] == "measure"), None) \
        if VALUES not in axis and VALUES not in {f for ch in channels.values() for f in ch} and NAMES not in on else None
    if mark == "Pie":
        # A pie's angle; "size" alone is one too.
        angle = channels.get("wedge-size") or channels.get("size", [])
        if not angle and not channels.get("color"):
            mark = "Circle"         # the hole of a donut
    if raw and pane["mark"] == "Automatic" and mark == "Bar":
        mark = "Circle"             # rows are dots, not one bar of them all
    ticks = mark == "Bar" and all(a["col"]["dim"] for a in (y, x) if a) and (y is None) != (x is None)
    if ticks:
        mark = "GanttBar"           # names on an axis: a tick at each, with nothing to add up
    if mark not in AXIS_MARKS:
        return None
    out = {"mark": mark, "notes": []}
    colour = list(dict.fromkeys(channels.get("color", [])))
    if NAMES in colour and (len(colour) > 1 or not named) and VALUES not in axis and named:
        colour.remove(NAMES)        # one measure here: the other field tells its marks apart
    if len(colour) > 1:
        # One colour for each pair of values.
        if NAMES in colour or any(not known[f]["dim"] for f in colour):
            return None
        out["color"] = {"name": ":".join(["tek:pair", *(known[f]["name"] for f in colour)]), "label": " / ".join(known[f]["label"] for f in colour), "type": "text",
                        "unit": None, "dim": True, "of": [known[f] for f in colour]}
    elif colour:
        c = known[colour[0]]
        if not c["dim"] and not c.get("ramp"):
            return None
        out["color"] = c
        if colour[0] == NAMES and named:
            out["named"] = by[named]["alias"]
    out["paint"] = looks._hex(pane.get("colour")) or inks.TABLEAU10[0]
    size = list(dict.fromkeys(channels.get("size", []) + channels.get("wedge-size", []) if mark != "Pie"
                              else channels.get("size", [])))
    if len(size) > 1:
        return None
    if size:
        c = known[size[0]]
        if (c["type"] != "number" and (mark not in ("Bar", "Circle", "Square", "Shape") or not c["dim"])) \
                or mark in ("Line", "Area", "Polygon", "Text") or ticks:      # a Gantt bar's size is its length
            out["notes"].append(f"Tableau shows {c['label']} as the size of the marks. This chart does not.")
        else:
            out["size"] = c
    if mark == "GanttBar" and y and x and "size" not in out and not ({y["col"]["dim"], x["col"]["dim"]} == {True, False}):
        return None
    if mark == "Pie":
        if len(angle) > 1 or angle and known[angle[0]]["type"] != "number":
            return None
        if angle:                   # no angle: slices of the same size
            out["angle"] = known[angle[0]]
        out.pop("size", None) if out.get("size") == out.get("angle") else None
        # The whole pie has one place on an axis.
        for a, side in ((y, "y"), (x, "x")):
            if a and not a["col"]["dim"] and a["field"] not in constants:
                if _part(a["field"]) == "attr":
                    continue            # the same for each slice
                if _part(a["field"]) not in ADD:
                    return None
                out["whole"] = [*out.get("whole", []), side]
    shape = channels.get("shape", [])
    if len(shape) > 1:
        return None
    if shape and mark in SYMBOLS:       # another mark has no shape to show
        c = known[shape[0]]
        given = next((s["map"] for s in ws.get("shapes") or [] if s["field"] == shape[0]), [])
        names = [[looks._key(k, by[shape[0]]["type"] if shape[0] in by else "string"), _symbol(v)] for k, v in given]
        if any(v is None for _k, v in names):
            out["notes"].append("Tableau uses its own pictures for some marks. This chart uses plain shapes.")
        out["shape"] = c | {"shapes": [n for n in names if None not in n]}
    elif mark in SYMBOLS:
        out["symbol"] = _symbol(pane.get("shape")) or ("circle" if mark == "Circle" else "square" if mark == "Square"
                                                      else "circle-open")
        if mark == "Shape" and pane.get("shape") and not _symbol(pane["shape"]):
            out["notes"].append("Tableau uses its own pictures for some marks. This chart uses plain shapes.")
    if pane.get("markers"):
        out["markers"] = pane["markers"] == "all"
    if pane.get("stack") == "off":
        out["loose"] = True             # marks over each other, not stacked
    if pane.get("stack") == "on" and mark in ("Line", "Circle") and (y or x):
        return None
    if pane.get("size"):
        out["scale"] = max(0.05, min(8.0, pane["size"]))
        if pane.get("as_sized") and mark == "Bar" and y and x:
            out["thick"] = round(9 * out["scale"], 1)       # as wide as set, however many there are
    if "alpha" in pane:
        out["alpha"] = round(pane["alpha"] / 255, 3)
    if channels.get("path"):
        c = known[channels["path"][0]]
        out["path"] = c

    # The dimensions that make a mark of their own here, beside the shelves'.
    dimension = {f for f in known if f in dims or f == NAMES}
    here = [f for ch in ("color", "size", "shape", "lod", "text", "path", "tooltip") for f in channels.get(ch, [])
            if f in dimension and f not in on and not (f == NAMES and named)]
    out["split"] = [known[f]["name"] for f in dict.fromkeys(here)]
    used = set(here) | on
    if melted and NAMES not in used and VALUES in axis | {f for ch in channels.values() for f in ch}:
        out["split"].append(N)
    lost = dims - used
    if lost and raw:
        return None
    if lost:
        # Another layer's fields: this one's marks are totals over them.
        ms = {f for ch in channels.values() for f in ch if not known[f]["dim"]} | \
            {a["field"] for a in (y, x) if a and not a["col"]["dim"]}
        ms = {f for f in ms if f not in constants}
        if VALUES in ms:
            return None
        # What cannot be added up must be one value, which the page checks.
        out["merge"] = [[known[f]["name"], adds(f)] for f in sorted(ms)]
    if not y and not x and mark not in ("Text", "Pie"):
        if mark not in SYMBOLS:
            return None
        if "size" in out and out["split"]:
            if mark == "Shape":
                return None
            if mark != "Square" or pane["mark"] == "Automatic" or not on:
                out["layout"] = "tree" if mark == "Square" else "bubbles"
                out.pop("shape", None)
        elif not on and "size" not in out and "shape" not in out and mark != "Shape":
            return None             # marks with no place of their own
    out["split"] = list(dict.fromkeys(out["split"]))
    out |= told(ws | {"panes": [pane]})
    if mark == "Line" and out.get("labels") and "only" not in out and any(
            (p.get("c") or {}).get("name") in out["split"] or p.get("n") and N in out["split"] for p in out.get("says") or []):
        out["only"] = {"first": False, "last": True}        # a line's own name, once
    shown = [f for f in dict.fromkeys([*(f["name"] for s in ("rows", "cols") for f in ws[s]["fields"] if f),
                                       *(f for ch in channels.values() for f in ch)]) if f in known]
    out["tips"] = [known[f] for f in sorted(shown, key=lambda f: not known[f]["dim"])]
    return out


def adds(f: str) -> str:
    """How a measure's marks make one mark of them all: added up, the least
    or the most; else they must be the same, which the page checks."""
    return _part(f) if _part(f) in ADD | LEAST and f.count(":") == 2 else "same"


def _part(f: str) -> str:
    return f.split(":", 1)[0].lower()


def _symbol(name: str | None) -> str | None:
    """Tableau's name for a shape, as one the page can draw."""
    if not name or "." in name or ("/" in name and not name.startswith(":filled/")):
        return None                 # a picture of the author's
    s = name.lower()
    full = s.startswith(":filled/")
    for key, sym in (("circle", "circle"), ("square", "square"), ("diamond", "diamond"), ("plus", "plus"),
                     ("times", "times"), ("asterisk", "asterisk"), ("arrow-up", "triangle"), ("triangle-up", "triangle"),
                     ("arrow-down", "triangle-down"), ("triangle-down", "triangle-down"), ("triangle", "triangle"),
                     ("star", "star")):
        if key in s:
            return sym if full or sym in ("plus", "times", "asterisk") else sym + "-open"
    return None
