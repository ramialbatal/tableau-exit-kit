"""Stage 6: the documents of one Claude dashboard per Tableau dashboard
(DESIGN.md section 5, stage 6).

A Claude dashboard (the Data artifact type) is a store of documents:

    dash/meta            the title
    datasets/<id>        one live BigQuery query each, run with every viewer's
                         own access through Claude's BigQuery connector
    files/index.html     the page
    files/charts.js      the one drawing every chart uses

This module writes those documents as files. Claude writes them into the
dashboard unchanged, from the files, so the SQL never passes through Claude.

Only worksheets that passed stage 5 get a query. Each one that did not is a
card that says why, so nothing vanishes (DESIGN.md section 15).
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path

from . import TOOL_VERSION, inks, looks, params as params_mod, viz
from .errors import CATALOGUE

CONNECTOR = "Google Cloud BigQuery"
TOOL = "execute_sql_readonly"
NUMBER_TYPES = ("integer", "real", "decimal")
DATE_TYPES = ("date", "datetime", "timestamp")
CONTINUOUS = ("qk",)                    # Tableau's suffix for a continuous field
CHARTS_JS = Path(__file__).with_name("charts.js")
# The map files a page loads, by the kind of place: name in the dashboard -> source.
GEO_FILES = {"country": "geo-world.js", "us_state": "geo-us.js", "city": "geo-cities.js"}
OTHER_SHEETS = "Other sheets"
# How a date field's values read on a chart, by the prefix Tableau gives the
# field: "tmn:Order Date:qk" is a whole month, "mn:Order Date:ok" its number.
DATE_UNITS = {"tyr": "year", "tqr": "quarter-year", "tmn": "month-year", "my": "month-year",
              "twk": "week", "tdy": "day", "md": "day", "qr": "quarter", "mn": "month", "wd": "weekday"}
DATE_PARTS = frozenset(DATE_UNITS) | {"yr", "dy", "wk", "hr"}
# Totals whose parts add up, so a stack's or a pie's whole means something.
ADDITIVE = ("sum", "cnt")
# Marks card channels that name a value without changing the drawing.
READ_ONLY_CHANNELS = frozenset({"text", "tooltip", "lod"})


def charts_js() -> str:
    """The drawing code, with Tableau's two palettes written in."""
    return CHARTS_JS.read_text(encoding="utf-8").replace("%TEN%", json.dumps(inks.TABLEAU10)) \
        .replace("%TWENTY%", json.dumps(inks.TABLEAU20))


def dataset_id(name: str, taken: set) -> str:
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower()[:48] or "sheet"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}-{n}", n + 1
    taken.add(out)
    return out


def _kind(t: str) -> str:
    return "number" if t in NUMBER_TYPES else "date" if t in DATE_TYPES else "text"


def _prefix(c: dict) -> str:
    """Tableau's own word for how a field is cut or totalled: "sum", "tmn"."""
    return c["field"].split(":", 1)[0] if ":" in c["field"] else ""


def _is_date(c: dict) -> bool:
    return _kind(c["type"]) == "date" or _prefix(c) in DATE_PARTS


def _axis_col(c: dict) -> dict:
    """A column as the page writes it: its unit for a part of a date, its
    number format, its axis's own, and the names given to its values."""
    return {"name": c["alias"], "label": c["label"], "type": _kind(c["type"]),
            "unit": DATE_UNITS.get(_prefix(c)), "dim": c["role"] == "dimension",
            **{k: c[k] for k in ("fmt", "axis", "names", "inks", "ramp", "bare", "bin") if c.get(k)},
            **({"title": c["title"]} if "title" in c else {})}


def _channels(ws_inv: dict) -> dict:
    """field name -> the Marks card channels it is on."""
    out = {}
    for pane in ws_inv["panes"]:
        for e in pane["encodings"]:
            if e["field"]:
                out.setdefault(e["field"]["name"], set()).add(e["channel"])
    return out


def _marks_spec(kind: str, cats: list, m: dict, channels: dict, series: dict | None = None,
                tips: list = ()) -> dict:
    """Bars or lines. cats: one category field, or two, the outer first.
    series: the field whose values split them by colour."""
    x, y = cats[-1], m
    if kind == "hbar":
        x, y = y, x
    return {"kind": kind, "x": x["alias"], "y": y["alias"],
            "cats": [_axis_col(c) for c in cats],
            "continuous": len(cats) == 1 and cats[0]["field"].rsplit(":", 1)[-1] in CONTINUOUS
            and _kind(cats[0]["type"]) in ("date", "number"),
            "val": _axis_col(m), "series": _axis_col(series) if series else None,
            "additive": _prefix(m) in ADDITIVE, "labels": "text" in channels.get(m["field"], ()),
            "tips": [_axis_col(c) for c in tips]}


def _split_spec(ws_inv: dict, dims: list, meas: list, mark: str | None) -> dict | None:
    """Two dimensions and one measure on an axis: stacked bars or a line per
    value (the second on Color), or bars side by side (both on one shelf).
    None when the sheet is anything else."""
    order = {"rows": [f["name"] for f in ws_inv["rows"]["fields"] if f],
             "cols": [f["name"] for f in ws_inv["cols"]["fields"] if f]}
    channels = _channels(ws_inv)
    axis = [m for m in meas if m["field"] in order["rows"] + order["cols"]]
    if len(dims) != 2 or len(axis) != 1 or mark not in ("Bar", "Line", "Automatic"):
        return None
    m = axis[0]
    tips = [c for c in meas if c is not m]
    # A measure that sizes or colours the marks says something the drawing
    # would drop, so that sheet stays a table.
    if any(not channels.get(c["field"]) or not channels[c["field"]] <= READ_ONLY_CHANNELS for c in tips) \
            or channels.get(m["field"], set()) - READ_ONLY_CHANNELS:
        return None
    upright = m["field"] in order["rows"]
    across = order["cols" if upright else "rows"]
    cats = sorted((d for d in dims if d["field"] in across), key=lambda d: across.index(d["field"]))
    rest = [d for d in dims if d not in cats]
    if not cats or (rest and ("color" not in channels.get(rest[0]["field"], ())
                              or rest[0]["field"] in order["rows"] + order["cols"])):
        return None
    by = cats[0] if not rest and "color" in channels.get(cats[0]["field"], ()) else None
    series = rest[0] if rest else cats[1] if "color" in channels.get(cats[1]["field"], ()) else None
    inner = cats[-1]
    lines = mark == "Line" or (mark == "Automatic" and (
        _is_date(inner) or inner["field"].rsplit(":", 1)[-1] in CONTINUOUS))
    if lines and (not upright or by or (series and not rest)):
        return None             # a line running down the page
    return _marks_spec("line" if lines else "bar" if upright else "hbar", cats, m, channels, series, tips) \
        | ({"by": _axis_col(by)} if by else {})


def _cross_spec(ws_inv: dict, dims: list, meas: list, mark: str | None) -> dict | None:
    """A crosstab: fields' names down the left and across the top, and in each
    cell its numbers, its words or a colour. Measure Names is one of those
    fields. None for a plain list, an axis, or a cell that would hold more
    than its names say (a field on Detail or Color only)."""
    if mark not in ("Automatic", "Text", "Square"):
        return None
    shelves = [[f["name"] for f in ws_inv[s]["fields"] if f] for s in ("rows", "cols")]
    by_field = {c["field"]: c for c in dims}
    on = shelves[0] + shelves[1]
    named = looks.NAMES in on
    if len(set(on)) != len(on) or any(
            f != looks.NAMES and (f not in by_field or f.rsplit(":", 1)[-1] in CONTINUOUS) for f in on):
        return None
    if not (looks.NAMES in shelves[0] or any(f in by_field for f in shelves[1])):
        return None
    channels = _channels(ws_inv)
    inside = [c for c in dims + meas if "text" in channels.get(c["field"], ())]
    if any(c["field"] not in on and c not in inside for c in dims) \
            or any("size" in ch for ch in channels.values()):
        return None
    loose = [m for m in meas if m["field"] not in channels]
    if named:
        cells = [m for m in meas if m in loose or m in inside]
        if not cells or "Multiple Values" not in {f for f, ch in channels.items() if "text" in ch}:
            return None
    else:
        cells = inside
        if loose or (not cells and not any("color" in channels.get(m["field"], ()) for m in meas)):
            return None
    return {"kind": "cross", "cells": [_axis_col(c) for c in cells], "blank": not cells,
            **{side: [{"measures": True} if f == looks.NAMES else _axis_col(by_field[f]) for f in shelf]
               for side, shelf in zip(("down", "across"), shelves, strict=True)},
            "tips": [_axis_col(m) for m in meas if m not in cells]}


def _sliced(ws_inv: dict) -> tuple[str, list]:
    """The channel a pie's angle is on, and the panes that have one."""
    for ch in ("wedge-size", "size"):
        panes = [p for p in ws_inv["panes"] if any(e["channel"] == ch for e in p["encodings"])]
        if panes:
            break
    return ch, panes


