"""Stage 7, parity: do the migrated query's numbers match Tableau's?
(DESIGN.md section 10.)

Tableau's numbers come from one of:

    an export      the CSV or crosstab a person downloads from a Tableau
                   sheet: comma or tab separated, UTF-8 or UTF-16, with the
                   sheet's display formatting ($, %, thousands separators)
    an answer      the connector's answer to the SQL Tableau itself sent to
                   BigQuery, read from BigQuery's job history and run again

The comparison is a script's, never Claude's: rows are matched by their
dimension values, counts must match exactly, decimals within a relative
1e-6, and a number shown rounded matches "as displayed" when it is within
half a unit of the last digit shown.

Standard library only.
"""

from __future__ import annotations

import csv
import io
import re
from decimal import Decimal, InvalidOperation

TOLERANCE = Decimal("1e-6")
MAX_MISMATCHES = 20
NULL_TEXTS = {"", "null", "%null%", "(null)"}

# Outcomes for one worksheet.
VERIFIED = "verified"
AS_DISPLAYED = "matches_as_displayed"
FAILED = "failed"
NOTHING = "nothing_to_compare"
NOT_READABLE = "not_readable"
# Tableau itself shows no mark, by the user's word: nothing to compare, so
# neither a match nor a difference.
EMPTY_IN_TABLEAU = "empty_in_tableau"


class NotReadable(Exception):
    """Tableau's numbers could not be read or lined up with the query's."""


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------

def decode(raw: bytes) -> str:
    """An export's bytes -> text. Tableau's crosstab is UTF-16 with a BOM."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise NotReadable("an export in an encoding that is not UTF-8 or UTF-16") from None


def read_export(text: str) -> tuple[list, list]:
    """CSV or TSV text -> (header, rows), each row a list of texts."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        raise NotReadable("an empty export")
    first = lines[0]
    delim = max(("\t", ",", ";"), key=first.count)
    if first.count(delim) == 0:
        delim = ","             # one column: a row that splits fails the check below
    rows = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=delim))
    header, body = [h.strip() for h in rows[0]], rows[1:]
    if any(len(r) != len(header) for r in body):
        raise NotReadable("an export whose rows do not all have the header's columns")
    return header, body


def read_answer(answer: dict) -> tuple[list, list]:
    """A BigQuery connector answer -> (header, rows), cells as text or None."""
    if not isinstance(answer, dict) or answer.get("error"):
        raise NotReadable("no answer from BigQuery")
    fields = ((answer.get("schema") or {}).get("fields")) or []
    rows = answer.get("rows") or []
    if answer.get("jobComplete") is not True or str(answer.get("totalRows", len(rows))) != str(len(rows)):
        raise NotReadable("an answer that is not complete")
    header = [f.get("name") for f in fields]
    body = []
    for r in rows:
        try:
            body.append([c.get("v") for c in r["f"]])
        except (KeyError, TypeError, AttributeError):
            raise NotReadable("an answer of an unexpected shape") from None
    if any(len(r) != len(header) for r in body):
        raise NotReadable("an answer whose rows do not match its columns")
    return header, body


# --------------------------------------------------------------------------
# Cells
# --------------------------------------------------------------------------

_UNITS = {"k": Decimal(10) ** 3, "m": Decimal(10) ** 6, "b": Decimal(10) ** 9, "bn": Decimal(10) ** 9}
_NUMBER = re.compile(r"^(?P<neg>[-−(])?\s*(?P<cur>[^\d\s.,-]{0,3})\s*(?P<num>\d[\d,\s]*(?:\.\d+)?|\.\d+)"
                     r"\s*(?P<unit>[kKmMbB]n?)?\s*(?P<pct>%)?\s*\)?$")


