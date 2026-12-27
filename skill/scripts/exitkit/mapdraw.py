"""What the page draws for a map sheet: each layer's places, marks, colours
and words, as charts.js reads them. Which places a sheet names is read in
maps.py. See DESIGN.md section 12.
"""

from __future__ import annotations

from . import inks, looks, maps, viz

OUTLINED = frozenset({"county", "us_state", "country"})
STYLES = {"Multipolygon": "filled", "Heatmap": "heat", "Line": "line", "Pie": "pie", "Text": "text",
          "Circle": "points", "Shape": "points", "Square": "points"}


def spec_of(ws: dict, q: dict, cols: list, datasources: list, axis_col, words) -> dict:
    """The map as charts.js draws it."""
    first = q["map"]
    by_alias = {c["alias"]: c for c in cols}
    by = {side: [by_alias[a] for a in first.get("by", {}).get(side, [])] for side in ("rows", "cols")}
    made = []
    for m in maps.layers(first):
        one = dict(ws, panes=[ws["panes"][m["pane"]]]) if "pane" in m else ws
        x = layer_of(one, m, cols, axis_col)
        meas = [c for c in cols if c["role"] == "measure"]
        shown = by_alias.get(x["color"] or x["size"] or "")
        told = shown if shown in meas else meas[0] if meas else None
        x["paint"] = looks.paint_of(one, told, meas, datasources) if told else \
            next((h for p in one["panes"] if (h := looks._hex(p.get("colour")))), inks.TABLEAU10[0])
        if "pane" in m:
            x |= _merged(one, m, cols, by)
        x |= words(one)
        if not x.pop("labels"):
            x["text"] = None
        x.pop("only", None)
        made.append(x)
    out = made[0] | {"kind": "map"}
    if made[1:]:
        out["over"] = made[1:]
    if by["rows"] or by["cols"]:
        out["by"] = {"down": [axis_col(c) for c in by["rows"]], "across": [axis_col(c) for c in by["cols"]]}
    return out


def _merged(ws: dict, m: dict, cols: list, by: dict) -> dict:
    """What a layer's marks stand for, where another layer has more fields:
    its marks are then totals over those."""
    here = {f["field"]["name"] for p in ws["panes"] for f in p["encodings"] if f["field"]}
    own = {g["alias"] for g in m["geo"]} | {m.get("lat"), m.get("lon")} | {c["alias"] for x in by.values() for c in x}
    dims = [c for c in cols if c["role"] == "dimension"]
    mine = [c["alias"] for c in dims if c["field"] in here or c["alias"] in own]
    if len(mine) == len(dims):
        return {}
    return {"split": mine, "merge": [[c["alias"], viz.adds(c["field"])] for c in cols
                                     if c["role"] == "measure" and (c["field"] in here or c["alias"] in own)]
            + ([[m["members"], "join"]] if m.get("members") else [])}


def layer_of(ws: dict, m: dict, cols: list, axis_col) -> dict:
    """A layer: its places (or latitude and longitude), what colour, size
    and labels show, and how Tableau marks the places."""
    by_field = {c["field"]: c for c in cols}

    def channel(name):
        for pane in ws["panes"]:
            for e in pane["encodings"]:
                if e["channel"] == name and e["field"] and e["field"]["name"] in by_field:
                    return by_field[e["field"]["name"]]
        return None

    color, size, text, path, angle = (channel(x) for x in ("color", "size", "text", "path", "wedge-size"))
    # Tableau's "Automatic": filled when colour shows a measure, as it draws a
    # filled map then; points otherwise.
    style = STYLES.get(m["mark"]) or (
        "filled" if color and color["role"] == "measure" and not size else "points")
    dotted = style == "filled" and m["level"] not in OUTLINED
    if dotted:
        style = "points"        # at its centre: Tableau's outline is not known here
    # The place is the tooltip's title; its other place columns (the country
    # of a US state) say nothing more, so they are left out.
    shown = {m.get("lat"), m.get("lon")} | {g["alias"] for g in m["geo"]}
    out = {"level": m["level"], "style": style,
           "context": {g["level"]: g["alias"] for g in m["geo"][1:] if g["level"] in ("country", "us_state")},
           "defaults": m.get("defaults") or {},
           "geo": m["geo"][0]["alias"] if m["geo"] else None, "lat": m.get("lat"), "lon": m.get("lon"),
           "place": next((c["label"] for c in cols if m["geo"] and c["alias"] == m["geo"][0]["alias"]), None),
           "color": color["alias"] if color else None, "colorType": axis_col(color)["type"] if color else None,
           "colorCol": axis_col(color) if color else None,
           "size": size["alias"] if size and (size["role"] == "measure" or style != "line") else None,
           "text": text["alias"] if text else None, "textCol": axis_col(text) if text else None,
           "tips": [axis_col(c) for c in cols if c["alias"] not in shown]}
    if m.get("members"):
        out["members"] = m["members"]
    if dotted and m["level"] == "zip":
        out["dotted"] = True
    if path:
        out["path"] = path["alias"]
    if angle:
        out["angle"] = angle["alias"]
    if style == "line":
        out["lines"] = [c["alias"] for c in cols if c["role"] == "dimension" and c is not path
                        and c["alias"] not in shown and c["field"] in {e["field"]["name"] for p in ws["panes"]
                                                                       for e in p["encodings"] if e["field"]}]
    alpha = next((p["alpha"] for p in ws["panes"] if "alpha" in p), None)
    if alpha is not None:
        out["alpha"] = round(alpha / 255, 3)
    return out


def notes_of(spec: dict) -> list:
    """What the reader is told about places drawn otherwise than in Tableau."""
    if any(x.get("dotted") for x in maps.layers(spec)):
        return ["Tableau fills each ZIP code's area. This map has a dot at its centre."]
    return []