def _pie_spec(ws_inv: dict, dims: list, meas: list, constants: frozenset) -> dict | None:
    """One pie: a dimension on Color, a measure on Angle. Tableau's donut is
    several pies on axes of a constant; its slices are the pane with an
    angle. None when the axes hold data: a pie per place on an axis."""
    axes = {f["name"] for shelf in ("rows", "cols") for f in ws_inv[shelf]["fields"] if f}
    if not axes <= constants or len(dims) != 1:
        return None
    # Its angle, which older workbooks keep on Size alone.
    angled, sliced = _sliced(ws_inv)
    if len(sliced) != 1 or sliced[0]["mark"] != "Pie":
        return None
    on = {}
    for e in sliced[0]["encodings"]:
        if e["field"]:
            on.setdefault(e["channel"], set()).add(e["field"]["name"])
    angle = [m for m in meas if m["field"] in on[angled]]
    if len(angle) != 1 or on.get("color") != {dims[0]["field"]}:
        return None
    m = angle[0]
    # Tableau's own percent of the same total is the slice's share, which
    # the pie prints itself.
    tips = [c for c in meas if c is not m and c["field"] not in constants
            and not (_prefix(m) in ADDITIVE and c["field"] == f"pcto:{m['field']}")]
    # What the author wrote in the hole: a total this can add up, or nothing.
    inside = [e["field"]["name"] for p in ws_inv["panes"] if p not in sliced for e in p["encodings"]
              if e["channel"] == "text" and e["field"]]
    hole = next((_axis_col(c) for c in meas if c["field"] in inside and _prefix(c) in ADDITIVE), None) if axes else None
    return {"kind": "pie", "series": _axis_col(dims[0]), "val": _axis_col(m),
            "additive": _prefix(m) in ADDITIVE, "donut": bool(axes) and len(ws_inv["panes"]) > 1, "hole": hole,
            "tips": [_axis_col(c) for c in tips]}


def constant_fields(inv: dict) -> frozenset:
    """Calculated fields that are one number, such as MIN(0): the empty axes
    Tableau authors build donuts on."""
    names = {c["name"] for ds in inv["datasources"] for c in ds["columns"]
             if re.fullmatch(r"\s*(?:(?:SUM|AVG|MIN|MAX)\s*\(\s*)?-?\d+(?:\.\d+)?\s*\)?\s*",
                             str(c.get("formula") or ""), re.I)}
    out = set()
    for w in inv["worksheets"]:
        for shelf in ("rows", "cols"):
            for f in w[shelf]["fields"]:
                if f and f["name"].count(":") >= 2 and f["name"].split(":", 1)[1].rsplit(":", 1)[0] in names:
                    out.add(f["name"])
    return frozenset(out)


def chart_spec(ws_inv: dict, q: dict, source: str, constants: frozenset = frozenset(),
               datasources: list = ()) -> dict:
    """The chart a sheet becomes, with its values written and ordered as
    Tableau's (looks.py). "notes": what the reader is told about its order."""
    cols = looks.dress(ws_inv, q["columns"], datasources)
    spec = _chart(ws_inv, q | {"columns": cols}, source, constants)
    meas = [c for c in cols if c["role"] == "measure"]
    by_alias = {c["alias"]: c for c in cols}
    for s in spec.get("panels") or [spec]:
        if s["kind"] in ("bar", "hbar", "line", "scatter", "map"):
            m = by_alias.get((s.get("val") or {}).get("name") or s.get("y")) or (meas[0] if meas else None)
            s["paint"] = looks.paint_of(ws_inv, m, meas, datasources) if m else inks.TABLEAU10[0]
    loose = spec["kind"] in ("bar", "hbar") and spec["series"] and any(
        p.get("stack") == "off" or any(e["channel"] == "size" for e in p["encodings"]) for p in ws_inv["panes"])
    if spec["kind"] in ("bar", "hbar", "line") and any(
            by_alias[c["name"]]["field"] in (ws_inv.get("unheaded") or []) for c in spec["cats"]):
        loose = True                # its values are not written on the sheet
    if spec["kind"] in ("table", "panels", "scatter") or loose:
        # What the kinds above do not cover, drawn as a grid of panes: small
        # charts, one chart over another, dots along an axis.
        whole = viz.spec_of(ws_inv, cols, datasources, _axis_col, lambda ws: _words(ws, cols),
                             bool(q.get("rows_only")), constants)
        if whole:
            spec = {k: v for k, v in spec.items() if k not in ("notes", "panels")} | whole
            spec["columns"] = [{k: v for k, v in c.items() if k not in ("inks", "ramp")} for c in spec["columns"]]
    if spec["kind"] != "viz":
        spec = _told(spec, ws_inv, cols)
    for s in spec.get("panels") or [spec]:
        if s["kind"] in ("bar", "hbar", "line"):
            m = by_alias.get(s["val"]["name"])
            pane = next((p for p in ws_inv["panes"] if m and p.get("axis") == m["field"]), ws_inv["panes"][0])
            if pane.get("size"):
                s["size"] = pane["size"]
            if pane.get("markers") == "all":
                s["markers"] = True
            if ("rows" if s["kind"] == "hbar" else "cols") in (ws_inv.get("unlabelled") or []):
                s["unlabelled"] = True
    lost = sorted({x for c in cols if c.get("ramp")
                   and (x := looks.ramp_of(looks._colour_rule(ws_inv, c["field"], datasources))[1])})
    if lost and spec["kind"] in ("bar", "hbar", "scatter", "map", "viz"):
        spec["notes"] = spec.get("notes", []) + [f"Tableau's colours “{x}” are not known here, so these are its usual ones." for x in lost]
    if spec["kind"] in ("kpi", "kpis", "map", "scatter"):
        return spec                     # places and points have no order
    order, notes = looks.order_of(ws_inv, cols, datasources, bool(q.get("rows_only")))
    if spec["kind"] == "table":
        # Names on Rows are written once for the rows they head.
        rows = [f["name"] for f in ws_inv["rows"]["fields"] if f]
        spec["once"] = next((i for i, c in enumerate(cols) if c["role"] != "dimension" or c["field"] not in rows),
                            len(cols))
    if spec["kind"] in ("table", "cross"):
        coloured = looks.on_colour(ws_inv)
        spec["columns"] = [{k: v for k, v in c.items() if k not in ("inks", "ramp")} for c in spec["columns"]]
        hit = [c for c in cols if c["field"] in coloured]
        square = {p["mark"] for p in ws_inv["panes"]} == {"Square"} or bool(spec.get("blank"))
        if "Multiple Values" in coloured:
            notes = notes + ["Tableau colours each number here by its size. This table does not."]
        if len(hit) == 1 and (hit[0].get("ramp") or hit[0]["role"] == "dimension"):
            # The numbers in the mark's colour, or on it (a highlight table).
            spec["tint"] = _axis_col(hit[0]) | {"fill": square}
        elif (p := next((x for p in ws_inv["panes"] if (x := looks._hex(p.get("colour")))), None)):
            spec["paint"] = p
    for s in spec.get("panels") or [spec]:
        if order:
            s["order"] = order
    notes = notes + spec.pop("notes", [])
    return spec | ({"notes": notes} if notes else {})


def _plain_title(ws_inv: dict) -> str:
    """The chart's name for a screen reader: its title, or the sheet's name
    where the title holds values that change."""
    title = (ws_inv["title"] or "").replace("\u00c6", "").strip()
    return title if title and not looks._TOKEN.search(title) else ws_inv["name"]


def _words(ws: dict, cols: list) -> dict:
    """A layer's tooltip and labels (looks.told_of), from its one pane."""
    x = looks.told_of(ws, None, {c["field"]: {k: v for k, v in _axis_col(c).items() if k not in ("inks", "ramp")}
                                 for c in cols})
    if x.pop("inside", None):
        x["inside"] = True
    if [{k: v for k, v in p.items() if k != "size"} for p in x.get("says") or []] == [{"v": True}]:
        x.pop("says")
    return x


def _told(spec: dict, ws_inv: dict, cols: list) -> dict:
    """The spec with its marks' tooltips and labels as the author wrote them."""
    by_field = {c["field"]: {k: v for k, v in _axis_col(c).items() if k not in ("inks", "ramp")} for c in cols}
    field = {c["alias"]: c["field"] for c in cols}
    if spec["kind"] == "kpis":
        # Several numbers written as one text, without their names.
        x = looks.told_of(ws_inv, None, by_field)
        if x.get("says") and not any(k in p for p in x["says"] for k in ("v", "n", "param", "page", "token")):
            first = spec["panels"][0]
            return {k: v for k, v in spec.items() if k != "panels"} | {
                "kind": "kpi", "y": first["y"], "val": first["val"], "says": x["says"]}
        return spec
    inside = set()
    for s in spec.get("panels") or [spec]:
        if s["kind"] == "table":
            continue
        # A donut's slices are one of its panes; the others are its hole.
        ws = ws_inv if s["kind"] != "pie" else ws_inv | {
            "panes": _sliced(ws_inv)[1]}
        x = looks.told_of(ws, None if s["kind"] == "pie" else field.get((s.get("val") or {}).get("name") or s.get("y")),
                          by_field)
        inside |= set(x.pop("inside", []))
        says = x.get("says")
        said = [{k: v for k, v in p.items() if k in "tcvn"} for p in says or [] if str(p.get("t", "x")).strip()]
        if said in ([{"v": True}], [{"c": by_field.get(field.get((s.get("val") or {}).get("name")))}]):
            x.pop("says")               # the number drawn, which every label is
        if s["kind"] == "map":
            if not x["labels"]:
                s["text"] = None
        if s["kind"] in ("map", "scatter", "kpi", "cross"):
            x.pop("labels")
            x.pop("only", None)
        if s["kind"] == "cross" and (len(x.get("says") or []) < 2 or any(
                "measures" in c for c in s["down"] + s["across"]) or not s["cells"]):
            x.pop("says", None)
        s.update(x)
    if inside:
        spec["notes"] = spec.get("notes", []) + [
            "Tableau's tooltip also draws " + ", ".join(f"“{n}”" for n in sorted(inside)) + ". This one does not."]
    return spec