def number(text, shown: bool = False) -> tuple[Decimal, Decimal | None] | None:
    """A cell -> (value, half of the last digit shown, or None when exact).
    None when the cell is not a number. Display formatting is undone:
    currency signs, thousands separators, %, K, M and B. shown: the cell is
    from a crosstab, as Tableau displayed it, so even a plain "46.33" is a
    value rounded to two places."""
    if text is None:
        return None
    s = str(text).strip()
    if s.lower() in NULL_TEXTS:
        return None
    try:
        plain = Decimal(s)
    except InvalidOperation:
        plain = None
    if plain is not None:
        # NaN and Infinity are not numbers to compare.
        if not plain.is_finite():
            return None
        if not shown:
            return plain, None
        places = max(-plain.as_tuple().exponent, 0)
        return plain, Decimal(5) * Decimal(10) ** -(places + 1)
    m = _NUMBER.match(s)
    if not m:
        return None
    digits = m.group("num").replace(",", "").replace(" ", "")
    try:
        value = Decimal(digits)
    except InvalidOperation:
        return None
    places = len(digits.split(".")[1]) if "." in digits else 0
    scale = Decimal(1)
    if m.group("unit"):
        scale = _UNITS[m.group("unit").lower()]
    if m.group("pct"):
        scale = scale / 100
    if m.group("neg"):
        value = -value
    half = Decimal(5) * Decimal(10) ** -(places + 1) * scale
    return value * scale, half


def text(cell) -> str | None:
    if cell is None:
        return None
    s = str(cell).strip()
    return None if s.lower() in NULL_TEXTS else s


# --------------------------------------------------------------------------
# Lining up columns
# --------------------------------------------------------------------------

_AGG = re.compile(r"^(sum|avg|average|min|max|count|cnt|countd|distinct count|attr|agg)\s*(of\s+)?\(?", re.I)


def _norm(name: str) -> str:
    s = (name or "").strip()
    s = _AGG.sub("", s).rstrip(")")
    return re.sub(r"[^0-9a-z]+", "", s.lower())


_SAME_AGG = {"average": "avg", "cnt": "count", "distinct count": "countd"}


def _norm_agg(name: str) -> str:
    """The name with its aggregation kept, written one way: "Avg. Sales",
    "AVG(Sales)" and "Avg of Sales" are one name, "Sales" another."""
    s = (name or "").strip()
    m = _AGG.match(s)
    agg = _SAME_AGG.get(m.group(1).lower(), m.group(1).lower()) if m else ""
    return agg + "|" + _norm(s)


def line_up(columns: list, header: list, named: dict | None = None) -> list:
    """For each of the query's columns, the index of Tableau's column with
    the same name (ignoring case, signs and a total's prefix), else, when
    the counts match, the one in the same place among those left. A name is
    the column's label, its alias, or its "source": the column of the data
    it is, as it is, in a query of one row per row of the data. Tableau may
    answer two such sheets with one query, of the columns of both."""
    if named is not None:
        # Told which is which (history.py, from the SQL Tableau sent): no name is guessed.
        if any(named.get(c["name"]) not in header for c in columns):
            raise NotReadable("Tableau's answer does not have the columns its query was matched by")
        return [header.index(named[c["name"]]) for c in columns]
    if len(header) < len(columns):
        raise NotReadable(f"{len(header)} columns in Tableau's numbers, {len(columns)} in the query")
    out, taken = [None] * len(columns), set()
    # By name with the aggregation first ("Avg. Sales" beside "Sales"), then
    # without, so that a name two of Tableau's columns share is decided by
    # the aggregation, or by the columns already taken.
    # A measure the author renamed is listed under its new name.
    def new(c):
        return ((c.get("renamed") or {}).get("label") or c["label"],)
    for norm, keys in ((str.strip, new), (_norm_agg, lambda c: (c["label"],)),
                       (_norm, lambda c: (c["label"], c["name"], *filter(None, [c.get("source")])))):
        normed = [norm(h) for h in header]
        for i, c in enumerate(columns):
            if out[i] is not None:
                continue
            for key in map(norm, keys(c)):
                hits = [j for j, n in enumerate(normed) if n == key and j not in taken]
                if len(hits) == 1:
                    out[i] = hits[0]
                    taken.add(hits[0])
                    break
    left = [j for j in range(len(header)) if j not in taken]
    if len(header) > len(columns) and None in out:
        # Tableau's View Data also lists fields the view does not show (a
        # measure Measure Names hides), and one answer may serve two sheets:
        # only names can say which is which, never the place.
        raise NotReadable(f"{len(header)} columns in Tableau's numbers, {len(columns)} in the query, "
                          "and not every one of the query's found by name")
    for i in range(len(columns)):
        if out[i] is None:
            out[i] = left.pop(0)
    return out


