"""Stage 4: build one BigQuery query for each worksheet (DESIGN.md section 7).

A worksheet stores what is on its shelves, not a query. This module writes
the query Tableau would run, keeping Tableau's order of operations (section
7.1), with named steps:

    base      the source, after data source, extract and context filters
    __fxN     one grouped step per FIXED expression, over base
    __setN    a Top N or condition set's members; __topN, a Top N filter's
    __lodN    one step per INCLUDE or EXCLUDE expression, after dimension
              filters, at the view's dimensions plus or minus its own
    __totalN  a total of level of detail values, at its grain
    result    base joined to the steps, after dimension filters, grouped by
              the worksheet's dimensions, after measure filters; table
              calculations are windows over its rows (DESIGN.md 7.4)

A FIXED value is its own grouped step, joined back on its dimensions, so
ordinary dimension filters never change it.

A filter with a card on a dashboard becomes a blank, {{name}}, that the page
fills; every other filter is written as a constant.

Nothing is guessed. A worksheet this version cannot write is reported with a
catalogue code, and no SQL is produced for it.
"""

from __future__ import annotations

import copy
import hashlib
import re
from decimal import Decimal

from . import clicks as clicks_mod
from . import geo as geo_mod
from . import looks
from . import maps as maps_mod
from . import params as params_mod
from . import rules
from . import windows
from .catalogue import SINGLE, TABLE_NAME, _relations, _table_path, connections, stored
from .errors import BugError, reason as _reason
from . import MEASURE_NAMES, MEASURE_VALUES, TOOL_VERSION
from .parse import bracket_parts, field_ref, member, unbracket

QUERIES_SCHEMA_VERSION = 1

# Tableau's short derivation names, as written in field names like "sum:sales:qk".
PREFIX_DERIVATIONS = {
    "none": "None", "sum": "Sum", "avg": "Avg", "min": "Min", "max": "Max",
    "cnt": "Count", "ctd": "CountD", "usr": "User",
    "yr": "Year", "qr": "Quarter", "mn": "Month", "dy": "Day",
    "tyr": "Year-Trunc", "tqr": "Quarter-Trunc", "tmn": "Month-Trunc",
    "twk": "Week-Trunc", "tdy": "Day-Trunc", "thr": "Hour-Trunc", "tmi": "Minute-Trunc", "tsc": "Second-Trunc",
    "attr": "Attribute", "my": "MY", "mdy": "MDY", "wd": "Weekday", "hr": "Hour",
    "io": "InOut", "wk": "Week", "med": "Median",
}
TOTALS = {"Sum": "SUM({0})", "Avg": "AVG({0})", "Min": "MIN({0})", "Max": "MAX({0})", "Count": "COUNT({0})",
          # Tableau's STDEV and VAR are of a sample; STDEVP and VARP of a population.
          "Stdev": "STDDEV_SAMP({0})", "StdevP": "STDDEV_POP({0})", "Var": "VAR_SAMP({0})",
          "VarP": "VAR_POP({0})", "Median": rules.MEDIAN}
DATE_PART_DERIVATIONS = {"Year": "YEAR", "Quarter": "QUARTER", "Month": "MONTH", "Day": "DAY"}
TRUNC_DERIVATIONS = {"Year-Trunc": "YEAR", "Quarter-Trunc": "QUARTER", "Month-Trunc": "MONTH",
                     "Week-Trunc": "WEEK", "Day-Trunc": "DAY",
                     "Hour-Trunc": "HOUR", "Minute-Trunc": "MINUTE", "Second-Trunc": "SECOND"}
JOIN_KINDS = {"inner": "INNER JOIN", "left": "LEFT JOIN", "right": "RIGHT JOIN", "full": "FULL JOIN"}
JOIN_OPERATORS = {"=": "=", "<>": "<>", "<": "<", "<=": "<=", ">": ">", ">=": ">="}
CHANNEL_ORDER = ("color", "size", "wedge-size", "shape", "text", "path", "lod", "tooltip")
# A table calculation's place for its partition or order, and a total over its
# partition: signed with the name of a calculation used by another.
_TC_PLACE = re.compile("\x00tc(part|order|then)(<[0-9a-f]+>)?")
_PART_TOTAL = re.compile(f"{rules.TC_TOTAL}(<[0-9a-f]+>)?(.*?){rules.TC_END}", re.S)
_FIXED_TOKEN = re.compile(r"`(__fixed_\d+)`")
_STEP_VALUE = re.compile(r"`(__fx\d+)`\.`__fx\d+_v`")
TOTAL_MARK = "\x00total{}\x00"       # a total of level of detail values, until built
# With Aggregate Measures off, these aggregations of one row are its value.
ROW_VALUE = frozenset({"Sum", "Avg", "Min", "Max", "Attribute"})
# Table calculations (DESIGN.md 7.4). Tableau's names for the directions it
# can move in: Columns is Table (down), Rows is Table (across), Field is
# along the fields it lists.
# Compute using: Table (across), Table (down), specific fields, Cell, Pane
# (down), Pane (across), as Tableau writes them.
TC_DIRECTIONS = ("Rows", "Columns", "Field", "CellInPane", "ColumnInPane", "RowInPane")
QUICK_RUNNING = {"Sum": "SUM", "Avg": "AVG", "Min": "MIN", "Max": "MAX"}
# The total over the partition of a mark's own total, by its aggregation.
QUICK_TOTAL = {"Sum": "SUM", "Count": "SUM", "Min": "MIN", "Max": "MAX"}
# The most places one map sheet's check reads; more is not a map to draw.
MAX_PLACES = 5000
# Tableau's filter cards that pick one value. Every other card picks several.
ONE_VALUE_MODES = ("dropdown", "radiolist", "slider")


def _total_type(derivation: str, kind: str) -> str:
    """The type of a total: AVG and the spreads are real, counts whole."""
    if derivation in ("Avg", "Stdev", "StdevP", "Var", "VarP", "Median"):
        return "real"
    return "integer" if derivation in ("Count", "CountD") else kind


def _uses_a_step(sql: str) -> bool:
    """True when the SQL reads a FIXED step or a Top N set's step."""
    return "`__fx" in sql or "`__set" in sql


class NotCompiled(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code} {detail}".strip())
        self.code = code
        self.detail = detail


# --------------------------------------------------------------------------
# Field names
# --------------------------------------------------------------------------

def split_instance(name: str) -> tuple[str | None, str]:
    """'sum:sales:qk' -> ('Sum', 'sales'). A plain column name has no derivation."""
    parts = (name or "").split(":")
    if len(parts) >= 3 and parts[0] in PREFIX_DERIVATIONS:
        return PREFIX_DERIVATIONS[parts[0]], ":".join(parts[1:-1])
    return None, name or ""


# How Tableau heads a total: a sum by its field's name alone. From its own
# exports (truth/): "Sales", "Avg. Per Customer", "Count of customers".
TITLES = {"Sum": "", "Avg": "Avg. ", "Min": "Min. ", "Max": "Max. ", "Count": "Count of ",
          "Stdev": "Std. dev. of ", "StdevP": "Std. dev. (pop.) of ", "Var": "Variance of ",
          "VarP": "Variance (pop.) of ", "Median": "Median ", "InOut": "In / Out of "}


def title_of(derivation: str | None, label: str) -> str:
    """A field's title in Tableau's words. The query's own column names keep
    the longer form: a total named as its column would be ambiguous in SQL."""
    if derivation not in TITLES:
        return label
    plain = f"{derivation} of "
    if label.startswith(plain):
        label = label[len(plain):]
    elif derivation != "InOut":
        return label                    # already a title: "Rank of Sales"
    return TITLES[derivation] + label


def alias_for(label: str, taken: set) -> str:
    """A readable column name for the result: letters, digits and _ only."""
    base = re.sub(r"[^0-9A-Za-z]+", "_", label or "").strip("_").lower()[:40] or "field"
    if base[0].isdigit():
        base = "f_" + base
    out, n = base, 2
    while out in taken:
        out, n = f"{base}_{n}", n + 1
    taken.add(out)
    return out


# --------------------------------------------------------------------------
# The source: tables, custom SQL and joins
# --------------------------------------------------------------------------

def _one_relation(rel: dict, conns: dict, several: bool) -> str:
    alias = rel.get("name") or ""
    if rel["type"] == "table":
        path = _table_path(rel, conns.get(rel.get("connection"), {}))
        if not path:
            raise NotCompiled("TEK-T104", "a table with no name")
        out = rules.quote_identifier(path)
    elif rel["type"] == "text":
        if rel.get("sql_error"):
            raise NotCompiled(*rel["sql_error"])
        sql = rel["sql"] if "sql" in rel else decode_custom_sql(rel.get("sql_raw") or "")
        out = f"(\n{sql}\n)"
    elif rel["type"] == "union":
        # By name, as Tableau puts them together; a column a table lacks is
        # Null. Each row keeps the name of its table.
        # A column whose types do not go together is left out: the union
        # would fail on it, and no sheet can use it (TEK-T007).
        def star(x):
            out = ", ".join(rules.quote_identifier(c) for c in x.get("left_out") or [])
            return f"* EXCEPT ({out})" if out else "*"
        parts = [f"SELECT {star(x)}, {rules.quote_string(_union_name(x))} AS `{TABLE_NAME}`\n"
                 f"FROM {_one_relation(x, conns, False)}" for x in rel["relations"]]
        out = "(\n" + "\nFULL OUTER UNION ALL BY NAME\n".join(parts) + "\n)"
    else:
        raise NotCompiled("TEK-T104", f"relation {rel['type']}")
    if several or rel["type"] != "table":
        out += f" AS {rules.quote_identifier(alias)}"
    return out


def _union_name(rel: dict) -> str:
    parts = [p for part in rel.get("table_parts", []) for p in part.split(".")]
    return parts[-1] if parts else rel.get("name") or ""


def _pivot_sql(rel: dict, conns: dict) -> str:
    """A pivot (columns to rows) over one table or custom SQL query. Each
    row becomes one row per turned column: the other columns as they were,
    the turned column's name in the names column and its value in the
    values column. A Null value keeps its row (INCLUDE NULLS), as Tableau
    keeps it (DESIGN.md 19, v0.15)."""
    inner = rel.get("relations") or []
    if len(inner) != 1 or inner[0]["type"] not in SINGLE or not rel.get("pivoted"):
        raise NotCompiled("TEK-T104", "a pivot of joined tables")
    name = inner[0].get("name") or ""
    if any(c["table"] != name for c in rel["pivoted"]):
        raise NotCompiled("TEK-T104", "a pivot of columns from another table")
    labels = [c["label"] for c in rel["pivoted"]]
    if len(set(labels)) != len(labels) or len({c["column"] for c in rel["pivoted"]}) != len(labels):
        raise NotCompiled("TEK-T104", "a pivot that turns one column twice")
    turned = ", ".join(f"{rules.quote_identifier(c['column'])} AS {rules.quote_string(c['label'])}"
                       for c in rel["pivoted"])
    src = _one_relation(inner[0], conns, False)
    return (f"(\nSELECT * FROM {src}\nUNPIVOT INCLUDE NULLS ({rules.quote_identifier(rel['values_column'])} "
            f"FOR {rules.quote_identifier(rel['names_column'])} IN ({turned}))\n)")


# Custom SQL as Tableau stores it: "<<" and ">>" are literal angle brackets,
# and <[Parameters].[name]> is where Tableau puts a parameter's value. Read
# left to right, so "<<<[Parameters].[p]>" is a "<" and then the parameter.
_CUSTOM_SQL_PART = re.compile(r"<<|>>|<\[Parameters\]\.\[([^\]]+)\]>")


def custom_sql_parameters(raw: str) -> list:
    """The names of the parameters a custom SQL query uses, in order."""
    return list(dict.fromkeys(m.group(1) for m in _CUSTOM_SQL_PART.finditer(raw or "") if m.group(1)))


def decode_custom_sql(raw: str, parameters: dict | None = None) -> str:
    """Custom SQL as Tableau stores it -> SQL. Tableau doubles angle
    brackets. Each parameter becomes its filter blank, written as a value of
    its type (rules.parameter_sql), where Tableau writes the value itself.
    `parameters`: name -> rules.Parameter; without it, a query with a
    parameter is not compiled."""
    def one(m):
        if m.group(0) == "<<":
            return "<"
        if m.group(0) == ">>":
            return ">"
        if parameters is None:
            raise NotCompiled("TEK-T104", "custom SQL with parameters")
        par = parameters.get(m.group(1))
        if par is None:
            raise NotCompiled("TEK-T104", f"custom SQL with a parameter of an unknown type: {m.group(1)}")
        return rules.parameter_sql(par)

    sql = _CUSTOM_SQL_PART.sub(one, raw).strip()
    while sql.endswith(";"):
        sql = sql[:-1].rstrip()
    if not sql:
        raise NotCompiled("TEK-T104", "empty custom SQL")
    return sql


def _join_condition(expr: dict, names: set) -> str:
    op = expr.get("op") or ""
    args = expr.get("args") or []
    if not args:
        # A constant: a join on 1 = 1 (every row with every row), or a
        # column against a fixed value.
        if re.fullmatch(r"-?\d+(\.\d+)?", op):
            return op
        if len(op) >= 2 and op[0] == op[-1] == '"' and '"' not in op[1:-1]:
            return rules.quote_string(op[1:-1])
        parts = bracket_parts(op)
        if len(parts) != 2 or parts[0] not in names:
            raise NotCompiled("TEK-T104", "a join on something other than two columns")
        return f"{rules.quote_identifier(parts[0])}.{rules.quote_identifier(parts[1])}"
    if op in ("AND", "and") and len(args) >= 2:
        return " AND ".join(f"({_join_condition(a, names)})" for a in args)
    if op in JOIN_OPERATORS and len(args) == 2:
        return f"{_join_condition(args[0], names)} {JOIN_OPERATORS[op]} {_join_condition(args[1], names)}"
    raise NotCompiled("TEK-T104", f"a join condition with {op or 'no operator'}")


def source_sql(ds: dict) -> str:
    """The FROM clause of a data source."""
    rel = ds["connection"]["relation"]
    if not rel:
        raise NotCompiled("TEK-T104", "no tables")
    conns = connections(ds)
    if rel["type"] in SINGLE:
        return _one_relation(rel, conns, False)
    if rel["type"] == "pivot":
        return _pivot_sql(rel, conns)
    if rel["type"] != "join":
        raise NotCompiled("TEK-T104", f"relation {rel['type']}")
    names = {r.get("name") for r in _relations(rel)}
    if None in names or "" in names or len(names) != len(_relations(rel)):
        raise NotCompiled("TEK-T104", "tables without distinct names")

    def walk(r: dict) -> str:
        if r["type"] in SINGLE:
            return _one_relation(r, conns, True)
        if r["type"] != "join":
            raise NotCompiled("TEK-T104", f"relation {r['type']}")
        kind = JOIN_KINDS.get((r.get("join") or "").lower())
        if kind is None or len(r.get("relations", [])) != 2 or len(r.get("clauses", [])) != 1:
            raise NotCompiled("TEK-T104", f"join {r.get('join')}")
        clause = r["clauses"][0]
        if clause.get("type") != "join" or len(clause.get("expressions", [])) != 1:
            raise NotCompiled("TEK-T104", "join clause")
        left, right = (walk(x) for x in r["relations"])
        on = _join_condition(clause["expressions"][0], names)
        if r["relations"][1]["type"] == "join":
            right = f"({right})"
        return f"{left}\n{kind} {right}\n  ON {on}"

    return walk(rel)


# --------------------------------------------------------------------------
# One worksheet
# --------------------------------------------------------------------------

# --------------------------------------------------------------------------
# Relationships (DESIGN.md 7.5)
# --------------------------------------------------------------------------

_TABLE_OF = re.compile(r"`((?:[^`\\]|\\.)+)`\.`")


def _is_related(ds: dict) -> bool:
    rel = ds["connection"]["relation"]
    return bool(rel) and rel.get("type") == "collection"


_COLUMN_OF = re.compile(r"`((?:[^`\\]|\\.)+)`\.`((?:[^`\\]|\\.)+)`")


def _lift_totals(sql: str, hidden: list, taken: set, row_table: str | None = None) -> str:
    """A table calculation's SQL with each total over rows (SUM(x),
    COUNT(*), ...) taken out as a hidden column of its own, and put back as
    that column's name: the window then runs over a query of those
    columns."""
    def lift(call):
        tables = tables_of(call) or ({row_table} if row_table and call == "COUNT(*)" else set())
        if len(tables) != 1:
            raise NotCompiled("TEK-F012", "a table calculation of a total not of one table, "
                              "on tables related by relationships")
        name = alias_for("total", taken)
        hidden.append({"alias": name, "field": name, "column": name, "role": "measure",
                       "type": "real", "label": name, "sql": call, "row_table": next(iter(tables))})
        return f"`{name}`"
    return windows.replace_totals(sql, lift)


def _group_by(keys) -> str:
    """GROUP BY the first columns of a SELECT, one per key (none: nothing)."""
    return ("\nGROUP BY " + ", ".join(str(i) for i in range(1, len(keys) + 1))) if keys else ""


def _join_step(name: str, keys) -> str:
    """Joins a step on its keys, a Null matching a Null; with no key, its one row."""
    on = " AND ".join(f"{k} IS NOT DISTINCT FROM `{name}`.`{name}_d{i}`" for i, k in enumerate(keys, 1))
    return f"\nLEFT JOIN `{name}`\n  ON {on}" if on else f"\nCROSS JOIN `{name}`"


