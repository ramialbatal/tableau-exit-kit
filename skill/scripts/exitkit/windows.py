"""Table calculations inside others, as queries around queries.

SQL has no window over a window: RUNNING_SUM of a rank, or a running total
along a field sorted by a total. Tableau works these out one after the
other over the view's marks, and so do the queries made here: the innermost
one groups the rows into marks, and each one around it adds the windows
that read the one before (DESIGN.md 7.4).
"""

from __future__ import annotations

import re

# A total over rows, when no OVER follows it.
TOTALS = frozenset({
    "ANY_VALUE", "ARRAY_AGG", "AVG", "CORR", "COUNT", "COVAR_POP", "COVAR_SAMP", "MAX", "MIN",
    "STDDEV_POP", "STDDEV_SAMP", "SUM", "VAR_POP", "VAR_SAMP",
})
_STRING = re.compile(r"'(?:[^'\\]|\\.)*'")
_NAME = re.compile(r"`[^`]+`(?:\.`[^`]+`)*|\x00total\d+\x00")
_CALL = re.compile(r"([A-Za-z_][\w.]*)?\(")
_WORD = re.compile(r"[A-Za-z_][\w.]*")
_OVER = re.compile(r"\s+OVER\s+\(")
_SUBQUERY = re.compile(r"\(\s*SELECT\b")


def _close(sql: str, i: int) -> int:
    """The end of the brackets that open at sql[i]."""
    depth = 0
    while i < len(sql):
        if m := _STRING.match(sql, i) or _NAME.match(sql, i):
            i = m.end()
            continue
        depth += {"(": 1, ")": -1}.get(sql[i], 0)
        i += 1
        if not depth:
            return i
    raise ValueError("brackets that do not close")


def _walk(sql: str):
    """The parts of an expression: ("text", text), ("name", a column),
    ("total", a total over rows, or a subquery), ("call", name, inside), and
    ("window", name, inside, over)."""
    i = 0
    while i < len(sql):
        if m := _STRING.match(sql, i):
            yield "text", m.group()
            i = m.end()
        elif m := _NAME.match(sql, i):
            yield "name", m.group()
            i = m.end()
        elif m := _CALL.match(sql, i):
            name, start, end = m.group(1) or "", m.end(), _close(sql, m.end() - 1)
            if not name and _SUBQUERY.match(sql, i):
                yield "total", sql[i:end]
            elif over := _OVER.match(sql, end):
                end, inside = _close(sql, over.end() - 1), sql[start:end - 1]
                yield "window", name, inside, sql[over.end():end - 1]
            elif name.upper() in TOTALS:
                yield "total", sql[i:end]
            else:
                yield "call", name, sql[start:end - 1]
            i = end
        else:
            m = _WORD.match(sql, i)
            yield "text", m.group() if m else sql[i]
            i = m.end() if m else i + 1


def depth(sql: str) -> int:
    """How many windows deep an expression is: 2 for a window over a window."""
    most = 0
    for kind, *parts in _walk(sql):
        if kind == "call":
            most = max(most, depth(parts[1]))
        elif kind == "window":
            most = max(most, 1 + max(depth(parts[1]), depth(parts[2])))
    return most


def replace_totals(sql: str, by) -> str:
    """The expression with each total over rows replaced by what `by` makes
    of it. A total of totals, over a window, keeps its outer part."""
    out = []
    for kind, *parts in _walk(sql):
        if kind == "total":
            out.append(by(parts[0]))
        elif kind == "call":
            out.append(f"{parts[0]}({replace_totals(parts[1], by)})")
        elif kind == "window":
            out.append(f"{parts[0]}({replace_totals(parts[1], by)}) OVER ({replace_totals(parts[2], by)})")
        else:
            out.append(parts[0])
    return "".join(out)


def _peel(sql: str, inner: dict) -> str:
    """The expression with every column, total and innermost window taken out
    into `inner` (their SQL -> the name of the column each becomes)."""
    out = []
    for kind, *parts in _walk(sql):
        if kind == "text":
            out.append(parts[0])
        elif kind == "call":
            out.append(f"{parts[0]}({_peel(parts[1], inner)})")
        elif kind == "window" and max(depth(parts[1]), depth(parts[2])):
            out.append(f"{parts[0]}({_peel(parts[1], inner)}) OVER ({_peel(parts[2], inner)})")
        else:
            whole = f"{parts[0]}({parts[1]}) OVER ({parts[2]})" if kind == "window" else parts[0]
            out.append(f"`{inner.setdefault(whole, f'__w{len(inner) + 1}')}`")
    return "".join(out)


def layers(columns: list) -> list:
    """[(name, SQL)] of one query as the queries it takes, the innermost
    first: each reads the names of the one before. One, unchanged, when no
    window is inside another."""
    out, names = [], {}
    while any(depth(sql) > 1 for _name, sql in columns):
        before = len(names)
        # A name of an earlier query is a column like any other in the next.
        fresh = {f"\x00{n}": name for n, name in enumerate(names.values())}
        after = [(name, _peel(sql, fresh)) if depth(sql) > 1 else (name, f"`{name}`") for name, sql in columns]
        kept = [(name, sql) for name, sql in columns if depth(sql) < 2]
        new = list(fresh.items())[before:]
        out.append(kept + [(name, sql) for sql, name in new])
        names, columns = fresh, after
    return out + [columns]