def _live(spec: dict, filters: dict, params: dict, names: dict, own: dict) -> None:
    """The parameters in marks' words: followed where the page has a control
    for them, else written as saved. own: a sheet's filtered field -> its
    control's blank, for the page shown."""
    for s in spec.get("layers") or spec.get("panels") or [spec]:
        for key in ("tip", "says"):
            if not s.get(key):
                continue
            out = []
            for p in s[key]:
                how = {k: v for k, v in p.items() if k in ("b", "i", "size")}
                if "token" in p:
                    p = how | {"t": names.get(p["token"], "")}
                elif "param" in p or "page" in p:
                    saved = params.get(p["param"], {}) if "param" in p else {"blank": own.get(p["page"])}
                    if saved.get("blank") in filters:
                        c = filters[saved["blank"]]["control"]
                        p = how | {"w": saved["blank"], "said": [[_js_value(v), str(lab)] for v, lab in zip(
                            c.get("values") or [], c.get("labels") or c.get("values") or [], strict=True)]}
                    elif "page" in p:
                        out = None          # not known here: the page's own words
                        break
                    else:
                        p = how | {"t": _us_date(saved.get("text", ""))}
                out.append(p)
            s[key] = out
            if out is None:
                del s[key]
            elif key == "says" and any("w" in p for p in out):
                del s[key]              # a label is drawn with its data, not with each choice


def _chart(ws_inv: dict, q: dict, source: str, constants: frozenset, part: bool = False) -> dict:
    """Which chart: Tableau's own choice for the shelves, for the kinds this
    version draws (DESIGN.md section 12). Anything else is a table."""
    cols = q["columns"]
    dims = [c for c in cols if c["role"] == "dimension"]
    meas = [c for c in cols if c["role"] == "measure"]
    marks = {p["mark"] for p in ws_inv["panes"]}
    mark = marks.pop() if len(marks) == 1 else None
    on_rows = {f["name"] for f in ws_inv["rows"]["fields"] if f}
    spec = {"source": source, "label": _plain_title(ws_inv),
            "columns": [_axis_col(c) for c in cols]}

    if q.get("map"):
        return spec | map_spec(ws_inv, q)
    if any(c.get("bin") for c in dims) and not part:
        return spec | {"kind": "table"}         # a histogram, along its axis (viz.py)
    on_cols = {f["name"] for f in ws_inv["cols"]["fields"] if f}
    across = [m for m in meas if m["field"] in on_cols]
    up = [m for m in meas if m["field"] in on_rows]
    if len(across) == 1 and len(up) == 1 and mark in ("Automatic", "Circle", "Shape", "Square", None):
        # A measure on Columns against one on Rows: Tableau's scatter plot.
        colour = next((e["field"]["name"] for p in ws_inv["panes"] for e in p["encodings"]
                       if e["channel"] == "color" and e["field"]), None)
        by_field = {c["field"]: c for c in cols}
        c = by_field.get(colour)
        return spec | {"kind": "scatter", "x": across[0]["alias"], "y": up[0]["alias"],
                       "xCol": _axis_col(across[0]), "yCol": _axis_col(up[0]),
                       "color": c["alias"] if c else None,
                       "colorCol": _axis_col(c) if c else None,
                       "tips": [_axis_col(x) for x in cols]}
    if q.get("rows_only"):
        # One mark per row, not a scatter plot: its rows, as a table.
        return spec | {"kind": "table"}
    if "Pie" in {p["mark"] for p in ws_inv["panes"]}:
        return spec | (_pie_spec(ws_inv, dims, meas, constants) or {"kind": "table"})
    if not part and (cross := _cross_spec(ws_inv, dims, meas, mark)):
        return spec | cross
    if len(dims) == 2:
        return spec | (_split_spec(ws_inv, dims, meas, mark) or {"kind": "table"})
    if not dims and len(meas) == 1 and mark in ("Automatic", "Text", None):
        return spec | {"kind": "kpi", "y": meas[0]["alias"], "val": _axis_col(meas[0])}
    if not dims and len(meas) > 1 and mark in ("Automatic", "Text", None):
        # Several headline numbers, each with its own label.
        return spec | {"kind": "kpis", "panels": [
            {"kind": "kpi", "y": m["alias"], "val": _axis_col(m), "title": m["label"],
             "source": source, "label": m["label"], "columns": spec["columns"]} for m in meas]}
    # Numbers on no axis are written out, as Tableau does: a table of
    # Measure Values, or of one total per name. part: one panel of a chart.
    axes = on_rows | on_cols
    if not part and "Multiple Values" not in axes and not any(m["field"] in axes for m in meas):
        return spec | {"kind": "table"}
    channels = _channels(ws_inv)
    axis = [m for m in meas if m["field"] in axes]
    others = [m for m in meas if m not in axis]
    tint = [m for m in meas if "color" in channels.get(m["field"], ()) and m.get("ramp")]
    if not part and len(dims) == 1 and len(axis) == 1 and tint and mark in ("Bar", "Automatic") \
            and all(channels.get(m["field"], {"-"}) <= {"color", "tooltip", "lod"} for m in others):
        # Bars of one measure, shaded by itself or another.
        sub = _chart(ws_inv, q | {"columns": [dims[0], axis[0]]}, source, constants, part=True)
        if sub["kind"] in ("bar", "hbar"):
            return spec | {k: v for k, v in sub.items() if k != "columns"} | {
                "tint": _axis_col(tint[0]), "tips": [_axis_col(m) for m in others]}
    if len(dims) == 1 and len(meas) > 1 and mark != "Text":
        # Several measures against one dimension: one panel per measure, each
        # on its own axis, as Tableau draws separate panes.
        panels = []
        for m in meas:
            sub = _chart(ws_inv, q | {"columns": [c for c in cols if c is dims[0] or c is m]}, source, constants,
                         part=True)
            if sub["kind"] == "table":
                return spec | {"kind": "table"}
            panels.append(sub | {"title": "" if m.get("bare") else m.get("title", m["label"]), "label": f"{spec['label']}: {m['label']}"})
        return spec | {"kind": "panels", "panels": panels}
    if len(dims) == 1 and len(meas) == 1 and mark != "Text":
        d, m = dims[0], meas[0]
        continuous = d["field"].rsplit(":", 1)[-1] in CONTINUOUS
        dkind = _kind(d["type"])
        # Tableau's Automatic draws a line for a date, whole or one part of
        # it (the year, the month), and bars for any other category.
        if mark == "Area":
            return spec | {"kind": "table"}         # drawn by viz.py
        if mark == "Line" or (mark == "Automatic" and (
                (continuous and dkind in ("date", "number")) or (_is_date(d) and d["field"] in on_cols))):
            if dkind in ("date", "number") or d["field"] in on_cols:
                return spec | _marks_spec("line", [d], m, channels)
        if mark in ("Bar", "Automatic"):
            return spec | _marks_spec("hbar" if d["field"] in on_rows else "bar", [d], m, channels) \
                | ({"by": _axis_col(d)} if "color" in channels.get(d["field"], ()) else {})
    return spec | {"kind": "table"}


def map_spec(ws_inv: dict, q: dict) -> dict:
    """A map: its places (or latitude and longitude), what colour, size and
    labels show, and whether Tableau fills the places or draws points."""
    m = q["map"]
    by_field = {c["field"]: c for c in q["columns"]}

    def channel(name):
        for pane in ws_inv["panes"]:
            for e in pane["encodings"]:
                if e["channel"] == name and e["field"] and e["field"]["name"] in by_field:
                    return by_field[e["field"]["name"]]
        return None

    color, size, text = channel("color"), channel("size"), channel("text")
    if m["level"] == "xy" or m["mark"] in ("Circle", "Shape", "Square"):
        style = "points"
    elif m["mark"] == "Multipolygon":
        style = "filled"
    else:
        # Tableau's "Automatic": filled when colour shows a measure, as it
        # draws a filled map then; points otherwise.
        style = "filled" if color and color["role"] == "measure" and not size else "points"
    # The place is the tooltip's title; its other place columns (the country
    # of a US state) say nothing more, so they are left out.
    shown = {m.get("lat"), m.get("lon")} | {g["alias"] for g in m["geo"]}
    if m["level"] == "city":
        style = "points"        # a city is a point, as Tableau draws it
    context = {g["level"]: g["alias"] for g in m["geo"][1:] if g["level"] in ("country", "us_state")}
    return {"kind": "map", "level": m["level"], "style": style,
            "context": context, "defaults": m.get("defaults") or {},
            "geo": m["geo"][0]["alias"] if m["geo"] else None, "lat": m.get("lat"), "lon": m.get("lon"),
            "color": color["alias"] if color else None, "colorType": _kind(color["type"]) if color else None,
            "colorCol": _axis_col(color) if color else None,
            "size": size["alias"] if size else None,
            "text": text["alias"] if text else None, "textCol": _axis_col(text) if text else None,
            "tips": [_axis_col(c) for c in q["columns"] if c["alias"] not in shown]}


