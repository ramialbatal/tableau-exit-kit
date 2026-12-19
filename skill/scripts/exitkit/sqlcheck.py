"""Stage 5, the part done in code: is a query one read-only SELECT on the
workbook's own datasets? (DESIGN.md section 5, stage 5, and section 11.)

BigQuery is the authority on valid SQL, so this does not try to parse SQL
fully. It reads the query as tokens, the way BigQuery splits it, and
refuses anything that is not a single SELECT, anything that could change
data, and any table outside the datasets the workbook names. The dry run
through the connector comes after it.

Standard library only: the skill must run wherever Claude runs it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Words that start a statement that is not a query. Matched as whole words,
# outside strings, quoted names and comments.
FORBIDDEN = frozenset({
    "INSERT", "UPDATE", "DELETE", "MERGE", "CREATE", "DROP", "ALTER", "TRUNCATE",
    "GRANT", "REVOKE", "CALL", "EXECUTE", "DECLARE", "SET", "BEGIN", "COMMIT",
    "ROLLBACK", "EXPORT", "LOAD", "ASSERT", "RAISE", "REPLACE_TABLE",
})
TABLE_KEYWORDS = frozenset({"FROM", "JOIN"})
# Words that end a FROM item, so they are never read as its alias.
CLAUSE_WORDS = frozenset({
    "WHERE", "GROUP", "HAVING", "QUALIFY", "WINDOW", "ORDER", "LIMIT", "UNION",
    "INTERSECT", "EXCEPT", "JOIN", "INNER", "LEFT", "RIGHT", "FULL", "CROSS",
    "ON", "USING", "TABLESAMPLE", "FOR", "PIVOT", "UNPIVOT",
})


@dataclass(frozen=True)
class Token:
    kind: str        # word, quoted, string, number, punct
    text: str


class Refused(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code} {detail}".strip())
        self.code = code
        self.detail = detail


_STRING_PREFIX = re.compile(r"[rRbB]{0,2}")


def tokens(sql: str) -> list:
    """BigQuery's tokens, without comments. Unclosed strings are refused."""
    out, i, n = [], 0, len(sql)
    while i < n:
        c = sql[i]
        if c.isspace():
            i += 1
        elif sql.startswith("--", i) or c == "#":
            j = sql.find("\n", i)
            i = n if j < 0 else j + 1
        elif sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            if j < 0:
                raise Refused("TEK-T201", "a comment that is not closed")
            i = j + 2
        elif c == "`":
            j = sql.find("`", i + 1)
            if j < 0:
                raise Refused("TEK-T201", "a quoted name that is not closed")
            out.append(Token("quoted", sql[i + 1:j]))
            i = j + 1
        elif c in "'\"" or (c in "rRbB" and _quote_after_prefix(sql, i)):
            j = i
            while sql[j] in "rRbB":
                j += 1
            raw = sql[i:j].lower().count("r") > 0
            q = sql[j]
            triple = sql.startswith(q * 3, j)
            end = q * 3 if triple else q
            k = j + len(end)
            while True:
                if k >= n:
                    raise Refused("TEK-T201", "a string that is not closed")
                if not raw and sql[k] == "\\":
                    k += 2
                    continue
                if sql.startswith(end, k):
                    break
                if not triple and sql[k] == "\n":
                    raise Refused("TEK-T201", "a string that is not closed")
                k += 1
            out.append(Token("string", sql[j + len(end):k]))
            i = k + len(end)
        elif c.isalpha() or c == "_":
            j = i
            while j < n and (sql[j].isalnum() or sql[j] == "_"):
                j += 1
            out.append(Token("word", sql[i:j]))
            i = j
        elif c.isdigit():
            j = i
            while j < n and (sql[j].isalnum() or sql[j] in "._"):
                j += 1
            out.append(Token("number", sql[i:j]))
            i = j
        else:
            out.append(Token("punct", c))
            i += 1
    return out


def _quote_after_prefix(sql: str, i: int) -> bool:
    j = i
    while j < len(sql) and j - i < 2 and sql[j] in "rRbB":
        j += 1
    return j > i and j < len(sql) and sql[j] in "'\"" and (i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] == "_"))


def _dotted(toks: list, i: int) -> tuple[list, int]:
    """The name parts starting at toks[i]: a.b.c, `a.b.c`, `a`.b and so on."""
    parts = []
    while i < len(toks) and toks[i].kind in ("word", "quoted"):
        parts += toks[i].text.split(".") if toks[i].kind == "quoted" else [toks[i].text]
        if i + 1 < len(toks) and toks[i + 1].text == "." and toks[i + 1].kind == "punct":
            i += 2
            continue
        # a word directly after a quoted name with a dash, as in my-project.ds
        i += 1
        break
    return parts, i


def _not_a_table_from(toks: list, k: int) -> bool:
    """FROM inside IS [NOT] DISTINCT FROM, or inside EXTRACT(... FROM x),
    whatever the part is: EXTRACT(WEEK(SUNDAY) FROM x) too."""
    if toks[k].text.upper() != "FROM" or k == 0:
        return False
    if toks[k - 1].kind == "word" and toks[k - 1].text.upper() == "DISTINCT":
        return True
    depth = 0
    for i in range(k - 1, -1, -1):
        t = toks[i]
        if t.kind != "punct":
            continue
        if t.text == ")":
            depth += 1
        elif t.text == "(":
            if depth == 0:
                # The bracket that holds this FROM: is it EXTRACT's?
                return i > 0 and toks[i - 1].kind == "word" and toks[i - 1].text.upper() == "EXTRACT"
            depth -= 1
    return False


