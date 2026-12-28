"""Stage 6: the documents of one Claude dashboard per workbook, a section
per Tableau dashboard (DESIGN.md section 5, stage 6).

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

from . import MEASURE_VALUES, TOOL_VERSION, clicks, inks, looks, mapdraw, maps, params as params_mod, reflines, viz
from .errors import CATALOGUE
from .parse import bracket_parts

CONNECTOR = "Google Cloud BigQuery"
TOOL = "execute_sql_readonly"
NUMBER_TYPES = ("integer", "real", "decimal")
DATE_TYPES = ("date", "datetime", "timestamp")
CONTINUOUS = ("qk",)                    # Tableau's suffix for a continuous field
CHARTS_JS = Path(__file__).with_name("charts.js")
# The map files a page loads, by the kind of place: name in the dashboard -> source.
OTHER_SHEETS = "Other sheets"
# How a date field's values read on a chart, by the prefix Tableau gives the
# field: "tmn:Order Date:qk" is a whole month, "mn:Order Date:ok" its number.
DATE_UNITS = {"tyr": "year", "tqr": "quarter-year", "tmn": "month-year", "my": "month-year",
              "twk": "week", "tdy": "day", "md": "day", "qr": "quarter", "mn": "month", "wd": "weekday"}
DATE_PARTS = frozenset(DATE_UNITS) | {"yr", "dy", "wk", "hr"}
# Totals whose parts add up, so a stack's or a pie's whole means something.
# Marks card channels that name a value without changing the drawing.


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
    channels = _channels(ws_inv)
    inside = [c for c in dims + meas if "text" in channels.get(c["field"], ())]
    if on:
        if not (looks.NAMES in shelves[0] or any(f in by_field for f in shelves[1])):
            return None
    elif mark == "Square" or not any(c in dims for c in inside):
        return None                     # only words with a name among them stand alone
    # A name that only colours the words: a line of its own in the cell.
    inks_ = {f for f, ch in channels.items() if "color" in ch}
    extra = [c for c in dims if c["field"] not in on and c not in inside]
    if (extra and (named or mark == "Square" or not inside or {c["field"] for c in extra} != inks_)) \
            or any("size" in ch for ch in channels.values()):
        return None
    loose = [m for m in meas if m["field"] not in channels]
    if named:
        cells = [m for m in meas if m in loose or m in inside]
        if not cells or MEASURE_VALUES not in {f for f, ch in channels.items() if "text" in ch}:
            return None
    else:
        cells = inside
        bare = not meas and not channels and mark != "Square"      # names alone: Tableau writes "Abc"
        if loose or (not cells and not bare and not any("color" in channels.get(m["field"], ()) for m in meas)):
            return None
    hidden = set(ws_inv.get("unheaded") or [])
    spec = {"kind": "cross", "cells": [_axis_col(c) for c in cells], "blank": not cells,
            **{side: [({"measures": True} if f == looks.NAMES else _axis_col(by_field[f]))
                      | ({"dark": True} if f in hidden else {}) for f in shelf]
               for side, shelf in zip(("down", "across"), shelves, strict=True)},
            "tips": [_axis_col(m) for m in extra + [m for m in meas if m not in cells]]}
    if not named and bare:
        spec |= {"abc": True, "blank": False}
    if ws_inv.get("unlabelled"):
        spec["unlabelled"] = ws_inv["unlabelled"]
    return spec


def constant_fields(inv: dict) -> frozenset:
    """Calculated fields that are one number, such as MIN(0): the empty axes
    Tableau authors build donuts on. The sum of a 1 for each row is not one."""
    names = {}
    for ds in inv["datasources"]:
        for c in ds["columns"]:
            if m := re.fullmatch(r"\s*(?:(SUM|AVG|MIN|MAX)\s*\(\s*)?(-?\d+(?:\.\d+)?)\s*\)?\s*",
                                 str(c.get("formula") or ""), re.I):
                names[c["name"]] = (m.group(1) or "").upper(), float(m.group(2))
    out = set()
    for w in inv["worksheets"]:
        for shelf in ("rows", "cols"):
            for f in w[shelf]["fields"]:
                if f and f["name"].count(":") >= 2 and (one := names.get(f["name"].split(":", 1)[1].rsplit(":", 1)[0])):
                    how = one[0] or f["name"].split(":", 1)[0].upper()
                    if one[1] == 0 or how in ("AVG", "MIN", "MAX", "ATTR"):
                        out.add(f["name"])
    return frozenset(out)


def chart_spec(ws_inv: dict, q: dict, source: str, constants: frozenset = frozenset(),
               datasources: list = ()) -> dict:
    """The chart a sheet becomes, with its values written and ordered as
    Tableau's (looks.py). "notes": what the reader is told about its order."""
    cols = looks.dress(ws_inv, q["columns"], datasources)
    if q.get("map"):
        spec = {"source": source, "label": _plain_title(ws_inv), "columns": [_axis_col(c) for c in cols]} \
            | mapdraw.spec_of(ws_inv, q, cols, datasources, _axis_col, lambda ws: _words(ws, cols))
        inside = {n for x in maps.layers(spec) for n in x.pop("inside", [])}
        spec["notes"] = mapdraw.notes_of(spec) + _inside(inside)
        if "by" in spec and (order := looks.order_of(ws_inv, cols, datasources, bool(q.get("rows_only")),
                                                     q.get("sorters") or [])[0]):
            spec["order"] = order
        if not spec["notes"]:
            del spec["notes"]
        return _lost_colours(spec, ws_inv, cols, datasources)
    spec = _chart(ws_inv, q | {"columns": cols}, source, constants)
    # A number on Rows or Columns has an axis there, with nothing beside it too.
    measures = {c["field"] for c in cols if c["role"] == "measure"} | {viz.VALUES}
    on_axis = any(f and f["name"] in measures and viz.is_continuous(f["name"])
                  for s in ("rows", "cols") for f in ws_inv[s]["fields"])
    drawn = viz.spec_of(ws_inv, cols, datasources, _axis_col, lambda ws: _words(ws, cols),
                        bool(q.get("rows_only")), constants) \
        if spec["kind"] == "table" or spec["kind"] in ("kpi", "kpis") and on_axis else None
    if drawn:
        spec = {k: spec[k] for k in ("source", "label", "columns")} | drawn
        inside = {n for x in spec["layers"] for n in x.pop("inside", [])}
        if inside:
            spec["notes"] = spec.get("notes", []) + _inside(inside)
        for x in spec["layers"]:
            # A label of the mark's own number alone is what every label is.
            axis = [spec[s][x[a][0]][x[a][1]]["col"] for s, a in (("ys", "y"), ("xs", "x")) if x[a]]
            own = [c["name"] for c in ([x["angle"]] if "angle" in x else axis) if not c["dim"]]
            says = [p for p in x.get("says") or [] if str(p.get("t", "x")).strip()]
            if len(own) == 1 and len(says) == 1 and (says[0].get("c") or {}).get("name") == own[0]:
                x.pop("says")
        spec["columns"] = [{k: v for k, v in c.items() if k not in ("inks", "ramp")} for c in spec["columns"]]
    else:
        spec = _told(spec, ws_inv, cols)
    if spec["kind"] == "viz":
        spec = _lost_colours(spec, ws_inv, cols, datasources)
    if q.get("totals"):
        spec["totals"] = _totals(ws_inv, q, cols)
    if q.get("totals_left_out"):
        spec["notes"] = spec.get("notes", []) + [f"Tableau also shows totals here. This version cannot work out totals {q['totals_left_out']}."]
    if spec["kind"] in ("kpi", "kpis"):
        return spec
    order, notes = looks.order_of(ws_inv, cols, datasources, bool(q.get("rows_only")), q.get("sorters") or [])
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
        if MEASURE_VALUES in coloured:
            notes = notes + ["Tableau colours each number here by its size. This table does not."]
        if len(hit) == 1 and (hit[0].get("ramp") or hit[0]["role"] == "dimension"):
            # The numbers in the mark's colour, or on it (a highlight table).
            spec["tint"] = _axis_col(hit[0]) | {"fill": square}
        elif (p := next((x for p in ws_inv["panes"] if (x := looks._hex(p.get("colour")))), None)):
            spec["paint"] = p
    if spec["kind"] != "viz" and any(p.get("lines") for p in ws_inv["panes"]):
        notes = notes + [reflines.LOST]
    if spec["kind"] != "viz" and any(p.get("trend") for p in ws_inv["panes"]):
        notes = notes + [reflines.NO_TREND]
    if order:
        spec["order"] = order
    notes = notes + spec.pop("notes", [])
    return spec | ({"notes": notes} if notes else {})


