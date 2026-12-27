"""Map sheets: which places, in which layers, a worksheet draws (stage 1),
and the map files its page loads (stage 5). See DESIGN.md section 12; what
the page draws is in mapdraw.py.

A map is a layer (Tableau's Marks card) or several over each other, repeated
for each value of the other fields on Rows and Columns. The first layer's
keys are the map's own; "over" has the rest, "by" the fields it is repeated
for.
"""

from __future__ import annotations

import json

from . import MEASURE_NAMES, MEASURE_VALUES, geo

GENERATED = frozenset({"Latitude (generated)", "Longitude (generated)", "Geometry (generated)"})
LATITUDE, LONGITUDE = "[Geographical].[Latitude]", "[Geographical].[Longitude]"
# The kinds of place, the finest first: a finer one is drawn, and the others
# say where to look for it.
LEVELS = {"[ZipCode].[Name]": "zip", "[City].[Name]": "city", "[County].[Name]": "county",
          "[State].[Name]": "us_state", "[Country].[ISO3166_2]": "country", "[Country].[Name]": "country"}
FINEST = ("zip", "city", "county", "us_state", "country")
MARKS = frozenset({"Automatic", "Multipolygon", "Circle", "Shape", "Square", "Heatmap", "Line", "Pie", "Text"})
FILES = {"country": "geo-world.js", "us_state": "geo-us.js", "city": "geo-cities.js",
         "county": "geo-counties.js", "zip": "geo-zips.js"}
# A US state's places are looked for with these outlines behind them.
IN_THE_US = frozenset({"zip", "county", "us_state"})


# --------------------------------------------------------------------------
# What the workbook says
# --------------------------------------------------------------------------

class _No(Exception):
    """A map this version does not draw, and why."""


def map_of(ws: dict, instances: dict, datasources: dict) -> tuple[dict | None, str | None]:
    """A worksheet drawn as a map -> ({kind, level, geo, mark, ...}, None); a
    map this version cannot draw -> (None, why); not a map -> (None, None).

    Tableau draws a map when its generated Latitude and Longitude are on the
    rows and columns, with the places on Detail (or colour, or labels), and
    from real latitude and longitude columns in the same way."""
    def column(ref):
        inst = instances.get((ref["datasource"], ref["name"]))
        name = inst["column"] if inst else ref["name"]
        return next((c for c in (datasources.get(ref["datasource"]) or {}).get("columns", [])
                     if c["name"] == name), {}), (inst or {}).get("derivation")

    def role(ref):
        if ref["name"] in GENERATED:
            return {"Latitude (generated)": LATITUDE, "Longitude (generated)": LONGITUDE}.get(ref["name"])
        return column(ref)[0].get("semantic_role")

    shelves = [r for r in ws["rows"]["fields"] + ws["cols"]["fields"] if r]
    on_cards = [e["field"] for p in ws["panes"] for e in p["encodings"] if e["field"]]
    marks = {"Multipolygon" if p.get("geometry") else p["mark"] for p in ws["panes"]}
    placed = [r for r in shelves if role(r) in (LATITUDE, LONGITUDE)]
    if not placed and "Multipolygon" not in marks and not any(r["name"] in GENERATED for r in on_cards):
        return None, None
    try:
        lat, lon = ([r for r in placed if role(r) == x] for x in (LATITUDE, LONGITUDE))
        if not lat or not lon or len({r["name"] for r in lat}) > 1 or len({r["name"] for r in lon}) > 1 \
                or (lat[0]["name"] in GENERATED) != (lon[0]["name"] in GENERATED):
            raise _No("a map with other fields on rows or columns")
        by = {side: [r for r in ws[side]["fields"] if r and r not in placed] for side in ("rows", "cols")}
        if any(r["name"].endswith(":qk") or r["name"] in (MEASURE_NAMES, MEASURE_VALUES)
               for r in by["rows"] + by["cols"]):
            raise _No("a map with other fields on rows or columns")
        # With several Marks cards, the first is "All" and draws nothing.
        cards = [(i, p) for i, p in enumerate(ws["panes"]) if len(ws["panes"]) == 1 or i]
        made = [_layer(p, by, lat[0], lon[0], role, column) | ({"pane": i} if len(cards) > 1 else {})
                for i, p in cards]
    except _No as no:
        return None, str(no)
    out = made[0]
    if made[1:]:
        out["over"] = made[1:]
    if by["rows"] or by["cols"]:
        out["by"] = by
    return out, None


