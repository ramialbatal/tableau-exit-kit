"""Maps: which places a map sheet's values name (DESIGN.md section 12).

Five kinds of place are drawn: countries (the world, Natural Earth), US
states, counties and ZIP codes (US Census) and cities (GeoNames, every city
of 15,000 people or more). Their outlines or points and every name each goes by are in
skill/assets/geo, built by tools/make_geo.py and tools/make_cities.py from
public sources.

A value is matched by its normalized text. The page's charts.js matches the
same way (its normalize must stay the same as this one: a test runs both).
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

GEO_DIR = Path(__file__).resolve().parent.parent.parent / "assets" / "geo"
LEVELS = {"country": "world.json", "us_state": "us.json", "city": "cities.json",
          "county": "counties.json", "zip": "zips.json"}
# The least share of a map's values that must be places on its map. Below
# it, the map would mislead (a "State" field of another country's states,
# say), so the sheet is a placeholder instead.
MIN_MATCHED = 0.9


def normalize(text: str) -> str:
    """Lower case, no accents, "&" as "and", letters and digits only, one
    space between words, no leading "the"."""
    s = unicodedata.normalize("NFKD", str(text))
    s = "".join(ch for ch in s if not unicodedata.category(ch).startswith("M")).lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^0-9a-z]+", " ", s).strip()
    return s[4:] if s.startswith("the ") else s


@lru_cache(maxsize=None)
def load(level: str) -> dict:
    return json.loads((GEO_DIR / LEVELS[level]).read_text(encoding="utf-8"))


def city(value, country: str | None = None, state: str | None = None) -> str | None:
    """A city's key, looked for in the country and US state given (their
    keys in world.json and us.json); None for no city, or an ambiguous one.

    As Tableau does it (truth/README.md, session 2): with a state, the city
    of that name in that state. Without one, a name that places in two
    regions share, small towns included, is ambiguous and drawn nowhere:
    Tableau does not pick the largest. charts.js resolves the same way (a
    test runs both)."""
    if value is None:
        return None
    data = load("city")
    n = normalize(value)
    places = data["places"]
    keys = [k for k in data["aliases"].get(n) or [] if not country or places[k]["cc"] == country]
    if state:
        keys = [k for k in keys if places[k]["a1"] == state]
        return keys[0] if keys else None
    regions = {(places[k]["cc"], places[k]["r"]) for k in keys}
    regions |= {(cc, r) for cc, _, r in data.get("others", {}).get(n, []) if not country or cc == country}
    return keys[0] if keys and len(regions) == 1 else None


_COUNTY = re.compile(r" (county|parish|borough|census area|municipality|municipio|city and borough|city)$")


def county(value, state: str | None = None) -> str | None:
    """A US county's FIPS code, from its name and its state (a key of
    us.json), or from the code itself. None for no county, or a name in
    several states with no state given. charts.js resolves the same way."""
    data = load("county")
    text = str(value)
    if re.fullmatch(r"\d{4,5}", text):
        code = text.zfill(5)
        return code if code in data["places"] else None
    n = normalize(value)
    keys = data["aliases"].get(n) or data["aliases"].get(_COUNTY.sub("", n)) or []
    if state:
        keys = [k for k in keys if data["places"][k]["st"] == state]
        # A city of its own beside the county of its name: Baltimore City.
        towns = [k for k in keys if k[2:] >= "500"]
        keys = (towns if n.endswith(" city") and towns else keys)[:1]
    return keys[0] if len(keys) == 1 else None


def zip_code(value) -> str:
    """A ZIP code as its five digits: 2139 (a number has lost its zero), or
    02139-4307."""
    m = re.fullmatch(r"(\d{3,5})(\.0+|-?\d{4})?", str(value).strip())
    return m.group(1).zfill(5) if m else ""


def zip_subset(digits) -> dict:
    """The ZIP codes that start with the digits given, as a page's map file
    holds them."""
    data = load("zip")
    return {"places": {k: c for k, c in data["places"].items() if k[0] in digits}, "aliases": {}}


def city_subset(countries) -> dict:
    """The cities of the countries given, as a page's map file holds them."""
    data = load("city")
    wanted = set(countries)
    places = {k: p for k, p in data["places"].items() if p["cc"] in wanted}
    aliases = {}
    for n, keys in data["aliases"].items():
        mine = [k for k in keys if k in places]
        if mine:
            aliases[n] = mine
    others = {n: [o for o in v if o[0] in wanted] for n, v in data.get("others", {}).items() if n in aliases}
    return {"places": places, "aliases": aliases, "others": {n: v for n, v in others.items() if v}}


def match(level: str, values: list) -> tuple[dict, list]:
    """values -> ({value: place key}, [values that name no place]). For a
    city: any city of that name, wherever (the key of the largest); for a
    county, any of that name."""
    data = load(level)
    aliases = data["aliases"]

    def of(v):
        if level == "zip":
            z = zip_code(v)
            return z if z in data["places"] else None
        if level == "county":
            n = normalize(v)
            return county(v) or next(iter(aliases.get(n) or aliases.get(_COUNTY.sub("", n)) or []), None)
        key = aliases.get(normalize(v))
        return key[0] if level == "city" and key else key

    found, missing = {}, []
    for v in values:
        key = of(v) if v is not None else None
        if key is None:
            missing.append(v)
        else:
            found[v] = key
    return found, missing