def _totals(ws_inv: dict, q: dict, cols: list) -> dict:
    """The rows that are totals: how the page knows them, the names on each
    shelf they are over, and what Tableau writes in those names' place."""
    alias = {c["field"]: c["alias"] for c in cols if c["role"] == "dimension"}
    said = {(kind, alias[f]): text for kind, f, text in ws_inv.get("total_labels") or [] if f in alias}
    sides = [[alias[f["name"]] for f in ws_inv[s]["fields"] if f and f["name"] in alias
              and f["name"].rsplit(":", 1)[-1] not in viz.CONTINUOUS] for s in ("rows", "cols")]
    coloured = {f for p in [ws_inv] + ws_inv["panes"] for c in p.get("colours") or [] if c.get("totals")
                for f in [c["field"]]}
    return {k: v for k, v in q["totals"].items() if k != "called"} | {
        "sides": [[[a, said.get(("total", a), "Grand Total") if not i else
                    said.get(("subtotal", side[i - 1]), said.get(("subtotal", a), "Total"))]
                   for i, a in enumerate(side)] for side in sides]} | (
        {"coloured": True} if coloured & {c["field"] for c in cols} else {})


def _plain_title(ws_inv: dict) -> str:
    """The chart's name for a screen reader: its title, or the sheet's name
    where the title holds values that change."""
    title = (ws_inv["title"] or "").replace("\u00c6", "").strip()
    return title if title and not looks._TOKEN.search(title) else ws_inv["name"]