# --------------------------------------------------------------------------
# Comparing
# --------------------------------------------------------------------------

def _close(ours: Decimal, theirs: Decimal) -> bool:
    if ours == theirs:
        return True
    big = max(abs(ours), abs(theirs))
    return abs(ours - theirs) <= TOLERANCE * big


def _same_rows(columns, o_rows, t_rows, where, dims, meas, shown) -> dict:
    def full(r, place, theirs):
        k = [_key(r[place(i)], columns[i]) for i in dims]
        for i in meas:
            n = number(r[place(i)], shown and theirs)
            # Rounded as Tableau shows it, when Tableau's has fewer places.
            k.append(None if n is None else round(n[0], 6))
        return tuple(k)
    from collections import Counter
    mine = Counter(full(r, lambda i: i, False) for r in o_rows)
    tableau = Counter(full(r, lambda i: where[i], True) for r in t_rows)
    if mine != tableau and shown:
        # A crosstab shows fewer places: compare at Tableau's.
        def places(x):
            s_ = repr(x)
            return len(s_.split(".")[1]) if "." in s_ else 0
        digits = max((places(v) for k in tableau for v in k[len(dims):] if isinstance(v, float)), default=6)
        mine = Counter(k[:len(dims)] + tuple(None if v is None else round(v, digits) for v in k[len(dims):])
                       for k in mine.elements())
    bad = [{"row": list(k), "column": None, "ours": f"{mine[k]} rows", "tableau": f"{tableau[k]} rows"}
           for k in sorted(set(mine) | set(tableau), key=_sort_key) if mine[k] != tableau[k]]
    return {"outcome": FAILED if bad else VERIFIED, "rows": len(o_rows), "rows_tableau": len(t_rows),
            "mismatch_count": len(bad), "mismatches": bad[:MAX_MISMATCHES]}


def _own_values(columns: list, where: list, rows: list) -> list:
    """Tableau's rows with the names an author gave values (aliases) back as
    the values themselves, which the query returns."""
    back = {where[i]: {name: key for key, name in c["renamed"]["names"]}
            for i, c in enumerate(columns) if (c.get("renamed") or {}).get("names")}
    if not back:
        return rows
    return [[back[j].get(str(v).strip(), v) if j in back else v for j, v in enumerate(r)] for r in rows]


def _unpivot_measure_values(header: list, rows: list) -> tuple:
    """Tableau's View Data lists a Measure Values sheet one measure per row
    (the dimensions, Measure Names, Measure Values); the query has one
    column per measure. Spread Tableau's rows out the same way."""
    if "Measure Names" not in header or "Measure Values" not in header:
        return header, rows
    n, v = header.index("Measure Names"), header.index("Measure Values")
    keep = [i for i in range(len(header)) if i not in (n, v)]
    names, wide = [], {}
    for r in rows:
        if r[n] not in names:
            names.append(r[n])
        k = tuple(r[i] for i in keep)
        cell = wide.setdefault(k, {})
        if r[n] in cell:
            raise NotReadable(f"two values of {r[n]} for {list(k)}")
        cell[r[n]] = r[v]
    return ([header[i] for i in keep] + names,
            [list(k) + [cell.get(m) for m in names] for k, cell in wide.items()])