def geo_file(level: str, countries=None) -> str:
    """The map file a page loads: the outlines and names as a script. For
    cities, those of the countries given."""
    from . import geo
    if level == "city":
        data = geo.city_subset(countries or [])
        return ("// Cities for Tableau Exit Kit: GeoNames (CC BY 4.0, geonames.org), from\n"
                "// geonamescache (MIT licence, Ramiro Gomez).\n"
                "window.TEK_GEO = window.TEK_GEO || {};\nwindow.TEK_GEO.city = "
                + json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + ";\n")
    data = geo.load(level)
    return ("// Map outlines and place names for Tableau Exit Kit. Natural Earth (public domain)\n"
            "// and US Census Bureau (public domain), as TopoJSON from world-atlas and us-atlas\n"
            "// (ISC licence, Mike Bostock).\n"
            f"window.TEK_GEO = window.TEK_GEO || {{}};\nwindow.TEK_GEO[{json.dumps(level)}] = "
            + json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + ";\n")


def _loader(ds_id: str, cols: list) -> str:
    """Turn BigQuery's answer into rows, numbers as numbers where no digit is lost."""
    nums = [c["alias"] for c in cols if c["type"] in NUMBER_TYPES]
    return (f"dash.loader({json.dumps(ds_id)}, {{\n"
            f"  description: 'Reads BigQuery\\'s answer into rows. Numbers become numbers unless a digit would be lost.',\n"
            f"  fn: async ({{answer, read}}) => {{\n"
            f"    const r = await read.bigquery(answer);\n"
            f"    const nums = {json.dumps(nums)};\n"
            f"    const data = r.data.map((row) => {{\n"
            f"      const o = {{...row}};\n"
            f"      for (const c of nums) {{\n"
            f"        const v = o[c];\n"
            f"        if (typeof v === 'string' && v.trim() !== '' && Number.isFinite(+v)\n"
            f"            && (!/^-?\\d+$/.test(v) || Number.isSafeInteger(+v))) o[c] = +v;\n"
            f"      }}\n"
            f"      return o;\n"
            f"    }});\n"
            f"    return {{...r, data}};\n"
            f"  }},\n"
            f"}});\n")


def _card(spec: dict, draw: str, title: str, left_out: list | None = None, bill: str | None = None,
          said: list = (), title_html: str | None = None, untitled: bool = False) -> str:
    """left_out: what the chart does not draw, each a line under it, such
    as a parameter on Tableau's Marks card (TEK-N016). bill: the line that
    says which project its query bills to, and what a run scans. said: notes in full sentences."""
    t = "" if untitled else title_html or html.escape(title)
    notes = "".join(f'<p class="tek-note">Not drawn: {html.escape(x)}.</p>' for x in left_out or [])
    notes += "".join(f'<p class="tek-note">{html.escape(x)}</p>' for x in said)
    if bill:
        notes += f'<p class="tek-note tek-bill">{html.escape(bill)}</p>'
    if spec["kind"] in ("panels", "kpis"):
        # Each panel is a drawing of its own; its title is known now, so it
        # is in the HTML.
        cls = "tek-kpis" if spec["kind"] == "kpis" else "tek-panels"
        inner = "".join(f'<div class="tek-panel"><h4>{html.escape(p["title"])}</h4>'
                        + _body(p, f"{draw}p{i}") + "</div>"
                        for i, p in enumerate(spec["panels"], 1))
        return (f'<article class="tek-card" id="{draw}-card" aria-label="{html.escape(title)}" data-embeddable>'
                f'<h3>{t}</h3><div class="{cls}">{inner}</div>{notes}</article>')
    # What the axis counts, as Tableau writes beside it.
    def named(c):
        return "" if c.get("bare") else c.get("title", c["label"])
    measure = foot = ""
    if spec["kind"] in ("bar", "hbar", "line"):
        if named(spec["val"]):
            measure = f'<h4>{html.escape(named(spec["val"]))}</h4>'
        if spec["continuous"] and named(spec["cats"][0]):
            foot = f'<p class="tek-axis">{html.escape(named(spec["cats"][0]))}</p>'
    return (f'<article class="tek-card" id="{draw}-card" aria-label="{html.escape(title)}" data-embeddable>'
            f'<h3>{t}</h3>{measure}{_body(spec, draw)}{foot}{notes}</article>')


def _body(spec: dict, draw: str) -> str:
    attr = html.escape(json.dumps(spec, sort_keys=True), quote=True)
    src = html.escape(spec["source"])
    if spec["kind"] == "kpi":
        body = (f'<div class="tek-kpi dash-skeleton" data-draw="{draw}" data-chart="{attr}" '
                f'data-source="{src}" data-field="{html.escape(spec["y"])}" data-row="0">—</div>')
    elif spec["kind"] == "table":
        # A table of many columns takes the page's width, and the names on its
        # left stay in sight.
        wide = " tek-wide" if len(spec["columns"]) > 6 else ""
        if spec["columns"] and spec["columns"][0]["dim"]:
            wide += " tek-named"
        ths = "".join(f'<th data-field="{html.escape(c["name"])}"'
                      + (' class="tek-num"' if c["type"] == "number" and not c.get("names") and not c.get("unit") else "")
                      + f'>{html.escape(c["label"])}</th>'
                      for c in spec["columns"])
        body = (f'<div class="tek-table-wrap{wide}"><table class="tek-table" data-source="{src}">'
                f'<thead><tr>{ths}</tr></thead>'
                f'<tbody class="dash-skeleton" data-draw="{draw}" data-chart="{attr}"></tbody></table></div>')
    elif spec["kind"] == "cross":
        body = (f'<div class="tek-cross dash-skeleton" data-draw="{draw}" data-chart="{attr}" '
                f'data-source="{src}"></div>')
    else:
        # Panes side by side take the page's width.
        wide = " tek-wide" if spec["kind"] == "viz" and (
            spec["xs"] and spec["across"] or len(spec["across"]) > 1 or len(spec["xs"]) > 2) else ""
        body = (f'<div class="tek-chart{wide} dash-skeleton" data-draw="{draw}" data-chart="{attr}" '
                f'data-source="{src}"></div>')
    return body


def left_out(inv: dict, sheet: str) -> list:
    """The parameters a sheet's Marks card holds, left out of its query
    (TEK-N016), as "<parameter> on <shelf>"."""
    return sorted({f["detail"] for f in inv["flags"] if f["code"] == "TEK-N016"
                   and f["scope"].get("kind") == "worksheet" and f["scope"].get("name") == sheet})


def _placeholder(name: str, reason: dict | None) -> str:
    why = html.escape(reason["message"]) if reason else "It was not migrated in this version."
    act = html.escape(reason["action"]) if reason else ""
    code = html.escape(reason["code"]) if reason else ""
    return (f'<article class="tek-card tek-missing"><h3>{html.escape(name)}</h3>'
            f'<p>Not migrated. {why} {act}</p><p class="tek-code">{code}</p></article>')


