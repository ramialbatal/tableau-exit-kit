"""Read a Tableau formula into tokens.

Stage 2 uses this to see which fields and functions a formula uses, so it can
flag what this version does not migrate and work out which fields a worksheet
depends on. Stage 3 (translation) will build on the same tokens.

The scanner never fails. Text it cannot classify becomes an "other" token, and
the translator, not the scanner, decides what to do with it.
"""

from __future__ import annotations

from dataclasses import dataclass

# Functions whose result depends on the layout of the worksheet.
# The table calculation functions stage 4 builds, as window functions over
# the view's marks (DESIGN.md 7.4). The rest of TABLE_CALC_FUNCTIONS block.
TABLE_CALC_BUILT = frozenset({
    "FIRST", "INDEX", "LAST", "LOOKUP", "RANK", "RANK_DENSE", "RANK_MODIFIED",
    "RANK_PERCENTILE", "RANK_UNIQUE", "RUNNING_AVG", "RUNNING_COUNT", "RUNNING_MAX", "RUNNING_MIN", "RUNNING_SUM",
    "SIZE", "TOTAL", "WINDOW_AVG", "WINDOW_COUNT", "WINDOW_MAX", "WINDOW_MIN",
    "WINDOW_CORR", "WINDOW_COVAR", "WINDOW_COVARP", "WINDOW_MEDIAN", "WINDOW_PERCENTILE", "WINDOW_STDEV",
    "WINDOW_STDEVP", "WINDOW_SUM", "WINDOW_VAR", "WINDOW_VARP",
})
TABLE_CALC_FUNCTIONS = frozenset({
    "FIRST", "INDEX", "LAST", "LOOKUP", "PREVIOUS_VALUE", "RANK", "RANK_DENSE",
    "RANK_MODIFIED", "RANK_PERCENTILE", "RANK_UNIQUE", "RUNNING_AVG",
    "RUNNING_COUNT", "RUNNING_MAX", "RUNNING_MIN", "RUNNING_SUM", "SIZE",
    "TOTAL", "WINDOW_AVG", "WINDOW_CORR", "WINDOW_COUNT", "WINDOW_COVAR",
    "WINDOW_COVARP", "WINDOW_MAX", "WINDOW_MEDIAN", "WINDOW_MIN",
    "WINDOW_PERCENTILE", "WINDOW_STDEV", "WINDOW_STDEVP", "WINDOW_SUM",
    "WINDOW_VAR", "WINDOW_VARP", "MODEL_PERCENTILE", "MODEL_QUANTILE",
    "SCRIPT_BOOL", "SCRIPT_INT", "SCRIPT_REAL", "SCRIPT_STR",
})

# Functions whose result depends on who is viewing.
USER_FUNCTIONS = frozenset({
    "FULLNAME", "ISFULLNAME", "ISMEMBEROF", "ISUSERNAME", "USERDOMAIN",
    "USERNAME", "USERATTRIBUTE", "USERATTRIBUTEINCLUDES",
})

LOD_KEYWORDS = frozenset({"FIXED", "INCLUDE", "EXCLUDE"})
# The words of the language itself. Any other word is a function when a "("
# follows it, else a field: Tableau takes a field with a one-word name
# without its brackets, as in SUM(Sales).
KEYWORDS = LOD_KEYWORDS | {
    "IF", "THEN", "ELSEIF", "ELSE", "END", "CASE", "WHEN", "AND", "OR", "NOT",
    "IN", "TRUE", "FALSE", "NULL",
}


@dataclass(frozen=True)
class Token:
    kind: str   # field | string | number | date | ident | op | comment | other
    text: str   # for a field: the name without brackets


@dataclass(frozen=True)
class Scan:
    functions: tuple      # upper-case names, sorted, unique
    fields: tuple         # (qualifier or None, name) in order of first use, unique
    lod: tuple            # subset of LOD_KEYWORDS, sorted
    tokens: tuple


def _read_bracket(s: str, i: int) -> tuple[str, int]:
    """Read "[...]" starting at s[i] == "[". "]]" is a literal "]"."""
    j, buf = i + 1, []
    while j < len(s):
        if s[j] == "]":
            if j + 1 < len(s) and s[j + 1] == "]":
                buf.append("]")
                j += 2
                continue
            return "".join(buf), j + 1
        buf.append(s[j])
        j += 1
    return "".join(buf), j


def tokenize(s: str) -> list[Token]:
    out: list[Token] = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
        elif s.startswith("//", i):
            j = s.find("\n", i)
            j = n if j < 0 else j
            out.append(Token("comment", s[i:j]))
            i = j
        elif s.startswith("/*", i):
            j = s.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(Token("comment", s[i:j]))
            i = j
        elif c in "'\"":
            # A quote written twice inside a text value is one quote.
            j = i + 1
            while True:
                j = s.find(c, j)
                if j < 0:
                    j = n
                    break
                if s.startswith(c * 2, j):
                    j += 2
                    continue
                j += 1
                break
            out.append(Token("string", s[i:j]))
            i = j
        elif c == "[":
            name, i = _read_bracket(s, i)
            out.append(Token("field", name))
        elif c == "#":
            j = s.find("#", i + 1)
            j = n if j < 0 else j + 1
            out.append(Token("date", s[i:j]))
            i = j
        elif c.isdigit() or (c == "." and i + 1 < n and s[i + 1].isdigit()):
            j = i + 1
            while j < n and (s[j].isalnum() or s[j] == "."):
                j += 1
            out.append(Token("number", s[i:j]))
            i = j
        elif c.isalpha() or c == "_":
            j = i + 1
            while j < n and (s[j].isalnum() or s[j] == "_"):
                j += 1
            out.append(Token("ident", s[i:j]))
            i = j
        elif s[i:i + 2] in ("<=", ">=", "<>", "!=", "==", "&&", "||"):
            out.append(Token("op", s[i:i + 2]))
            i += 2
        elif c in "+-*/%^=<>(),{}:.!":
            out.append(Token("op", c))
            i += 1
        else:
            out.append(Token("other", c))
            i += 1
    return out


def scan(formula: str) -> Scan:
    tokens = [t for t in tokenize(formula or "") if t.kind != "comment"]
    functions, lod, fields = set(), set(), []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if t.kind == "ident":
            upper = t.text.upper()
            if nxt is not None and nxt.kind == "op" and nxt.text == "(":
                functions.add(upper)
            elif upper not in KEYWORDS and (None, t.text) not in fields:
                fields.append((None, t.text))
            if upper in LOD_KEYWORDS and i > 0 and tokens[i - 1].text == "{":
                lod.add(upper)
        elif t.kind == "op" and t.text == "{":
            # "{ SUM(x) }" with no keyword is FIXED over the whole table.
            if not (nxt is not None and nxt.kind == "ident"
                    and nxt.text.upper() in LOD_KEYWORDS):
                lod.add("FIXED")
        elif t.kind == "field":
            # "[a].[b]" is one qualified reference.
            if (i + 2 < len(tokens) and tokens[i + 1].kind == "op"
                    and tokens[i + 1].text == "." and tokens[i + 2].kind == "field"):
                ref = (t.text, tokens[i + 2].text)
                i += 2
            else:
                ref = (None, t.text)
            if ref not in fields:
                fields.append(ref)
        i += 1
    return Scan(functions=tuple(sorted(functions)), fields=tuple(fields),
                lod=tuple(sorted(lod)), tokens=tuple(tokens))