def _select(columns: list) -> str:
    return ",\n  ".join(f"{sql} AS `{name}`" for name, sql in columns)


def _around(sql: str, outer: list) -> str:
    """A query with others around it, each reading the one before."""
    for columns in outer:
        sql = f"SELECT\n  {_select(columns)}\nFROM (\n{sql}\n)"
    return sql


def tables_of(sql: str) -> set:
    """The tables an expression's columns come from, in a data source whose
    columns are written `table`.`column`."""
    return set(_TABLE_OF.findall(sql or ""))


def _relationship_edges(ds: dict) -> dict:
    """(table, table) -> the condition relating them, both ways round."""
    objects = {o["id"]: o["relation"] for o in ds["object_graph"]["objects"]}
    meta = {m["local_name"]: m for m in ds["metadata"] if m.get("local_name")}

    def side(e: dict) -> tuple[str, str]:
        if e.get("args"):
            raise NotCompiled("TEK-F012", "a relationship on an expression")
        m = meta.get(unbracket(e.get("op")) or "")
        if not m or not m.get("parent_name") or not m.get("remote_name"):
            raise NotCompiled("TEK-F012", "a relationship on a field not found")
        return m["parent_name"], f"{rules.quote_identifier(m['parent_name'])}.{rules.quote_identifier(m['remote_name'])}"

    def condition(e: dict, a: str, b: str) -> str:
        op = e.get("op") or ""
        if op.upper() == "AND" and len(e.get("args") or []) >= 2:
            return " AND ".join(f"({condition(x, a, b)})" for x in e["args"])
        if op not in ("=", "==") or len(e.get("args") or []) != 2:
            raise NotCompiled("TEK-F012", f"a relationship with {op or 'no operator'}")
        (ta, x), (tb, y) = (side(x) for x in e["args"])
        if {ta, tb} != {a, b}:
            raise NotCompiled("TEK-F012", "a relationship whose fields are not of its two tables")
        return f"{x} = {y}"

    out = {}
    for r in ds["object_graph"]["relationships"]:
        a, b = objects.get(r["first"]), objects.get(r["second"])
        if not a or not b or a == b:
            raise NotCompiled("TEK-F012", "a relationship between tables not found")
        if (a, b) in out:
            raise NotCompiled("TEK-F012", "two relationships between the same two tables")
        out[(a, b)] = out[(b, a)] = condition(r["expression"], a, b)
    return out



_COLUMN_REF = re.compile(r"(`[^`]+`[.])?`[^`]+`")


def _atom(sql: str) -> str:
    """An expression made safe to put before IN, >= or IS NULL: in
    parentheses when an operator stands outside any bracket or quote. BigQuery
    reads `a = b IN (TRUE)` as an error, not as (a = b) IN (TRUE)."""
    depth, quote = 0, None
    for i, ch in enumerate(sql):
        if quote:
            if ch == "\\":
                continue
            if ch == quote and sql[i - 1] != "\\":
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch.isspace() and depth == 0:
            return f"({sql})"
    return sql


def _as_dates(field: str, members: list) -> list:
    """A discrete Month / Year or exact date's values as Tableau saves them,
    numbers (202107 is July 2021, 20210715 the 15th), as dates."""
    kind = field.split(":", 1)[0]
    if kind not in ("my", "md", "mdy"):
        return members
    out = []
    for m in members:
        v = str(m.get("value"))
        if m["type"] == "number" and kind == "my" and re.fullmatch(r"\d{6}", v):
            m = dict(m, type="date", value=f"{v[:4]}-{v[4:]}-01")
        elif m["type"] == "number" and kind != "my" and re.fullmatch(r"\d{8}", v):
            m = dict(m, type="date", value=f"{v[:4]}-{v[4:6]}-{v[6:]}")
        out.append(m)
    return out


def _of_its_own_grain(sql: str) -> bool:
    """Whether a total reads an INCLUDE or EXCLUDE, or level of detail values:
    each is worked out for the view's own marks."""
    return "`__lod" in sql or "\x00total" in sql


def _setting(tc: dict, signed: str | None) -> dict:
    """The setting for a part of a table calculation: its own, or that of
    the calculation it uses."""
    inside = tc.get("inside") or {}
    return inside.get(bytes.fromhex(signed[1:-1]).decode(), tc) if signed else tc


def _grouped(sql: str) -> str:
    """A grouped expression as a window's PARTITION BY or ORDER BY may name
    it. BigQuery takes a column there, but not an expression of one, even
    one the query groups by ("references column Order_Date which is neither
    grouped nor aggregated", for EXTRACT(YEAR FROM Order_Date)); ANY_VALUE
    of it is the group's own value."""
    return sql if _COLUMN_REF.fullmatch(sql) else f"ANY_VALUE({sql})"

def _not_related(why: str):
    raise NotCompiled("TEK-F012", why + ", on tables related by relationships")


def _columns_of(sql: str, table: str) -> set:
    return {x for t, x in _COLUMN_OF.findall(sql) if t == table}


def _where(conds: list) -> str:
    return ("\nWHERE " + "\n  AND ".join(f"({c})" for c in conds)) if conds else ""


class _Related:
    """The tables of a data source on Tableau's relationships, and the way
    from one to another."""

    def __init__(self, ds: dict):
        self.rels = {r.get("name"): r for r in _relations(ds["connection"]["relation"])}
        if None in self.rels or any(r["type"] not in SINGLE for r in self.rels.values()):
            _not_related("a table made of a join or a pivot")
        self.conns = connections(ds)
        self.edges = _relationship_edges(ds)

    def table_of(self, sql: str, given: str | None = None, constant_ok: bool = False) -> str | None:
        found = {given} if given else tables_of(sql)
        if not found:
            # A constant (a label, a parameter, SUM(0)): no table's
            # rows decide it. A row count needs its table.
            if constant_ok and "COUNT(" not in sql.upper():
                return None
            _not_related("a field made of no table's columns")
        if len(found) != 1 or next(iter(found)) not in self.rels:
            _not_related("a field made of columns of several tables")
        return next(iter(found))

    def from_table(self, name: str) -> str:
        return _one_relation(self.rels[name], self.conns, True)

    def edge(self, a: str, b: str) -> str:
        on = self.edges.get((a, b))
        if on is None:
            _not_related("fields of two tables that are not related directly")
        return on

    def path(self, a: str, b: str) -> list:
        """The tables from a to b along the relationships, a left out:
        Tableau relates two tables through the ones between them."""
        prev, todo = {a: None}, [a]
        while todo:
            x = todo.pop(0)
            for (p, q) in sorted(self.edges):
                if p == x and q not in prev:
                    prev[q] = x
                    todo.append(q)
        if b not in prev:
            _not_related("fields of two tables that are not related")
        out = []
        while b != a:
            out.append(b)
            b = prev[b]
        return out[::-1]

    def tree(self, home: str, targets: list) -> list:
        """(table, the table it hangs from) for every table between home
        and the targets, each once, nearest first."""
        out = {}
        for t in targets:
            parent = home
            for x in self.path(home, t):
                out.setdefault(x, parent)
                parent = x
        return list(out.items())

    def joined(self, home: str, others: list, dim_cols: dict) -> str:
        """The home table, with the columns of each related table that
        the view uses (dim_cols), one row per distinct value; a table
        further away through the ones between."""
        out = self.from_table(home)
        hops = self.tree(home, others)
        for t, parent in hops:
            on = self.edge(parent, t)
            need = _columns_of(on, t) | dim_cols.get(t, set())
            for u, up in hops:
                if up == t:
                    need |= _columns_of(self.edge(t, u), t)       # the key to the next table
            picks = ", ".join(rules.quote_identifier(x) for x in sorted(need))
            out += (f"\nLEFT JOIN (\nSELECT DISTINCT {picks}\nFROM {self.from_table(t)}\n) AS "
                    f"{rules.quote_identifier(t)}\n  ON {on}")
        return out

    def related_rows(self, home: str, t: str) -> str:
        """FROM and WHERE of the rows of t (and the tables between)
        related to a row of home."""
        hops = self.tree(home, [t])
        src = " JOIN ".join(self.from_table(x) if i == 0 else f"{self.from_table(x)} ON {self.edge(up, x)}"
                            for i, (x, up) in enumerate(hops))
        return f"{src}\nWHERE {self.edge(hops[0][1], hops[0][0])}"