def compare(columns: list, ours: tuple, theirs: tuple, shown: bool = False,
            totals: frozenset = frozenset(), named: dict | None = None) -> dict:
    """columns: the query's columns ({name, label, role, type}). ours and
    theirs: (header, rows). Returns {outcome, rows, mismatches, ...}."""
    o_header, o_rows = ours
    if totals and "Measure Names" in theirs[0]:
        # A total over the measures is no measure, unless one has its name.
        at, own = theirs[0].index("Measure Names"), {c["label"] for c in columns}
        theirs = (theirs[0], [r for r in theirs[1] if str(r[at]).strip() not in totals - own])
    t_header, t_rows = _unpivot_measure_values(*theirs)
    if [c["name"] for c in columns] != o_header:
        raise NotReadable("the query's answer does not have the query's columns")
    where = line_up(columns, t_header, named)
    t_rows = _own_values(columns, where, t_rows)
    dims = [i for i, c in enumerate(columns) if c["role"] == "dimension"]
    if totals:
        # A crosstab's export has its totals too, named where a value would
        # be. A value of the data that has the same name is one of our rows.
        real = {tuple(_key(r[i], columns[i]) for i in dims) for r in o_rows}
        t_rows = [r for r in t_rows if not totals & {str(r[where[i]]).strip() for i in dims}
                  or tuple(_key(r[where[i]], columns[i]) for i in dims) in real]
    meas = [i for i, c in enumerate(columns) if c["role"] != "dimension"]
    if not o_rows and not t_rows:
        return {"outcome": NOTHING, "rows": 0, "mismatches": []}

    def keyed(rows, place):
        out = {}
        for r in rows:
            k = tuple(_key(r[place(i)], columns[i]) for i in dims)
            if k in out:
                raise NotReadable(f"two rows for {list(k)}")
            out[k] = r
        return out

    try:
        mine = keyed(o_rows, lambda i: i)
        tableau = keyed(t_rows, lambda i: where[i])
    except NotReadable:
        # Rows that repeat their dimensions (one mark per row): the same
        # rows, as many times each, measures and all.
        return _same_rows(columns, o_rows, t_rows, where, dims, meas, shown)
    bad = []
    for k in sorted(set(mine) ^ set(tableau), key=_sort_key):
        bad.append({"row": list(k), "column": None,
                    "ours": "a row" if k in mine else "no row",
                    "tableau": "a row" if k in tableau else "no row"})
    displayed = False
    for k in sorted(set(mine) & set(tableau), key=_sort_key):
        for i in meas:
            a, b = mine[k][i], tableau[k][where[i]]
            na, nb = number(a), number(b, shown)
            if na is None and nb is None:
                # Tableau draws "*" where ATTR finds more than one value; our
                # query returns NULL there.
                if text(a) != text(b) and not (text(a) is None and text(b) == "*"):
                    bad.append(_miss(k, columns[i], a, b))
                continue
            if na is None or nb is None:
                bad.append(_miss(k, columns[i], a, b))
                continue
            (va, _), (vb, half) = na, nb
            if half is None:
                if not _close(va, vb):
                    bad.append(_miss(k, columns[i], a, b))
            elif _close(va, vb):
                pass
            elif abs(va - vb) <= half + TOLERANCE * max(abs(va), abs(vb)):
                # Half a unit of the last digit shown, and float's own error:
                # 149.685 is 149.68499999999997 once summed, and Tableau,
                # rounding the decimal, shows 149.69.
                displayed = True
            else:
                bad.append(_miss(k, columns[i], a, b))
    outcome = FAILED if bad else AS_DISPLAYED if displayed else VERIFIED
    return {"outcome": outcome, "rows": len(mine), "rows_tableau": len(tableau),
            "mismatch_count": len(bad), "mismatches": bad[:MAX_MISMATCHES]}


def _key(cell, column) -> str | None:
    """A dimension value as a key: numbers by value, so 2024 and 2024.0 meet."""
    t = text(cell)
    if t is None:
        return None
    if column["type"] in ("integer", "real", "decimal"):
        n = number(t)
        if n is not None:
            return str(n[0].normalize())
    if column["type"] == "boolean":
        # A set shows its members as In and Out; a boolean field as True and False.
        return {"in": "true", "out": "false"}.get(t.lower(), t.lower())
    if column["type"] in ("date", "datetime", "timestamp"):
        return _date(re.sub(r"[T ]00:00:00(\.0+)?$", "", t))
    return t


