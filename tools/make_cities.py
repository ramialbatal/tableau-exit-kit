#!/usr/bin/env python3
"""Build skill/assets/geo/cities.json, the cities a map of cities can show.
Run by a maintainer; the output is committed.

    python tools/make_cities.py --geonamescache DIR

Source: geonamescache 3.0.2 (MIT licence, Ramiro Gómez), whose data is
GeoNames (CC BY 4.0, geonames.org): cities15000.json, every city of 15,000
people or more (about 34,000), the places drawn; cities500.json, every place
of 500 people or more, only to know which names smaller towns share; and
countries.json for country codes.

Tableau's list of places takes in small towns: in the 2026-12-16 session,
with the country set to the United States, it left Atlanta, Austin and
Boston undrawn ("Ambiguous") because small towns of those names exist in
other states, and drew Seattle and Chicago, whose names no other US place of
500 people has (truth/README.md).

The output holds:
    places   key (GeoNames id) -> {"name", "c": [longitude, latitude],
             "cc": the country's key in world.json, "a1": the state's key in
             us.json for a US city (Puerto Rico and the other territories
             included, as Tableau counts them), else null, "r": the place's
             first-level region (GeoNames admin1 code), "pop": people}
    aliases  a name, normalized (geo.normalize) -> [keys], most people first.
    others   a name some place in aliases goes by -> [[cc, a1, r], ...]: the
             smaller places (500 people or more) with that name, not drawn.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skill" / "scripts"))

from exitkit.geo import normalize  # noqa: E402

GEO = Path(__file__).resolve().parent.parent / "skill" / "assets" / "geo"
# Places GeoNames gives their own country code that Tableau, and us.json,
# count as US states.
US_TERRITORIES = ("PR", "GU", "VI", "AS", "MP")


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
    small = json.loads((args.geonamescache / "cities500.json").read_text(encoding="utf-8"))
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

    def where(c: dict) -> tuple | None:
        """(country key, US state key or None, region) of a GeoNames place."""
        code = c["countrycode"]
        if code in US_TERRITORIES and code in us["places"]:
            return country_key("US"), code, code
        cc = country_key(code)
        if cc is None:
            return None
        a1 = c["admin1code"] if code == "US" and c["admin1code"] in us["places"] else None
        return cc, a1, str(c["admin1code"] or "")

    def names_of(c: dict) -> set:
        names = variants(c["name"])
        # The short form GeoNames lists among the other names of a city
        # called "... City" ("New York" for "New York City").
        for alt in c["alternatenames"]:
            if normalize(alt) and normalize(c["name"]) == normalize(alt) + " city":
                names |= variants(alt)
        return names

    places, aliases, lost = {}, {}, 0
    for c in cities.values():
        w = where(c)
        if w is None:
            lost += 1
            continue
        key = str(c["geonameid"])
        cc, a1, r = w
        places[key] = {"name": c["name"], "c": [round(c["longitude"], 3), round(c["latitude"], 3)],
                       "cc": cc, "a1": a1, "r": r, "pop": c["population"]}
        for n in names_of(c):
            aliases.setdefault(n, []).append(key)
    for n, keys in aliases.items():
        keys.sort(key=lambda k: (-places[k]["pop"], int(k)))
    others = {}
    for c in small.values():
        key = str(c["geonameid"])
        w = where(c)
        if key in places or w is None:
            continue
        for n in variants(c["name"]):
            if n in aliases:
                others.setdefault(n, set()).add(w)
    others = {n: sorted([list(t) for t in v], key=lambda t: [x or "" for x in t])
              for n, v in sorted(others.items())}
    out = {"places": places, "aliases": dict(sorted(aliases.items())), "others": others}
    args.out.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n",
                        encoding="utf-8")
    print(f"{len(places)} cities, {len(aliases)} names, {len(others)} shared with smaller places, "
          f"{lost} in no country on the map -> {args.out}")


if __name__ == "__main__":
    main()
