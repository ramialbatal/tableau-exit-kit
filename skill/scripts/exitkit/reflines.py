"""Reference lines, bands, distributions, box plots and trend lines, as the page is told of them.
parse.py reads them from the workbook; charts.js works them out from the
marks on the page, so a line follows the filters as Tableau's does."""

import re

from . import looks

# Tableau's name of a computation -> the word its label has for it.
COMPUTED = {"average": "Average", "median": "Median", "min": "Minimum", "max": "Maximum",
            "sum": "Sum", "total": "Total", "constant": "Constant", "stdev": "", "quantiles": "", "box": ""}
DASHES = {"dotted": "1 3", "dashed": "5 4", "solid": ""}
VALUE, STEP = {"v": 1}, {"p": 1}        # a label's pieces that the page fills in
LOST = "Tableau also draws a reference line here, of a value this chart cannot work out."
NO_TREND = "Tableau also draws a trend line here. A table has none."
LOST_TREND = "Tableau also draws a trend line here, of a kind that needs numbers on both axes."


def add(ws: dict, layers: list, known: dict) -> set:
    """layers: [(the page's layer, its pane, its y axis, its x axis)]. Gives
    each layer its "lines"; returns the notes for those left out."""
    notes = set()
    for pane in ws["panes"]:
        given = {x["id"] for x in pane.get("lines") or []}
        for line in pane.get("lines") or []:
            on = [(x, p, side, a) for x, p, y, z in layers for side, a in (("y", y), ("x", z))
                  if a and a["field"] == line["axis"]]
            on = [o for o in on if o[1] is pane] or on
            what = _line(line, on[0][3]["col"], known, given) if on else None
            if not what:
                notes.add(LOST)
                continue
            for layer, _p, side, a in on:
                layer.setdefault("lines", []).append({"side": side} | what | _look(ws, line, side, a["col"]))
        if trend := pane.get("trend"):
            for layer, p, y, x in layers:
                if p is pane and not (x and y) and (trend["fit"] in ("log", "power") or "zero" in trend):
                    notes.add(LOST_TREND)       # names have a place, but no zero to start from
                elif p is pane:
                    layer["trend"] = _trend(ws, pane, layer, "y" if y else "x", known)
    return notes


def _trend(ws: dict, pane: dict, layer: dict, side: str, known: dict) -> dict:
    """One line in each pane for each colour, but for the fields left out."""
    trend = pane["trend"]
    look = _style(ws, "trendline", ("",), side) | pane.get("trend_style", {})
    out = {k: trend[k] for k in ("fit", "degree", "zero", "likely") if k in trend} | _stroke(look)
    without = [known[f]["name"] for f in trend.get("without", []) if f in known]
    colour = layer.get("color") or {}
    if colour.get("dim") and "one" not in trend and colour["name"] not in without:
        out["by"] = colour["name"]
    return out | ({"without": without} if without else {})


def _line(line: dict, col: dict, known: dict, given: set) -> dict | None:
    """What it is worked out from; None where this chart does not have it."""
    out = {k: line[k] for k in ("id", "how", "scope", "steps", "tiles", "population", "below", "above", "symmetric", "far", "alone")
           if k in line}
    ref, value = line["value"], {}
    if line["how"] == "constant":
        if isinstance(line["at"], str) != (col["type"] == "date"):
            return None
        out["at"] = line["at"]
    elif ref["datasource"] == "Parameters":
        out["at"] = {"param": ref["name"]}
    else:
        value = known.get(ref["name"]) or {}
        # A total of a sum is the sum of the marks; one of an average is not.
        if value.get("type") != col["type"] or col["type"] not in ("number", "date") \
                or line["how"] == "total" and ref["name"].split(":", 1)[0].lower() not in ("sum", "cnt"):
            return None
        out["of"] = value["name"]
    out["word"] = "" if "at" in out else COMPUTED[line["how"]]
    if line.get("pair") in given:
        out["to"] = line["pair"]
    if says := _says(line, value.get("label") or col["label"]):
        out["says"] = says
    return out