CSS = """
.tek-head p { color: var(--color-fg-muted); margin: 0 0 var(--cds-gap-lg); }
.tek-head h1 { font-family: var(--font-anthropic-serif); font-weight: 400; margin: 0 0 var(--cds-gap-xs); }
.tek-section h2 { font-size: var(--cds-font-size-heading); font-weight: var(--cds-font-weight-medium); margin: var(--cds-gap-lg) 0 var(--cds-gap-md); }
.tek-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr)); gap: var(--cds-gap-md); }
.tek-col { display: flex; flex-direction: column; gap: var(--cds-gap-md); min-width: 0; }
.tek-row { display: flex; flex-wrap: wrap; gap: var(--cds-gap-md); align-items: stretch; }
.tek-part { flex: 1 1 280px; min-width: min(100%, 280px); display: flex; flex-direction: column; }
.tek-part > * { flex: 1 1 auto; }
.tek-part:has(.tek-wide) { flex-basis: 100%; }
.tek-text { overflow-wrap: anywhere; white-space: pre-line; align-self: stretch; }
.tek-mid { text-align: center; }
.tek-end { text-align: right; }
.tek-axis { font-size: var(--cds-font-size-caption); color: var(--color-fg-muted); text-align: center; margin: 0; }
.tek-card h3 { white-space: pre-line; }
.tek-card h3:empty { display: none; }
.tek-about { margin-top: var(--cds-gap-lg); font-size: var(--cds-font-size-caption); color: var(--color-fg-muted); }
.tek-about summary { cursor: pointer; }
.tek-ramp { flex: none; width: 120px; height: 10px; border-radius: 2px; }
.tek-card { background: var(--color-panel); border: 1px solid var(--color-border-line); border-radius: var(--cds-radius); padding: var(--cds-pad-lg); min-width: 0; }
.tek-card h3 { font-size: var(--cds-font-size-body); font-weight: var(--cds-font-weight-medium); margin: 0 0 var(--cds-gap-sm); }
.tek-chart { min-height: 260px; }
.tek-panel h4, .tek-card > h4 { font-size: var(--cds-font-size-caption); font-weight: var(--cds-font-weight-medium); color: var(--color-fg-muted); margin: var(--cds-gap-sm) 0 0; }
.tek-kpis { display: flex; flex-wrap: wrap; gap: var(--cds-gap-lg); }
.tek-chart-box { position: relative; }
.tek-kpi { white-space: pre-line; line-height: 1.2; font-family: var(--font-anthropic-serif); font-weight: 400; font-size: 2.6rem; font-variant-numeric: tabular-nums; min-height: 3rem; }
.tek-table-wrap { overflow: auto; max-height: 560px; }
.tek-card:has(.tek-wide) { grid-column: 1 / -1; }
.tek-table thead th { position: sticky; top: 0; z-index: 1; background: var(--color-panel); vertical-align: bottom; }
.tek-table th { font-size: var(--cds-font-size-caption); font-weight: var(--cds-font-weight-medium); color: var(--cds-text-secondary); }
.tek-wide th { min-width: 8.5rem; }
.tek-cross { position: relative; }
.tek-cross .tek-table { width: auto; }
.tek-cross .tek-table th, .tek-cross .tek-table td { border: 1px solid var(--color-border-line); vertical-align: top; }
.tek-cross thead { position: sticky; top: 0; z-index: 1; }
.tek-cross thead th { position: static; text-align: center; }
.tek-cross thead th.tek-left { text-align: left; vertical-align: bottom; }
.tek-cross tbody th { font-size: inherit; font-weight: inherit; color: inherit; background: var(--color-panel); }
.tek-cross .tek-stuck { position: sticky; left: 0; z-index: 1; background: var(--color-panel); max-width: 40vw; }
.tek-cross td { min-width: 4rem; }
.tek-cross td.tek-fill { min-width: 2.4rem; height: 1.6rem; }
.tek-card:has(.tek-many) { grid-column: 1 / -1; }
.tek-named th:first-child, .tek-named td:first-child { position: sticky; left: 0; background: var(--color-panel); max-width: 40vw; }
.tek-named thead th:first-child { z-index: 2; }
.tek-table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
.tek-table th, .tek-table td { text-align: left; padding: var(--cds-pad-xs) var(--cds-pad-sm); border-bottom: 1px solid var(--color-border-line); }
.tek-table .tek-num { text-align: right; }
.tek-scroll { overflow: auto; max-height: 420px; }
.tek-scroll svg { display: block; }
.tek-plot:focus { outline: none; }
.tek-plot:focus-visible { outline: 2px solid var(--color-fg-muted); outline-offset: 2px; border-radius: var(--cds-radius); }
.tek-keys { max-height: 190px; overflow-y: auto; display: flex; flex-wrap: wrap; gap: 2px var(--cds-gap-sm); margin: 0 0 var(--cds-gap-xs); }
.tek-key { font: inherit; font-size: var(--cds-font-size-caption); color: var(--cds-text-secondary); background: none; border: 0; border-radius: var(--cds-radius); padding: 2px 4px; display: inline-flex; align-items: center; gap: 6px; max-width: 100%; cursor: pointer; text-align: left; }
.tek-key:hover { color: var(--color-fg); }
.tek-key:focus-visible { outline: 2px solid var(--color-fg-muted); }
.tek-key[aria-pressed="true"] { color: var(--color-fg); text-decoration: underline; text-underline-offset: 3px; }
.tek-key i { flex: none; width: 10px; height: 10px; border-radius: 2px; }
.tek-key i.tek-line { height: 2px; width: 14px; border-radius: 1px; }
.tek-key span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.tek-pie { display: flex; flex-wrap: wrap; align-items: center; justify-content: center; gap: var(--cds-gap-md) var(--cds-gap-lg); min-height: 260px; }
.tek-pie .tek-keys { flex: 1 1 180px; max-width: 340px; flex-direction: column; flex-wrap: nowrap; margin: 0; min-width: 0; }
.tek-pie .tek-key { width: 100%; }
.tek-pie .tek-key b { margin-left: auto; padding-left: var(--cds-gap-sm); flex: none; color: var(--color-fg); font-weight: var(--cds-font-weight-medium); font-variant-numeric: tabular-nums; }
.tek-pie .tek-key em { flex: none; font-style: normal; min-width: 3.2em; text-align: right; font-variant-numeric: tabular-nums; }
.tek-tip-row { display: flex; align-items: center; gap: 6px; color: var(--cds-text-secondary); }
.tek-tip-row i { flex: none; width: 10px; height: 2px; }
.tek-tip-row span { overflow: hidden; text-overflow: ellipsis; max-width: 200px; }
.tek-tip-row b { margin-left: auto; padding-left: 12px; color: var(--color-fg); font-weight: var(--cds-font-weight-medium); font-variant-numeric: tabular-nums; }
.tek-tip-on, .tek-tip-head { color: var(--color-fg); font-weight: var(--cds-font-weight-medium); }
.tek-said { display: grid; grid-template-columns: auto 1fr; gap: 0 12px; white-space: pre-wrap; max-width: 320px; color: var(--color-fg); }
.tek-said .tek-line { grid-column: 1 / -1; min-height: 1.2em; }
.tek-said span { color: var(--cds-text-secondary); }
.tek-tip-sum { border-top: 1px solid var(--color-border-line); margin-top: 2px; padding-top: 2px; }
.tek-tip { z-index: 4; max-width: 100%; box-sizing: border-box; position: absolute; pointer-events: none; background: var(--cds-surface-popover); border: 1px solid var(--cds-border); box-shadow: var(--cds-shadow-popover); border-radius: var(--cds-radius); padding: var(--cds-pad-xs) var(--cds-pad-sm); font-size: var(--cds-font-size-caption); white-space: pre; }
.tek-missing p { color: var(--color-fg-muted); margin: 0; }
.tek-code { font-size: var(--cds-font-size-caption); margin-top: var(--cds-gap-xs) !important; }
.tek-msg { color: var(--color-bad); margin: 0; }
.tek-filters { display: flex; flex-wrap: wrap; gap: var(--cds-gap-md); align-items: end; margin: 0 0 var(--cds-gap-md); }
.tek-filter { max-width: 100%; min-width: 0; display: flex; flex-direction: column; gap: var(--cds-gap-xs); font-size: var(--cds-font-size-caption); color: var(--color-fg-muted); }
.tek-filter select, .tek-filter input { max-width: 100%; }
.tek-long { width: min(28rem, 80vw); resize: vertical; }
.tek-input { font: inherit; color: var(--color-fg); background-color: var(--color-bg); border: 1px solid var(--color-border-line); border-radius: var(--cds-radius); padding: var(--cds-pad-xs) var(--cds-pad-sm); }
.tek-checks { position: relative; }
.tek-checks summary { list-style: none; cursor: pointer; min-width: 10rem; }
.tek-checks summary::-webkit-details-marker { display: none; }
.tek-checks-list { position: absolute; z-index: 5; max-height: 18rem; overflow-y: auto; min-width: 100%; background: var(--cds-surface-popover); border: 1px solid var(--cds-border); box-shadow: var(--cds-shadow-popover); border-radius: var(--cds-radius); padding: var(--cds-pad-xs) var(--cds-pad-sm); }
.tek-check { display: flex; gap: var(--cds-gap-xs); align-items: center; color: var(--color-fg); white-space: nowrap; padding: 2px 0; }
.tek-head .tek-status { color: var(--color-fg); border-left: 3px solid var(--color-border-line); padding-left: var(--cds-pad-sm); }
.tek-legend { display: flex; flex-wrap: wrap; gap: var(--cds-gap-sm) var(--cds-gap-md); font-size: var(--cds-font-size-caption); color: var(--color-fg-muted); margin-top: var(--cds-gap-xs); }
.tek-legend span { display: inline-flex; align-items: center; gap: var(--cds-gap-xs); }
.tek-legend i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; }
.tek-head .tek-bill { font-size: var(--cds-font-size-caption); }
.tek-note { font-size: var(--cds-font-size-caption); color: var(--color-fg-muted); margin: var(--cds-gap-xs) 0 0; }
.tek-reset { font: inherit; color: var(--color-fg); background-color: var(--color-panel); border: 1px solid var(--color-border-line); border-radius: var(--cds-radius); padding: var(--cds-pad-xs) var(--cds-pad-sm); cursor: pointer; }
"""


BLANK = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")


def _js_value(v) -> str:
    return "true" if v is True else "false" if v is False else str(v)


def _us_date(v) -> str:
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)", str(v))
    return f"{int(m.group(2))}/{int(m.group(3))}/{m.group(1)}" if m else str(v)