class Worksheet:
    def __init__(self, ws: dict, ds: dict, fields: dict, controls: dict, blanks: dict | None = None,
                 shared: dict | None = None):
        # controls: (datasource, field) -> the mode of this sheet's own card;
        # shared: the same for cards of filters several sheets share
        self.ws, self.ds, self.fields, self.controls = ws, ds, fields, controls
        self.shared = shared or {}
        self.blanks = blanks or {}          # parameter name -> filter blank
        self.top_steps: list = []
        self.instances = {(i["datasource"], i["name"]): i for i in ws["instances"]}
        self.fixed: dict = {}         # (dims, expression) -> step name
        self.fixed_steps: list = []
        self.set_steps: list = []
        self.part_steps: dict = {}    # (dimensions, total) -> the name of a TOTAL() step
        self.lod_steps: list = []     # INCLUDE and EXCLUDE, at this view's dimensions
        self.totals: list = []        # totals of level of detail values, built at the end
        # Aggregate Measures off: one mark per row, each measure its row's value.
        self.rows_only = ws.get("aggregated") is False
        self._top_keys: dict = {}     # a Top N condition on relationships -> its field
        self.no_totals = None         # why the sheet's totals are left out
        self._late: list = []         # filters on table calculations, over the marks
        self.parameters: set = set()

    # -- fields ---------------------------------------------------------------

    def _entry(self, column: str) -> dict:
        e = self.fields.get((self.ds["name"], column))
        if e is None or e["status"] != "translated":
            raise NotCompiled("TEK-T102", column)
        return e

    def _row_sql(self, e: dict) -> str:
        """A catalogue entry's SQL, with its FIXED steps named for this query.
        A total of level of detail values becomes a marker, filled in once
        the view's dimensions are known (_finish_totals)."""
        self.parameters |= set(e["parameters"])
        return self._swap(e["sql"], {f["id"]: f for f in e["fixed"]}, None, set())

    def _add_total(self, template: str, arg: str, local: dict) -> str:
        key = ("total", template, arg, tuple(sorted(local)))
        n = self.fixed.get(key)
        if n is None:
            n = len(self.totals)
            self.fixed[key] = n
            self.totals.append({"template": template, "arg": arg, "local": local})
        return TOTAL_MARK.format(n)

    def _swap(self, text: str, local: dict, view: list | None, grain: set) -> str:
        """Name the steps in an entry's SQL. view is None outside a total
        of level of detail values; inside one, it is the view's dimensions,
        and grain gathers the dimensions of its FIXED and INCLUDE steps."""
        def swap(m):
            f = local.get(m.group(1))
            if f is None:
                raise BugError("TEK-B002", "a FIXED step missing from the catalogue")
            lod = f.get("lod")
            if lod == "total":
                if view is not None:
                    raise BugError("TEK-B002", "a total inside a total")
                return self._add_total(f["template"], f["arg"], local)
            if lod in ("include", "exclude"):
                if view is None:
                    raise NotCompiled("TEK-T102", f"{lod.upper()} outside a total")
                if lod == "include":
                    grain.update(f["dimensions"])
                return self._lod_step(f, view)
            if f.get("kind") in ("top", "condition"):
                # A Top N set: in when its value is one of the top N. A
                # condition set: in when the condition holds for its value.
                key = ("set", tuple(sorted((k, str(v)) for k, v in f.items() if k != "id")))
                step = self.fixed.get(key)
                if step is None:
                    step = f"__set{len(self.set_steps) + 1}"
                    self.fixed[key] = step
                    self.set_steps.append(dict(f, name=step))
                return f"COALESCE(`{step}`.`{step}_in`, FALSE)"
            grain.update(f["dimensions"])
            body = self._fixed_body(f, local)
            key = (tuple(f["dimensions"]), str(body))
            step = self.fixed.get(key)
            if step is None:
                step = f"__fx{len(self.fixed_steps) + 1}"
                self.fixed[key] = step
                self.fixed_steps.append({"name": step, "dimensions": list(f["dimensions"])} | body)
            return f"`{step}`.`{step}_v`"

        return _FIXED_TOKEN.sub(swap, text)

    def _fixed_body(self, f: dict, local: dict) -> dict:
        """What a FIXED step works out: {"expression"}, with the names of
        the steps it reads ("needs"). A total of another FIXED alone is of
        that one's values, one for each of its groups ("each": the value,
        "grain": the groups), not one for each row."""
        inside = [local[x] for x in _FIXED_TOKEN.findall(f["expression"]) if x in local]
        if any(x.get("kind") or x.get("lod") not in (None, "total") for x in inside):
            raise NotCompiled("TEK-T102", "a set inside a level of detail expression")
        out, grain, value = {"expression": f["expression"]}, set(), None
        if any(x.get("lod") == "total" for x in inside):
            if len(inside) != 1 or _FIXED_TOKEN.fullmatch(f["expression"]) is None:
                raise NotCompiled("TEK-T102", "a FIXED expression of a total of level of detail values, with other things")
            value = self._swap(inside[0]["arg"], local, None, grain)
            out = {"expression": inside[0]["template"], "each": value, "grain": sorted(grain)}
        elif inside:
            out["expression"] = value = self._swap(f["expression"], local, None, grain)
        return out | {"needs": sorted(set(_STEP_VALUE.findall(value)))} if value else out

    def _lod_step(self, f: dict, view: list) -> str:
        """An INCLUDE or EXCLUDE step: its total over the rows the filters
        keep, grouped by the view's dimensions plus (INCLUDE) or minus
        (EXCLUDE) its own."""
        if f["lod"] == "include":
            dims = list(dict.fromkeys(view + f["dimensions"]))
        else:
            for d in f["dimensions"]:
                if d not in view and any(d in v for v in view):
                    # The view shows the field in another form (a month of a
                    # date, say): which one Tableau leaves out is not tested.
                    raise NotCompiled("TEK-T102", "EXCLUDE of a field the view shows in another form")
            dims = [v for v in view if v not in f["dimensions"]]
        key = (f["lod"], tuple(dims), f["expression"])
        step = self.fixed.get(key)
        if step is None:
            step = f"__lod{len(self.lod_steps) + 1}"
            self.fixed[key] = step
            self.lod_steps.append({"name": step, "dimensions": dims, "expression": f["expression"]})
        return f"`{step}`.`{step}_v`"

    def _finish_totals(self, view: list) -> list:
        """Each total of level of detail values, at its grain: the view's
        dimensions with those of its FIXED and INCLUDE expressions. Tableau
        works the total out over one value per grain row (AVG over customers,
        not orders), and ignores it when the grain is the view's own
        (DESIGN.md 19, v0.15)."""
        out = []
        for n, t in enumerate(self.totals):
            dims: set = set()
            arg = self._swap(t["arg"], t["local"], view, dims)
            grain = list(dict.fromkeys(view + sorted(d for d in dims if d not in view)))
            if len(grain) == len(view):
                if not t["template"].startswith(("SUM(", "AVG(", "MIN(", "MAX(", "CASE WHEN MIN(")):
                    raise NotCompiled("TEK-T102",
                                      "a count or spread of a level of detail value as coarse as the view")
                total = "ANY_VALUE({})"
            else:
                total = t["template"]
            out.append({"name": f"__total{n + 1}", "mark": TOTAL_MARK.format(n), "arg": arg,
                        "grain": grain, "total": total})
        return out

    def resolve(self, ref: dict) -> dict:
        """A field on a shelf, card or filter -> its SQL, role and type. A
        table calculation's SQL holds markers for its window, filled in by
        build() once the view's dimensions are known."""
        r = self._resolve(ref)
        inst = self.instances.get((ref["datasource"], ref["name"])) or {}
        calcs = inst.get("table_calcs") or []
        quick, nested = [t for t in calcs if t.get("type")], {}
        if quick:
            if len(calcs) != len(quick) or len(quick) > 2:
                raise NotCompiled("TEK-F020", "a quick table calculation with more settings")
            first = r
            r = self._quick(r, quick[0], inst["derivation"], inst.get("column"))
            if len(quick) == 2:
                # A secondary calculation, on the first one's numbers.
                nested["first"] = quick[0]
                r = dict(r, sql=rules.tagged(r["sql"], "first"))
                if quick[1]["type"] == "PctTotal":
                    if quick[0]["type"] != "CumTotal":
                        raise NotCompiled("TEK-F020", "percent of total of a table calculation")
                    # Of the measure's total, so a running total ends at 100%.
                    whole = self._partition_total(first["sql"], inst["derivation"], inst.get("column"))
                    r = dict(r, sql=f"SAFE_DIVIDE({r['sql']}, {whole})", type="real",
                             label=f"% of Total {r['label']}")
                else:
                    r = self._quick(r, quick[1], None)
        if not rules.is_calc(r["sql"]):
            return r
        if not calcs:
            column = inst.get("column") or split_instance(ref["name"])[1]
            calcs = self._own_calcs(column)
        # With no setting saved, Tableau computes along Table (across).
        plain = {"ordering": "Rows", "ordering_field": None, "order": []}
        main = quick[-1] if quick else next((t for t in calcs if not t.get("nested")), plain)
        if (len(calcs) > 1 or any(t.get("nested") for t in calcs)) and not quick:
            # A calculation that uses others: each has a setting of its own.
            for t in calcs:
                if t.get("nested"):
                    name = (field_ref(t["nested"]) or {}).get("name") or unbracket(t["nested"])
                    nested[split_instance(name)[1] if name not in self._names() else name] = t
            for name in self._names():
                if name not in nested and f"<{name.encode().hex()}>" in r["sql"]:
                    nested[name] = next(iter(self._own_calcs(name)), plain)
        for t in (main, *nested.values()):
            other = set(t.get("other") or ())
            if t.get("type") == "WindowTotal":
                other -= {"from", "to", "window-options"}
            if t.get("type") in ("Difference", "PctDiff", "PctValue"):
                other -= {"level-address"}
            if other:
                raise NotCompiled("TEK-F020", "a table calculation with a window or a level of its own")
            if t.get("ordering") not in TC_DIRECTIONS:
                raise NotCompiled("TEK-F020", f"a table calculation computed using {t.get('ordering')}")
        return dict(r, table_calc=dict(main, inside=nested))

    def _names(self) -> set:
        return {c["name"] for c in self.ds["columns"]}

    def _own_calcs(self, column: str) -> list:
        """The table calculation settings a calculated field has of its own."""
        return next((c for c in self.ds["columns"] if c["name"] == column), {}).get("table_calcs") or []

    def _partition_total(self, x: str, derivation: str | None, column: str | None) -> str:
        """TOTAL() of a mark's total, over a table calculation's partition."""
        if fn := QUICK_TOTAL.get(derivation):
            return f"{fn}({x}) OVER ({rules.TC_PART})"
        total = self._entry(column).get("total_sql") if derivation == "User" and column else None
        if derivation in ("CountD", "Avg", "Median"):
            total = rules.TC_TOTAL + x + rules.TC_END
        if not total:
            raise NotCompiled("TEK-F020", f"percent of total of {derivation or 'a calculation'}")
        return total

    def _quick(self, r: dict, tc: dict, derivation: str | None, column: str | None = None) -> dict:
        """A quick table calculation on a mark's total."""
        if r["role"] != "measure":
            raise NotCompiled("TEK-F020", "a quick table calculation on a dimension")
        x, label = r["sql"], title_of(derivation, r["label"])     # "% of Total Sales"
        if derivation and rules.is_calc(x):
            raise NotCompiled("TEK-F020", "a quick table calculation on a table calculation")
        part, order = rules.TC_PART, rules.TC_ORDER
        kind = tc["type"]
        if kind == "PctTotal":
            # Divided by TOTAL of it: the calculation over the partition
            # (SUM(a)/SUM(b) is SUM of a's totals over SUM of b's, and a
            # distinct count counts again), not a sum of the marks.
            return dict(r, sql=f"SAFE_DIVIDE({x}, {self._partition_total(x, derivation, column)})",
                        type="real", label=f"% of Total {label}")
        if kind == "CumTotal":
            fn = QUICK_RUNNING.get(tc.get("aggregation") or "Sum")
            if fn is None:
                raise NotCompiled("TEK-F020", f"a running {tc.get('aggregation')}")
            if fn in ("SUM", "AVG") and r["type"] not in rules.NUMERIC:
                raise NotCompiled("TEK-F020", f"a running total of a {r['type']}")
            out = "real" if fn == "AVG" and r["type"] != "decimal" else r["type"]
            word = {"SUM": "Sum", "AVG": "Average", "MIN": "Minimum", "MAX": "Maximum"}[fn]
            return dict(r, sql=f"{fn}({x}) OVER ({part} {order} ROWS BETWEEN UNBOUNDED PRECEDING "
                               "AND CURRENT ROW)", type=out, label=f"Running {word} of {label}")
        if kind == "Rank":
            opts = set((tc.get("rank") or "Competition,Descending").split(","))
            way = "ASC" if "Ascending" in opts else "DESC"
            if "Competition" in opts:
                over = f"RANK() OVER ({part} ORDER BY {x} {way} NULLS LAST)"
            elif "Dense" in opts:
                over = f"DENSE_RANK() OVER ({part} ORDER BY {x} {way} NULLS LAST)"
            elif "Unique" in opts:
                over = f"ROW_NUMBER() OVER ({part} ORDER BY {x} {way} NULLS LAST{rules.TC_THEN})"
            elif "Modified" in opts and r["type"] in rules.NUMERIC:
                over = (f"COUNT({x}) OVER ({part} ORDER BY {x} {way} "
                        "RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)")
            else:
                raise NotCompiled("TEK-F020", f"a rank of kind {tc.get('rank')}")
            return dict(r, sql=f"IF({x} IS NULL, NULL, {over})", type="integer", label=f"Rank of {label}")
        if kind in ("Difference", "PctDiff", "PctValue"):
            if r["type"] not in rules.NUMERIC:
                raise NotCompiled("TEK-F020", f"a difference of a {r['type']}")
            other = self._other_mark(x, tc)
            if kind == "Difference":
                return dict(r, sql=f"{x} - {other}", label=f"Difference in {label}")
            if kind == "PctValue":
                # "Percent of": the mark's value over the other mark's.
                return dict(r, sql=f"SAFE_DIVIDE({x}, {other})", type="real", label=f"% of {label}")
            return dict(r, sql=f"SAFE_DIVIDE({x} - {other}, ABS({other}))", type="real",
                        label=f"% Difference in {label}")
        if kind == "WindowTotal":
            # A moving calculation: the marks from `from` to `to` around this one.
            fn = QUICK_RUNNING.get(tc.get("aggregation") or "Sum")
            if fn is None or (tc.get("window") or "") != "IncludeCurrent":
                raise NotCompiled("TEK-F020", f"a moving calculation ({tc.get('aggregation') or 'no total'}) "
                                              f"with options {tc.get('window') or 'none'}")
            try:
                lo, hi = int(tc.get("from") or 0), int(tc.get("to") or 0)
            except ValueError:
                raise NotCompiled("TEK-F020", "a moving calculation with no window") from None
            if lo > 0 or hi < 0:
                raise NotCompiled("TEK-F020", "a moving calculation that leaves out the mark itself")
            if fn in ("SUM", "AVG") and r["type"] not in rules.NUMERIC:
                raise NotCompiled("TEK-F020", f"a moving total of a {r['type']}")
            frame = (f"ROWS BETWEEN {-lo} PRECEDING AND {hi} FOLLOWING")
            out = "real" if fn == "AVG" and r["type"] != "decimal" else r["type"]
            word = {"SUM": "Sum", "AVG": "Average", "MIN": "Minimum", "MAX": "Maximum"}[fn]
            return dict(r, sql=f"{fn}({x}) OVER ({part} {order} {frame})", type=out,
                        label=f"Moving {word} of {label}")
        if kind == "PctRank":
            # Percentile: RANK_PERCENTILE, ascending unless the options say.
            if r["type"] not in rules.NUMERIC:
                raise NotCompiled("TEK-F020", f"a percentile of a {r['type']}")
            way = "DESC" if "Descending" in (tc.get("rank") or "") else "ASC"
            upto = (f"COUNT({x}) OVER ({part} ORDER BY {x} {way} "
                    "RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)")
            return dict(r, sql=f"IF({x} IS NULL, NULL, SAFE_DIVIDE({upto} - 1, COUNT({x}) OVER ({part}) - 1))",
                        type="real", label=f"Percentile of {label}")
        raise NotCompiled("TEK-F020", f"a quick table calculation of kind {kind}")

    def _one_table(self, columns: list, conds: list) -> str | None:
        """On relationships: the FROM of the one table every column,
        filter and step of the sheet reads, when there is one; else None."""
        texts = [c["sql"] for c in columns] + list(conds) + [
            str(v) for st in self.fixed_steps + self.top_steps + self.set_steps + self.lod_steps
            for v in st.values()] + [str(t) for t in self.totals]
        found = set().union(*(tables_of(x) for x in texts)) | {c["row_table"] for c in columns if c.get("row_table")}
        rels = {r.get("name"): r for r in _relations(self.ds["connection"]["relation"])}
        if len(found) != 1 or next(iter(found)) not in rels or \
                rels[next(iter(found))]["type"] not in SINGLE:
            return None
        for c in columns:
            c.pop("row_table", None)
        return _one_relation(rels[next(iter(found))], connections(self.ds), True)

    def _late_filter(self, f: dict, origin: str, columns: list) -> str | None:
        """A worksheet filter on a table calculation, as a condition on a
        hidden column of the marks (Tableau filters table calculations
        last: the marks it hides, the others' numbers unchanged). None for
        any other filter."""
        if origin not in ("worksheet", "shared") or f["kind"] not in ("include", "exclude", "range") \
                or not f.get("field"):
            return None
        try:
            r = self.resolve(f["field"])
        except NotCompiled:
            return None
        if not rules.is_calc(r["sql"]):
            return None
        if f.get("context"):
            raise NotCompiled("TEK-F020", "a context filter on a table calculation")
        name = f"__tcf{len(self._late) + 1}"
        columns.append({"alias": name, "field": f["field"]["name"], "column": f["field"]["name"],
                        "role": "measure", "type": r["type"], "sql": r["sql"], "label": name,
                        "table_calc": r.get("table_calc"), "hidden": True})
        cond, _ = self.filter_sql(f)
        if cond is None:
            columns.pop()
            return None
        x = _atom(r["sql"])
        if x not in cond:
            raise NotCompiled("TEK-F020", "a filter on a table calculation of an unknown form")
        return cond.replace(x, f"`{name}`")

    def _other_mark(self, x: str, tc: dict) -> str:
        """The value a difference or percent compares a mark with: the one
        so many marks before or after ("Relative", -1 for the previous), or
        the mark whose field has a given value ("Fixed")."""
        diff = tc.get("diff") or "Relative"
        if diff == "Relative" and len(tc["address"]) == 1 and re.fullmatch(r"-?[1-9]\d*", tc["address"][0]):
            n = int(tc["address"][0])
            return f"{'LAG' if n < 0 else 'LEAD'}({x}, {abs(n)}) OVER ({rules.TC_PART} {rules.TC_ORDER})"
        if diff == "Fixed" and len(tc["address"]) == 1 and tc.get("ordering") == "Field" \
                and tc.get("ordering_field"):
            f = self.resolve(tc["ordering_field"])
            if f["role"] != "dimension" or rules.is_calc(f["sql"]):
                raise NotCompiled("TEK-F020", "a difference from a mark of a field that is not a dimension")
            value = self._literal(member(tc["address"][0]), f["type"])
            return f"MAX(IF({_grouped(f['sql'])} = {value}, {x}, NULL)) OVER ({rules.TC_PART})"
        raise NotCompiled("TEK-F020", f"a difference from a mark given as {diff}")

    def _percentages(self, columns: list) -> None:
        """Analysis > Percentage of: each measure as a share of the total of
        its column (the marks with the same fields on Columns), its row or
        the whole table. Totals that add up only: sums and counts."""
        mode = self.ws.get("percentages")
        if not mode:
            return
        if mode not in ("column", "row", "table") or self.rows_only:
            raise NotCompiled("TEK-F020", f"percentages of {mode}"
                              + (", with Aggregate Measures off" if self.rows_only else ""))
        shelf = {"column": self.ws["cols"], "row": self.ws["rows"]}.get(mode)
        names = {(r or {}).get("name") for r in shelf["fields"]} if shelf else set()
        part = [_grouped(c["sql"]) for c in columns if c["role"] == "dimension" and c["field"] in names]
        over = ("PARTITION BY " + ", ".join(part)) if part else ""
        for c in columns:
            if c["role"] != "measure" or c.get("hides"):
                continue
            if str(c["field"]).startswith("pcto:"):
                # Tableau saves the setting twice: here, and as a percent of
                # total on the measure itself, already worked out.
                continue
            inst = self.instances.get((self.ds["name"], c["field"])) or {}
            derivation = inst.get("derivation") or split_instance(c["field"])[0]
            if c.get("table_calc") or derivation not in ("Sum", "Count") or c["type"] not in rules.NUMERIC:
                raise NotCompiled("TEK-F020", f"percentages of {derivation or 'a calculation'}")
            c["sql"] = f"SAFE_DIVIDE({c['sql']}, SUM({c['sql']}) OVER ({over}))"
            c["type"] = "real"

    def _along(self, tc: dict, dims: list) -> list:
        """The view's dimensions a table calculation moves along, in their
        order. It restarts at each value of the others."""
        way = tc["ordering"]
        if way in ("Columns", "Rows"):
            shelf = {(r or {}).get("name") for r in self.ws["rows" if way == "Columns" else "cols"]["fields"]}
            return [d for d in dims if d["field"] in shelf]
        if way == "CellInPane":
            return []           # each mark alone
        if way in ("ColumnInPane", "RowInPane"):
            # A pane: down (or across) the innermost field of Rows (or
            # Columns), restarting at each value of the outer ones.
            shelf = self.ws["rows" if way == "ColumnInPane" else "cols"]["fields"]
            return [d for d in dims if d["field"] in {(r or {}).get("name") for r in shelf}][-1:]
        wanted = [f for f in ([tc["ordering_field"]] if tc.get("ordering_field") else tc["order"]) if f]
        if not wanted or any(f.get("datasource") != self.ds["name"] for f in wanted):
            raise NotCompiled("TEK-F020", "a table calculation along fields of another data source")
        along: list = []
        for f in wanted:
            along += [d for d in dims if f["name"] in (d["field"], d["column"]) and d not in along]
        if not along:
            raise NotCompiled("TEK-F020", "a table calculation along a field not in the view")
        if tc.get("level"):
            # "At the level" of a year, say: from a quarter to the same
            # quarter of the year before.
            at = next((i for i, d in enumerate(along) if tc["level"]["name"] in (d["field"], d["column"])), None)
            if at is None:
                raise NotCompiled("TEK-F020", "a table calculation at the level of a field not in the view")
            along = along[:at + 1]
        return along

    def _partition_totals(self, columns: list, having: list) -> None:
        """Each TOTAL() that is not a sum of the marks' own totals, as a step
        of its own: the total over the rows of each partition."""
        dims = [c for c in columns if c["role"] == "dimension"]
        for c in columns:
            def step(m, tc=c.get("table_calc")):
                if having:
                    # Tableau leaves the hidden marks' rows out of it.
                    raise NotCompiled("TEK-F020", "a total over several marks, with a filter on a total")
                mine = _setting(tc, m.group(1))
                along = self._along(mine, dims)
                if _of_its_own_grain(m.group(2)):
                    raise NotCompiled("TEK-F020", "a total over several marks of a level of detail expression")
                return self._part_total(tuple(d["sql"] for d in dims if d not in along), m.group(2))
            c["sql"] = _PART_TOTAL.sub(step, c["sql"])

    def _walk_order(self, columns: list, dims: list) -> dict:
        """How each dimension a table calculation moves along is walked: its
        alias -> the ORDER BY terms for it, or a function that makes them.
        In the order the sheet shows its values, as Tableau does."""
        shown = {e["name"]: e for e in looks.order_of(
            self.ws, columns, [self.ds], self.rows_only, [c for c in columns if c.get("sorts")])[0] or []}
        out = {}
        for d in dims:
            x, e = _grouped(d["sql"]), shown.get(d["alias"], {})
            own = [f"{x} ASC NULLS FIRST"]
            sort = looks.sort_of(self.ws, d["field"], [self.ds])
            if not looks.reorders(sort):
                out[d["alias"]] = own
            elif "list" in e:
                # Set by hand: the author's order, then any new values.
                listed = _as_dates(d["field"], [member(b) for b in sort["order"] if b != "%all%"])
                whens = " ".join(f"WHEN {x} IS NULL THEN {i}" if m["type"] == "null"
                                 else f"WHEN {x} = {self._literal(m, d['type'])} THEN {i}"
                                 for i, m in enumerate(listed))
                out[d["alias"]] = [f"CASE {whens} ELSE {len(listed)} END ASC", *own]
            elif "by" in e:
                within = [_grouped(c["sql"]) for c in dims if c["alias"] in (*e["within"], d["alias"])]
                way = "DESC" if e["desc"] else "ASC"

                def by(value, e=e, within=within, way=way, own=own):
                    x = value if len(within) == len(dims) else \
                        f"{e['agg'].upper()}({value}) OVER (PARTITION BY {', '.join(within)})"
                    return [f"{x} {way} NULLS LAST", *own]
                out[d["alias"]] = (e["by"], by)
            elif e.get("desc"):
                out[d["alias"]] = [f"{x} DESC NULLS LAST"]
            else:
                out[d["alias"]] = None          # in a way that is not known here
        return out

    def _window(self, columns: list) -> None:
        """Fills in each table calculation's partition and order: the
        view's dimensions it moves along, in their order, and the rest."""
        dims = [c for c in columns if c["role"] == "dimension"]
        by_alias, walked = {c["alias"]: c for c in columns}, self._walk_order(columns, dims)

        def terms(d: dict, asked: tuple) -> list:
            way = walked[d["alias"]]
            if way is None:
                raise NotCompiled("TEK-F020", "a table calculation along a sorted field")
            if isinstance(way, list):
                return way
            alias, make = way
            return make(placed(by_alias[alias], asked))

        def placed(c: dict, asked: tuple = ()) -> str:
            """A column's SQL with its table calculations in place."""
            tc = c.get("table_calc")
            if tc is None:
                return c["sql"]
            if c["alias"] in asked:
                raise NotCompiled("TEK-F020", "a table calculation along a field sorted by it")

            def fill(m):
                along = self._along(_setting(tc, m.group(2)), dims)
                if m.group(1) == "part":
                    rest = [d for d in dims if d not in along]
                    return ("PARTITION BY " + ", ".join(_grouped(d["sql"]) for d in rest)) if rest else ""
                order = [t for d in along for t in terms(d, (*asked, c["alias"]))]
                if m.group(1) == "then":
                    return "".join(f", {t}" for t in order)
                return "ORDER BY " + (", ".join(order) or "NULL")
            return _TC_PLACE.sub(fill, c["sql"])

        done = [placed(c) for c in columns]
        for c, sql in zip(columns, done, strict=True):
            c["sql"] = sql
            c.pop("table_calc", None)

    def _resolve(self, ref: dict) -> dict:
        if ref is None or ref.get("datasource") != self.ds["name"]:
            raise NotCompiled("TEK-T102", "a field from another data source")
        inst = self.instances.get((ref["datasource"], ref["name"]))
        if inst is not None:
            derivation, column = inst["derivation"], inst["column"]
        else:
            derivation, column = split_instance(ref["name"])
        e = self._entry(column)
        label = e["label"]
        if self.rows_only and derivation not in (None, "None", "InOut") and derivation in ROW_VALUE:
            # Aggregate Measures off: a measure is its row's value; a total
            # of one row is that row's value, whatever the aggregation.
            if e["aggregate"] or e["type"] == "table" or e["fixed"]:
                raise NotCompiled("TEK-T101", "a total, a row count or a level of detail value, "
                                              "with Aggregate Measures off")
            return {"sql": self._row_sql(e), "role": "measure", "type": e["type"], "label": label}
        if self.rows_only and (derivation in TOTALS or derivation in ("CountD", "Count")
                               or e["aggregate"] or e["type"] == "table"):
            raise NotCompiled("TEK-T101", f"{'a total' if e['aggregate'] else derivation} "
                                          "with Aggregate Measures off")
        lods = [f for f in e["fixed"] if f.get("kind") is None and f.get("lod") != "total"]
        if lods and not e["aggregate"] and not e["row_level"] \
                and (derivation in TOTALS or derivation in ("CountD", "Attribute")):
            return self._total_of_lods(e, derivation, label)

        if e["type"] == "table":
            return self._row_count(column, derivation, label)
        sql, kind = self._row_sql(e), e["type"]
        if e["aggregate"]:
            if derivation not in (None, "User", "None"):
                raise NotCompiled("TEK-T102", f"{derivation} of a total")
            return {"sql": sql, "role": "measure", "type": kind, "label": label}
        if derivation == "User" and not (e["fields"] or e["fixed"] or e["row_level"]):
            # A formula of constants and parameters only: Tableau counts it
            # as a total, one value whatever the marks. With Aggregate
            # Measures off there is a mark, and so the value, for each row.
            return {"sql": sql if self.rows_only else f"MAX({sql})", "role": "measure", "type": kind, "label": label}
        if derivation in (None, "None"):
            return {"sql": sql, "role": "dimension", "type": kind, "label": label}
        if derivation == "InOut":
            # A set's In/Out: its membership, TRUE in and FALSE out.
            if kind != "boolean":
                raise NotCompiled("TEK-T102", "In/Out of a field that is not a set")
            return {"sql": sql, "role": "dimension", "type": "boolean", "label": label}
        if derivation in TOTALS:
            if derivation not in ("Min", "Max", "Count") and kind not in rules.NUMERIC:
                raise NotCompiled("TEK-T102", f"{derivation} of a {kind}")
            return {"sql": TOTALS[derivation].format(sql), "role": "measure",
                    "type": _total_type(derivation, kind),
                    "label": f"{derivation} of {label}"}
        if derivation == "CountD":
            return {"sql": f"COUNT(DISTINCT {sql})", "role": "measure", "type": "integer",
                    "label": f"Distinct count of {label}"}
        if derivation == "Attribute":
            # ATTR: the value when every row shares it, else nothing. Tableau
            # draws "*" there; this query returns NULL.
            return {"sql": f"CASE WHEN MIN({sql}) = MAX({sql}) THEN MIN({sql}) END",
                    "role": "measure", "type": kind, "label": label}
        return self._date_part(sql, kind, derivation, label)

    def _total_of_lods(self, e: dict, derivation: str, label: str) -> dict:
        """A total of a field made only of level of detail values: worked
        out at its grain, as AVG({FIXED ...}) written in a formula is."""
        kind = e["type"]
        if derivation not in ("Min", "Max", "Count", "CountD", "Attribute") and kind not in rules.NUMERIC:
            raise NotCompiled("TEK-T102", f"{derivation} of a {kind}")
        out = _total_type(derivation, kind)
        if derivation == "Attribute":
            # ATTR, Tableau's default for EXCLUDE: the value when the
            # mark has one, else nothing.
            out, template, name = kind, "CASE WHEN MIN({0}) = MAX({0}) THEN MIN({0}) END", None
        elif derivation == "CountD":
            template, name = "COUNT(DISTINCT {})", "Distinct count"
        else:
            template, name = TOTALS[derivation], derivation
        self.parameters |= set(e["parameters"])
        return {"sql": self._add_total(template, e["sql"], {f["id"]: f for f in e["fixed"]}),
                "role": "measure", "type": out, "label": f"{name} of {label}" if name else label}

    def _row_count(self, column: str, derivation: str, label: str) -> dict:
        """A table as a field: the count of its rows."""
        if derivation not in ("Count", "Sum"):
            raise NotCompiled("TEK-T102", f"{derivation} of a table")
        # "Count of Orders", as Tableau 2026.3 heads it (the field is
        # "Orders (Count)").
        out = {"sql": "COUNT(*)", "role": "measure", "type": "integer", "label": f"Count of {label}"}
        if _is_related(self.ds):
            # A table of a relationship model: the rows of that table.
            hit = [o for o in self.ds["object_graph"]["objects"] if o["id"] and o["id"] in column]
            if len(hit) != 1 or not hit[0]["relation"]:
                raise NotCompiled("TEK-F012", "a row count of a table not found in the relationships")
            return dict(out, table=hit[0]["relation"])
        if len(_relations(self.ds["connection"]["relation"])) != 1:
            raise NotCompiled("TEK-T102", "a row count over joined tables")
        return out

    def _date_part(self, sql: str, kind: str, derivation: str, label: str) -> dict:
        """A part of a date, or a date cut to one."""
        if derivation in ("MY", "MDY", "Weekday", "Hour"):
            if kind not in rules.TEMPORAL:
                raise NotCompiled("TEK-T102", f"{derivation} of a {kind}")
            if derivation == "MY":
                prefix = rules.TYPE_PREFIX[kind]
                return {"sql": f"{prefix}_TRUNC({sql}, MONTH)", "role": "dimension", "type": kind,
                        "label": f"Month of {label}"}
            if derivation == "MDY":
                out = sql if kind == "date" else f"DATE({sql})"
                return {"sql": out, "role": "dimension", "type": "date", "label": f"Day of {label}"}
            if derivation == "Hour":
                if kind == "date":
                    raise NotCompiled("TEK-T102", "the hour of a date with no time")
                return {"sql": f"EXTRACT(HOUR FROM {sql})", "role": "dimension", "type": "integer",
                        "label": f"Hour of {label}"}
            # Weekday: 1 is Sunday, as in Tableau with weeks starting on Sunday.
            # With another week start Tableau numbers the days from it, so
            # the grouping is the same and only the numbers differ.
            return {"sql": f"EXTRACT(DAYOFWEEK FROM {sql})", "role": "dimension", "type": "integer",
                    "label": f"Weekday of {label}"}
        if self.ds["date_options"].get("calendar") == "iso8601" and kind in rules.TEMPORAL \
                and derivation in DATE_PART_DERIVATIONS.keys() | TRUNC_DERIVATIONS.keys() | {"Week", "MY"}:
            return self._iso_part(sql, kind, derivation, label)
        if derivation == "Week":
            if kind not in rules.TEMPORAL:
                raise NotCompiled("TEK-T102", f"{derivation} of a {kind}")
            start = self.ds["date_options"].get("start_of_week")
            if not start:
                raise NotCompiled("TEK-T102", "a week number, with no week start set in the data source")
            return {"sql": rules.week_number(sql, kind, start), "role": "dimension", "type": "integer",
                    "label": f"Week of {label}"}
        if derivation in DATE_PART_DERIVATIONS:
            if kind not in rules.TEMPORAL:
                raise NotCompiled("TEK-T102", f"{derivation} of a {kind}")
            return {"sql": f"EXTRACT({DATE_PART_DERIVATIONS[derivation]} FROM {sql})",
                    "role": "dimension", "type": "integer", "label": f"{derivation} of {label}"}
        if derivation in TRUNC_DERIVATIONS:
            if kind not in rules.TEMPORAL:
                raise NotCompiled("TEK-T102", f"{derivation} of a {kind}")
            unit = TRUNC_DERIVATIONS[derivation]
            if unit == "WEEK":
                start = self.ds["date_options"].get("start_of_week")
                if not start:
                    raise NotCompiled("TEK-T102", "a week, with no week start set in the data source")
                unit = f"WEEK({start.upper()})"
            if unit in ("HOUR", "MINUTE", "SECOND") and kind == "date":
                sql, kind = f"DATETIME({sql})", "datetime"
            prefix = rules.TYPE_PREFIX[kind]
            return {"sql": f"{prefix}_TRUNC({sql}, {unit})", "role": "dimension", "type": kind,
                    "label": f"{derivation.split('-')[0]} of {label}"}
        raise NotCompiled("TEK-T102", f"derivation {derivation}")

    @staticmethod
    def _iso_part(sql: str, kind: str, derivation: str, label: str) -> dict:
        """A part of a date where the data source's calendar is ISO 8601's:
        its years hold whole weeks, and it has no months. Only fields on a
        sheet follow the calendar; formulas do not (help: ISO-8601
        Week-Based Calendar)."""
        week = f"EXTRACT(ISOWEEK FROM {sql})"
        parts = {"Year": f"EXTRACT(ISOYEAR FROM {sql})", "Week": week,
                 # Quarters of 13 weeks; a 53rd week is in the last one.
                 "Quarter": f"LEAST(4, DIV({week} - 1, 13) + 1)"}
        starts = {"Year-Trunc": "ISOYEAR", "Week-Trunc": "ISOWEEK", "Day-Trunc": "DAY"}
        name = f"{derivation.split('-')[0]} of {label}"
        if derivation in parts:
            return {"sql": parts[derivation], "role": "dimension", "type": "integer", "label": name}
        if derivation in starts:
            return {"sql": f"{rules.TYPE_PREFIX[kind]}_TRUNC({sql}, {starts[derivation]})",
                    "role": "dimension", "type": kind, "label": name}
        raise NotCompiled("TEK-T102", f"{derivation} on the ISO 8601 calendar")

    # -- filters --------------------------------------------------------------

    def _literal(self, m: dict, kind: str) -> str:
        t, v = m["type"], m["value"]
        if t == "string" and kind == "string":
            return rules.quote_string(v)
        if t == "number" and kind in rules.NUMERIC:
            return v
        if t == "boolean" and kind == "boolean":
            return "TRUE" if v else "FALSE"
        if t in ("date", "number") and kind in rules.TEMPORAL + ("integer",):
            text = str(v)
            if kind == "integer" and re.fullmatch(r"-?\d+", text):
                return text
            date = re.fullmatch(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?))?", text)
            if date and kind == "date" and date.group(2) in (None, "00:00:00"):
                return f"DATE '{date.group(1)}'"
            if date and kind in ("datetime", "timestamp"):
                time = date.group(2) or "00:00:00"
                return f"{kind.upper()} '{date.group(1)} {time}'"
        raise NotCompiled("TEK-T103", f"a {t} value on a {kind} field")

    def _members(self, members: list, kind: str) -> tuple[list, bool]:
        values = [self._literal(m, kind) for m in members if m["type"] != "null"]
        return values, any(m["type"] == "null" for m in members)

    def filter_sql(self, f: dict) -> tuple[str | None, str]:
        """One filter -> (SQL condition or None, 'row' or 'total')."""
        if f["kind"] in ("all", "action"):
            return None, "row"
        if f.get("field") is None:
            raise NotCompiled("TEK-T103", "a filter with no field")
        r = self.resolve(f["field"])
        where = "total" if r["role"] == "measure" else "row"
        x = _atom(r["sql"])
        if f["kind"] in ("include", "exclude"):
            if f.get("latest"):
                # "Latest value on open": the newest value, not the saved one.
                if where != "row" or _uses_a_step(x):
                    raise NotCompiled("TEK-T103", "a latest-value filter on a total or a FIXED field")
                return ("__latest__", x), where
            values, null = self._members(_as_dates(f["field"]["name"], f["members"]), r["type"])
            inside = [f"{x} IN ({', '.join(values)})"] if values else []
            for rg in f.get("ranges", []):
                rg = {k: _as_dates(f["field"]["name"], [v])[0] for k, v in rg.items() if v}
                if not rg.get("from") and not rg.get("to"):
                    raise NotCompiled("TEK-T103", "a range of values with no ends")
                ends = []
                if rg.get("from"):
                    ends.append(f"{x} >= {self._literal(rg['from'], r['type'])}")
                if rg.get("to"):
                    ends.append(f"{x} <= {self._literal(rg['to'], r['type'])}")
                inside.append(" AND ".join(ends))
            any_of = (inside[0] if len(inside) == 1 else " OR ".join(f"({c})" for c in inside)) \
                if inside else None
            if f["kind"] == "include":
                parts = ([any_of] if any_of else []) + ([f"{x} IS NULL"] if null else [])
                return (" OR ".join(parts) if parts else "FALSE"), where
            # Tableau keeps NULL rows when other values are excluded (DESIGN.md 7.3).
            if any_of and null:
                return f"{x} IS NOT NULL AND NOT ({any_of})", where
            if any_of:
                return f"{x} IS NULL OR NOT ({any_of})", where
            return (f"{x} IS NOT NULL" if null else None), where
        if f["kind"] == "relative_date":
            return self._relative_date(f, r), where
        if f["kind"] == "range":
            inc = f.get("included_values") or "in-range"
            if inc == "all":
                return None, where
            if inc == "non-null":
                return f"{x} IS NOT NULL", where
            if inc == "null":
                return f"{x} IS NULL", where
            if inc not in ("in-range", "in-range-or-null"):
                raise NotCompiled("TEK-T103", f"range filter {inc}")
            bounds = []
            for side, op in (("min", ">="), ("max", "<=")):
                raw = f.get(side)
                if raw not in (None, ""):
                    m = member(raw)
                    if r["type"] == "date" and m["type"] == "date" and len(m["value"]) > 10:
                        # A time of day on a date with none: the date is its
                        # midnight, before any later time that day.
                        op = ">" if side == "min" and m["value"][11:] != "00:00:00" else op
                        m = dict(m, value=m["value"][:10])
                    bounds.append(f"{x} {op} {self._literal(m, r['type'])}")
            cond = " AND ".join(bounds) or f"{x} IS NOT NULL"
            if inc == "in-range-or-null":
                cond = f"{x} IS NULL OR ({cond})"
            return cond, where
        raise NotCompiled("TEK-T103", f"filter kind {f['kind']}")

    def _has_card(self, ref: dict, origin: str) -> bool:
        key = (ref.get("datasource"), ref.get("name"))
        return key in (self.shared if origin == "shared" else self.controls)

    def _control(self, f: dict, origin: str) -> dict | None:
        """A filter with a card on a dashboard: blanks the page fills with the
        viewer's choice. A filter this cannot do stays at its saved values.

            list    picks among a text, whole-number, date or true-or-false
                    field's values;
                    empty means every value, as Tableau's "(All)". On a
                    card that excludes, the picks are the values left out
            range   a "from" and a "to" on a number or date; an empty box
                    means no limit on that side
        """
        ref = f.get("field") or {}
        key = (ref.get("datasource"), ref.get("name"))
        mode = "page" if origin == "page" else \
            (self.shared if origin == "shared" else self.controls).get(key, False)
        if mode is False or origin not in ("worksheet", "shared", "page") or f.get("latest"):
            return None
        r = self.resolve(ref)
        if _uses_a_step(r["sql"]):
            return None
        # A sheet's own filter has a blank of its own; a filter some sheets
        # share, one for them; a filter of all sheets or a page, one blank.
        own = "" if origin != "worksheet" else f"\0group {f['group']}" if f.get("group") else self.ws["name"]
        tag = hashlib.sha256(f"{self.ds['name']}|{ref['name']}|{own}".encode()).hexdigest()[:6]
        blank = f"f_{alias_for(r['label'], set())[:30]}_{tag}"
        inst = self.instances.get(key)
        r = dict(r, label=title_of(inst["derivation"] if inst else split_instance(ref["name"])[0], r["label"]))
        if f["kind"] == "range":
            return self._range_control(f, r, blank)
        if f["kind"] not in ("include", "all", "exclude") or f.get("ranges") or r["role"] != "dimension":
            return None
        if f["kind"] == "exclude" and (mode == "page" or mode in ONE_VALUE_MODES):
            return None             # a card of one value has nothing to leave out
        # Text as it is; a whole number or a date as BigQuery writes it as
        # text, which is how the values are read and how the picks come back.
        as_text = {"string": "string", "integer": "number", "date": "date", "boolean": "boolean"}.get(r["type"])
        if as_text is None:
            return None
        saved = [] if f["kind"] == "all" else f["members"]
        if as_text == "boolean":
            saved = [dict(m, value="true" if m["value"] else "false") if m["type"] == "boolean" else m for m in saved]
        if as_text == "date":
            # A date saved at midnight is the date ("#2018-12-01 00:00:00#").
            saved = [dict(m, value=re.sub(r" 00:00:00(\.0+)?$", "", str(m["value"])))
                     if m["type"] == "date" else m for m in saved]
        # Tableau's "Null", the rows with no value, is a pick of its own.
        saved = [dict(m, value=params_mod.choice(str(m["value"]))) if m["type"] == as_text
                 else dict(m, type=as_text, value=params_mod.NO_VALUE) if m["type"] == "null" else m for m in saved]
        for m in saved:
            if m["type"] != as_text or m["value"] is None:
                return None
            if m["value"] == params_mod.NO_VALUE:
                continue
            if as_text == "number" and not re.fullmatch(r"-?\d+", m["value"]):
                return None
            if as_text == "date" and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", m["value"]):
                return None
        x = r["sql"] if as_text == "string" else f"CAST({r['sql']} AS STRING)"
        b = "{{" + blank + "}}"
        # A text with a comma or a quote comes as its bytes in hexadecimal
        # (params.choice), so the field is looked for in that form too.
        # A text that looks like such a pick is one itself, and is not read as it is.
        forms = [f"IF(STARTS_WITH({x}, '=') OR {x} = '{params_mod.NO_VALUE}', NULL, {x})",
                 f"CONCAT('=', TO_HEX(CAST({x} AS BYTES)))"] if as_text == "string" else [x]
        forms.append(f"IF({x} IS NULL, '{params_mod.NO_VALUE}', NULL)")
        picked = " OR ".join(f"{y} IN UNNEST(SPLIT('{b}', ','))" for y in forms)
        if mode == "page":
            # Pages: always one page, with no "(All)".
            if len(saved) != 1:
                return None
            return {"kind": "list", "blank": blank, "label": r["label"], "x": x, "one": True,
                    "all": False, "default": str(saved[0]["value"]), "where": "row",
                    "sql": "(" + " OR ".join(f"{y} = '{b}'" for y in forms) + ")"}
        one = mode in ONE_VALUE_MODES and len(saved) <= 1
        values = sorted({str(m["value"]) for m in saved})
        if f["kind"] == "exclude":
            # Tableau keeps NULL rows when other values are excluded
            # (DESIGN.md 7.3): a row is left out only where it is a pick.
            return {"kind": "list", "blank": blank, "label": r["label"], "x": x, "one": False, "exclude": True,
                    "default": values, "where": "row", "sql": f"('{b}' = '' OR NOT COALESCE({picked}, FALSE))"}
        return {"kind": "list", "blank": blank, "label": r["label"], "x": x, "one": one,
                "default": (values[0] if values else "") if one else values,
                "where": "row", "sql": f"('{b}' = '' OR {picked})"}

    def _range_control(self, f: dict, r: dict, blank: str) -> dict | None:
        inc = f.get("included_values") or "in-range"
        if inc not in ("in-range", "in-range-or-null", "all"):
            return None             # "only Null" and "only non-Null" have no ends
        if r["type"] in ("integer", "real", "decimal"):
            # A real number's end is the double it is: NUMERIC keeps nine decimals.
            kind, cast, pattern = "number", "FLOAT64" if r["type"] == "real" else "NUMERIC", params_mod.BOUND_NUMBER
        elif r["type"] == "date":
            kind, cast, pattern = "date", "DATE", params_mod.BOUND_DATE
        elif r["type"] in ("datetime", "timestamp"):
            # A timestamp is compared at that time in UTC, as BigQuery has it.
            kind, cast, pattern = "datetime", "DATETIME", params_mod.BOUND_DATETIME
        else:
            return None
        ends = []
        for side in ("min", "max"):
            raw = f.get(side) if inc != "all" else None
            if raw in (None, ""):
                ends.append("")
                continue
            m = member(raw)
            v = str(m["value"])
            if kind == "number" and m["type"] == "number" and re.search(r"\.\d{10,}$", v):
                # Tableau writes a real number with every digit of its
                # double ("2.7000000000000002"): the same number, at its shortest.
                v = _shortest(v)
            if kind == "date" and m["type"] == "date":
                v = re.sub(r" 00:00:00(\.0+)?$", "", v)
            if kind == "datetime" and m["type"] == "date":
                v = re.sub(r"\.0+$", "", v).replace(" ", "T")
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                    v += "T00:00:00"
            if m["type"] != ("number" if kind == "number" else "date") or not re.fullmatch(pattern, v):
                return None
            ends.append(v)
        lo, hi = blank + "_from", blank + "_to"
        x = r["sql"]
        def end(b):
            value = f"SAFE_CAST('{{{{{b}}}}}' AS {cast})"
            return f"TIMESTAMP({value})" if r["type"] == "timestamp" else value
        conds = [f"('{{{{{b}}}}}' = '' OR {x} {op} {end(b)})" for b, op in ((lo, ">="), (hi, "<="))]
        sql = " AND ".join(conds)
        if inc == "in-range-or-null":
            # Tableau's "Include Null values": empty rows stay, whatever the ends.
            sql = f"{x} IS NULL OR ({sql})"
        # Otherwise an end leaves out empty rows, as Tableau does, and with
        # both boxes empty every row stays, as "all values" does.
        return {"kind": "range", "blank": blank, "blanks": [lo, hi], "label": r["label"],
                "type": kind, "pattern": pattern, "default": ends,
                "where": "total" if r["role"] == "measure" else "row", "sql": sql}

    def _tuples(self, f: dict) -> str:
        """Combinations of values of several fields: a row is kept when one
        combination holds all its values (or, to exclude, when none does).
        IS NOT DISTINCT FROM, so a listed Null matches and nothing is unknown."""
        ds = (f.get("field") or {}).get("datasource") or self.ds["name"]
        cols = {lvl: self.resolve({"datasource": ds, "name": lvl}) for lvl in f["levels"]}
        if any(c["role"] != "dimension" or _uses_a_step(c["sql"]) for c in cols.values()):
            raise NotCompiled("TEK-T103", "combinations of values on a total or a FIXED field")
        boxes = []
        for box in f["boxes"]:
            parts = []
            for lvl, members in sorted(box.items()):
                if members is None:
                    continue
                c = cols[lvl]
                ors = [f"{c['sql']} IS NULL" if m["type"] == "null" else
                       f"{c['sql']} IS NOT DISTINCT FROM {self._literal(m, c['type'])}" for m in members]
                parts.append(ors[0] if len(ors) == 1 else "(" + " OR ".join(ors) + ")")
            boxes.append(" AND ".join(parts) if parts else "TRUE")
        match = " OR ".join(f"({b})" for b in boxes) if len(boxes) > 1 else boxes[0]
        return match if f["mode"] == "include" else f"NOT ({match})"

    def _related(self, columns: list, filters: list, conds: list, totals: list, latest: list,
                 controls: list) -> dict:
        """A worksheet on Tableau's relationships (DESIGN.md 7.5). Each
        measure is a total over its own table's rows, with the dimensions
        of related tables brought to those rows; the totals of the tables
        are then put side by side for each mark. A mark one table has and
        another does not keeps the first's values, as in Tableau. Table
        calculations are windows over that result."""
        no = _not_related
        for steps, what in ((self.fixed_steps, "a FIXED expression"), (self.lod_steps, "an INCLUDE or EXCLUDE"),
                            (self.totals, "a total of level of detail values"), (self.set_steps, "a set by a total")):
            if steps:
                no(what)
        if self.top_steps:
            conds = conds + [self._related_top(step) for step in self.top_steps]
        if latest:
            no("a filter on the latest value")
        if self.ws.get("percentages"):
            no("percentages")
        if any(rules.is_calc(x) for x in conds):
            no("a filter on a table calculation")
        if any(c.get("table_calc") for c in columns):
            return self._related_windows(columns, filters, conds, controls)
        g = _Related(self.ds)
        dims = [c for c in columns if c["role"] == "dimension"]
        meas = [c for c in columns if c["role"] != "dimension"]
        for c in columns:
            c["table"] = g.table_of(c["sql"], c.pop("row_table", None), constant_ok=True)
        # A Top N's condition is on the table of the field it keeps values of.
        # A condition of no table's columns (a parameter's test) holds or
        # not for every row alike: it goes on each table's rows.
        cond_tables = [(x, g.table_of(self._top_keys.get(x, x), constant_ok=True)) for x in conds]
        dim_tables = list(dict.fromkeys(c["table"] for c in dims if c["table"]))
        if meas and all(c["table"] is None for c in meas):
            if not dim_tables:
                no("only constants")
            for c in meas:
                c["table"] = dim_tables[0]      # worked out over the first table's rows
        else:
            first = next((c["table"] for c in meas if c["table"]), None)
            for c in meas:
                c["table"] = c["table"] or first
        # Each column where the view has it; the dimensions grouped on.
        dpos = ", ".join(str(i) for i, c in enumerate(columns, 1) if c["role"] == "dimension")
        if meas:
            sql = self._related_totals(g, columns, cond_tables, dim_tables, dpos)
        else:
            # Only dimensions: the values that exist together.
            tables = list(dict.fromkeys(dim_tables + [t for _, t in cond_tables if t]))
            if not tables:
                no("only constants")
            src = g.from_table(tables[0])
            for t, parent in g.tree(tables[0], tables[1:]):
                src += f"\nINNER JOIN {g.from_table(t)}\n  ON {g.edge(parent, t)}"
            sql = ("SELECT\n  " + ",\n  ".join(f"{c['sql']} AS `{c['alias']}`" for c in dims)
                   + f"\nFROM {src}{_where(conds)}\nGROUP BY {dpos}\nORDER BY {dpos}\n")
        if totals:
            # Filters on totals: over the marks, each total by its column.
            late = []
            shown = sorted(meas, key=lambda c: -len(c["sql"]))
            for x in totals:
                for c in shown:
                    x = x.replace(c["sql"], f"`{c['alias']}`")
                if re.search(r"\b(SUM|AVG|MIN|MAX|COUNT|ANY_VALUE)\s*\(", x, re.I):
                    no("a filter on a total that is not on the sheet")
                late.append(x)
            sql = (f"SELECT *\nFROM (\n{sql})\nWHERE " + "\n  AND ".join(f"({x})" for x in late)
                   + (f"\nORDER BY {', '.join(p + ' NULLS FIRST' for p in dpos.split(', '))}" if dims else "")
                   + "\n")

        for c in controls:
            # The values a card offers come from its field's own table.
            own = "{{" + c["blank"] + "}}"
            x = c.pop("x", None)
            c.pop("sql")
            c.pop("where")
            if c["kind"] == "list" and x is not None:
                t = g.table_of(x)
                same = [y for y, tt in cond_tables if tt == t and own not in y]
                c["values_sql"] = (f"SELECT DISTINCT {x} AS `value`\nFROM {g.from_table(t)}"
                                   f"{_where(same)}\nORDER BY 1\nLIMIT {params_mod.MAX_CHOICES + 1}\n")
        the_map = self._map(columns, sql)
        for c in columns:
            del c["sql"], c["column"], c["table"]
            c.pop("table_calc", None)
        return {"sql": sql, "columns": columns, "filters": filters, "map": the_map,
                "parameters": sorted(self.parameters),
                "controls": sorted(controls, key=lambda c: c["blank"])}

    def _related_totals(self, g: _Related, columns: list, cond_tables: list, dim_tables: list, dpos: str) -> str:
        """The marks of a sheet with measures: each table's totals over its
        own rows, then one row per mark."""
        dims = [c for c in columns if c["role"] == "dimension"]
        meas = [c for c in columns if c["role"] != "dimension"]
        dim_cols: dict = {}
        for c in dims:
            if c["table"] is not None:
                dim_cols.setdefault(c["table"], set()).update(_columns_of(c["sql"], c["table"]))
        parts = []
        for home in dict.fromkeys(c["table"] for c in meas):
            mine = [c for c in meas if c["table"] == home]
            keep = []
            for x, t in cond_tables:
                if t is None or t == home or _columns_of(self._top_keys.get(x, x), t) <= dim_cols.get(t, set()):
                    keep.append(x)      # on this table's rows, or on a related one's in the view
                else:
                    # A filter on a related table's field not in the view:
                    # the rows related to one that passes it.
                    keep.append(f"EXISTS (\nSELECT 1 FROM {g.related_rows(home, t)} AND ({x})\n)")
            others = [t for t in dim_tables if t != home]
            sel = [f"{c['sql'] if c['role'] == 'dimension' or c in mine else 'NULL'} AS `{c['alias']}`"
                   for c in columns]
            parts.append("SELECT\n  " + ",\n  ".join(sel) + f"\nFROM {g.joined(home, others, dim_cols)}"
                         + _where(keep) + (f"\nGROUP BY {dpos}" if dims else ""))
        if len(parts) == 1:
            return parts[0] + (f"\nORDER BY {dpos}" if dims else "") + "\n"
        outer = []
        for c in columns:
            if c["role"] == "dimension":
                outer.append(f"`{c['alias']}`")
                continue
            # One row per table for each mark: its value is the one there.
            # A count over no rows is 0, as Tableau shows it.
            v = f"MAX(`{c['alias']}`)"
            outer.append(f"{'COALESCE(' + v + ', 0)' if c['sql'].startswith('COUNT(') else v} "
                         f"AS `{c['alias']}`")
        return ("SELECT\n  " + ",\n  ".join(outer) + "\nFROM (\n"
                + "\nUNION ALL\n".join(parts) + "\n)"
                + (f"\nGROUP BY {dpos}\nORDER BY {dpos}" if dims else "") + "\n")

    def _related_top(self, step: dict) -> str:
        """A Top N on relationships: the N values of its field with the
        highest total, worked out on the relationships after the context
        filters (as Tableau), kept as a condition on that field."""
        if "having" in step:
            raise NotCompiled("TEK-F012", "a condition on a total, on tables related by relationships")
        key = {"alias": "k", "field": "__k", "column": "__k", "role": "dimension", "type": "string",
               "label": "k", "sql": step["key"]}
        by = {"alias": "v", "field": "__v", "column": "__v", "role": "measure", "type": "real",
              "label": "v", "sql": step["by"]}
        saved, self.top_steps = self.top_steps, []
        try:
            inner = self._related([key, by], [], self._context + ([step["within"]] if step.get("within") else []),
                                  [], [], [])
        finally:
            self.top_steps = saved
        order = "DESC" if step["desc"] else "ASC"
        top = (f"SELECT `k` FROM (\nSELECT `k`, ROW_NUMBER() OVER (ORDER BY `v` {order} NULLS LAST, `k`) AS `r`\n"
               f"FROM (\n{inner['sql']})\n)\nWHERE `r` <= {step['n']}")
        # Not a correlated subquery: BigQuery joins those on equality only,
        # and NULL can be among the N values.
        cond = (f"{step['key']} IN (\nSELECT `k` FROM (\n{top}\n) WHERE `k` IS NOT NULL\n)"
                f" OR ({step['key']} IS NULL AND EXISTS (\nSELECT 1 FROM (\n{top}\n) WHERE `k` IS NULL\n))")
        self._top_keys[cond] = step["key"]
        return cond

    def _related_windows(self, columns: list, filters: list, conds: list, controls: list) -> dict:
        """Table calculations on relationships: each total inside a table
        calculation is worked out as a column of the relationship query,
        and the calculation is a window over that query's rows."""
        if any(c["role"] == "dimension" and c.get("table_calc") for c in columns):
            raise NotCompiled("TEK-F020", "a table calculation used as a dimension")
        if any(rules.TC_TOTAL in c["sql"] for c in columns):
            raise NotCompiled("TEK-F020", "a total over several marks that does not add up, on tables "
                              "related by relationships")
        taken = {c["alias"] for c in columns}
        hidden: list = []
        outer_sql = {}
        for c in columns:
            if c.get("table_calc"):
                outer_sql[c["alias"]] = _lift_totals(c["sql"], hidden, taken, c.get("row_table"))
        base = [dict(c) for c in columns if not c.get("table_calc")] + hidden
        inner = self._related(base, filters, conds, [], [], controls)
        proxy = []
        for c in columns:
            p = dict(c, sql=outer_sql.get(c["alias"], f"`{c['alias']}`"))
            proxy.append(p)
        self._window(proxy)
        dpos = ", ".join(str(i) for i, c in enumerate(columns, 1) if c["role"] == "dimension")
        sql = (_around(inner["sql"].rstrip("\n"), windows.layers([(p["alias"], p["sql"]) for p in proxy])) + (f"\nORDER BY {dpos}" if dpos else "") + "\n")
        for c in columns:
            del c["sql"], c["column"]
            for k in ("table_calc", "row_table"):
                c.pop(k, None)
        return dict(inner, sql=sql, columns=columns, map=self._map(columns, sql))

    def _add_members(self, columns: list, taken: set) -> None:
        """A hidden column for a map of regions made of places (a group of
        states): the places in each, a line for each."""
        for layer in maps_mod.layers(self.ws.get("map")):
            if "members" not in layer:
                continue
            r = self.resolve(layer["members"])
            if _is_related(self.ds) or r["role"] != "dimension" or self.rows_only:
                raise NotCompiled("TEK-F024", "a map of regions, on tables related by relationships")
            x = f"CAST({r['sql']} AS STRING)"
            columns.append({"alias": alias_for("places", taken), "field": layer["geo"][0]["name"], "column": "",
                            "role": "measure", "type": "string", "label": "", "hides": "members",
                            "sql": f"ARRAY_TO_STRING(ARRAY_AGG(DISTINCT {x} IGNORE NULLS ORDER BY {x}), '\\n')"})

    def _map(self, columns: list, sql: str) -> dict | None:
        """A map sheet: for each layer, which columns hold its places (or its
        latitude and longitude), and, for each place column, a query for the
        names it will draw, so stage 5 can check they are places on the map."""
        m = self.ws.get("map")
        if not m:
            return None
        alias = {c["field"]: c["alias"] for c in columns if not c.get("hides")}
        members = {c["field"]: c["alias"] for c in columns if c.get("hides") == "members"}
        first, *over = [self._map_layer(x, alias, members, sql) for x in maps_mod.layers(m)]
        if over:
            first["over"] = over
            seen = set()                # a check for each column, once
            for x in (first, *over):
                x["checks"] = [c for c in x["checks"] if (k := (c["alias"], c["level"])) not in seen and not seen.add(k)]
            first["checks"] += [c for x in over for c in x.pop("checks")]
        if "by" in m:
            if any(r["name"] not in alias for refs in m["by"].values() for r in refs):
                raise NotCompiled("TEK-T102", "a map whose fields are not in the query")
            first["by"] = {side: [alias[r["name"]] for r in refs] for side, refs in m["by"].items()}
        return first

    def _map_layer(self, m: dict, alias: dict, members: dict, sql: str) -> dict:
        at = {"pane": m["pane"]} if "pane" in m else {}
        if m["kind"] == "points" and m["level"] == "xy":
            lat, lon = alias.get(m["lat"]["name"]), alias.get(m["lon"]["name"])
            if not lat or not lon:
                raise NotCompiled("TEK-T102", "a map whose latitude or longitude is not in the query")
            return {"kind": "points", "level": "xy", "lat": lat, "lon": lon, "mark": m["mark"], "geo": [],
                    "checks": []} | at
        geo = []
        for ref, level in zip(m["geo"], m["levels"], strict=True):
            a = alias.get(ref["name"])
            if a is None:
                raise NotCompiled("TEK-T102", "a map whose places are not in the query")
            if m["level"] in maps_mod.IN_THE_US and level == "country":
                level = "country_usa"       # a US state map's country: it must be the US
            geo.append({"alias": a, "level": level})
        names = "FROM (\n" + sql + ")"
        if "members" in m:
            at["members"] = members[m["geo"][0]["name"]]
            checks = [{"alias": at["members"], "level": m["level"],
                       "sql": f"SELECT DISTINCT `value`\n{names}, UNNEST(SPLIT(`{at['members']}`, '\\n')) AS `value`\n"
                              f"LIMIT {MAX_PLACES + 1}\n"}]
        else:
            # A city's, a county's or a ZIP code's state and country only say
            # where to look for it.
            fine = m["level"] in ("city", "county", "zip")
            checks = [{"alias": g["alias"], "level": g["level"],
                       "sql": f"SELECT DISTINCT CAST(`{g['alias']}` AS STRING) AS `value`\n{names}\n"
                              f"LIMIT {MAX_PLACES + 1}\n"}
                      for g in geo if not fine or g["level"] in (m["level"], "country_usa")]
        out = {"kind": "places", "level": m["level"], "geo": geo, "mark": m["mark"], "checks": checks} | at
        if m["level"] in ("city", "county"):
            # Edit Locations' fixed country and state, for a view without them.
            d = self.ds.get("geo_defaults") or {}
            out["defaults"] = {
                "country": geo_mod.match("country", [d["country"]])[0].get(d["country"]) if d.get("country") else None,
                "us_state": geo_mod.match("us_state", [d["state"]])[0].get(d["state"]) if d.get("state") else None,
            }
        return out

    def _relative_date(self, f: dict, r: dict) -> str:
        """A relative date filter ("last 3 months"): whole periods counted
        from the one today falls in, on BigQuery's clock (UTC). Without
        "include future", nothing after today."""
        unit = (f.get("period_type") or "").upper()
        if r["type"] not in rules.TEMPORAL or unit not in ("DAY", "WEEK", "MONTH", "QUARTER", "YEAR"):
            raise NotCompiled("TEK-T103", f"a relative date of {unit.lower() or 'no'} periods")
        try:
            first, last = int(f.get("first_period")), int(f.get("last_period"))
        except (TypeError, ValueError):
            raise NotCompiled("TEK-T103", "a relative date with no periods") from None
        if unit == "WEEK":
            start = self.ds["date_options"].get("start_of_week")
            if not start:
                raise NotCompiled("TEK-T103", "a relative week, with no week start set in the data source")
            trunc = f"DATE_TRUNC(CURRENT_DATE(), WEEK({start.upper()}))"
        else:
            trunc = f"DATE_TRUNC(CURRENT_DATE(), {unit})"
        d = r["sql"] if r["type"] == "date" else f"DATE({r['sql']})"
        cond = (f"{d} >= DATE_ADD({trunc}, INTERVAL {first} {unit}) "
                f"AND {d} < DATE_ADD({trunc}, INTERVAL {last + 1} {unit})")
        if f.get("include_future") == "false":
            cond += f" AND {d} <= CURRENT_DATE()"
        if f.get("include_null") == "true":
            cond = f"{r['sql']} IS NULL OR ({cond})"
        return cond

    def _condition(self, f: dict, origin: str) -> str | None:
        """A Condition filter: keep the field's values for which a formula
        holds. A formula on totals is a step like Top N; a row formula on the
        field alone is an ordinary condition. Returns that condition, or None
        when a step was added."""
        if f.get("context") or origin in ("data source", "extract"):
            raise NotCompiled("TEK-T103", "a condition filter in context or on the data source")
        key = self.resolve(f["field"])
        by_entry = self._entry(f["by"]["name"])
        by_sql = self._row_sql(by_entry)
        if key["role"] != "dimension" or _uses_a_step(key["sql"]) or _uses_a_step(by_sql):
            raise NotCompiled("TEK-T103", "a condition filter this version does not migrate")
        if not by_entry["aggregate"]:
            own = self._entry(self.instances.get((f["field"]["datasource"], f["field"]["name"]), {})
                              .get("column") or split_instance(f["field"]["name"])[1])
            if not set(by_entry["fields"]) <= set(own["fields"]):
                raise NotCompiled("TEK-T103", "a condition on fields other than its own")
            return f"COALESCE({by_sql}, FALSE)"
        self.top_steps.append({"name": f"__top{len(self.top_steps) + 1}", "key": key["sql"],
                               "having": by_sql})
        return None

    def _top(self, f: dict, origin: str) -> None:
        """A Top N filter: worked out after context filters and before the
        other filters (DESIGN.md section 7.1), so it is a step of its own."""
        if f.get("context") or origin in ("data source", "extract"):
            raise NotCompiled("TEK-T103", "a Top N filter in context or on the data source")
        key = self.resolve(f["field"])
        by = self.resolve(f["by"])
        if key["role"] != "dimension" or by["role"] != "measure":
            raise NotCompiled("TEK-T103", "a Top N filter that does not rank a dimension by a total")
        if _uses_a_step(key["sql"]) or _uses_a_step(by["sql"]):
            raise NotCompiled("TEK-T103", "a Top N filter on a FIXED field")
        if f.get("count_parameter"):
            blank = self.blanks.get(f["count_parameter"])
            if blank is None:
                raise NotCompiled("TEK-T103", "a Top N filter whose count parameter is not translated")
            n = "({{" + blank + "}})"
            self.parameters.add(blank)
        else:
            n = str(int(f["count"]))
        highest_first = (f["direction"] == "DESC") == (f["end"] == "top")
        within = None
        if f.get("within"):
            # Ranked only among the values chosen on the General tab.
            w = f["within"]
            within, _ = self.filter_sql({"kind": w["kind"], "members": w["members"], "ranges": [],
                                         "field": f["field"]})
        self.top_steps.append({"name": f"__top{len(self.top_steps) + 1}", "key": key["sql"],
                               "by": by["sql"], "desc": highest_first, "n": n, "within": within})

    # -- the query --------------------------------------------------------------

    def build(self) -> dict:
        """The sheet's query. "sorters": the columns only its order, or its
        map, needs."""
        out = self._build()
        hidden = [c for c in out["columns"] if c.get("hides")]
        if hidden:
            out["columns"] = [c for c in out["columns"] if not c.get("hides")]
            out["sorters"] = [{"alias": c["alias"], "sorts": c.get("sorts"), "type": c["type"]} for c in hidden]
        return out

    # What resolving a field adds to the query, beside its SQL.
    _GATHERED = ("parameters", "fixed", "fixed_steps", "set_steps", "lod_steps", "top_steps", "totals", "part_steps")

    def _add_sorters(self, columns: list, taken: set, having: list) -> None:
        """A hidden column for each field the sheet sorts by a number it does
        not show, or one its marks do not add up to: that number for each of
        the field's values, from the rows."""
        related = _is_related(self.ds)
        for c, by, within in looks.unsorted(self.ws, columns, [self.ds], self.rows_only):
            if by.get("datasource") not in (None, self.ds["name"]):
                continue
            # A sorter given up leaves nothing behind: no step, no parameter.
            before = {k: copy.copy(getattr(self, k)) for k in self._GATHERED}
            try:
                r = self.resolve({"datasource": self.ds["name"], "name": by["name"]})
            except (rules.Untranslatable, NotCompiled):
                vars(self).update(before)
                continue
            each = {c["alias"], *within}
            whole = each == {d["alias"] for d in columns if d["role"] == "dimension"}
            sql = r["sql"]
            if r["role"] != "measure" or r["type"] not in rules.NUMERIC or rules.is_calc(sql) or related and not (
                    whole and tables_of(sql) and tables_of(sql) <= {t for m in columns if m["role"] == "measure"
                                                                    for t in tables_of(m["sql"])}) \
                    or len(self.totals) != len(before["totals"]):       # the sheet's own totals would be lost
                vars(self).update(before)
                continue
            if not whole:
                if having or _of_its_own_grain(sql):
                    vars(self).update(before)
                    continue
                sql = self._part_total(tuple(d["sql"] for d in columns if d["alias"] in each), sql)
            columns.append({"alias": alias_for("sort", taken), "field": by["name"], "column": "", "role": "measure",
                            "type": r["type"], "sql": sql, "label": "", "hides": "order", "sorts": c["alias"]})

    def _part_total(self, part: tuple, total: str) -> str:
        """A total over the rows of the marks that share some of their
        fields, from a step of its own."""
        name = self.part_steps.setdefault((part, total), f"__part{len(self.part_steps) + 1}")
        return f"ANY_VALUE(`{name}`.`{name}_v`)"

    def _columns(self) -> tuple:
        """The fields the chart shows, in shelf order. Measure Values stands
        for the measures it lists; Measure Names is which of them a value
        belongs to, so each listed measure is a column of its own.
        Gives the columns and the names taken."""
        ws = self.ws
        refs = list(ws["rows"]["fields"]) + list(ws["cols"]["fields"])
        for channel in CHANNEL_ORDER:
            for pane in ws["panes"]:
                refs += [e["field"] for e in pane["encodings"] if e["channel"] == channel]
        expanded = []
        for ref in refs:
            name = (ref or {}).get("name")
            if name == MEASURE_NAMES or name in maps_mod.GENERATED:
                continue        # which measure a value is; a map's own position
            if name == MEASURE_VALUES:
                if not ws.get("measure_values"):
                    raise NotCompiled("TEK-T102", "Measure Values with no list of measures")
                expanded += ws["measure_values"]
                continue
            expanded.append(ref)
        spread = any((r or {}).get("name") == MEASURE_VALUES for r in refs)
        refs = expanded
        if ws.get("measure_values") and not spread:
            # A Measure Names filter with the measures on the shelves: the
            # measures it does not list are hidden in Tableau, so left out.
            listed = {(m["datasource"], m["name"]) for m in ws["measure_values"]}
            on_axes = {(r["datasource"], r["name"]) for r in ws["rows"]["fields"] + ws["cols"]["fields"] if r}
            refs = [r for r in refs if not r or (r.get("datasource"), r.get("name")) not in on_axes
                    or (r.get("datasource"), r.get("name")) in listed
                    or self.resolve(r)["role"] != "measure"]
        seen, shown = set(), []
        for ref in refs:
            key = (ref.get("datasource"), ref.get("name")) if ref else None
            if key and key not in seen:
                seen.add(key)
                shown.append(ref)
        if not shown:
            raise NotCompiled("TEK-T102", "nothing on the shelves")

        columns, taken = [], set()
        for ref in shown:
            r = self.resolve(ref)
            inst = self.instances.get((ref["datasource"], ref["name"]))
            columns.append({"alias": alias_for(r["label"], taken), "field": ref["name"],
                            "column": inst["column"] if inst else split_instance(ref["name"])[1],
                            "role": r["role"], "type": r["type"], "sql": r["sql"],
                            "label": title_of(inst["derivation"] if inst else split_instance(ref["name"])[0],
                                              r["label"]),
                            "table_calc": r.get("table_calc")})
            if r.get("table"):
                columns[-1]["row_table"] = r["table"]
        return columns, taken

    def _place_filters(self, columns) -> tuple:
        """Each filter at its place in Tableau's order: before the FIXED steps, on
        the rows, on the totals, on the latest date, or a control's blank."""
        ws = self.ws
        base, rows, totals, filters, latest, controls = [], [], [], [], [], []
        sources = (
            [("data source", f) for f in self.ds["filters"]]
            + [("extract", f) for f in ((self.ds.get("extract") or {}).get("filters") or [])]
            + [("worksheet", f) for f in ws["filters"]]
            + [("shared", f) for f in ws.get("shared_filters", [])]
            + ([("page", {"kind": "include", "members": [ws["page"]["current"]], "ranges": [],
                          "field": ws["page"]["field"]})] if ws.get("page") else [])
        )
        for origin, f in sources:
            if (f.get("field") or {}).get("name") == MEASURE_NAMES:
                continue                # which measures to show, read above
            if f["kind"] == "condition":
                cond = self._condition(f, origin)
                ref = f.get("field") or {}
                filters.append({"field": ref.get("name"), "kind": "condition", "origin": origin,
                                "step": "top" if cond is None else "where", "applied": True,
                                "control": self._has_card(ref, origin)})
                if cond is not None:
                    rows.append(cond)
                if f.get("within"):
                    # The values chosen on the General tab, kept as well.
                    w = f["within"]
                    extra, _ = self.filter_sql({"kind": w["kind"], "members": w["members"],
                                                "ranges": w["ranges"], "field": f["field"]})
                    if extra is not None:
                        rows.append(extra)
                continue
            if f["kind"] == "in_set":
                # A set on the Filters shelf: its members.
                r = self.resolve(f["field"])
                if r["type"] != "boolean" or r["role"] != "dimension":
                    raise NotCompiled("TEK-T103", "a filter with no rule on a field that is not a set")
                step = "base" if origin in ("data source", "extract") or f.get("context") else "where"
                (base if step == "base" else rows).append(f"COALESCE({r['sql']}, FALSE)")
                filters.append({"field": (f.get("field") or {}).get("name"), "kind": "in_set", "origin": origin,
                                "step": step, "applied": True, "control": False})
                continue
            if f["kind"] == "tuples":
                cond = self._tuples(f)
                step = "base" if origin in ("data source", "extract") or f.get("context") else "where"
                (base if step == "base" else rows).append(cond)
                filters.append({"field": None, "kind": "tuples", "origin": origin, "step": step,
                                "applied": True, "control": False})
                continue
            if f["kind"] == "top":
                self._top(f, origin)
                ref = f.get("field") or {}
                filters.append({"field": ref.get("name"), "kind": "top", "origin": origin,
                                "step": "top", "applied": True,
                                "control": self._has_card(ref, origin)})
                continue
            if origin in ("data source", "extract"):
                if f.get("field") is None:
                    raise NotCompiled("TEK-T103", f"a {origin} filter with no field")
                if f["field"].get("datasource") is None:
                    # A data source's own filter names its field without the source.
                    f = dict(f, field=dict(f["field"], datasource=self.ds["name"]))
            late = self._late_filter(f, origin, columns)
            if late is not None:
                # A filter on a table calculation: last, over the marks.
                self._late.append(late)
                ref = f.get("field") or {}
                filters.append({"field": ref.get("name"), "kind": f["kind"], "origin": origin,
                                "step": "table calculation", "applied": True, "control": False})
                continue
            made = self._control(f, origin)
            if made is not None and not (f.get("context") and made["where"] == "total"):
                step = "base" if f.get("context") else "having" if made["where"] == "total" else "where"
                (base if step == "base" else totals if step == "having" else rows).append(made["sql"])
                controls.append(made)
                ref = f.get("field") or {}
                filters.append({"field": ref.get("name"), "kind": f["kind"], "origin": origin,
                                "step": step, "applied": True, "control": True,
                                "blank": made["blank"]})
                continue
            cond, where = self.filter_sql(f)
            step = "base" if origin in ("data source", "extract") or f.get("context") else \
                ("having" if where == "total" else "where")
            if step == "base" and where == "total":
                raise NotCompiled("TEK-T103", f"a {origin} filter on a total")
            ref = f.get("field") or {}
            filters.append({"field": ref.get("name"), "kind": f["kind"], "origin": origin,
                            "step": step, "applied": cond is not None,
                            "control": self._has_card(ref, origin)})
            if isinstance(cond, tuple):
                latest.append((step, cond[1]))
                continue
            if cond is not None:
                (base if step == "base" else rows if step == "where" else totals).append(cond)

        for c in ws.get("clicks") or []:
            # A click on another sheet: a dimension filter like any other.
            if c["datasource"] in ws["datasources"] and c["datasource"] != self.ds["name"]:
                continue
            try:
                r = self.resolve({"datasource": self.ds["name"], "name": c["name"]})
            except (rules.Untranslatable, NotCompiled):
                continue                # not a field of this sheet's data
            if r["role"] == "dimension" and r["type"] in clicks_mod.KINDS \
                    and not rules.is_calc(r["sql"]):
                rows.append(clicks_mod.condition(_atom(r["sql"]), r["type"], c["blank"]))
        return base, rows, totals, filters, latest, controls

    def _build(self) -> dict:
        columns, taken = self._columns()
        base, rows, totals, filters, latest, controls = self._place_filters(columns)
        if any(_uses_a_step(c) for c in base):
            # Tableau works out FIXED after context filters, so a context
            # filter cannot depend on one.
            raise NotCompiled("TEK-T103", "a context or data source filter on a FIXED field")
        if self._late and (_is_related(self.ds) or self.rows_only):
            raise NotCompiled("TEK-F020", "a filter on a table calculation, on tables related by "
                              "relationships or with Aggregate Measures off")
        self._add_sorters(columns, taken, totals)
        self._add_members(columns, taken)
        only = self._one_table(columns, base + rows + totals + [x for _, x in latest]) \
            if _is_related(self.ds) else None
        if _is_related(self.ds) and only is None:
            self._context = list(base)       # what a Top N is worked out after
            return self._related(columns, filters, base + rows, totals, latest, controls)
        # On relationships, a sheet whose every field is of one table reads
        # that table alone, as Tableau queries it: level of detail
        # expressions and all work as on any one table.
        src = only or source_sql(self.ds)
        dims = [c for c in columns if c["role"] == "dimension"]
        view = list(dict.fromkeys(c["sql"] for c in dims))
        self._partition_totals(columns, totals)
        built = self._finish_totals(view)        # names any more steps it needs
        mark = "\x00total"
        if any(mark in c for c in base + rows) \
                or any(mark in str(v) for st in self.top_steps + self.set_steps for v in st.values()):
            # A total of level of detail values depends on the marks, so it
            # cannot decide which rows there are.
            raise NotCompiled("TEK-T103", "a filter or a set on a total of a level of detail expression")

        for c in controls:
            del c["sql"], c["where"]
            if c["kind"] != "list":
                continue
            # The values the card offers: the field's values in the data,
            # after the filters before it, but not after its own.
            own = "{{" + c["blank"] + "}}"
            c["values_sql"] = (f"SELECT DISTINCT {c.pop('x')} AS `value`\nFROM {src}"
                               f"{_where([b for b in base if own not in b])}\n"
                               f"ORDER BY 1\nLIMIT {params_mod.MAX_CHOICES + 1}\n")

        for step, x in latest:
            # The newest value among the rows the earlier filters keep.
            cond = f"{x} = (SELECT MAX({x}) FROM {src}{_where(base)})"
            (base if step == "base" else rows).append(cond)

        def join_of(step: dict) -> str:
            return _join_step(step["name"], step["dimensions"])

        ctes = []
        for step in self.fixed_steps:
            nm, dims_ = step["name"], step["dimensions"]
            needs = "".join(join_of(x) for x in self.fixed_steps if x["name"] in step.get("needs", ()))
            if "each" in step:
                g = list(dict.fromkeys([*dims_, *step["grain"]]))
                picks = [f"{d} AS `{nm}_d{i}`" for i, d in enumerate(g, 1)] + [f"ANY_VALUE({step['each']}) AS `{nm}_e`"]
                ctes.append(f"`{nm}` AS (\nSELECT " + ", ".join(
                    [f"`{nm}_d{i}`" for i in range(1, len(dims_) + 1)] + [step["expression"].format(f"`{nm}_e`") + f" AS `{nm}_v`"])
                    + f"\nFROM (\nSELECT {', '.join(picks)}\nFROM {src}{needs}{_where(base)}"
                    + _group_by(g) + "\n)" + _group_by(dims_) + "\n)")
                continue
            sel = [f"{d} AS `{step['name']}_d{i}`" for i, d in enumerate(step["dimensions"], 1)]
            sel.append(f"{step['expression']} AS `{step['name']}_v`")
            group = _group_by(step["dimensions"])
            ctes.append(f"`{step['name']}` AS (\nSELECT {', '.join(sel)}\nFROM {src}{needs}"
                        f"{_where(base)}{group}\n)")

        for step in self.set_steps:
            nm = step["name"]
            if step["kind"] == "condition":
                keep = base + ([f"{step['key']} IS NOT NULL"] if step["null_out"] else [])
                ctes.append(f"`{nm}` AS (\nSELECT {step['key']} AS `{nm}_k`, TRUE AS `{nm}_in`\nFROM {src}"
                            f"{_where(keep)}\nGROUP BY 1\nHAVING COALESCE({step['condition']}, FALSE)\n)")
                continue
            ctes.append(
                f"`{nm}` AS (\nSELECT `{nm}_k`, TRUE AS `{nm}_in` FROM (\n"
                f"SELECT `{nm}_k`, ROW_NUMBER() OVER (ORDER BY `{nm}_v` {'DESC' if step['highest_first'] else 'ASC'} "
                f"NULLS LAST, `{nm}_k`) AS `{nm}_r`\n"
                f"FROM (\nSELECT {step['key']} AS `{nm}_k`, {step['by']} AS `{nm}_v`\nFROM {src}"
                f"{_where(base)}\nGROUP BY 1\n)\n)\nWHERE `{nm}_r` <= {step['n']}\n)")

        for step in self.top_steps:
            nm = step["name"]
            if "having" in step:
                ctes.append(f"`{nm}` AS (\nSELECT {step['key']} AS `{nm}_k`\nFROM {src}"
                            f"{_where(base)}\nGROUP BY 1\nHAVING COALESCE({step['having']}, FALSE)\n)")
                continue
            order = "DESC" if step["desc"] else "ASC"
            ctes.append(
                f"`{nm}` AS (\nSELECT `{nm}_k` FROM (\n"
                f"SELECT `{nm}_k`, ROW_NUMBER() OVER (ORDER BY `{nm}_v` {order} NULLS LAST, `{nm}_k`) AS `{nm}_r`\n"
                f"FROM (\nSELECT {step['key']} AS `{nm}_k`, {step['by']} AS `{nm}_v`\nFROM {src}"
                f"{_where(base + ([step['within']] if step.get('within') else []))}"
                f"\nGROUP BY 1\n)\n)\nWHERE `{nm}_r` <= {step['n']}\n)")

        joins = ""
        for step in self.top_steps:
            nm = step["name"]
            joins += f"\nINNER JOIN `{nm}`\n  ON {step['key']} IS NOT DISTINCT FROM `{nm}`.`{nm}_k`"
        for step in self.set_steps:
            nm = step["name"]
            joins += f"\nLEFT JOIN `{nm}`\n  ON {step['key']} IS NOT DISTINCT FROM `{nm}`.`{nm}_k`"
        joins += "".join(join_of(step) for step in self.fixed_steps)

        keep = base + rows
        for step in self.lod_steps:
            # INCLUDE and EXCLUDE: after the dimension filters, as in Tableau.
            nm = step["name"]
            sel = [f"{d} AS `{nm}_d{i}`" for i, d in enumerate(step["dimensions"], 1)]
            sel.append(f"{step['expression']} AS `{nm}_v`")
            group = _group_by(step["dimensions"])
            ctes.append(f"`{nm}` AS (\nSELECT {', '.join(sel)}\nFROM {src}{joins}{_where(keep)}{group}\n)")
        lod_joins = "".join(join_of(step) for step in self.lod_steps)
        total_joins = ""
        for (part, total), nm in self.part_steps.items():
            picks = [f"{d} AS `{nm}_d{i}`" for i, d in enumerate(part, 1)] + [f"{total} AS `{nm}_v`"]
            group = _group_by(part)
            ctes.append(f"`{nm}` AS (\nSELECT {', '.join(picks)}\nFROM {src}{joins}{_where(keep)}{group}\n)")
            total_joins += _join_step(nm, part)
        for t in built:
            # One value per grain row, then the total of those for each mark.
            nm, g = t["name"], t["grain"]
            picks = [f"{d} AS `{nm}_g{i}`" for i, d in enumerate(g, 1)]
            picks.append(f"ANY_VALUE({t['arg']}) AS `{nm}_v`")
            inner = (f"SELECT {', '.join(picks)}\n"
                     f"FROM {src}{joins}{lod_joins}{_where(keep)}"
                     + _group_by(g))
            outer = [f"`{nm}_g{g.index(v) + 1}` AS `{nm}_d{i}`" for i, v in enumerate(view, 1)]
            outer.append(f"{t['total'].format(f'`{nm}_v`')} AS `{nm}_v`")
            ctes.append(f"`{nm}` AS (\nSELECT {', '.join(outer)}\nFROM (\n{inner}\n){_group_by(view)}\n)")
            total_joins += _join_step(nm, view)

        steps = [str(v) for st in self.fixed_steps + self.top_steps + self.set_steps + self.lod_steps
                 for v in st.values()]
        if any(rules.is_calc(x) for x in base + rows + totals + steps):
            # Tableau filters on a table calculation last, over the marks.
            raise NotCompiled("TEK-F020", "a filter, a set or a level of detail expression "
                              "on a table calculation")
        if any(c["role"] == "dimension" and c.get("table_calc") for c in columns):
            raise NotCompiled("TEK-F020", "a table calculation used as a dimension")
        summed = self._totals(columns, taken, totals, built)     # while a table calculation is known as one
        self._percentages(columns)
        self._window(columns)
        if summed and any(re.search(r"\bOVER\b", c["sql"]) for c in columns):
            raise BugError("TEK-B002", "a total of a table calculation")
        inner, *outer = windows.layers([(c["alias"], c["sql"]) for c in columns])
        place = {name: str(i) for i, (name, _x) in enumerate(inner, 1)}
        select = _select(inner)
        if summed:
            # Which names a row is a total over, a bit for each dimension.
            select += ",\n  " + " + ".join(
                f"GROUPING({c['sql']})" + (f" * {2 ** i}" if i else "") for i, c in enumerate(dims)) \
                + f" AS `{summed['name']}`"
        sql = ("WITH " + ",\n".join(ctes) + "\n") if ctes else ""
        if self.rows_only:
            # One mark per row: no grouping; a filter on a measure is on its row.
            if self.top_steps or self.set_steps or self.lod_steps or built or any(
                    c.get("table_calc") for c in columns) or rules.is_calc(select):
                raise NotCompiled("TEK-T101", "a Top N, a set, a level of detail expression or a "
                                              "table calculation, with Aggregate Measures off")
            keep = keep + totals
            sql += f"SELECT\n  {select}\nFROM {src}{joins}{total_joins}{_where(keep)}\n"
            the_map = self._map(columns, sql)
            for c in columns:
                del c["sql"], c["column"]
            return {"sql": sql, "columns": columns, "filters": filters, "map": the_map,
                    "parameters": sorted(self.parameters), "rows_only": True,
                    "controls": sorted(controls, key=lambda c: c["blank"])}
        sql += f"SELECT\n  {select}\nFROM {src}{joins}{total_joins}{_where(keep)}"
        if summed:
            at = {c["alias"]: str(columns.index(c) + 1) for c in dims}
            sql += "\nGROUP BY GROUPING SETS (" + ", ".join(
                "(" + ", ".join(at[c["alias"]] for c in dims if c["alias"] not in off) + ")"
                for off in summed.pop("sets")) + ")"
        elif dims:
            sql += "\nGROUP BY " + ", ".join(place[c["alias"]] for c in dims)
        if totals:
            sql += "\nHAVING " + "\n  AND ".join(f"({c})" for c in totals)
        sql = _around(sql, outer)
        if dims:
            sql += "\nORDER BY " + ", ".join(str(columns.index(c) + 1) for c in dims)
        sql += "\n"
        for t in built:
            # Each mark has one row of its total: ANY_VALUE takes it.
            sql = sql.replace(t["mark"], f"ANY_VALUE(`{t['name']}`.`{t['name']}_v`)")
        if mark in sql:
            raise BugError("TEK-B002", "a total of a level of detail expression left unbuilt")
        if self._late:
            # Filters on table calculations: over the finished marks.
            shown = [c for c in columns if not c.get("hidden")]
            order = [str(shown.index(c) + 1) + " NULLS FIRST" for c in shown if c["role"] == "dimension"]
            sql = ("SELECT\n  " + ",\n  ".join(f"`{c['alias']}`" for c in shown) + f"\nFROM (\n{sql})\nWHERE "
                   + "\n  AND ".join(f"({c})" for c in self._late)
                   + (f"\nORDER BY {', '.join(order)}" if order else "") + "\n")
            columns[:] = shown
        the_map = self._map(columns, sql)

        for c in columns:
            del c["sql"], c["column"]
        return {"sql": sql, "columns": columns, "filters": filters, "map": the_map,
                "parameters": sorted(self.parameters),
                "controls": sorted(controls, key=lambda c: c["blank"])} \
            | ({"totals": summed} if summed else {})

    def _totals(self, columns: list, taken: set, having: list, built: list) -> dict | None:
        """The sheet's grand totals and subtotals: each is worked out from the
        rows, as Tableau's are, by grouping the same query without the names
        it is a total over (DESIGN.md 19, v0.41). None when it has none, or
        when they cannot be known this way (self.no_totals says why)."""
        dims = [c for c in columns if c["role"] == "dimension"]
        sides = total_sides(self.ws, dims)
        if not sides:
            return None
        using = {c["alias"]: self.instances[k]["total_using"] for c in columns if not c.get("hides")
                 for k in [(self.ds["name"], c["field"])] if self.instances.get(k, {}).get("total_using")}
        dropped = {a for side in sides for off in side for a in off}
        on_colour = {e["field"]["name"] for p in self.ws["panes"] for e in p["encodings"]
                     if e["channel"] == "color" and e["field"]}
        self.no_totals = (
            "with Aggregate Measures off" if self.rows_only
            else "of a table calculation" if any(c.get("table_calc") for c in columns) or self._late
            else "as a percentage" if self.ws.get("percentages")
            else "of a level of detail expression" if built or self.lod_steps
            else "with a filter on a total" if having
            else "on a map" if self.ws.get("map")
            else "worked out in a way not known here" if set(using.values()) - set(TOTAL_USING)
            else "of a constant" if any("`" not in c["sql"] for c in dims)
            else "of a field that is also on Color" if any(
                c["alias"] in dropped and c["field"] in on_colour for c in dims)
            else None)
        if self.no_totals:
            return None
        sets = [tuple(c["alias"] for c in dims if c["alias"] in a or c["alias"] in b)
                for a in sides[0] for b in sides[1]]
        out = {"name": alias_for("total_level", taken), "dims": [c["alias"] for c in dims],
               "sets": list(dict.fromkeys(sets))}
        if own := sorted({x[2] for x in self.ws.get("total_labels") or []}):
            out["called"] = own             # the author's words for them
        if using:
            out["using"] = {a: TOTAL_USING[u] for a, u in sorted(using.items())}
        return out