def _layer(pane: dict, by: dict, lat: dict, lon: dict, role, column) -> dict:
    """One Marks card: its places, or its latitude and longitude."""
    mark = "Multipolygon" if pane.get("geometry") else pane["mark"]
    if mark not in MARKS:
        raise _No(f"a map with {(mark or 'mixed').lower()} marks")
    mine = [e["field"] for e in pane["encodings"] if e["field"] and e["field"]["name"] not in GENERATED]
    if any(r["name"].startswith("clct:") or column(r)[1] == "Collect" for r in mine):
        raise _No("a map of shapes from a spatial file")
    if lat["name"] in GENERATED:
        # A layer of its own points keeps their position on Detail.
        own = [next((r for r in mine if role(r) == x), None) for x in (LATITUDE, LONGITUDE)]
        if all(own) and not pane.get("geometry"):
            lat, lon = own
    if lat["name"] not in GENERATED:
        return {"kind": "points", "level": "xy", "geo": [], "lat": lat, "lon": lon, "mark": mark}
    found: dict = {}
    other, regions = set(), []
    for r in dict.fromkeys((x["datasource"], x["name"]) for x in by["rows"] + by["cols"] + mine):
        r = {"datasource": r[0], "name": r[1]}
        col, derivation = column(r)
        is_a = col.get("semantic_role")
        if is_a in LEVELS and derivation in (None, "None"):
            found.setdefault(LEVELS[is_a], []).append(r)
        elif is_a and is_a.startswith("[") and is_a not in (LATITUDE, LONGITUDE) and is_a not in LEVELS:
            other.add(is_a.split("]")[0].strip("["))
        elif col.get("role_from") and derivation in (None, "None"):
            regions.append((r, col["role_from"]))
    if other:
        raise _No(f"a map of places of kind {', '.join(sorted(other))}")
    if not found and len(regions) == 1:
        # A region made of places, such as a group of states: drawn as them.
        r, source = regions[0]
        level = LEVELS.get(column({"datasource": r["datasource"], "name": source})[0].get("semantic_role"))
        if level:
            return {"kind": "places", "level": level, "geo": [r], "levels": [level], "mark": mark,
                    "members": {"datasource": r["datasource"], "name": source}}
    if not found:
        raise _No("a map whose places have no geographic role (country, state or city)")
    if any(len(v) > 1 for v in found.values()):
        raise _No("a map with several countries, states or cities fields")
    levels = [x for x in FINEST if x in found]
    return {"kind": "places", "level": levels[0], "geo": [found[x][0] for x in levels], "levels": levels, "mark": mark}


def layers(m: dict | None) -> list:
    """A map's layers, the lowest first."""
    return [m, *m.get("over", [])] if m else []


# --------------------------------------------------------------------------
# The files a page loads
# --------------------------------------------------------------------------

class Files:
    """The map files a page's maps need: which kinds of place, and which of
    the many cities and ZIP codes."""

    def __init__(self):
        self.levels, self.countries, self.zips = set(), set(), set()

    def add(self, spec: dict, check: dict) -> None:
        for x in layers(spec):
            level = x["level"]
            self.levels |= {level} - {"xy"} | ({"country"} if level in ("xy", "city") else
                                               {"us_state"} if level in IN_THE_US else set())
            if level == "city":
                if "us_state" in x["context"]:
                    self.levels.add("us_state")     # the names of a row's state
                self.countries |= set(check.get("map_countries") or [])
                if x["defaults"].get("country"):
                    self.countries.add(x["defaults"]["country"])
            if level == "zip":
                self.zips |= set(check.get("map_zips") or [])

    def documents(self) -> dict:
        """File name -> its text."""
        only = {"city": self.countries, "zip": self.zips}
        return {name: text for x in sorted(self.levels) for name, text in geo_files(x, only.get(x)).items()}


SOURCES = {
    "city": "Cities for Tableau Exit Kit: GeoNames (CC BY 4.0, geonames.org), from\n"
            "// geonamescache (MIT licence, Ramiro Gomez).",
    "zip": "Centres of ZIP code areas for Tableau Exit Kit: US Census Bureau (public domain).",
}
OUTLINES = ("Map outlines and place names for Tableau Exit Kit. Natural Earth (public domain)\n"
            "// and US Census Bureau (public domain), as TopoJSON from world-atlas and us-atlas\n"
            "// (ISC licence, Mike Bostock).")


def geo_files(level: str, only=None) -> dict:
    """The map files a page loads for a kind of place, name -> script: the
    outlines and names. For cities, those of the countries given; for ZIP
    codes, those that start with the digits given. In parts, where one
    would not fit in a dashboard's document."""
    data = geo.city_subset(only or []) if level == "city" else geo.zip_subset(only or []) if level == "zip" \
        else geo.load(level)
    head = f"// {SOURCES.get(level, OUTLINES)}\nwindow.TEK_GEO = window.TEK_GEO || {{}};\n"
    whole = f"{head}window.TEK_GEO[{json.dumps(level)}] = {_json(data)};\n"
    if _size(whole) <= PART:
        return {FILES[level]: whole}
    # The long lists and tables a piece at a time, each added to the last.
    texts, now = [], f"{head}window.TEK_GEO[{json.dumps(level)}] = {_json(_emptied(data))};\n"
    for path, piece in _pieces(data):
        at = "".join(f"[{json.dumps(k)}]" for k in (level, *path))
        more = f"window.TEK_GEO{at}.push(...{_json(piece)});\n" if isinstance(piece, list) else \
            f"Object.assign(window.TEK_GEO{at}, {_json(piece)});\n"
        if _size(now) + _size(more) > PART:
            texts.append(now)
            now = f"// {SOURCES.get(level, OUTLINES)}\n"
        now += more
    texts.append(now)
    return {FILES[level].replace(".js", f"-{i}.js" if i > 1 else ".js"): x for i, x in enumerate(texts, 1)}


# A dashboard's document holds 256 KB.
PART, PIECE = 240_000, 500


def _json(x) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _size(text: str) -> int:
    """A text's size in a document, in bytes."""
    return len(json.dumps(text, ensure_ascii=False).encode())


def _long(data: dict) -> list:
    """The paths of a map file's long lists and tables."""
    outlines = [("topology", "arcs"), ("topology", "objects", data["object"], "geometries")] if "topology" in data else []
    return [*outlines, ("places",), ("aliases",)]


def _emptied(data: dict) -> dict:
    out = json.loads(_json(data))
    for *path, last in _long(data):
        at = out
        for k in path:
            at = at[k]
        at[last] = type(at[last])()
    return out


def _pieces(data: dict):
    for path in _long(data):
        x = data
        for k in path:
            x = x[k]
        items = x if isinstance(x, list) else list(x.items())
        for i in range(0, len(items), PIECE):
            yield path, items[i:i + PIECE] if isinstance(x, list) else dict(items[i:i + PIECE])
