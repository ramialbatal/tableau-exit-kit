"""Workbook parameters as dashboard filters (DESIGN.md section 7.3).

A parameter is a blank in the stored query. The page fills it with the
viewer's choice. The blank's rule is the security boundary: anyone who can
open the dashboard can send any value the rule allows, so each rule is the
narrowest one that still does the parameter's job, and no rule may let in a
quote, backslash or backtick.

For each parameter a query uses:

    rule      what the blank may hold
    default   the value the workbook saved
    control   how the page offers it: a list, a number or a date
"""

from __future__ import annotations

import re

from .parse import member

# Text a viewer may type into a free-text parameter: letters, marks, digits,
# spaces and a few safe signs. Never a quote, backslash or backtick.
FREE_TEXT = r"^[\p{L}\p{M}\p{N} .,&/_()+:-]{0,100}$"
# The same signs at any length, where the workbook's own text is longer: a
# list of names to look for, say.
LONG_TEXT = r"^[\p{L}\p{M}\p{N} .,&/_()+:-]*$"
DATE = r"^[0-9]{4}-[01][0-9]-[0-3][0-9]$"
UNSAFE = re.compile(r"['\"`\\]")
MAX_STEPS_IN_A_LIST = 50
# A value a viewer may pick from a filter's list: letters, marks, digits,
# spaces and a few signs. No comma, since a list of picks reaches the query
# as one text joined by commas, and no quote or look-alike of one.
CHOICE_SIGNS = set(" .&/_()+:-%#!?@*")
# A "from" or "to" box of a range card: empty for no limit, else a plain
# number or date. Years 1900 to 2099, so a year half typed (0002) is refused.
# Every digit of a double, as Tableau saves a real number ("5.8149999999999995").
BOUND_NUMBER = r"^(|-?[0-9]{1,15}(\.[0-9]{1,17})?)$"
BOUND_DATE = r"^(|(19|20)[0-9]{2}-[01][0-9]-[0-3][0-9])$"
BOUND_DATETIME = r"^(|(19|20)[0-9]{2}-[01][0-9]-[0-3][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9](\.[0-9]{1,3})?)$"
MAX_CHOICES = 200


def safe_choice(value) -> bool:
    import unicodedata
    if not isinstance(value, str) or not 0 < len(value) <= 100 or value != value.strip():
        return False
    return all(ch in CHOICE_SIGNS or unicodedata.category(ch)[0] in "LMN" for ch in value)


# The pick that stands for rows with no value, Tableau's "Null". No text is
# this pick: "~" is not a sign a pick may have, so the text "~" is "=7e".
NO_VALUE = "~"


def choice(value) -> str | None:
    """A text as a list of picks holds it: itself, or, where it has a comma,
    a quote or another sign a pick cannot have, "=" and its bytes in
    hexadecimal, as a click's value is sent (clicks.py). None for a text too
    long to be a pick."""
    if safe_choice(value):
        return value
    return "=" + value.encode().hex() if isinstance(value, str) and len(value) <= 100 else None


def plain(pick: str) -> str:
    """The text a pick stands for; "Null" for the rows with no value."""
    if pick == NO_VALUE:
        return "Null"
    if not pick.startswith("="):
        return pick
    try:
        return bytes.fromhex(pick[1:]).decode()
    except ValueError:              # not a pick this made: shown as it is
        return pick


def free_text_ok(value) -> bool:
    """What LONG_TEXT lets in, checked here: the page refuses anything else,
    so a saved value outside it could never be sent, not even first."""
    import unicodedata
    return isinstance(value, str) and all(
        ch in " .,&/_()+:-" or unicodedata.category(ch)[0] in "LMN" for ch in value)


class NotAFilter(Exception):
    """A parameter this version keeps at its saved value."""


def _number(text):
    """A number as Tableau writes it ("3", "-2.5", or "3." for a whole real
    number), or None."""
    if text is None or not re.fullmatch(r"-?\d+(\.\d*)?", str(text)):
        return None
    f = float(text)
    return int(f) if f.is_integer() else f