# "Total using", in the menu of a measure: over the marks and not the rows.
TOTAL_USING = {"Sum": "sum", "Avg": "avg", "Min": "min", "Max": "max"}


def total_sides(ws: dict, dims: list) -> tuple | None:
    """For each shelf, the names each of its totals is over: () for none, the
    whole shelf's for a grand total, those after a field for its subtotals.
    None when the sheet has no total to show."""
    want = ws.get("totals")
    if not want:
        return None
    by_field, out = {c["field"]: c["alias"] for c in dims}, []
    for side in ("rows", "cols"):
        on = [f["name"] for f in ws[side]["fields"] if f and f["name"] in by_field
              and f["name"].rsplit(":", 1)[-1] not in ("qk", "qi")]
        offs = [()] + [tuple(by_field[f] for f in on[i:]) for i in range(len(on) - 1, -1, -1)
                       if (want.get(side) if i == 0 else on[i - 1] in want.get("within", ()))]
        out.append(offs)
    return tuple(out) if len(out[0]) > 1 or len(out[1]) > 1 else None


def _over_measures(ws: dict) -> bool:
    """Whether a grand total adds a sheet's measures to each other: its shelf
    holds Measure Names and no other name."""
    return any((ws.get("totals") or {}).get(side) and [
        f["name"] for f in ws[side]["fields"] if f and f["name"].rsplit(":", 1)[-1] not in ("qk", "qi")
    ] == [MEASURE_NAMES] for side in ("rows", "cols"))