def check(sql: str, allowed: set) -> list:
    """Refuse a query that is not one read-only SELECT on allowed datasets.
    `allowed` holds (project, dataset) pairs; dataset None allows a whole
    project. Returns the tables the query reads, as project.dataset.table."""
    toks = tokens(sql)
    if not toks:
        raise Refused("TEK-T201", "an empty query")
    semis = [k for k, t in enumerate(toks) if t.kind == "punct" and t.text == ";"]
    if semis and semis != [len(toks) - 1]:
        raise Refused("TEK-T201", "more than one statement")
    first = toks[0].text.upper() if toks[0].kind == "word" else toks[0].text
    if first not in ("SELECT", "WITH", "("):
        raise Refused("TEK-T201", f"starts with {first[:20]}")
    for t in toks:
        if t.kind == "word" and t.text.upper() in FORBIDDEN:
            raise Refused("TEK-T201", t.text.upper())

    # Names a WITH clause defines can be read like tables.
    ctes = set()
    for k, t in enumerate(toks[:-1]):
        nxt = toks[k + 1]
        if t.kind in ("word", "quoted") and nxt.kind == "word" and nxt.text.upper() == "AS" \
                and k + 2 < len(toks) and toks[k + 2].text == "(":
            prev = toks[k - 1] if k else None
            if prev is None or prev.text in (",",) or (prev.kind == "word" and prev.text.upper() in ("WITH", "RECURSIVE")):
                ctes.add(t.text.lower())

    tables = []

    def after_brackets(j: int) -> int:
        """toks[j] is "(": where its matching ")" ends."""
        depth = 0
        for k in range(j, len(toks)):
            if toks[k].kind == "punct" and toks[k].text == "(":
                depth += 1
            elif toks[k].kind == "punct" and toks[k].text == ")":
                depth -= 1
                if depth == 0:
                    return k + 1
        raise Refused("TEK-T201", "a bracket that is not closed")

    def item(j: int) -> int:
        """One FROM item at toks[j]: check it, return where it ends. A
        subquery's own FROM is checked where it stands; what follows the
        subquery (an alias, a comma and another table) is checked here."""
        if j >= len(toks):
            return j
        if toks[j].text == "(":
            end = after_brackets(j)
        elif toks[j].kind == "word" and toks[j].text.upper() == "UNNEST" \
                and j + 1 < len(toks) and toks[j + 1].text == "(":
            end = after_brackets(j + 1)
        else:
            end = name(j)
            if end is None:
                return j
        return alias_then_more(end)

    def name(j: int):
        parts, end = _dotted(toks, j)
        if not parts:
            return None
        function = end < len(toks) and toks[end].text == "("
        if function and len(parts) != 3:
            # ML.PREDICT, a function with no dataset: not a table function
            # of the workbook's own datasets.
            raise Refused("TEK-T202", "a table function")
        if len(parts) == 1:
            if parts[0].lower() not in ctes:
                raise Refused("TEK-T202", "a table with no dataset, or a dash outside backticks")
        elif len(parts) == 2:
            raise Refused("TEK-T202", "a table with no project")
        else:
            project, dataset = parts[0], parts[1]
            if (project, dataset) not in allowed and (project, None) not in allowed:
                raise Refused("TEK-T202", f"{project}.{dataset}")
            tables.append(".".join(parts))
        # A table function of an allowed dataset is a saved SELECT: it
        # cannot change data. Its arguments are checked like the rest of
        # the query (any FROM in them is found by the loop below).
        return after_brackets(end) if function else end

    def alias_then_more(end: int) -> int:
        # An alias, then a comma means another table (an old-style join).
        if end < len(toks) and toks[end].kind == "word" and toks[end].text.upper() == "AS":
            end += 1
        if end < len(toks) and toks[end].kind in ("word", "quoted") \
                and toks[end].text.upper() not in CLAUSE_WORDS | {"WITH"}:
            end += 1
        # UNNEST(...) [AS] x WITH OFFSET [AS] y
        if end + 1 < len(toks) and toks[end].text.upper() == "WITH" \
                and toks[end + 1].text.upper() == "OFFSET":
            end += 2
            if end < len(toks) and toks[end].text.upper() == "AS":
                end += 1
            if end < len(toks) and toks[end].kind in ("word", "quoted") \
                    and toks[end].text.upper() not in CLAUSE_WORDS:
                end += 1
        if end < len(toks) and toks[end].kind == "punct" and toks[end].text == ",":
            return item(end + 1)
        return end

    for k, t in enumerate(toks):
        if t.kind == "word" and t.text.upper() in TABLE_KEYWORDS:
            if _not_a_table_from(toks, k):
                continue
            item(k + 1)
    return sorted(set(tables))


def fill_blanks(sql: str, values: dict) -> str:
    """{{name}} -> its value, for the dry run and trial run at saved values.
    Each value is the bare text for its blank (see checks.default_values)."""
    def one(m):
        name = m.group(1)
        if name not in values:
            raise Refused("TEK-T201", f"a filter blank with no value: {name}")
        return values[name]
    return re.sub(r"\{\{([A-Za-z0-9_]+)\}\}", one, sql)
