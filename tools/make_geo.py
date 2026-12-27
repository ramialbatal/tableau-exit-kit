#!/usr/bin/env python3
"""Build the map files the dashboards use, in skill/assets/geo: world.json,
us.json, counties.json and zips.json. Run by a maintainer; the outputs are committed.

    python tools/make_geo.py --world-atlas DIR --us-atlas DIR --us-zips FILE --natural-earth FILE

Sources, all free to use and redistribute:
    world-atlas 2.0.2 (ISC, Mike Bostock): countries-110m.json, Natural
        Earth 4.1.0 admin 0 countries at 1:110m, as TopoJSON
    us-atlas 3.0.1 (ISC, Mike Bostock): states-10m.json and counties-10m.json,
        US Census Bureau cartographic boundaries, as TopoJSON
    us-zips 2022.9.1 (MIT): array.js, the centres of the US Census Bureau's
        ZIP code areas (Gazetteer files, public domain)
    Natural Earth 4.1.0 (public domain): ne_50m_admin_0_countries.geojson,
        for every country's names and codes, and a centre for each country
        too small to have an outline at 1:110m

Each output holds:
    topology    the TopoJSON outlines, as the source has them
    object      the name of the outlines' object in the topology
    places      key -> {"name": ..., "shape": the outline's index, or null,
                "c": [longitude, latitude], the centre for a dot or a label}
    aliases     a name or code, normalized (geo.normalize) -> key
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skill" / "scripts"))

from exitkit.geo import normalize  # noqa: E402

# Names Tableau recognises that Natural Earth does not hold, or holds for
# another place. Checked one by one; each must point at an existing key.
COUNTRY_EXTRA = {
    "USA": "USA", "US": "USA", "U.S.": "USA", "U.S.A.": "USA", "United States": "USA",
    "United States of America": "USA", "America": "USA",
    "UK": "GBR", "U.K.": "GBR", "Great Britain": "GBR", "Britain": "GBR",
    "Russia": "RUS", "Russian Federation": "RUS",
    "South Korea": "KOR", "Korea, South": "KOR", "Republic of Korea": "KOR", "Korea": "KOR",
    "North Korea": "PRK", "Korea, North": "PRK",
    "Czech Republic": "CZE", "Czechia": "CZE",
    "Ivory Coast": "CIV", "Cote d'Ivoire": "CIV",
    "Vietnam": "VNM", "Viet Nam": "VNM", "Laos": "LAO", "Iran": "IRN", "Syria": "SYR",
    "Bolivia": "BOL", "Venezuela": "VEN", "Tanzania": "TZA", "Moldova": "MDA",
    "DR Congo": "COD", "DRC": "COD", "Democratic Republic of the Congo": "COD", "Congo, Dem. Rep.": "COD",
    "Congo (Kinshasa)": "COD", "Republic of the Congo": "COG", "Congo (Brazzaville)": "COG",
    "Congo, Rep.": "COG",
    "Eswatini": "SWZ", "Swaziland": "SWZ", "North Macedonia": "MKD", "Macedonia": "MKD",
    "Myanmar": "MMR", "Burma": "MMR", "Turkey": "TUR", "Türkiye": "TUR", "Turkiye": "TUR",
    "Cape Verde": "CPV", "Cabo Verde": "CPV", "East Timor": "TLS", "Timor-Leste": "TLS",
    "The Bahamas": "BHS", "Bahamas": "BHS", "The Gambia": "GMB", "Gambia": "GMB",
    "Holland": "NLD", "The Netherlands": "NLD", "Brunei": "BRN", "Palestine": "PSX",
    "Vatican": "VAT", "Vatican City": "VAT", "Micronesia": "FSM", "St. Lucia": "LCA",
    "St. Kitts and Nevis": "KNA", "St. Vincent and the Grenadines": "VCT",
    "UAE": "ARE", "United Arab Emirates": "ARE", "Bosnia": "BIH", "Hong Kong": "HKG", "Macau": "MAC",
    "Macao": "MAC", "Taiwan": "TWN", "Falkland Islands": "FLK", "Kosovo": "KOS",
}

OUTLINE_NAMES = {"eSwatini": "SWZ"}

US_STATES = {  # FIPS -> USPS code, checked against the outlines' names below
    "01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA", "08": "CO", "09": "CT", "10": "DE",
    "11": "DC", "12": "FL", "13": "GA", "15": "HI", "16": "ID", "17": "IL", "18": "IN", "19": "IA",
    "20": "KS", "21": "KY", "22": "LA", "23": "ME", "24": "MD", "25": "MA", "26": "MI", "27": "MN",
    "28": "MS", "29": "MO", "30": "MT", "31": "NE", "32": "NV", "33": "NH", "34": "NJ", "35": "NM",
    "36": "NY", "37": "NC", "38": "ND", "39": "OH", "40": "OK", "41": "OR", "42": "PA", "44": "RI",
    "45": "SC", "46": "SD", "47": "TN", "48": "TX", "49": "UT", "50": "VT", "51": "VA", "53": "WA",
    "54": "WV", "55": "WI", "56": "WY", "60": "AS", "66": "GU", "69": "MP", "72": "PR", "78": "VI",
}
US_NAMES = {  # USPS code -> the name the outlines use, to check the table above
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "AS": "American Samoa", "GU": "Guam", "MP": "Commonwealth of the Northern Mariana Islands",
    "PR": "Puerto Rico", "VI": "United States Virgin Islands",
}
US_EXTRA = {"Washington DC": "DC", "Washington D.C.": "DC", "D.C.": "DC",
            "Northern Mariana Islands": "MP", "US Virgin Islands": "VI", "U.S. Virgin Islands": "VI",
            "Virgin Islands": "VI"}


def _centre(geometry) -> list:
    """The centre of the largest ring: a plain average is good enough for a dot."""
    polys = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]

    def area(ring):
        return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1], strict=True))) / 2

    ring = max((p[0] for p in polys), key=area)
    xs, ys = [p[0] for p in ring[:-1]], [p[1] for p in ring[:-1]]
    return [round(sum(xs) / len(xs), 3), round(sum(ys) / len(ys), 3)]


def _add(aliases: dict, clashes: set, name, key) -> None:
    if not name or str(name) in ("-99", "-1"):
        return
    k = normalize(str(name))
    if not k:
        return
    if k in aliases and aliases[k] != key:
        clashes.add(k)
    aliases.setdefault(k, key)


def world(atlas_dir: Path, ne_file: Path) -> dict:
    topo = json.loads((atlas_dir / "countries-110m.json").read_text())
    topo["objects"] = {"countries": topo["objects"]["countries"]}       # not "land"
    shapes = topo["objects"]["countries"]["geometries"]
    by_name = {normalize(g["properties"]["name"]): i for i, g in enumerate(shapes)}
    ne = json.loads(ne_file.read_text())["features"]
    places, aliases, clashes, used = {}, {}, set(), set()
    for f in sorted(ne, key=lambda f: f["properties"]["ADM0_A3"]):
        p = f["properties"]
        key = p["ADM0_A3"]
        # The outline whose name is one of this record's names ("eSwatini"
        # in the outlines is "Swaziland" in this edition's NAME).
        shape = next((by_name[normalize(p[f])] for f in ("NAME", "ADMIN", "NAME_LONG", "NAME_ALT", "GEOUNIT")
                      if p.get(f) and normalize(p[f]) in by_name), None)
        if shape is not None:
            used.add(shape)
        places[key] = {"name": p["NAME"], "shape": shape, "c": _centre(f["geometry"])}
        for field in ("NAME", "NAME_LONG", "ADMIN", "FORMAL_EN", "NAME_SORT", "NAME_ALT", "BRK_NAME",
                      "GEOUNIT", "SUBUNIT", "NAME_CIAWF", "ISO_A2", "ISO_A3", "ISO_A3_EH", "ADM0_A3",
                      "WB_A2", "WB_A3"):
            _add(aliases, clashes, p.get(field), key)
    # Outlines named otherwise than any name of their record in this edition.
    for outline, key in OUTLINE_NAMES.items():
        i = by_name.get(normalize(outline))
        if i is not None and i not in used and places.get(key, {}).get("shape") is None:
            places[key]["shape"] = i
            used.add(i)
    missing = [g["properties"]["name"] for i, g in enumerate(shapes) if i not in used]
    if missing:
        raise SystemExit(f"outlines with no Natural Earth record: {missing}")
    for name, key in COUNTRY_EXTRA.items():
        if key not in places:
            raise SystemExit(f"an extra name for a place that does not exist: {name} -> {key}")
        aliases[normalize(name)] = key                  # checked names win over clashes
        clashes.discard(normalize(name))
    for k in clashes:                                    # a name of two places names neither
        aliases.pop(k, None)
    for g in shapes:
        g["properties"] = {}                             # the names are in "places"
        g.pop("id", None)
    return {"topology": topo, "object": "countries", "places": places,
            "aliases": dict(sorted(aliases.items()))}


def us(atlas_dir: Path) -> dict:
    topo = json.loads((atlas_dir / "states-10m.json").read_text())
    topo["objects"] = {"states": topo["objects"]["states"]}             # not "nation"
    places, aliases = {}, {}
    for i, g in enumerate(topo["objects"]["states"]["geometries"]):
        code = US_STATES[g["id"]]
        if g["properties"]["name"] != US_NAMES[code]:
            raise SystemExit(f"FIPS {g['id']}: {g['properties']['name']} is not {US_NAMES[code]}")
        places[code] = {"name": g["properties"]["name"], "shape": i, "c": None}
        aliases[normalize(code)] = code
        aliases[normalize(g["properties"]["name"])] = code
        g["properties"] = {}
        g.pop("id", None)
    if set(places) != set(US_NAMES):
        raise SystemExit(f"states with no outline: {sorted(set(US_NAMES) - set(places))}")
    for name, code in US_EXTRA.items():
        aliases[normalize(name)] = code
    return {"topology": topo, "object": "states", "places": dict(sorted(places.items())),
            "aliases": dict(sorted(aliases.items()))}


def counties(atlas_dir: Path) -> dict:
    """US counties, by their FIPS code. A name is of several counties: its
    state says which."""
    topo = json.loads((atlas_dir / "counties-10m.json").read_text())
    topo["objects"] = {"counties": topo["objects"]["counties"]}
    places, aliases = {}, {}
    for i, g in enumerate(topo["objects"]["counties"]["geometries"]):
        code, name = g["id"], g["properties"]["name"]
        places[code] = {"name": name, "shape": i, "c": None, "st": US_STATES[code[:2]]}
        aliases.setdefault(normalize(name), []).append(code)
        del g["properties"], g["id"]
    return {"topology": topo, "object": "counties", "places": dict(sorted(places.items())),
            "aliases": {n: sorted(c) for n, c in sorted(aliases.items())}}


def zips(file: Path) -> dict:
    """The centre of each ZIP code's area, as [longitude, latitude]."""
    rows = re.findall(r'latitude: (-?[\d.]+), longitude: (-?[\d.]+), zipCode: "(\d{5})"', file.read_text())
    return {"places": {z: [round(float(lon), 3), round(float(lat), 3)] for lat, lon, z in sorted(rows, key=lambda r: r[2])},
            "aliases": {}}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--world-atlas", type=Path, required=True)
    ap.add_argument("--us-atlas", type=Path, required=True)
    ap.add_argument("--us-zips", type=Path, required=True)
    ap.add_argument("--natural-earth", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent.parent / "skill" / "assets" / "geo")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for name, doc in (("world.json", world(args.world_atlas, args.natural_earth)), ("us.json", us(args.us_atlas)),
                      ("counties.json", counties(args.us_atlas)), ("zips.json", zips(args.us_zips))):
        text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        (args.out / name).write_text(text + "\n", encoding="utf-8")
        print(name, len(text.encode()), "bytes,", len(doc["places"]), "places,", len(doc["aliases"]), "names")


if __name__ == "__main__":
    main()