def _lost_colours(spec: dict, ws_inv: dict, cols: list, datasources: list) -> dict:
    lost = sorted({x for c in cols if c.get("ramp")
                   and (x := looks.ramp_of(looks._colour_rule(ws_inv, c["field"], datasources))[1])})
    return spec if not lost else spec | {"notes": spec.get("notes", []) + [
        f"Tableau's colours “{x}” are not known here, so these are its usual ones." for x in lost]}


def _words(ws: dict, cols: list) -> dict:
    """A layer's tooltip and labels (looks.told_of), from its one pane."""
    x = looks.told_of(ws, None, {c["field"]: {k: v for k, v in _axis_col(c).items() if k not in ("inks", "ramp")}
                                 for c in cols})
    if [{k: v for k, v in p.items() if k in "tcvn"} for p in x.get("says") or []] == [{"v": True}]:
        x.pop("says")
    return x


def _inside(names: set) -> list:
    """A sheet drawn in Tableau's tooltip, which is told and not drawn."""
    return ["Tableau's tooltip also draws " + ", ".join(f"“{n}”" for n in sorted(names)) + ". This one does not."] \
        if names else []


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
        x = looks.told_of(ws_inv, field.get((s.get("val") or {}).get("name") or s.get("y")), by_field)
        inside |= set(x.pop("inside", []))
        says = x.get("says")
        said = [{k: v for k, v in p.items() if k in "tcvn"} for p in says or [] if str(p.get("t", "x")).strip()]
        if said in ([{"v": True}], [{"c": by_field.get(field.get((s.get("val") or {}).get("name")))}]):
            x.pop("says")               # the number drawn, which every label is
        if s["kind"] in ("kpi", "cross"):
            x.pop("labels")
            x.pop("only", None)
        if s["kind"] == "cross" and (len(x.get("says") or []) < 2 or any(
                "measures" in c for c in s["down"] + s["across"]) or not s["cells"]):
            x.pop("says", None)
        s.update(x)
    if inside:
        spec["notes"] = spec.get("notes", []) + _inside(inside)
    return spec


def _live(spec: dict, filters: dict, params: dict, names: dict, own: dict) -> None:
    """The parameters in marks' words: followed where the page has a control
    for them, else written as saved. own: a sheet's filtered field -> its
    control's blank, for the page shown."""
    for axis in (a for b in spec.get("ys", []) + spec.get("xs", []) for a in b):
        # A bin's size: a number, or a parameter's, which may have a control.
        if isinstance(p := axis["col"].get("bin"), str):
            saved = params.get(bracket_parts(p)[-1], {})
            axis["col"] = axis["col"] | {"bin": {
                **({"w": saved["blank"]} if saved.get("blank") in filters else {}),
                **({"size": float(saved["text"])} if re.fullmatch(r"\d+(\.\d+)?", saved.get("text") or "") else {})}}
    for line in (x for s in spec.get("layers") or [] for x in s.get("lines") or []):
        if isinstance(at := line.get("at"), dict):
            saved = params.get(at["param"], {})
            line["at"] = {**({"w": saved["blank"]} if saved.get("blank") in filters else {}), "saved": saved.get("raw") or saved.get("text")}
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