# --------------------------------------------------------------------------
# All worksheets
# --------------------------------------------------------------------------

SHARED = "\x00shared"


def _shortest(number: str) -> str:
    """A decimal number as the shortest text that is the same double, with
    no exponent; itself where there is none."""
    try:
        d = Decimal(repr(float(number)))
    except (ValueError, OverflowError):
        return number
    return format(d, "f") if d.is_finite() else number


def _controls(inv: dict) -> dict:
    """Worksheet -> {field: card mode}: the cards that change its filters.

    A card is one worksheet's filter (the zone names it), as in Tableau, so
    it changes that sheet alone. A filter shared by several sheets has one
    state, so its card, on any dashboard, changes every sheet that shares it:
    those its author chose ("Apply to selected worksheets") have a group in
    common, and those of all sheets are under the key SHARED. A card that
    names no sheet (an old workbook) is taken for each sheet on its dashboard."""
    out: dict = {SHARED: {}}
    group_of, together = {}, {}
    for ws in inv["worksheets"]:
        for f in ws.get("filters") or []:
            if f.get("group") and f.get("field"):
                k = (f["field"]["datasource"], f["field"]["name"])
                group_of[ws["name"], k] = f["group"]
                together.setdefault((k, f["group"]), []).append(ws["name"])
    for db in sorted(inv["dashboards"], key=lambda d: d["name"]):
        shown = [z["name"] for z in db["zones"] if z["type"] == "worksheet" and z.get("name")]
        for z in db["zones"]:
            if z["type"] != "filter" or not z.get("field"):
                continue
            k, mode = (z["field"]["datasource"], z["field"]["name"]), z.get("mode") or ""
            out[SHARED].setdefault(k, mode)
            for name in ([z["name"]] if z.get("name") else shown):
                for one in {name, *together.get((k, group_of.get((name, k))), ())}:
                    out.setdefault(one, {}).setdefault(k, mode)
    return out