def _says(line: dict, field: str) -> list | None:
    """Its label, in pieces."""
    kind, word = line["label"], COMPUTED[line["how"]]
    if kind == "value" or kind == "automatic" and line["how"] == "constant":
        return [VALUE]
    if kind == "automatic":
        return [STEP, f" of {word}"] if "steps" in line and word else [word] if word else None
    if kind != "custom":
        return None
    known = {"<Value>": VALUE, "<Computation>": word, "<Field Label>": field}
    return [known.get(p, p) for p in re.split(r"(<[^<>]+>)", line["words"]) if p] or None


def _tint(x: str | None) -> list | None:
    """A colour and how much of it is seen: #rrggbb or #rrggbbaa."""
    m = re.fullmatch(r"(#[0-9a-fA-F]{6})([0-9a-fA-F]{2})?", x or "")
    return [m[1].lower(), round(int(m[2] or "ff", 16) / 255, 3)] if m else None


def _style(ws: dict, of: str, ids: tuple, side: str) -> dict:
    """A later one of ids wins."""
    return {x["attr"]: x["value"] for own in ids for x in ws.get("line_styles") or []
            if x["of"] == of and x["id"] == own and x["scope"] in (None, "rows" if side == "y" else "cols")}


def _stroke(style: dict, shown: bool = True) -> dict:
    out, size = {}, style.get("stroke-size") or ""
    size = float(size) if re.fullmatch(r"\d{1,2}(\.\d+)?", size) else None
    if style.get("line-visibility", "on" if shown else "off") == "off" or size == 0:
        out["bare"] = True
    if size:
        out["width"] = min(size, 10)
    if ink := _tint(style.get("stroke-color")):
        out["ink"] = ink
    pattern = style.get("line-pattern-only") or style.get("line-pattern")
    if pattern in DASHES:
        out["dash"] = DASHES[pattern]
    return out


def _look(ws: dict, line: dict, side: str, col: dict) -> dict:
    """Its colours, thickness and dashes: the sheet's for every line, then its
    own. Both sides of a band share one style, which either may hold. A band
    and a distribution have lines only where the author says so."""
    if line["how"] == "box":
        # The fill it was given counts where no palette of Tableau's is chosen.
        style = _style(ws, "refboxplot", ("", line["id"]), side)
        fill, seen = _tint(style.get("fill-color")), style.get("opacity", "")
        return ({"fill": fill} if fill and "palette" not in style else {}) \
            | ({"seen": round(int(seen) / 255, 3)} if re.fullmatch(r"\d{1,3}", seen) and int(seen) < 256 else {})
    alone = not ("pair" in line or "steps" in line or line["how"] == "quantiles")
    style = _style(ws, "refline", ("", line["id"]), side)
    words = {k: style.get(k, "") for k in ("color", "vertical-align", "text-align", "text-orientation", "text-format")}
    if not alone:
        style = _style(ws, "refband", ("", line.get("pair"), line["id"]), side)
    out = _stroke(style, alone)
    if colour := looks._hex(words["color"]):
        out["word_ink"] = colour
    if words["vertical-align"] in ("top", "center", "bottom"):
        out["valign"] = words["vertical-align"]
    if words["text-align"] in ("center", "right"):
        out["align"] = words["text-align"]
    if words["text-orientation"] in ("90", "-90") and side == "x":
        out["turn"] = int(words["text-orientation"])
    if col["type"] == "number" and (written := looks.number_format(words["text-format"])):
        out["fmt"] = written
    if fill := _tint(style.get("fill-color")):
        out["fill"] = fill
    if style.get("reverse-palette") == "true":
        out["reverse"] = True
    if alone:
        out |= {f"fill_{k}": fill for k in ("above", "below") if (fill := _tint(style.get(f"fill-{k}"))) and fill[1]}
    return out
