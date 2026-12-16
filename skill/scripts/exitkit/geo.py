"""Maps: which places a map sheet's values name (DESIGN.md section 12).

Three kinds of place are drawn: countries (the world, Natural Earth), US
states (US Census) and cities (GeoNames, every city of 15,000 people or
more). Their outlines or points and every name each goes by are in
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
LEVELS = {"country": "world.json", "us_state": "us.json", "city": "cities.json"}
# A city name several cities share goes to the largest when it has this many
# times the people of the next (London, England over London, Ontario). Else
# it is ambiguous, and not drawn, until the map's country or state says which.
DOMINANT = 10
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
    charts.js resolves the same way (a test runs both)."""
    if value is None:
        return None
    data = load("city")
    keys = data["aliases"].get(normalize(value)) or []
    places = data["places"]
    if country:
        keys = [k for k in keys if places[k]["cc"] == country]
    if state:
        keys = [k for k in keys if places[k]["a1"] == state]
    if len(keys) == 1:
        return keys[0]
    if len(keys) > 1 and places[keys[0]]["pop"] >= DOMINANT * places[keys[1]]["pop"]:
        return keys[0]
    return None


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
    return {"places": places, "aliases": aliases}


def match(level: str, values: list) -> tuple[dict, list]:
    """values -> ({value: place key}, [values that name no place]). For a
    city: any city of that name, wherever (the key of the largest)."""
    if level == "city":
        aliases = load("city")["aliases"]
        found, missing = {}, []
        for v in values:
            keys = aliases.get(normalize(v)) if v is not None else None
            if keys:
                found[v] = keys[0]
            else:
                missing.append(v)
        return found, missing
    aliases = load(level)["aliases"]
    found, missing = {}, []
    for v in values:
        key = aliases.get(normalize(v)) if v is not None else None
        if key is None:
            missing.append(v)
        else:
            found[v] = key
    return found, missing