def _file_name(name: str, taken: set) -> str:
    base = re.sub(r"[^\w\- ]+", "_", name, flags=re.UNICODE).strip(" ._") or "worksheet"
    base = re.sub(r"\s+", " ", base)[:80]
    out, n = base, 2
    while out.lower() in taken:
        out, n = f"{base} ({n})", n + 1
    taken.add(out.lower())
    return out + ".sql"


def _shown_refs(ws: dict) -> list:
    """The fields on the sheet's shelves, in the order Worksheet.build takes them."""
    refs = list(ws["rows"]["fields"]) + list(ws["cols"]["fields"])
    for channel in CHANNEL_ORDER:
        for pane in ws["panes"]:
            refs += [e["field"] for e in pane["encodings"] if e["channel"] == channel]
    out, seen = [], set()
    for r in refs:
        key = (r.get("datasource"), r.get("name")) if r else None
        if key and key not in seen and r["name"] != MEASURE_NAMES and r["name"] not in maps_mod.GENERATED:
            seen.add(key)
            out.append(r)
    return out


def _part(ws: dict, ds_name: str, rows: list, instances: list) -> dict:
    """The sheet as one data source sees it: its own fields, filters and
    pages; for a secondary source, its links and fields on Rows alone."""
    def mine(r):
        return bool(r) and r.get("datasource") == ds_name
    part = dict(ws)
    part.update(
        rows={"fields": rows, "text": "", "operators": []},
        cols={"fields": [], "text": "", "operators": []},
        panes=[dict(p, encodings=[]) for p in ws["panes"]] or [{"encodings": []}],
        filters=[f for f in ws["filters"] if mine(f.get("field"))],
        shared_filters=[f for f in ws.get("shared_filters", []) if mine(f.get("field"))],
        instances=list(ws["instances"]) + instances, datasources=[ds_name], blend=None,
        page=ws.get("page") if ws.get("page") and mine(ws["page"]["field"]) else None,
        sorts=[], measure_values=None, percentages=None, totals=None, clicks=None)
    return part