def _chart(ws_inv: dict, q: dict, source: str, constants: frozenset) -> dict:
    """What a sheet is: a map, words in a grid, a number or several. Anything
    else is a "table", which viz.py draws when there is something to draw."""
    cols = q["columns"]
    dims = [c for c in cols if c["role"] == "dimension"]
    meas = [c for c in cols if c["role"] == "measure"]
    marks = {p["mark"] for p in ws_inv["panes"]}
    mark = marks.pop() if len(marks) == 1 else None
    spec = {"source": source, "label": _plain_title(ws_inv),
            "columns": [_axis_col(c) for c in cols]}

    if not any(c.get("bin") for c in dims) and not q.get("rows_only") and mark != "Pie":
        if cross := _cross_spec(ws_inv, dims, meas, mark):
            return spec | cross
        on = {s: {f["name"] for f in ws_inv[s]["fields"] if f} for s in ("rows", "cols")}
        crossed = all(any(m["field"] in on[s] for m in meas) for s in on)       # a measure against another
        if not dims and meas and mark in ("Automatic", "Text", None) and not crossed \
                and "Pie" not in {p["mark"] for p in ws_inv["panes"]}:
            if len(meas) == 1:
                return spec | {"kind": "kpi", "y": meas[0]["alias"], "val": _axis_col(meas[0])}
            # Several headline numbers, each with its own label.
            return spec | {"kind": "kpis", "panels": [
                {"kind": "kpi", "y": m["alias"], "val": _axis_col(m), "title": m["label"],
                 "source": source, "label": m["label"], "columns": spec["columns"]} for m in meas]}
    return spec | {"kind": "table"}


def _loader(ds_id: str, cols: list, totals: dict | None = None) -> str:
    """Turn BigQuery's answer into rows, numbers as numbers where no digit is lost."""
    nums = [c["alias"] for c in cols if c["type"] in NUMBER_TYPES] + ([totals["name"]] if totals else [])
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
          said: list = (), title_html: str | None = None, untitled: bool = False, ground: str | None = None) -> str:
    """left_out: what the chart does not draw, each a line under it, such
    as a parameter on Tableau's Marks card (TEK-N016). bill: the line that
    says which project its query bills to, and what a run scans. said: notes in full
    sentences. ground: the sheet's own background."""
    t = "" if untitled else title_html or html.escape(title)
    notes = "".join(f'<p class="tek-note">Not drawn: {html.escape(x)}.</p>' for x in left_out or [])
    notes += "".join(f'<p class="tek-note">{html.escape(x)}</p>' for x in said)
    if bill:
        notes += f'<p class="tek-note tek-bill">{html.escape(bill)}</p>'
    on = f' style="--color-panel:{ground};--tek-ink:{_ink_on(ground)}"' if ground else ""
    cls_ = "tek-card tek-ground" if ground else "tek-card"
    if spec["kind"] in ("panels", "kpis"):
        # Each panel is a drawing of its own; its title is known now, so it
        # is in the HTML.
        cls = "tek-kpis" if spec["kind"] == "kpis" else "tek-panels"
        inner = "".join(f'<div class="tek-panel"><h4>{html.escape(p["title"])}</h4>'
                        + _body(p, f"{draw}p{i}") + "</div>"
                        for i, p in enumerate(spec["panels"], 1))
        return (f'<article class="{cls_}"{on} id="{draw}-card" aria-label="{html.escape(title)}" data-embeddable>'
                f'<h3>{t}</h3><div class="{cls}">{inner}</div>{notes}</article>')
    return (f'<article class="{cls_}"{on} id="{draw}-card" aria-label="{html.escape(title)}" data-embeddable>'
            f'<h3>{t}</h3>{_body(spec, draw)}{notes}</article>')