def _value(m: dict, kind: str):
    """A saved value as the page sends it, or NotAFilter."""
    if m["type"] == "string" and kind == "string":
        if UNSAFE.search(m["value"]):
            raise NotAFilter("a value with a quote or backslash")
        return m["value"]
    if m["type"] == "number" and kind in ("integer", "real"):
        n = _number(m["value"])
        if n is None:
            raise NotAFilter("a number in a form not understood")
        return n
    if m["type"] == "boolean" and kind == "boolean":
        return bool(m["value"])
    if m["type"] == "date" and kind in ("date", "datetime"):
        text = str(m["value"])
        if kind == "date" and re.fullmatch(r"\d{4}-\d{2}-\d{2}( 00:00:00)?", text):
            return text[:10]
        if kind == "datetime" and re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", text):
            return text
    raise NotAFilter(f"a {m['type']} value for a {kind} parameter")


def filter_for(par: dict, saved: dict) -> dict:
    """One parameter -> {blank, caption, rule, default, control}.
    `par` is the catalogue's entry, `saved` the inventory's parameter."""
    kind, domain = par["type"], saved.get("domain")
    default = _value(member(saved.get("value")), kind)
    out = {"blank": par["blank"], "name": par["name"], "caption": par.get("caption") or par["name"],
           "type": kind, "default": default}

    if domain == "list":
        values = [_value(m["value"], kind) for m in saved.get("members") or []]
        labels = [m.get("alias") or str(v) for m, v in zip(saved["members"], values, strict=True)]
        if not values or default not in values:
            raise NotAFilter("a list that does not hold its saved value")
        rule = {"enum": values}
        if kind in ("integer", "real"):
            rule = {"type": "number", "enum": values}
        return out | {"rule": rule, "control": {"kind": "list", "values": values, "labels": labels}}

    if domain == "range" and kind in ("integer", "real"):
        r = saved.get("range") or {}
        lo, hi, step = _number(r.get("min")), _number(r.get("max")), _number(r.get("granularity"))
        rule = {"type": "number"}
        if lo is not None:
            rule["minimum"] = lo
        if hi is not None:
            rule["maximum"] = hi
        if lo is not None and hi is not None and step and step > 0 \
                and (hi - lo) / step + 1 <= MAX_STEPS_IN_A_LIST:
            n = int(round((hi - lo) / step))
            values = [lo + i * step for i in range(n + 1)]
            values = [int(v) if float(v).is_integer() else round(v, 10) for v in values]
            if default not in values:
                values = sorted(set(values) | {default})
            return out | {"rule": rule, "control": {"kind": "list", "values": values,
                                                    "labels": [f"{v:,}" for v in values]}}
        if kind == "integer" and not step:
            step = 1
        return out | {"rule": rule, "control": {"kind": "number", "min": lo, "max": hi, "step": step}}

    if domain in ("any", None):
        if kind in ("integer", "real"):
            return out | {"rule": {"type": "number"},
                          "control": {"kind": "number", "min": None, "max": None,
                                      "step": 1 if kind == "integer" else None}}
        if kind == "string":
            if not free_text_ok(default):
                raise NotAFilter("a saved text with signs a viewer cannot type")
            if len(default) > 100:
                return out | {"rule": {"pattern": LONG_TEXT, "description": "Any text of letters, digits and simple signs"},
                              "control": {"kind": "text", "long": True}}
            return out | {"rule": {"pattern": FREE_TEXT, "description": "Any short text"},
                          "control": {"kind": "text"}}
        if kind == "date":
            return out | {"rule": {"pattern": DATE, "description": "Any date"},
                          "control": {"kind": "date"}}
        if kind == "boolean":
            return out | {"rule": {"type": "boolean"},
                          "control": {"kind": "list", "values": [True, False], "labels": ["True", "False"]}}
    raise NotAFilter(f"a {domain} parameter of type {kind}")


def filters(inv: dict, cat: dict) -> tuple[dict, dict]:
    """blank -> filter for each parameter that can be one, and
    blank -> reason for each that stays at its saved value."""
    saved = {p["name"]: p for p in inv["parameters"]}
    ok, kept = {}, {}
    for par in cat["parameters"]:
        try:
            ok[par["blank"]] = filter_for(par, saved.get(par["name"]) or {})
        except NotAFilter as e:
            kept[par["blank"]] = str(e)
    return ok, kept
