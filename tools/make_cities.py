#!/usr/bin/env python3
"""Build skill/assets/geo/cities.json, the cities a map of cities can show.
Run by a maintainer; the output is committed.

    python tools/make_cities.py --geonamescache DIR

Source: geonamescache 3.0.2 (MIT licence, Ramiro Gómez), whose data is
GeoNames (CC BY 4.0, geonames.org): cities15000.json, every city of 15,000
people or more (about 34,000), and countries.json for country codes. Tableau's
own list of cities is of the same kind.

The output holds:
    places   key (GeoNames id) -> {"name", "c": [longitude, latitude],
             "cc": the country's key in world.json, "a1": the US state's key
             in us.json for a US city, else null, "pop": people}
    aliases  a name, normalized (geo.normalize) -> [keys], most people first.
             A name with several keys is ambiguous until the map's country
             or state tells them apart, as in Tableau.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skill" / "scripts"))

from exitkit.geo import normalize  # noqa: E402

GEO = Path(__file__).resolve().parent.parent / "skill" / "assets" / "geo"


def variants(name: str) -> set:
    """The name, and the same with "Saint" written "St" and the other way."""
    n = normalize(name)
    out = {n}
    for a, b in (("saint ", "st "), ("sainte ", "ste "), ("fort ", "ft "), ("mount ", "mt ")):
        if n.startswith(a):
            out.add(b + n[len(a):])
        if n.startswith(b):
            out.add(a + n[len(b):])
    return {v for v in out if v}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--geonamescache", type=Path, required=True, help="geonamescache/data")
    ap.add_argument("--out", type=Path, default=GEO / "cities.json")
    args = ap.parse_args()
    cities = json.loads((args.geonamescache / "cities15000.json").read_text(encoding="utf-8"))
    countries = json.loads((args.geonamescache / "countries.json").read_text(encoding="utf-8"))
    world = json.loads((GEO / "world.json").read_text(encoding="utf-8"))
    us = json.loads((GEO / "us.json").read_text(encoding="utf-8"))

    def country_key(cc: str) -> str | None:
        c = countries.get(cc)
        if not c:
            return None
        if c["iso3"] in world["places"]:
            return c["iso3"]
        return world["aliases"].get(normalize(c["name"]))

    places, aliases, lost = {}, {}, 0
    for c in cities.values():
        cc = country_key(c["countrycode"])
        if cc is None:
            lost += 1
            continue
        key = str(c["geonameid"])
        a1 = c["admin1code"] if c["countrycode"] == "US" and c["admin1code"] in us["places"] else None
        places[key] = {"name": c["name"], "c": [round(c["longitude"], 3), round(c["latitude"], 3)],
                       "cc": cc, "a1": a1, "pop": c["population"]}
        names = variants(c["name"])
        # The short form GeoNames lists among the other names of a city
        # called "... City" ("New York" for "New York City").
        for alt in c["alternatenames"]:
            if normalize(alt) and normalize(c["name"]) == normalize(alt) + " city":
                names |= variants(alt)
        for n in names:
            aliases.setdefault(n, []).append(key)
    for n, keys in aliases.items():
        keys.sort(key=lambda k: (-places[k]["pop"], int(k)))
    out = {"places": places, "aliases": dict(sorted(aliases.items()))}
    args.out.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n",
                        encoding="utf-8")
    print(f"{len(places)} cities, {len(aliases)} names, {lost} in no country on the map -> {args.out}")


if __name__ == "__main__":
    main()