def _text(runs: list, draw: str, ws: dict | None, spec: dict | None, filters: dict, params: dict,
          names: dict, sources: list = ()) -> str:
    """An author's own words, as Tableau shows them: bold and italic kept,
    and each value in them ("<[Parameters].[Year]>") followed as it changes.
    names: what "<Sheet Name>" and the like stand for."""
    out, n = [], 0
    cols = {c["field"]: c for c in (spec or {}).get("fields") or []}
    own = {f["field"]: f["blank"] for f in (ws or {}).get("filters_live") or []
           if f.get("field") and f.get("blank")}
    for p in looks.words(runs):
        if "token" not in p:
            x = html.escape(p["text"])
        elif p["token"] in names:
            x = html.escape(names[p["token"]])
        else:
            ref = looks.field_ref(p["token"]) or {}
            name = ref.get("name") or p["token"].strip("[]")
            if name == "Page Name" and ws:
                name = looks.page_of(ws) or name
            blank = params.get(name, {}).get("blank") if ref.get("datasource") == "Parameters" else own.get(name)
            n += 1
            at = f'data-draw="{draw}-w{n}"'
            if blank in filters:
                f = filters[blank]
                c = f["control"]
                said = [[_js_value(v), str(lab)] for v, lab in
                        zip(c.get("values") or [], c.get("labels") or c.get("values") or [], strict=True)]
                first = f["default"] if isinstance(f["default"], list) else [f["default"]]
                now = ", ".join(dict(said).get(_js_value(v), _us_date(_js_value(v))) for v in first) or "All"
                x = (f'<span {at} data-word="{html.escape(blank)}" '
                     f'data-said="{html.escape(json.dumps(said), quote=True)}">{html.escape(now)}</span>')
            elif ref.get("datasource") == "Parameters":
                saved = params.get(name, {})
                x = html.escape(_us_date(saved.get("text", "")))
            elif name in cols:
                chart = {"kind": "word", "source": spec["source"], "columns": [], "col": _axis_col(cols[name])}
                x = (f'<span {at} data-chart="{html.escape(json.dumps(chart, sort_keys=True), quote=True)}" '
                     f'data-source="{html.escape(spec["source"])}"></span>')
            else:
                col = looks._column(ws, name, sources) if ws else None
                x = html.escape((col or {}).get("caption") or looks.base_of(name))
        for k, el in (("bold", "strong"), ("italic", "em")):
            if p.get(k):
                x = f"<{el}>{x}</{el}>"
        out.append(x)
    return "".join(out).strip()


def _cut(items: list, key: str, size: str) -> list | None:
    """Items split into bands none of which crosses into the next, along
    one side; None when they do not split."""
    bands, end = [], None
    for it in sorted(items, key=lambda i: i[key]):
        if end is None or it[key] >= end - 800:         # of 100,000: less than 1% may overlap
            bands.append([it])
            end = it[key] + it[size]
        else:
            bands[-1].append(it)
            end = max(end, it[key] + it[size])
    return bands if len(bands) > 1 else None


def arrange(items: list, down: bool = True) -> str:
    """A dashboard's sheets and texts where Tableau has them: rows of
    columns of rows, each as wide a share of the page as in Tableau. On a
    narrow page they stand under each other, in reading order."""
    if len(items) == 1:
        return items[0]["html"]
    for way in ((True, False) if down else (False, True)):
        bands = _cut(items, "y" if way else "x", "h" if way else "w")
        if not bands:
            continue
        if way:
            return '<div class="tek-col">' + "".join(arrange(b, False) for b in bands) + "</div>"
        whole = sum(max(i["x"] + i["w"] for i in b) - min(i["x"] for i in b) for b in bands) or 1
        out = []
        for b in bands:
            share = (max(i["x"] + i["w"] for i in b) - min(i["x"] for i in b)) / whole
            out.append(f'<div class="tek-part" style="flex-grow:{max(1, round(share * 100))}">{arrange(b, True)}</div>')
        return '<div class="tek-row">' + "".join(out) + "</div>"
    # Laid over each other: in reading order.
    return '<div class="tek-grid">' + "".join(
        i["html"] for i in sorted(items, key=lambda i: (i["y"], i["x"]))) + "</div>"


def _controls(filters: list) -> str:
    """The page's filter bar: every choice known now is in the HTML."""
    if not filters:
        return ""
    out = []
    for f in filters:
        c, cap = f["control"], html.escape(f["caption"])
        typ = "number" if f["type"] in NUMBER_TYPES else f["type"]
        attrs = f'data-param="{f["blank"]}" data-type="{typ}" aria-label="{cap}"'
        if c["kind"] == "checks":
            boxes = "".join(f'<label class="tek-check"><input type="checkbox" value="{html.escape(v)}">'
                            f'<span>{html.escape(lab)}</span></label>'
                            for v, lab in zip(c["values"], c.get("labels") or c["values"], strict=True))
            out.append(f'<div class="tek-filter"><span>{cap}</span>'
                       f'<details class="tek-checks" {attrs}><summary class="tek-input">'
                       f'<span data-draw="pick-{f["blank"]}">—</span></summary>'
                       f'<div class="tek-checks-list">{boxes}</div></details></div>')
            continue
        if c["kind"] == "bound":
            typ_attr = {"date": "date", "datetime": "datetime-local"}.get(c["input"], "text")
            mode = ' inputmode="decimal"' if c["input"] == "number" else \
                ' step="1"' if c["input"] == "datetime" else ""
            out.append(f'<label class="tek-filter"><span>{cap}</span>'
                       f'<input type="{typ_attr}" class="tek-input"{mode} data-param="{f["blank"]}" '
                       f'data-type="bound" aria-label="{cap}" data-pattern="{html.escape(f["rule"]["pattern"])}">'
                       '</label>')
            continue
        if c["kind"] == "list":
            opts = "".join(f'<option value="{html.escape(_js_value(v))}">{html.escape(str(lab))}</option>'
                           for v, lab in zip(c["values"], c["labels"], strict=True))
            el = f'<select class="dash-select" {attrs}>{opts}</select>'
        elif c["kind"] == "number":
            lim = "".join(f' {k}="{c[k]}"' for k in ("min", "max", "step") if c.get(k) is not None)
            el = f'<input type="number" class="tek-input" {attrs}{lim}>'
        elif c["kind"] == "date":
            el = f'<input type="date" class="tek-input" {attrs}>'
        else:
            pattern = html.escape(f["rule"]["pattern"])
            if c.get("long"):
                el = f'<textarea class="tek-input tek-long" rows="3" {attrs} data-pattern="{pattern}"></textarea>'
            else:
                el = f'<input type="text" class="tek-input" maxlength="100" {attrs} data-pattern="{pattern}">'
        out.append(f'<label class="tek-filter"><span>{cap}</span>{el}</label>')
    return ('<div class="tek-filters" id="filters">' + "".join(out)
            + '<button type="button" class="tek-reset">Reset</button></div>')


CONTROLS_JS = """
(function () {
  const controls = () => document.querySelectorAll('[data-param]');
  const boxes = (el) => [...el.querySelectorAll('input[type=checkbox]')];
  // A list of picks: none means every value, so every box shows ticked.
  const picks = (el) => {
    const v = dash.params()[el.dataset.param];
    return Array.isArray(v) ? v : [];
  };
  const show = () => controls().forEach((el) => {
    if (el.dataset.type === 'list') {
      const p = picks(el);
      boxes(el).forEach((b) => { b.checked = p.length === 0 || p.includes(b.value); });
      return;
    }
    const v = dash.params()[el.dataset.param];
    if (v !== undefined && v !== null && document.activeElement !== el) el.value = String(v);
  });
  controls().forEach((el) => {
    if (el.dataset.type !== 'list') return;
    dash.draw('pick-' + el.dataset.param, (span) => {
      const p = picks(el);
      const one = boxes(el).find((b) => b.value === p[0]);
      span.textContent = p.length === 0 ? 'All' : p.length > 1 ? p.length + ' selected'
        : one ? one.nextElementSibling.textContent : p[0];
    });
  });
  // Send a box's value. True when it was sent, or was already the value in
  // use; false when it is not a value its rule takes.
  const commit = (el) => {
    const t = el.dataset.type;
    const now = dash.params()[el.dataset.param];
    let v = el.value.trim();
    if (el.validity && !el.validity.valid) return false;
    // A date-and-time box leaves out the seconds when they are zero.
    if (el.type === 'datetime-local' && /T\\d\\d:\\d\\d$/.test(v)) v += ':00';
    if (t === 'bound') {                              // empty: no limit
      if (!new RegExp(el.dataset.pattern, 'u').test(v)) return false;
    } else {
      // A list's "(All)" is empty, and a text may be.
      if (!v && el.tagName !== 'SELECT' && !el.dataset.pattern) return false;
      // A value is one line: a list pasted down the box is joined up.
      if (el.tagName === 'TEXTAREA') v = v.replace(/,\\s*\\n\\s*/g, ',').replace(/\\s*\\n\\s*/g, ' ');
      if (t === 'number') v = Number(v);
      else if (t === 'boolean') v = v === 'true';
      else if (el.dataset.pattern && !new RegExp(el.dataset.pattern, 'u').test(v)) return false;
    }
    if (v !== now) dash.setParams({ [el.dataset.param]: v });
    return true;
  };
  controls().forEach((el) => {
    if (el.dataset.type === 'list') {
      el.addEventListener('change', () => {
        const all = boxes(el);
        const p = all.filter((b) => b.checked).map((b) => b.value);
        if (p.length === 0) { show(); return; }       // one pick at least
        dash.setParams({ [el.dataset.param]: p.length === all.length ? [] : p });
      });
      return;
    }
    el.addEventListener('change', () => commit(el));
    // A phone's date picker gives whole dates as they are picked, and may
    // leave the box before it reports a change: send on input too, and on
    // leaving, send first and put the value in use back only if refused.
    if (el.type === 'date') el.addEventListener('input', () => commit(el));
    el.addEventListener('blur', () => { if (!commit(el)) show(); });
  });
  // A checklist closes on a tap or click outside it, and on Escape.
  const closeOthers = (keep) => document.querySelectorAll('details.tek-checks[open]')
    .forEach((d) => { if (d !== keep) d.open = false; });
  document.addEventListener('pointerdown', (e) => {
    closeOthers(e.target.closest ? e.target.closest('details.tek-checks') : null);
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeOthers(null); });
  document.querySelectorAll('.tek-reset').forEach((b) => b.addEventListener('click', () => {
    dash.resetParams();
    show();
  }));
  show();
})();
"""