def _ink_on(ground: str) -> str:
    """White or near-black, whichever reads better on a background."""
    r, g, b = (int(ground[i:i + 2], 16) / 255 for i in (1, 3, 5))
    light = sum(k * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4)
                for k, x in ((0.2126, r), (0.7152, g), (0.0722, b)))
    return "#ffffff" if 1.05 / (light + 0.05) > (light + 0.05) / 0.058 else "#1a1a1a"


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
    code = html.escape(": ".join(x for x in (reason["code"], str(reason.get("detail") or "")[:200]) if x)) if reason else ""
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
.tek-text { overflow-wrap: anywhere; white-space: pre-line; align-self: stretch; }
.tek-mid { text-align: center; }
.tek-end { text-align: right; }
.tek-card h3 { white-space: pre-line; }
.tek-card h3:empty { display: none; }
.tek-about { margin-top: var(--cds-gap-lg); font-size: var(--cds-font-size-caption); color: var(--color-fg-muted); }
.tek-about summary { cursor: pointer; }
.tek-ramp { flex: none; width: 120px; height: 10px; border-radius: 2px; }
.tek-card { background: var(--color-panel); border: 1px solid var(--color-border-line); border-radius: var(--cds-radius); padding: var(--cds-pad-lg); min-width: 0; }
/* A sheet with a background of its own: the card has it, and words that read on it. */
.tek-ground { color: var(--tek-ink); --color-fg: var(--tek-ink); --color-fg-muted: color-mix(in srgb, var(--tek-ink) 78%, var(--color-panel)); --cds-text-secondary: var(--color-fg-muted); --color-border-line: color-mix(in srgb, var(--tek-ink) 22%, var(--color-panel)); --cds-chart-grid: color-mix(in srgb, var(--tek-ink) 14%, var(--color-panel)); --cds-chart-axis: color-mix(in srgb, var(--tek-ink) 45%, var(--color-panel)); --cds-surface-popover: var(--color-panel); --cds-border: var(--color-border-line); }
.tek-card h3 { font-size: var(--cds-font-size-body); font-weight: var(--cds-font-weight-medium); margin: 0 0 var(--cds-gap-sm); }
.tek-chart { min-height: 260px; }
.tek-panel h4, .tek-card > h4 { font-size: var(--cds-font-size-caption); font-weight: var(--cds-font-weight-medium); color: var(--color-fg-muted); margin: var(--cds-gap-sm) 0 0; }
.tek-kpis { display: flex; flex-wrap: wrap; gap: var(--cds-gap-lg); }
.tek-chart-box { position: relative; }
.tek-maps { display: grid; overflow-x: auto; gap: 4px; }
.tek-maps-head { font-size: var(--cds-font-size-caption); text-align: center; align-self: center; }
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
.tek-cross .tek-abc { color: var(--color-fg-muted); }
.tek-cross .tek-alone td { border: 0; text-align: center; white-space: pre-line; }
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
.tek-checks[data-exclude] input:checked + span { text-decoration: line-through; }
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
                       f'<details class="tek-checks" {attrs}{" data-exclude" if c.get("exclude") else ""}>'
                       '<summary class="tek-input">'
                       f'<span data-draw="pick-{f["blank"]}">—</span></summary>'
                       f'<div class="tek-checks-list">{boxes}</div></details></div>')
            continue
        if c["kind"] == "bound":
            typ_attr = {"date": "date", "datetime": "datetime-local"}.get(c["input"], "text")
            # To the second, or to the fraction of one the saved end has.
            mode = ' inputmode="decimal"' if c["input"] == "number" else \
                f' step="{"0.001" if "." in str(f.get("default") or "") else "1"}"' if c["input"] == "datetime" else ""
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
  // A list of picks: none means every value, so every box shows ticked. On a
  // card that excludes, the ticked values are the ones left out, as in Tableau.
  const leaves = (el) => el.hasAttribute('data-exclude');
  const picks = (el) => {
    const v = dash.params()[el.dataset.param];
    return Array.isArray(v) ? v : [];
  };
  const show = () => controls().forEach((el) => {
    if (el.dataset.type === 'list') {
      const p = picks(el);
      boxes(el).forEach((b) => { b.checked = p.includes(b.value) || (p.length === 0 && !leaves(el)); });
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
      const said = p.length > 1 ? p.length + (leaves(el) ? ' values' : ' selected') : one ? one.nextElementSibling.textContent : p[0];
      span.textContent = p.length === 0 ? 'All' : (leaves(el) ? 'All but ' : '') + said;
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
        if (leaves(el)) {
          if (p.length === all.length) { show(); return; }      // one value kept at least
          dash.setParams({ [el.dataset.param]: p });
          return;
        }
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
        labels = [renamed.get(b, {}).get(v, v) for v in map(params_mod.plain, values)]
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
            # Several picks; none means every value. On a card that excludes,
            # the picks are the values left out.
            out = {"exclude": True} if c.get("exclude") else {}
            ok[b] = f | {"type": "list", "default": c["default"],
                         "rule": {"type": "array", "items": {"enum": values},
                                  "minItems": 0, "maxItems": len(values),
                                  **({"description": "The values to leave out"} if out else {})},
                         "control": {"kind": "checks", "values": values, "labels": labels} | out}
    return ok, kept


def _names(control: dict) -> dict:
    """What a list's values are called on the page, for the report: a pick
    may be a code (params.choice), which is not what a reader sees."""
    if "labels" not in control:
        return {}
    return {"names": [str(n) for v, n in zip(control["values"], control["labels"], strict=True) if v != ""]}


def bill_line(c: dict, limits: dict) -> str:
    """One query's billing, in words, for its card and the report."""
    from .checks import billed_bytes, cost_usd, cost_words, size_words
    billed = billed_bytes(c.get("bytes"), c.get("tables"))
    return (f"Bills to {c['billing_project']}. One run scans {size_words(c.get('bytes'))} "
            f"at the saved filter values{_least(c.get('bytes'), billed)}, "
            f"{cost_words(cost_usd(billed, limits))} at BigQuery's on-demand price.")


def _least(scanned, billed) -> str:
    """What is billed, where BigQuery's minimum makes it more than the scan."""
    from .checks import size_words
    return f" and is billed as {size_words(billed)}, BigQuery's minimum" if billed and billed > (scanned or 0) else ""


def billing_words(cost: dict) -> str:
    """Opening the page: what it scans, per billing project."""
    from .checks import cost_words, size_words
    # A plan of before the minimum was counted has no billed amount: the scan stands in.
    def billed(p):
        return p.get("billed_bytes", p["bytes"])
    parts = [f"{p['project']} {size_words(p['bytes'])} scanned, {size_words(billed(p))} billed "
             f"({cost_words(p['cost_usd'])})" for p in cost.get("projects") or []]
    if not parts:
        return ""
    return (f"Opening the dashboard runs each chart's query once, about {size_words(cost['bytes'])} "
            f"scanned at the saved filter values and {size_words(billed(cost))} billed (BigQuery bills "
            f"at least 10 MB for each table a query reads), {cost_words(cost['cost_usd'])} at BigQuery's "
            f"on-demand price of ${cost['price_per_tib_usd']:g} per TiB. By project: "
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


class _Page:
    """What the sections of one page share: the workbook's stages, the filters
    a viewer can set, and what has been made so far (each sheet's stored
    query, the maps' files, the lines of the bill)."""

    def __init__(self, inv, queries, checks, project, cat):
        from .checks import DEFAULT_LIMITS, control_defaults, default_values
        from .errors import BugError
        self.inv, self.queries = inv, queries
        self.limits = checks.get("limits") or DEFAULT_LIMITS
        filters, kept = params_mod.filters(inv, cat) if cat else ({}, {})
        cards, kept_cards = card_filters(queries, checks, inv)
        self.clicked = clicks.filters(queries)
        self.filters, self.kept = filters | cards | self.clicked, kept | kept_cards
        self.plan_defaults = (default_values(inv, cat) if cat else {}) | control_defaults(queries)
        self.constants = constant_fields(inv)
        self.ws_inv = {w["name"]: w for w in inv["worksheets"]}
        self.q_by = {w["name"]: w for w in queries["worksheets"]}
        self.c_by = {w["name"]: dict(w, billing_project=w.get("billing_project") or project)
                     for w in checks["worksheets"]}
        self.passed = {n for n, c in self.c_by.items() if c["status"] == "passed"}
        if any(not self.c_by[n]["billing_project"] for n in self.passed):
            raise BugError("TEK-B002", "a query that passed with no billing project")
        self.file_name = re.sub(r"\.(twbx?|tds)$", "", inv["source"].get("file") or "Workbook")
        self.par = {p["name"]: {"text": next((m["alias"] for m in p.get("members") or [] if m.get("alias") and
                                              m["value"]["raw"] == p.get("value")), None)
                                or str(looks.member(p.get("value"))["value"] or ""),
                                "raw": looks.member(p.get("value"))["value"]} for p in inv["parameters"]}
        for p in (cat or {}).get("parameters") or []:
            self.par.setdefault(p["name"], {})["blank"] = p["blank"]
        self.boards = {}
        self.groups = self._groups()
        section_ids: set = set()
        self.sids = {g: "s-" + dataset_id(g, section_ids) for g, _ in self.groups}
        self.places = {(g if g in self.boards else None, n): f"c{i}" for i, (g, n) in
                       enumerate(((g, n) for g, names in self.groups for n in names if n in self.passed), 1)}
        self.lights = clicks.lights(inv, queries, self.places)
        self.taken, self.datasets, self.used, self.used_filters = set(), {}, {}, set()
        self.files, self.bills = maps.Files(), {}

    def _groups(self) -> list:
        """The page's sections in tab order: each Tableau dashboard with its
        sheets, then the sheets on none."""
        inv, groups, on_a_dashboard = self.inv, [], set()
        tab = {n: i for i, n in enumerate(inv.get("tabs") or [])}
        for db in sorted(inv["dashboards"], key=lambda d: (tab.get(d["name"], len(tab)), d["name"])):
            names = []
            for z in db["zones"]:
                if z["type"] == "worksheet" and z.get("name") and z["name"] not in names:
                    names.append(z["name"])
            on_a_dashboard |= set(names)
            self.boards[db["name"]] = db
            groups.append((db["name"], names))
        loose = sorted((n for n, w in self.ws_inv.items() if n not in on_a_dashboard and not w["hidden"]),
                       key=lambda n: (tab.get(n, len(tab)), n))
        if loose:
            groups.append((OTHER_SHEETS if groups else inv["source"].get("file", "Workbook"), loose))
        return groups

    def _dataset(self, n: str) -> tuple:
        """A sheet's stored query, made once: its id and its compiled query."""
        if n not in self.used:
            filters, plan_defaults, c_by = self.filters, self.plan_defaults, self.c_by
            ds_id = dataset_id(n, self.taken)
            # The SQL as compiled. Stage 5 ran it with every blank at
            # its saved value, which is what the page sends first. A
            # parameter that cannot be a dashboard filter is written
            # in at that value; the others keep their blank and rule.
            q = self.q_by[n]
            blanks = sorted(set(BLANK.findall(q["sql"])))
            fixed = {b: plan_defaults[b] for b in blanks if b not in filters and b in plan_defaults}
            # Only those: the filters' blanks stay for the page.
            run_sql = BLANK.sub(lambda m: fixed.get(m.group(1), m.group(0)), q["sql"])
            if BLANK.search(run_sql) and not all(b in filters for b in BLANK.findall(run_sql)):
                run_sql = c_by[n]["run_sql"]
            live = sorted(set(BLANK.findall(run_sql)))
            self.datasets[ds_id] = {
                "title": n,
                "description": f"The query for the Tableau worksheet “{n}”, migrated by Tableau Exit Kit.",
                "source": {"kind": "call", "connector": CONNECTOR, "tool": TOOL,
                           "args": {"projectId": c_by[n]["billing_project"], "query": run_sql}},
                "langs": {"query": "sql"},
            }
            if live:
                self.datasets[ds_id]["source"]["rules"] = {b: filters[b]["rule"] for b in live}
                self.used_filters.update(live)
            self.used[n] = (ds_id, q)
        return self.used[n]

    def _chart(self, gname: str, n: str) -> str:
        """The card of a sheet whose query passed."""
        inv, queries, filters, par, file_name = self.inv, self.queries, self.filters, self.par, self.file_name
        ws_inv, c_by, boards = self.ws_inv, self.c_by, self.boards
        ds_id, q = self._dataset(n)
        spec = chart_spec(ws_inv[n], q, ds_id, self.constants, inv["datasources"])
        _live(spec, filters, par, {"Sheet Name": n, "Workbook Name": file_name},
              {f["field"]: f["blank"] for f in q.get("filters") or [] if f.get("field") and f.get("blank")})
        here = gname if gname in boards else None
        card = self.places[here, n]
        said = spec.pop("notes", []) + clicks.notes(queries, n, here)
        if spec["kind"] in ("viz", "cross", "table", "map") and (does := clicks.picks(queries, here, n, self.sids)):
            spec["picks"] = does
        if card in self.lights:
            spec["lights"] = self.lights[card]
        if spec["kind"] == "map":
            self.files.add(spec, c_by[n])
        w = ws_inv[n]
        title_html = _text(w["title_runs"], f"{card}t", w | {"filters_live": q.get("filters") or []},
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
        self.bills.setdefault(n, bill_line(c_by[n], self.limits))
        untitled = w["title"] == "" or any(z["type"] == "worksheet" and z["name"] == n and z.get("untitled")
                                           for z in (boards.get(gname) or {"zones": []})["zones"])
        return _card(spec, card, n, gone, None, said, title_html, untitled, looks.ground_of(w))

    def _placeholder(self, n: str) -> str:
        """The card of a sheet that did not migrate, with the reason."""
        c_by, q_by, ws_inv = self.c_by, self.q_by, self.ws_inv
        reason = (c_by.get(n) or {}).get("reason") or (q_by.get(n) or {}).get("reason")
        if reason is None and n in ws_inv and ws_inv[n]["blocking"]:
            code = ws_inv[n]["blocking"][0]
            reason = {"code": code, "message": CATALOGUE[code].message,
                      "action": CATALOGUE[code].action}
        return _placeholder(n, reason)

    def section(self, gname: str, names: list) -> str:
        """One section: a Tableau dashboard's sheets and texts where its author
        put them, or the sheets on no dashboard."""
        filters, par, groups = self.filters, self.par, self.groups
        cards = [self._chart(gname, n) if n in self.passed else self._placeholder(n) for n in names]
        sid = self.sids[gname]
        db = self.boards.get(gname)
        called, body = html.escape(gname), f'<div class="tek-grid">{"".join(cards)}</div>'
        if db:
            say = {"Sheet Name": gname, "Workbook Name": self.file_name}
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
        return (f'<section class="tek-section" id="{sid}">'
                        + ("" if len(groups) == 1 and not db else f"<h2>{called}</h2>") + f"{body}</section>")


def build(inv: dict, queries: dict, checks: dict, project: str | None = None, cat: dict | None = None,
          status: str | None = None, said: str | None = None) -> dict:
    """One plan per Claude dashboard: its title and its documents. status is
    stage 7's, once it has run: every status but "verified" is one line under
    the title, so a viewer sent the link knows what the numbers are.

    Each query runs and bills in its own project, the one stage 5 checked it
    in (checks.json). project is only for a checks.json from before 0.3.4,
    which has none."""
    from .verify import SHOWN
    from .checks import cost_per_open
    pg = _Page(inv, queries, checks, project, cat)
    filters, kept, clicked, par, boards, groups = pg.filters, pg.kept, pg.clicked, pg.par, pg.boards, pg.groups
    ws_inv, c_by, passed = pg.ws_inv, pg.c_by, pg.passed
    cost = cost_per_open(list(c_by.values()), pg.limits)
    title = re.sub(r"\.(twbx?|tds)$", "", inv["source"].get("file") or "Workbook").replace("_", " ")
    sections = [pg.section(g, names) for g, names in groups]
    datasets, used, used_filters, files, bills = pg.datasets, pg.used, pg.used_filters, pg.files, pg.bills

    geo_files = files.documents()
    loaders = "".join(_loader(ds_id, q["columns"] + q.get("sorters", []), q.get("totals"))
                      for ds_id, q in sorted(used.values(), key=lambda v: v[0]))
    used_controls = used_filters - set(clicked)
    bar = _bar(inv, queries, filters, used_controls, par, boards)
    page = (
        '<meta name="dash-one-writer">\n<meta name="dash-form" content="dashboard">\n'
        f"<style>{CSS}</style>\n"
        f'<header class="tek-head"><h1>{html.escape(title)}</h1>'
        + (f'<p class="tek-status" id="status">{html.escape(said or SHOWN[status or "unverified"])}</p>'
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
        + "".join(f'<script src="{name}"></script>\n' for name in geo_files)
        + "<script src=\"charts.js\"></script>\n"
        + (f"<script>{CONTROLS_JS}</script>\n" if bar else "")
    )

    docs = {"dash/meta": {"title": title}, "files/index.html": {"text": page},
            **({"dash/params": {b: filters[b]["default"] for b in sorted(used_filters)}} if used_filters else {}),
            "files/charts.js": {"text": charts_js()},
            **{f"files/{name}": {"text": text} for name, text in geo_files.items()}}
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
                        | _names(filters[b]["control"]) for b in sorted(used_controls)],
            "clicks": [{k: c[k] for k in ("dashboard", "sheet", "targets", "lost")} for c in queries.get("clicks") or []],
            "kept_at_saved_value": kept,
            "summary": {k: list(outcome.values()).count(k) for k in ("migrated", "placeholder", "skipped")}
                       | {"total": len(outcome)}}
