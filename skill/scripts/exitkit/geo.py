"""Maps: which places a map sheet's values name (DESIGN.md section 12).

Two kinds of place are drawn: countries (the world, Natural Earth) and US
states (US Census). Their outlines and every name and code each place goes
by are in skill/assets/geo, built by tools/make_geo.py from public sources.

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
LEVELS = {"country": "world.json", "us_state": "us.json"}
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


def match(level: str, values: list) -> tuple[dict, list]:
    """values -> ({value: place key}, [values that name no place])."""
    aliases = load(level)["aliases"]
    found, missing = {}, []
    for v in values:
        key = aliases.get(normalize(v)) if v is not None else None
        if key is None:
            missing.append(v)
        else:
            found[v] = key
    return found, missing