def card_filters(queries: dict, checks: dict, inv: dict | None = None) -> tuple[dict, dict]:
    """Tableau's filter cards as dashboard filters: blank -> filter, for each
    card whose values were read, and blank -> reason for each kept at its
    saved picks."""
    read = checks.get("controls") or {}
    sheets = {w["name"]: w for w in (inv or {}).get("worksheets", [])}
    cards, renamed = {}, {}
    for w in sorted(queries["worksheets"], key=lambda w: w["name"]):
        for c in w.get("controls") or []:
            cards.setdefault(c["blank"], c)
            field = next((f["field"] for f in w.get("filters") or [] if f.get("blank") == c["blank"]), None)
            if field and w["name"] in sheets and c["blank"] not in renamed:
                renamed[c["blank"]] = dict(looks.filter_names(sheets[w["name"]], field, inv["datasources"]))
    ok, kept = {}, {}
    for b, c in sorted(cards.items()):
        if c.get("kind") == "range":
            # Two boxes, "from" and "to". The rule is a plain number or date,
            # or empty for no limit on that side.
            word = {"date": "date", "datetime": "date and time"}.get(c["type"], "number")
            for blank, end, value in zip(c["blanks"], ("from", "to"), c["default"], strict=True):
                ok[blank] = {"blank": blank, "name": f"{c['label']} {end}",
                             "caption": f"{c['label']} {end}", "type": "bound", "default": value,
                             "rule": {"pattern": c["pattern"],
                                      "description": f"Any {word}, or none for no limit"},
                             "control": {"kind": "bound", "input": c["type"]}}
            continue
        got = read.get(b) or {}
        if "values" not in got:
            reason = got.get("reason") or {"message": "Its values were not read."}
            kept[b] = f"{c['label']}: {reason['message']} {reason.get('detail') or ''}".strip()
            continue
        values = got["values"]
        labels = [renamed.get(b, {}).get(v, v) for v in values]
        f = {"blank": b, "name": c["label"], "caption": c["label"], "type": "string"}
        if c["one"] and c.get("all") is False:
            # A page: one value, always.
            ok[b] = f | {"default": c["default"], "rule": {"enum": values},
                         "control": {"kind": "list", "values": values, "labels": labels}}
        elif c["one"]:
            # One pick, or "" for every value, as Tableau's "(All)".
            ok[b] = f | {"default": c["default"], "rule": {"enum": [""] + values},
                         "control": {"kind": "list", "values": [""] + values,
                                     "labels": ["(All)"] + labels}}
        else:
            # Several picks; none means every value.
            ok[b] = f | {"type": "list", "default": c["default"],
                         "rule": {"type": "array", "items": {"enum": values},
                                  "minItems": 0, "maxItems": len(values)},
                         "control": {"kind": "checks", "values": values, "labels": labels}}
    return ok, kept


def bill_line(c: dict, limits: dict) -> str:
    """One query's billing, in words, for its card and the report."""
    from .checks import cost_usd, cost_words, size_words
    return (f"Bills to {c['billing_project']}. One run scans {size_words(c.get('bytes'))} "
            f"at the saved filter values, {cost_words(cost_usd(c.get('bytes'), limits))} "
            "at BigQuery's on-demand price.")


def billing_words(cost: dict) -> str:
    """Opening the page: what it scans, per billing project."""
    from .checks import cost_words, size_words
    parts = [f"{p['project']} {size_words(p['bytes'])} ({cost_words(p['cost_usd'])})"
             for p in cost.get("projects") or []]
    if not parts:
        return ""
    return (f"Opening the dashboard runs each chart's query once, about {size_words(cost['bytes'])} "
            f"scanned at the saved filter values, {cost_words(cost['cost_usd'])} at BigQuery's "
            f"on-demand price of ${cost['price_per_tib_usd']:g} per TiB. Billed by project: "
            + "; ".join(parts) + ".")


def _bar(inv: dict, queries: dict, filters: dict, used: set, par: dict, boards: dict) -> list:
    """The filters shown, by the titles and in the order Tableau has them:
    as they stand on the dashboards, then beside the sheets."""
    blank = {n: [p["blank"]] for n, p in par.items() if p.get("blank")}
    for w in queries["worksheets"]:
        ends = {c["blank"]: c["blanks"] for c in w.get("controls") or [] if c.get("blanks")}
        for f in w.get("filters") or []:
            if f.get("blank") and f.get("field"):
                blank.setdefault(f["field"], []).extend(ends.get(f["blank"], [f["blank"]]))
    names = [z["field"]["name"] for db in boards.values() for z in sorted(
        db["zones"], key=lambda z: (z.get("y") or 0, z.get("x") or 0))
        if z["type"] in ("filter", "paramctrl") and z.get("field")]
    names += [n for w in inv["worksheets"] for n in w.get("cards") or []]
    rank, called = {}, {}
    for n in names:
        for b in blank.get(n, []):
            rank.setdefault(b, len(rank))
    for w in inv["worksheets"]:
        for t in w.get("control_titles") or []:
            for b in blank.get(t["field"]["name"], []):
                if t["value"].strip() and "<" not in t["value"] and filters.get(b, {}).get("type") != "bound":
                    called.setdefault(b, t["value"].strip())
    return [filters[b] | ({"caption": called[b]} if b in called else {})
            for b in sorted(used, key=lambda b: (rank.get(b, len(rank)), filters[b]["caption"].lower(), b))]