def _blend_shown(ws: dict, primary: str) -> tuple:
    """The fields a blended sheet shows, Measure Values as the measures it
    lists, and those of them that are the primary source's; or why the
    sheet cannot be blended here."""
    if ws.get("aggregated") is False:
        raise NotCompiled("TEK-T101", "a blend, with Aggregate Measures off")
    if ws.get("percentages"):
        raise NotCompiled("TEK-F020", "percentages, on blended data")
    shown = _shown_refs(ws)
    values = ws.get("measure_values") or []
    if any(r["name"] == MEASURE_VALUES for r in shown):
        # Measure Values: each measure it lists is a column, from its own source.
        if not values:
            raise NotCompiled("TEK-T102", "Measure Values with no list of measures")
        at = next(i for i, r in enumerate(shown) if r["name"] == MEASURE_VALUES)
        shown = shown[:at] + [m for m in values if m not in shown] + shown[at + 1:]
    elif values:
        raise NotCompiled("TEK-F013", "a Measure Names filter on blended data")
    p_values = [m for m in values if m["datasource"] == primary]
    if ws.get("page") and ws["page"]["field"].get("datasource") != primary:
        raise NotCompiled("TEK-F013", "pages of a secondary data source's field")
    for f in ws["filters"] + ws.get("shared_filters", []):
        if (f.get("field") or {}).get("datasource") not in (primary, None, "Parameters") \
                and f["kind"] not in ("include", "exclude", "range", "relative_date"):
            raise NotCompiled("TEK-F013", f"a {f['kind']} filter on a secondary data source's field")
    return shown, p_values