MONTHS = {m: i for i, m in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"), 1)}


def _date(t: str) -> str:
    """A date as Tableau shows it in an export, in English, as ISO: "January
    2025" (a month) is 2025-01-01, "15 January 2025" and "January 15, 2025"
    are 2025-01-15. Anything else (ISO, or numbers whose order depends on
    the locale) is left as it is. A quarter, "2025 Q2", is 2025-04-01."""
    q = re.fullmatch(r"(\d{4})\s*Q([1-4])", t.strip())
    if q:
        return f"{q.group(1)}-{3 * int(q.group(2)) - 2:02d}-01"
    words = t.replace(",", " ").split()
    month = [w for w in words if w.lower() in MONTHS or w.lower()[:3] in
             {m[:3] for m in MONTHS} and w.isalpha() and len(w) == 3]
    nums = [w for w in words if w.isdigit()]
    if len(month) != 1 or len(words) != len(nums) + 1 or not 1 <= len(nums) <= 2:
        return t
    m = next(i for name, i in MONTHS.items() if name.startswith(month[0].lower()[:3]))
    year = [n for n in nums if len(n) == 4]
    day = [n for n in nums if len(n) <= 2]
    if len(year) != 1 or len(day) != len(nums) - 1 or (day and not 1 <= int(day[0]) <= 31):
        return t
    return f"{year[0]}-{m:02d}-{int(day[0]) if day else 1:02d}"


def _sort_key(k):
    # Zero is falsy: never replace a value with "", or 0 meets text.
    return [(v is None, type(v).__name__, "" if v is None else v) for v in k]


def _miss(k, column, a, b) -> dict:
    return {"row": list(k), "column": column["name"], "ours": a, "tableau": b}


def check(columns: list, ours_answer: dict, truth: dict, totals: dict | None = None,
          hidden: tuple = ()) -> dict:
    """One worksheet. truth: {"kind": "export", "text": ...} or
    {"kind": "answer", "answer": ...}, with "taken_at" and "filters" as the
    person gave them, or {"kind": "empty"}: empty in Tableau, by their word.
    An answer may come with "columns" (ours -> Tableau's, by name). totals: the query's, if it has any. hidden: the columns
    the page never shows (a number a field is sorted by). Never raises: an unreadable input is an outcome."""
    base = {"source": truth.get("kind"), "taken_at": truth.get("taken_at"),
            "filters": truth.get("filters")} | {k: truth[k] for k in ("job_id", "answer_is", "read_at") if truth.get(k)}
    try:
        if truth.get("unreadable"):
            raise NotReadable(truth["unreadable"])
        ours = read_answer(ours_answer)
        if truth.get("kind") == "empty":
            return base | {"outcome": EMPTY_IN_TABLEAU, "rows": len(ours[1]), "seen_at": truth.get("seen_at"),
                           "note": truth.get("note"), "mismatches": []}
        keep = [i for i, h in enumerate(ours[0]) if h not in hidden]
        ours = ([ours[0][i] for i in keep], [[r[i] for i in keep] for r in ours[1]])
        if totals and totals["name"] in ours[0]:
            # The sheet's totals, which Tableau's exports of its marks leave out.
            at = ours[0].index(totals["name"])
            ours = ([h for i, h in enumerate(ours[0]) if i != at],
                    [[v for i, v in enumerate(r) if i != at] for r in ours[1] if str(r[at]) == "0"])
        if truth.get("kind") == "export":
            theirs = read_export(truth.get("text") or "")
        elif truth.get("kind") == "answer":
            theirs = read_answer(truth.get("answer"))
        else:
            raise NotReadable("Tableau's numbers of an unknown kind")
        names = frozenset({"Grand Total", "Total", *totals.get("called", ())}) if totals else frozenset()
        return base | compare(columns, ours, theirs, shown=truth.get("kind") == "export", totals=names,
                              named=truth.get("columns"))
    except NotReadable as e:
        return base | {"outcome": NOT_READABLE, "detail": str(e), "mismatches": []}