def build(inv: dict, queries: dict, checks: dict, project: str | None = None, cat: dict | None = None,
          status: str | None = None) -> dict:
    """One plan per Claude dashboard: its title and its documents. status is
    stage 7's, once it has run: every status but "verified" is one line under
    the title, so a viewer sent the link knows what the numbers are.

    Each query runs and bills in its own project, the one stage 5 checked it
    in (checks.json). project is only for a checks.json from before 0.3.4,
    which has none."""
    from .verify import SHOWN
    from .checks import DEFAULT_LIMITS, control_defaults, cost_per_open, default_values
    from .errors import BugError
    limits = checks.get("limits") or DEFAULT_LIMITS
    filters, kept = params_mod.filters(inv, cat) if cat else ({}, {})
    cards, kept_cards = card_filters(queries, checks, inv)
    filters, kept = filters | cards, kept | kept_cards
    plan_defaults = (default_values(inv, cat) if cat else {}) | control_defaults(queries)
    constants = constant_fields(inv)
    ws_inv = {w["name"]: w for w in inv["worksheets"]}
    q_by = {w["name"]: w for w in queries["worksheets"]}
    c_by = {w["name"]: dict(w, billing_project=w.get("billing_project") or project)
            for w in checks["worksheets"]}
    passed = {n for n, c in c_by.items() if c["status"] == "passed"}
    if any(not c_by[n]["billing_project"] for n in passed):
        raise BugError("TEK-B002", "a query that passed with no billing project")
    cost = cost_per_open(list(c_by.values()), limits)

    groups, boards, bills = [], {}, {}
    on_a_dashboard = set()
    file_name = re.sub(r"\.(twbx?|tds)$", "", inv["source"].get("file") or "Workbook")
    par = {p["name"]: {"text": next((m["alias"] for m in p.get("members") or [] if m.get("alias") and
                                     m["value"]["raw"] == p.get("value")), None)
                       or str(looks.member(p.get("value"))["value"] or "")} for p in inv["parameters"]}
    for p in (cat or {}).get("parameters") or []:
        par.setdefault(p["name"], {})["blank"] = p["blank"]
    tab = {n: i for i, n in enumerate(inv.get("tabs") or [])}
    for db in sorted(inv["dashboards"], key=lambda d: (tab.get(d["name"], len(tab)), d["name"])):
        names = []
        for z in db["zones"]:
            if z["type"] == "worksheet" and z.get("name") and z["name"] not in names:
                names.append(z["name"])
        on_a_dashboard |= set(names)
        boards[db["name"]] = db
        groups.append((db["name"], names))
    loose = sorted((n for n, w in ws_inv.items() if n not in on_a_dashboard and not w["hidden"]),
                   key=lambda n: (tab.get(n, len(tab)), n))
    if loose:
        groups.append((OTHER_SHEETS if groups else inv["source"].get("file", "Workbook"), loose))

    title = re.sub(r"\.(twbx?|tds)$", "", inv["source"].get("file") or "Workbook").replace("_", " ")
    taken, datasets, sections, used = set(), {}, [], {}
    section_ids: set = set()
    used_filters: set = set()
    draw_n = 0
    levels: set = set()
    city_countries: set = set()
    for gname, names in groups:
        cards = []
        for n in names:
            if n in passed:
                if n not in used:
                    ds_id = dataset_id(n, taken)
                    # The SQL as compiled. Stage 5 ran it with every blank at
                    # its saved value, which is what the page sends first. A
                    # parameter that cannot be a dashboard filter is written
                    # in at that value; the others keep their blank and rule.
                    q = q_by[n]
                    blanks = sorted(set(BLANK.findall(q["sql"])))
                    fixed = {b: plan_defaults[b] for b in blanks if b not in filters and b in plan_defaults}
                    # Only those: the filters' blanks stay for the page.
                    run_sql = BLANK.sub(lambda m: fixed.get(m.group(1), m.group(0)), q["sql"])
                    if BLANK.search(run_sql) and not all(b in filters for b in BLANK.findall(run_sql)):
                        run_sql = c_by[n]["run_sql"]
                    live = sorted(set(BLANK.findall(run_sql)))
                    datasets[ds_id] = {
                        "title": n,
                        "description": f"The query for the Tableau worksheet “{n}”, migrated by Tableau Exit Kit.",
                        "source": {"kind": "call", "connector": CONNECTOR, "tool": TOOL,
                                   "args": {"projectId": c_by[n]["billing_project"], "query": run_sql}},
                        "langs": {"query": "sql"},
                    }
                    if live:
                        datasets[ds_id]["source"]["rules"] = {b: filters[b]["rule"] for b in live}
                        used_filters.update(live)
                    used[n] = (ds_id, q)
                ds_id, q = used[n]
                draw_n += 1
                spec = chart_spec(ws_inv[n], q, ds_id, constants, inv["datasources"])
                _live(spec, filters, par, {"Sheet Name": n, "Workbook Name": file_name},
                      {f["field"]: f["blank"] for f in q.get("filters") or [] if f.get("field") and f.get("blank")})
                said = spec.pop("notes", [])
                if spec["kind"] == "map":
                    # Points and cities are drawn on the world's outlines.
                    levels.add("country" if spec["level"] in ("xy", "city") else spec["level"])
                    if spec["level"] == "city":
                        levels.add("city")
                        if "us_state" in spec["context"]:
                            levels.add("us_state")      # the names of a row's state
                        city_countries.update(c_by[n].get("map_countries") or [])
                        if spec.get("defaults", {}).get("country"):
                            city_countries.add(spec["defaults"]["country"])
                w = ws_inv[n]
                title_html = _text(w["title_runs"], f"c{draw_n}t", w | {"filters_live": q.get("filters") or []},
                                   {"source": ds_id, "fields": looks.dress(w, q["columns"], inv["datasources"])},
                                   filters, par, {"Sheet Name": n, "Workbook Name": file_name}, inv["datasources"]) \
                    if w.get("title_runs") else None
                # A parameter on Detail shows nothing in Tableau either, and one
                # on Color is its one colour, which a table has.
                if spec["kind"] in ("table", "cross") and "tint" not in spec and any(
                        x.endswith(" on Color") for x in left_out(inv, n)):
                    spec["paint"] = inks.TABLEAU10[0]       # one value: Tableau's first colour
                gone = [x for x in left_out(inv, n) if not x.endswith(" on Detail")
                        and not (x.endswith(" on Color") and spec.get("paint"))]
                bills.setdefault(n, bill_line(c_by[n], limits))
                untitled = any(z["type"] == "worksheet" and z["name"] == n and z.get("untitled")
                               for z in (boards.get(gname) or {"zones": []})["zones"])
                cards.append(_card(spec, f"c{draw_n}", n, gone, None, said, title_html, untitled))
            else:
                reason = (c_by.get(n) or {}).get("reason") or (q_by.get(n) or {}).get("reason")
                if reason is None and n in ws_inv and ws_inv[n]["blocking"]:
                    code = ws_inv[n]["blocking"][0]
                    reason = {"code": code, "message": CATALOGUE[code].message,
                              "action": CATALOGUE[code].action}
                cards.append(_placeholder(n, reason))
        sid = "s-" + dataset_id(gname, section_ids)
        db = boards.get(gname)
        called, body = html.escape(gname), f'<div class="tek-grid">{"".join(cards)}</div>'
        if db:
            say = {"Sheet Name": gname, "Workbook Name": file_name}
            if db.get("title_runs") and any(z["type"] == "title" for z in db["zones"]):
                called = _text(db["title_runs"], sid + "t", None, None, filters, par, say) or called
            items = [{"html": c, **next({k: z.get(k) or 0 for k in "xywh"} for z in db["zones"]
                                        if z["type"] == "worksheet" and z["name"] == n)}
                     for n, c in zip(names, cards, strict=True)]
            for i, z in enumerate(db["zones"]):
                if z["type"] == "text" and (x := _text(z.get("runs") or [], f"{sid}x{i}", None, None, filters, par, say)):
                    side = {"1": " tek-mid", "2": " tek-end"}.get(next(
                        (r["align"] for r in z["runs"] if r.get("align")), ""), "")
                    items.append({"html": f'<div class="tek-text{side}">{x}</div>',
                                  **{k: z.get(k) or 0 for k in "xywh"}})
            if items:
                body = arrange(items)
        sections.append(f'<section class="tek-section" id="{sid}">'
                        + ("" if len(groups) == 1 and not db else f"<h2>{called}</h2>") + f"{body}</section>")

    loaders = "".join(_loader(ds_id, q["columns"])
                      for ds_id, q in sorted(used.values(), key=lambda v: v[0]))
    bar = _bar(inv, queries, filters, used_filters, par, boards)
    page = (
        '<meta name="dash-one-writer">\n<meta name="dash-form" content="dashboard">\n'
        f"<style>{CSS}</style>\n"
        f'<header class="tek-head"><h1>{html.escape(title)}</h1>'
        + (f'<p class="tek-status" id="status">{html.escape(SHOWN[status or "unverified"])}</p>'
           if (status or "unverified") in SHOWN else "")
        + "</header>\n"
        + _controls(bar) + "\n"
        + "\n".join(sections)
        # What Tableau does not say is at the foot, out of the way.
        + '\n<details class="tek-about"><summary>About this page</summary>'
        f"<p>Migrated from the Tableau workbook {html.escape(inv['source'].get('file') or '')}. "
        "Each chart runs live on BigQuery, with each viewer’s own access.</p>"
        + (f'<p class="tek-bill">{html.escape(billing_words(cost))}</p>' if cost["projects"] else "")
        + ("<ul>" + "".join(f'<li>{html.escape(n)}: {html.escape(b)}</li>' for n, b in bills.items()) + "</ul>"
           if bills else "") + "</details>"
        + f"\n<script>\n{loaders}</script>\n"
        + "".join(f'<script src="{GEO_FILES[lv]}"></script>\n' for lv in sorted(levels))
        + "<script src=\"charts.js\"></script>\n"
        + (f"<script>{CONTROLS_JS}</script>\n" if bar else "")
    )

    docs = {"dash/meta": {"title": title}, "files/index.html": {"text": page},
            **({"dash/params": {b: filters[b]["default"] for b in sorted(used_filters)}} if used_filters else {}),
            "files/charts.js": {"text": charts_js()},
            **{f"files/{GEO_FILES[lv]}": {"text": geo_file(lv, city_countries)} for lv in sorted(levels)}}
    for ds_id, body in datasets.items():
        docs[f"datasets/{ds_id}"] = body
    hashes = {p: "sha256:" + hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()
              for p, d in docs.items()}
    outcome = {n: ("migrated" if n in passed and any(n in names for _, names in groups)
                   else "placeholder" if any(n in names for _, names in groups) else "skipped")
               for n in ws_inv}
    return {"tool_version": TOOL_VERSION, "title": title, "documents": docs, "hashes": hashes,
            "outcomes": outcome,
            "datasets": {n: used[n][0] for n in sorted(used)},
            "billing": {n: c_by[n]["billing_project"] for n in sorted(used)},
            "cost_per_open": cost,
            "renamed": {n: got for n, (_, q) in sorted(used.items())
                        if (got := looks.renamed(ws_inv[n], q["columns"], inv["datasources"]))},
            "sections": [{"name": g, "worksheets": names} for g, names in groups],
            "filters": [{"caption": filters[b]["caption"], "blank": b, "rule": filters[b]["rule"]}
                        for b in sorted(used_filters)],
            "kept_at_saved_value": kept,
            "summary": {k: list(outcome.values()).count(k) for k in ("migrated", "placeholder", "skipped")}
                       | {"total": len(outcome)}}