def _blend_primary(ws: dict, primary: str, p_values: list) -> dict:
    """The sheet with the primary source's own fields alone, laid out as
    the sheet lays them out."""
    def keep(r):
        return bool(r) and (r["datasource"] == primary or (r["name"] == MEASURE_VALUES and p_values))
    return dict(ws, blend=None, totals=None, datasources=[primary], measure_values=p_values or None,
                rows=dict(ws["rows"], fields=[r for r in ws["rows"]["fields"] if keep(r)]),
                cols=dict(ws["cols"], fields=[r for r in ws["cols"]["fields"] if keep(r)]),
                panes=[dict(p, encodings=[e for e in p["encodings"] if (e["field"] or {}).get("datasource")
                                          in (primary, None)]) for p in ws["panes"]],
                filters=[f for f in ws["filters"]
                         if (f.get("field") or {}).get("datasource") in (primary, None, "Parameters")],
                shared_filters=[f for f in ws.get("shared_filters", [])
                                if (f.get("field") or {}).get("datasource") in (primary, None, "Parameters")])


def _blend_links(ws: dict, other: str, mine: list, p_dims: dict) -> tuple:
    """A secondary source on a blended sheet: its active links, the fields
    its own query has (the links first), their instances, and the
    dimensions shown as ATTR, by the field that stands for each."""
    b = ws["blend"]
    over = b.get("overrides") or {}
    off = {r["name"] for r in over.get("exclude", []) if r["datasource"] == other}
    on = {r["name"] for r in over.get("include", []) if r["datasource"] == other}
    links = [pr for pr in b.get("pairs", []) if pr["secondary"]["datasource"] == other
             and pr["primary"] in p_dims and pr["secondary"]["column"] not in off]
    if on - {pr["secondary"]["column"] for pr in links}:
        # A link switched on by hand for a field not on the sheet: Tableau
        # blends at that finer level and totals back up.
        raise NotCompiled("TEK-F013", "a blend link switched on for a field not on the sheet")
    if not links:
        raise NotCompiled("TEK-F013", "a secondary data source with no active link")
    link_refs, link_inst = [], []
    for pr in links:
        sref = {"datasource": other, "name": pr["secondary"]["name"]}
        link_refs.append(sref)
        link_inst.append({"datasource": other, "name": sref["name"], "column": pr["secondary"]["column"],
                          "derivation": pr["secondary"]["derivation"] or "None"})
    linked = {(x["datasource"], x["name"]) for x in link_refs}
    rows, attr = list(link_refs), {}
    for r in mine:
        if (r["datasource"], r["name"]) in linked:
            continue
        inst = next((i for i in ws["instances"] if (i["datasource"], i["name"]) == (r["datasource"], r["name"])),
                    None)
        if inst is not None and inst.get("derivation") in (None, "None") and inst["name"].startswith("none:"):
            # A secondary source's dimension: Tableau shows its value
            # when the mark has one, else "*" (ATTR).
            a = {"datasource": other, "name": "attr:" + inst["name"][len("none:"):]}
            link_inst.append({"datasource": other, "name": a["name"], "column": inst["column"],
                              "derivation": "Attribute"})
            attr[(a["datasource"], a["name"])] = r
            r = a
        rows.append(r)
    return links, rows, link_inst, attr


def _blend(ws: dict, datasources: dict, fields: dict, controls: dict, blanks: dict, shared: dict) -> dict:
    """A blend (DESIGN.md 7.6). The primary data source's marks, as if the
    sheet showed its fields alone; each secondary source's fields totalled
    at its active links; the secondary values joined to the marks on the
    links. A link is active when its primary field is a dimension of the
    view; a sheet whose secondary source has none fails in Tableau too."""
    b = ws["blend"]
    primary = b["primary"]
    shown, p_values = _blend_shown(ws, primary)
    p = Worksheet(_blend_primary(ws, primary, p_values), datasources[primary], fields, controls, blanks, shared).build()
    if p.get("map"):
        raise NotCompiled("TEK-F024", "a map of blended data")
    p_dims = {c["field"]: c for c in p["columns"] if c["role"] == "dimension"}

    taken, out_cols, joins, picks = set(), [], [], {}
    for c in p["columns"]:
        picks[(primary, c["field"])] = (f"`__p`.`{c['alias']}`", c)
    parameters, filters, made = set(p["parameters"]), list(p["filters"]), list(p["controls"])
    for n, other in enumerate(b["secondaries"], 1):
        mine = [r for r in shown if r["datasource"] == other]
        if not mine:
            continue
        links, rows, link_inst, attr = _blend_links(ws, other, mine, p_dims)
        s = Worksheet(_part(ws, other, rows, link_inst), datasources[other], fields, controls, blanks,
                      shared).build()
        s_cols = s["columns"]
        if any(c["role"] == "dimension" for c in s_cols[len(links):]):
            raise NotCompiled("TEK-F013", "a dimension of a secondary data source that is not a link")
        if rules.is_calc(s["sql"]) or " OVER (" in s["sql"]:
            raise NotCompiled("TEK-F020", "a table calculation on a secondary data source")
        al = f"__s{n}"
        on = " AND ".join(f"`__p`.`{p_dims[pr['primary']]['alias']}` = `{al}`.`{sc['alias']}`"
                          for pr, sc in zip(links, s_cols))
        joins.append(f"LEFT JOIN (\n{s['sql']}) AS `{al}`\n  ON {on}")
        for c in s_cols[len(links):]:
            was = attr.get((other, c["field"]))
            if was is not None:
                c = dict(c, field=was["name"], role="dimension")
            picks[(other, c["field"])] = (f"`{al}`.`{c['alias']}`", c)
        parameters |= set(s["parameters"])
        filters += s["filters"]
        made += s["controls"]

    select = []
    for r in shown:
        got = picks.get((r["datasource"], r["name"]))
        if got is None:
            continue
        expr, c = got
        col = {k: v for k, v in c.items() if k != "alias"}
        col["alias"] = alias_for(c["alias"], taken)
        out_cols.append(col)
        select.append(f"{expr} AS `{col['alias']}`")
    for key, (expr, c) in picks.items():
        if key[0] == primary and not any(oc["field"] == c["field"] for oc in out_cols):
            # The primary source's own columns the shelves name otherwise
            # (a field on Detail, say): kept, after the others.
            col = {k: v for k, v in c.items() if k != "alias"}
            col["alias"] = alias_for(c["alias"], taken)
            out_cols.append(col)
            select.append(f"{expr} AS `{col['alias']}`")
    dims = [i for i, c in enumerate(out_cols, 1) if c["role"] == "dimension"]
    sql = ("SELECT\n  " + ",\n  ".join(select) + f"\nFROM (\n{p['sql']}) AS `__p`\n" + "\n".join(joins)
           + (("\nORDER BY " + ", ".join(f"{i} NULLS FIRST" for i in dims)) if dims else "") + "\n")
    return {"sql": sql, "columns": out_cols, "filters": filters, "map": None,
            "parameters": sorted(parameters),
            "controls": sorted({c["blank"]: c for c in made}.values(), key=lambda c: c["blank"]),
            "blend": {"primary": primary, "secondaries": [o for o in b["secondaries"]]}}


def _without_mixed(ds: dict, unions: dict) -> dict:
    """The data source with, on each table of a union, the columns the
    union leaves out (the catalogue's "unions")."""
    mine = unions.get(ds["name"])
    if not mine:
        return ds
    ds = copy.deepcopy(ds)
    for key, rel, _union in stored(ds["connection"]["relation"]):
        if mine.get(key):
            rel["left_out"] = mine[key]
    return ds


def _with_parameters(ds: dict, parameters: dict) -> dict:
    """The data source with each custom SQL query decoded once, its
    parameters as filter blanks. A query that cannot be keeps its reason,
    given to each worksheet that reads it."""
    if not any(r.get("type") == "text" and custom_sql_parameters(r.get("sql_raw"))
               for r in _all_relations(ds["connection"]["relation"])):
        return ds
    ds = copy.deepcopy(ds)
    for r in _all_relations(ds["connection"]["relation"]):
        if r.get("type") == "text":
            try:
                r["sql"] = decode_custom_sql(r.get("sql_raw") or "", parameters)
            except NotCompiled as e:
                r["sql_error"] = (e.code, e.detail)
    return ds


def _all_relations(rel: dict | None) -> list:
    """Every relation in a source, nested ones too: joins, pivots,
    relationships."""
    if not rel:
        return []
    return [rel] + [x for r in rel.get("relations") or [] for x in _all_relations(r)]


def build_queries(inv: dict, cat: dict) -> dict:
    parameters = {p["name"]: rules.Parameter(blank=p["blank"], kind=p["type"])
                  for p in cat.get("parameters", [])}
    datasources = {ds["name"]: _with_parameters(_without_mixed(ds, cat.get("unions") or {}), parameters)
                   for ds in inv["datasources"]}
    fields = {(e["datasource"], e["column"]): e for e in cat["fields"]}
    status = {w["name"]: w for w in cat["worksheets"]}
    controls = _controls(inv)
    blanks = {p["name"]: p["blank"] for p in cat.get("parameters", [])}
    in_sql_of = {name: "{{" + p.blank + "}}" for name, p in parameters.items()}

    def compiled(ws: dict) -> dict:
        if ws.get("blend"):
            sheet = None
            built = _blend(ws, datasources, fields, controls.get(ws["name"], {}), blanks, controls[SHARED])
        elif len(ws["datasources"]) != 1:
            raise NotCompiled("TEK-T102", "more than one data source")
        else:
            sheet = Worksheet(ws, datasources[ws["datasources"][0]], fields, controls.get(ws["name"], {}),
                              blanks, controls[SHARED])
            built = sheet.build()
        if "totals" not in built and total_sides(
                ws, [c for c in built["columns"] if c["role"] == "dimension"]):
            built["totals_left_out"] = (sheet and sheet.no_totals) or "on blended or related tables"
        elif _over_measures(ws):
            built["totals_left_out"] = "across Measure Names"
        return built

    out, taken = [], set()
    for ws in sorted(inv["worksheets"], key=lambda w: w["name"]):
        entry = {"name": ws["name"], "status": "not_compiled", "file": None, "sql": None,
                 "columns": [], "filters": [], "parameters": [], "controls": [], "map": None,
                 "reason": None}
        translated = status.get(ws["name"], {}).get("status") == "translated"
        if ws["parse_status"] != "ok" or not translated:
            entry["status"] = "skipped"
            why = next(iter(status.get(ws["name"], {}).get("reasons") or []), None)
            if why:
                entry["reason"] = _reason(why["code"], why["detail"])
            out.append(entry)
            continue
        try:
            built = compiled(ws)
            # A parameter of custom SQL is in the query's text, not in any
            # field: it is one of the query's parameters all the same.
            from_sql = {n for d in ws["datasources"]
                        for r in _all_relations(datasources[d]["connection"]["relation"])
                        if r.get("type") == "text" for n in custom_sql_parameters(r.get("sql_raw"))}
            built["parameters"] = sorted(set(built["parameters"]) | {
                n for n in from_sql if n in parameters and in_sql_of[n] in built["sql"]})
            entry.update(status="compiled", file=_file_name(ws["name"], taken), **built)
        except (rules.Untranslatable, NotCompiled) as e:
            entry["reason"] = _reason(e.code, e.detail)
        out.append(entry)

    # The sheets a click filters, once it is known what each sheet shows.
    done, sheets = {w["name"]: w for w in out if w["status"] == "compiled"}, {w["name"]: w for w in inv["worksheets"]}
    clicks = clicks_mod.plan(inv, done, lambda sheet, field: next(
        (r["datasource"] for r in _shown_refs(sheets[sheet]) if r["name"] == field), sheets[sheet]["datasources"][0]))
    for name in sorted({t for c in clicks for t in c["wants"]} & set(done)):
        try:
            done[name].update({k: v for k, v in compiled(dict(sheets[name], clicks=[
                w for c in clicks for w in c["wants"].get(name, [])])).items() if k != "parameters"})
        except (rules.Untranslatable, NotCompiled):
            pass                        # it stays as it was, and its card says so
    clicks = clicks_mod.settle(clicks, done)

    statuses = [w["status"] for w in out]
    return {
        **({"clicks": clicks} if clicks else {}),
        "schema_version": QUERIES_SCHEMA_VERSION,
        "tool_version": TOOL_VERSION,
        "source": inv["source"],
        "worksheets": out,
        "summary": {k: statuses.count(k) for k in ("compiled", "not_compiled", "skipped")}
                   | {"total": len(out)},
    }

