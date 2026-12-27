"""Stage 3, tier 1: turn a Tableau formula into a BigQuery expression by rules.

Every rule works from the types of its arguments, which come from the
warehouse (schema.json), not from the formula text alone. A formula the rules
do not cover raises Untranslatable with a catalogue code. Nothing is guessed.

Where Tableau gives NULL and BigQuery raises an error, the rule uses a form
that gives NULL (DESIGN.md principle 7).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import calc
from .parse import OBJECT_ID, WEEKDAYS

NUMERIC = ("integer", "real", "decimal")
TEMPORAL = ("date", "datetime", "timestamp")      # in order of widening
# The prefix of BigQuery's function for each kind of date: DATE_TRUNC and so on.
TYPE_PREFIX = {"date": "DATE", "datetime": "DATETIME", "timestamp": "TIMESTAMP"}

# BigQuery column types this version reads.
WAREHOUSE_KINDS = {
    "STRING": "string", "INT64": "integer", "INTEGER": "integer",
    "FLOAT64": "real", "FLOAT": "real", "NUMERIC": "decimal",
    "BIGNUMERIC": "decimal", "DECIMAL": "decimal", "BIGDECIMAL": "decimal",
    "BOOL": "boolean", "BOOLEAN": "boolean", "DATE": "date",
    "DATETIME": "datetime", "TIMESTAMP": "timestamp",
}
# Tableau's own name for a column's type -> the warehouse kinds it fits as is.
TABLEAU_FITS = {
    "string": ("string",), "integer": ("integer",),
    "real": ("real", "decimal", "integer"), "boolean": ("boolean",),
    "date": ("date",), "datetime": ("datetime", "timestamp"),
}
PARAMETER_KINDS = {"string": "string", "integer": "integer", "real": "real",
                   "boolean": "boolean", "date": "date", "datetime": "datetime"}

DATE_PARTS = ("year", "quarter", "month", "week", "day")
TIME_PARTS = ("hour", "minute", "second")
# Functions whose first argument names a part of a date.
PART_FUNCTIONS = frozenset({"DATETRUNC", "DATEPART", "DATENAME", "DATEADD", "DATEDIFF"})
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_ISO_DATETIME = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}")


# A table calculation is a window over the view's marks. Its partition and
# its order depend on the view, so the catalogue writes these markers and
# stage 4 fills them in for each worksheet (DESIGN.md 7.4).
TC_PART = "\x00tcpart"
TC_ORDER = "\x00tcorder"
# The fields a table calculation moves along, as a tie-break after an
# ORDER BY of its own (", `a` ASC NULLS FIRST"), or nothing.
TC_THEN = "\x00tcthen"
# TOTAL() of a total that cannot be added up from the marks' own, such as a
# distinct count: worked out from the rows of the partition. The total goes
# between the two.
TC_TOTAL, TC_END = "\x00tctotal", "\x00tcend"
_TC_MARK = re.compile("\x00tc(?:part|order|then|total)(?!<)")


def is_calc(sql: str) -> bool:
    """Whether an expression holds a table calculation still to be placed."""
    return "\x00tc" in sql


def tagged(sql: str, name: str) -> str:
    """A table calculation used by another, its markers signed with its
    name: each may move along fields of its own. Those of the calculations
    it uses itself are signed already."""
    return _TC_MARK.sub(lambda m: f"{m.group()}<{name.encode().hex()}>", sql)


# The aggregate each total becomes inside TOTAL(): the total over the
# partition, worked out from the marks' own totals.
TOTAL_OF = {"SUM({})": "SUM({}) OVER ({p})", "COUNT({})": "SUM({}) OVER ({p})",
            "MIN({})": "MIN({}) OVER ({p})", "MAX({})": "MAX({}) OVER ({p})"}


class Untranslatable(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code} {detail}".strip())
        self.code = code
        self.detail = detail


def percentile_sql(share: str) -> str:
    """The template of an exact percentile, between the two values nearest to
    it as Tableau's is. BigQuery has none that is a total like SUM, so it is
    read from the sorted list of the values."""
    at = f"({share} * (COUNT({{0}}) - 1))"
    values = "ARRAY_AGG({0} IGNORE NULLS ORDER BY {0})"
    low, high = (f"{values}[SAFE_OFFSET(CAST({way}{at} AS INT64))]" for way in ("FLOOR", "CEIL"))
    return f"({low} + ({high} - {low}) * ({at} - FLOOR{at}))"


MEDIAN = percentile_sql("0.5")


@dataclass(frozen=True)
class Sql:
    text: str
    kind: str            # string integer real decimal boolean date datetime timestamp null
    agg: bool = False    # the value is a total over rows
    atom: bool = True    # can sit inside a larger expression without brackets
    const: bool = False  # holds no column


@dataclass
class Context:
    """What one catalogue entry gathers while it is translated."""
    fixed: list = field(default_factory=list)
    parameters: set = field(default_factory=set)
    columns: dict = field(default_factory=dict)
    functions: set = field(default_factory=set)
    uses_clock: bool = False
    stack: list = field(default_factory=list)
    in_lod: str = ""            # inside one: "FIXED", or another kind of place
    row_level: bool = False     # a column is used outside any LOD expression
    in_total: bool = False      # inside TOTAL(): totals become totals over the partition


@dataclass(frozen=True)
class Column:
    sql: str             # the quoted reference
    kind: str
    warehouse_type: str


@dataclass(frozen=True)
class Parameter:
    blank: str           # the name of the dashboard filter blank
    kind: str


def parameter_sql(par: Parameter) -> str:
    """A parameter as a value in SQL: its filter blank, written so that what
    the page puts in the blank is read as one value of the parameter's type.
    Formulas and custom SQL both use this, so a parameter reads the same
    wherever it appears."""
    blank = "{{" + par.blank + "}}"
    if par.kind == "string":
        return f"'{blank}'"
    if par.kind == "date":
        return f"DATE '{blank}'"
    if par.kind == "datetime":
        return f"DATETIME '{blank}'"
    if par.kind == "integer":
        # A whole number stays whole: the dashboard's rule can only say "a
        # number", so anyone could send 2.5. Tableau never would, so the
        # decimals are cut off here.
        return f"SAFE_CAST(TRUNC({blank}) AS INT64)"
    # A number or a boolean is bracketed, so a negative value cannot join
    # the operator before it into something else.
    return f"({blank})"


def quote_identifier(name: str) -> str:
    if not name or "`" in name or "\\" in name or "\n" in name:
        raise Untranslatable("TEK-T004", "a column name that cannot be quoted")
    return f"`{name}`"


def quote_string(value: str) -> str:
    out = value.replace("\\", "\\\\").replace("'", "\\'")
    out = out.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f"'{out}'"


def week_number(sql: str, kind: str, start: str) -> str:
    """Tableau's week number: week 1 is the week holding 1 January, each
    week starting on the data source's first day. BigQuery's WEEK(day)
    numbers the days before the first such day as week 0, so 1 is added in
    a year that does not begin on that day."""
    d = sql if kind == "date" else f"DATE({sql})"
    unit = f"WEEK({start.upper()})"
    return (f"(EXTRACT({unit} FROM {d}) + "
            f"IF(EXTRACT({unit} FROM DATE_TRUNC({d}, YEAR)) = 1, 0, 1))")


def b(x: Sql) -> str:
    """The expression, in brackets if it needs them."""
    return x.text if x.atom else f"({x.text})"


def _widen(x: Sql, kind: str) -> Sql:
    """A date as a datetime or timestamp at midnight, as Tableau compares them."""
    if x.kind == kind or x.kind == "null" or kind not in TEMPORAL:
        return x
    fn = "DATETIME" if kind == "datetime" else "TIMESTAMP"
    return Sql(f"{fn}({x.text})", kind, x.agg, True, x.const)


def common_kind(items: list, what: str) -> str:
    kinds = {x.kind for x in items} - {"null"}
    if not kinds:
        return "null"
    if len(kinds) == 1:
        return kinds.pop()
    if kinds <= set(NUMERIC):
        return "real" if "real" in kinds else "decimal"
    if kinds <= set(TEMPORAL):
        return max(kinds, key=TEMPORAL.index)
    raise Untranslatable("TEK-T003", f"{what}: {' and '.join(sorted(kinds))}")


def together(items: list, what: str) -> tuple[list, str]:
    kind = common_kind(items, what)
    return [_widen(x, kind) for x in items], kind


def _fields_of(node) -> set:
    """The fields a formula reads row by row: not its parameters, nor what
    is inside a FIXED expression."""
    if isinstance(node, calc.Field):
        return set() if node.qualifier == "Parameters" else {node.name}
    if isinstance(node, calc.Lod) and node.kind == "FIXED":
        return set()
    if isinstance(node, tuple):
        return set().union(*map(_fields_of, node))
    return set().union(*(_fields_of(v) for v in vars(node).values())) if hasattr(node, "__dict__") else set()


def mixing(items: list) -> bool:
    """One result for the group: a total, or a row value. Never both."""
    aggs = [x for x in items if x.agg]
    rows = [x for x in items if not x.agg and not x.const]
    if aggs and rows:
        raise Untranslatable("TEK-T005", "a total mixed with a row value")
    return bool(aggs)


def literal_int(node) -> int | None:
    if isinstance(node, calc.Num) and node.text.isdigit():
        return int(node.text)
    if isinstance(node, calc.Unary) and node.op == "-":
        inner = literal_int(node.arg)
        return -inner if inner is not None else None
    return None


# Tableau's DATEPARSE patterns (ICU) as BigQuery's (strftime). Only the
# letters whose meaning is the same in both; anything else is refused.
ICU = {"yyyy": "%Y", "yy": "%y", "y": "%Y", "MMMM": "%B", "MMM": "%b", "MM": "%m", "M": "%m",
       "dd": "%d", "d": "%d", "HH": "%H", "H": "%H", "hh": "%I", "h": "%I", "mm": "%M", "m": "%M",
       "ss": "%S", "s": "%S", "a": "%p", "EEEE": "%A", "EEE": "%a"}


def icu_to_strftime(pattern: str) -> str | None:
    out, i = [], 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "'":
            j = pattern.find("'", i + 1)
            if j < 0:
                return None
            out.append(pattern[i + 1:j].replace("%", "%%") if j > i + 1 else "'")
            i = j + 1
            continue
        if ch.isalpha():
            j = i
            while j < len(pattern) and pattern[j] == ch:
                j += 1
            code = ICU.get(pattern[i:j])
            if code is None:
                return None
            out.append(code)
            i = j
            continue
        out.append("%%" if ch == "%" else ch)
        i += 1
    return "".join(out)


class Translator:
    """Translates the formulas of one data source."""

    def __init__(self, columns: dict, formulas: dict, parameters: dict,
                 week_start: str | None = None):
        self.columns = columns          # field name -> Column
        self.formulas = formulas        # field name -> formula text
        self.parameters = parameters    # parameter name -> Parameter
        self.week_start = week_start if week_start in WEEKDAYS else None

    # -- entry points ---------------------------------------------------------

    def field(self, name: str, ctx: Context) -> Sql:
        """The expression for one field of the data source."""
        if name in self.formulas:
            if name in ctx.stack:
                raise Untranslatable("TEK-T002", "a field that refers to itself")
            try:
                tree = calc.parse(self.formulas[name])
            except calc.FormulaError as e:
                raise Untranslatable("TEK-T002", str(e)) from None
            ctx.stack.append(name)
            try:
                out = self.expr(tree, ctx)
            finally:
                ctx.stack.pop()
            return Sql(out.text, out.kind, out.agg, out.atom, out.const)
        col = self.columns.get(name)
        if col is None:
            raise Untranslatable("TEK-T004", name)
        if isinstance(col, Untranslatable):
            raise col           # why this column could not be resolved
        ctx.columns[name] = col
        ctx.row_level = True
        return Sql(col.sql, col.kind)

    # -- the tree ---------------------------------------------------------------

    def expr(self, node, ctx: Context) -> Sql:
        if isinstance(node, calc.Num):
            return Sql(node.text, "integer" if node.text.isdigit() else "real", const=True)
        if isinstance(node, calc.Str):
            return Sql(quote_string(node.value), "string", const=True)
        if isinstance(node, calc.Bool):
            return Sql("TRUE" if node.value else "FALSE", "boolean", const=True)
        if isinstance(node, calc.Null):
            return Sql("NULL", "null", const=True)
        if isinstance(node, calc.DateLit):
            return self._date_literal(node)
        if isinstance(node, calc.Field):
            return self._field(node, ctx)
        if isinstance(node, calc.Unary):
            return self._unary(node, ctx)
        if isinstance(node, calc.Binary):
            return self._binary(node, ctx)
        if isinstance(node, calc.In):
            return self._in(node, ctx)
        if isinstance(node, calc.If):
            return self._if(node, ctx)
        if isinstance(node, calc.Case):
            return self._case(node, ctx)
        if isinstance(node, calc.Lod):
            return self._lod(node, ctx)
        if isinstance(node, calc.Call):
            return self._call(node, ctx)
        raise Untranslatable("TEK-T002", "a part of the formula that was not read")

    def _date_literal(self, node) -> Sql:
        if _ISO_DATE.fullmatch(node.text):
            return Sql(f"DATE '{node.text}'", "date", const=True)
        if _ISO_DATETIME.fullmatch(node.text):
            return Sql(f"DATETIME '{node.text.replace('T', ' ')}'", "datetime", const=True)
        raise Untranslatable("TEK-T005", "a date written in a form that depends on the locale")

    def _field(self, node, ctx: Context) -> Sql:
        if node.qualifier == "Parameters":
            par = self.parameters.get(node.name)
            if par is None:
                raise Untranslatable("TEK-T004", "a parameter that is not in the workbook")
            ctx.parameters.add(node.name)
            return Sql(parameter_sql(par), par.kind, const=True)
        if node.qualifier == OBJECT_ID:
            raise Untranslatable("TEK-T005", "a table used outside COUNT")
        if node.qualifier is not None:
            raise Untranslatable("TEK-T005", "a field from another data source")
        out = self.field(node.name, ctx)
        if ctx.stack and is_calc(out.text):
            out = Sql(tagged(out.text, node.name), out.kind, out.agg, out.atom, out.const)
        return out if out.atom else Sql(f"({out.text})", out.kind, out.agg, True, out.const)

    def _unary(self, node, ctx: Context) -> Sql:
        x = self.expr(node.arg, ctx)
        if node.op == "NOT":
            self._need(x, ("boolean",), "NOT")
            return Sql(f"NOT {b(x)}", "boolean", x.agg, False, x.const)
        self._need(x, NUMERIC, "a minus sign")
        if x.const and x.atom and x.text[:1].isdigit():
            return Sql(f"-{x.text}", x.kind, const=True)
        return Sql(f"-{b(x)}", x.kind, x.agg, False, x.const)

    def _binary(self, node, ctx: Context) -> Sql:
        op = node.op
        left, right = self.expr(node.left, ctx), self.expr(node.right, ctx)
        agg = mixing([left, right])
        const = left.const and right.const

        if op in ("AND", "OR"):
            self._need(left, ("boolean",), op)
            self._need(right, ("boolean",), op)
            return Sql(f"{b(left)} {op} {b(right)}", "boolean", agg, False, const)

        if op in ("=", "!=", "<", ">", "<=", ">="):
            (left, right), _ = together([left, right], "a comparison")
            return Sql(f"{b(left)} {op} {b(right)}", "boolean", agg, False, const)

        if op == "%":
            # Tableau's modulo of whole numbers: the sign of the first, as MOD;
            # NULL for a modulo by zero, where BigQuery raises an error.
            self._need(left, ("integer", "null"), "%")
            self._need(right, ("integer", "null"), "%")
            return Sql(f"IF({b(right)} = 0, NULL, MOD({left.text}, {right.text}))", "integer",
                       agg, True, const)
        if op == "^":
            self._need(left, NUMERIC, op)
            self._need(right, NUMERIC, op)
            return Sql(f"SAFE.POW({left.text}, {right.text})", "real", agg, True, const)

        lk, rk = left.kind, right.kind
        if op == "/":
            self._need(left, NUMERIC, "a division")
            self._need(right, NUMERIC, "a division")
            kind = "real" if "real" in (lk, rk) or {lk, rk} <= {"integer", "null"} else "decimal"
            # Tableau gives NULL for a division by zero. BigQuery raises an error.
            return Sql(f"SAFE_DIVIDE({left.text}, {right.text})", kind, agg, True, const)

        if op == "+" and lk == "string" and rk in ("string", "null"):
            return Sql(f"CONCAT({left.text}, {right.text})", "string", agg, True, const)
        if op == "+" and lk == "null" and rk == "string":
            return Sql(f"CONCAT({left.text}, {right.text})", "string", agg, True, const)

        if op in ("+", "-") and lk in TEMPORAL and rk == "integer":
            return self._shift_days(left, right, op, agg)
        if op == "+" and lk == "integer" and rk in TEMPORAL:
            return self._shift_days(right, left, op, agg)
        if op == "-" and lk == "date" and rk == "date":
            return Sql(f"DATE_DIFF({left.text}, {right.text}, DAY)", "integer", agg, True, const)

        what = {"+": "an addition", "-": "a subtraction", "*": "a multiplication"}[op]
        self._need(left, NUMERIC, what)
        self._need(right, NUMERIC, what)
        kind = common_kind([left, right], what)
        if kind == "null":
            kind = "integer"
        return Sql(f"{b(left)} {op} {b(right)}", kind, agg, False, const)

    @staticmethod
    def _shift_days(when: Sql, days: Sql, op: str, agg: bool) -> Sql:
        prefix = TYPE_PREFIX[when.kind]
        fn = f"{prefix}_ADD" if op == "+" else f"{prefix}_SUB"
        return Sql(f"{fn}({when.text}, INTERVAL {b(days)} DAY)", when.kind, agg, True, False)

    def _in(self, node, ctx: Context) -> Sql:
        items = [self.expr(node.expr, ctx)] + [self.expr(i, ctx) for i in node.items]
        agg = mixing(items)
        items, _ = together(items, "IN")
        inside = ", ".join(x.text for x in items[1:])
        return Sql(f"{b(items[0])} IN ({inside})", "boolean", agg, False,
                   all(x.const for x in items))

    def _if(self, node, ctx: Context) -> Sql:
        conds = [self.expr(c, ctx) for c, _ in node.branches]
        values = [self.expr(v, ctx) for _, v in node.branches]
        if node.default is not None:
            values.append(self.expr(node.default, ctx))
        for c in conds:
            self._need(c, ("boolean",), "IF")
        agg = mixing(conds + values)
        values, kind = together(values, "the results of IF")
        parts = [f"WHEN {c.text} THEN {v.text}" for c, v in zip(conds, values, strict=False)]  # values may end with ELSE
        if node.default is not None:
            parts.append(f"ELSE {values[-1].text}")
        return Sql(f"CASE {' '.join(parts)} END", kind, agg, True,
                   all(x.const for x in conds + values))

    def _case(self, node, ctx: Context) -> Sql:
        subject = self.expr(node.subject, ctx)
        tests = [self.expr(w, ctx) for w, _ in node.whens]
        values = [self.expr(v, ctx) for _, v in node.whens]
        if node.default is not None:
            values.append(self.expr(node.default, ctx))
        agg = mixing([subject] + tests + values)
        compared, _ = together([subject] + tests, "CASE")
        values, kind = together(values, "the results of CASE")
        parts = [f"WHEN {t.text} THEN {v.text}" for t, v in zip(compared[1:], values, strict=False)]  # values may end with ELSE
        if node.default is not None:
            parts.append(f"ELSE {values[-1].text}")
        return Sql(f"CASE {b(compared[0])} {' '.join(parts)} END", kind, agg, True,
                   all(x.const for x in compared + values))

    def _lod(self, node, ctx: Context) -> Sql:
        """A FIXED, INCLUDE or EXCLUDE expression becomes its own grouped
        step (DESIGN.md 7.1). Here it is only named: stage 4 builds the step,
        as INCLUDE and EXCLUDE depend on the dimensions in the view. A FIXED
        may total another FIXED: its step then reads that one's."""
        if ctx.in_lod and (ctx.in_lod, node.kind) != ("FIXED", "FIXED"):
            raise Untranslatable("TEK-T005", f"{node.kind} inside another level of detail expression")
        around = ctx.in_lod, ctx.row_level
        try:
            ctx.in_lod = "a dimension"
            dims = [self.expr(d, ctx) for d in node.dims]
            ctx.in_lod = node.kind
            inner = self.expr(node.expr, ctx)
        finally:
            ctx.in_lod, ctx.row_level = around
        if any(d.agg for d in dims):
            raise Untranslatable("TEK-T005", f"a total used as a {node.kind} dimension")
        if not inner.agg:
            raise Untranslatable("TEK-T005", f"{node.kind} without a total inside")
        step = f"__fixed_{len(ctx.fixed) + 1}"
        entry = {"id": step, "dimensions": [d.text for d in dims],
                 "expression": inner.text, "type": inner.kind}
        if node.kind != "FIXED":
            entry["lod"] = node.kind.lower()
        ctx.fixed.append(entry)
        return Sql(f"`{step}`", inner.kind)

    # -- functions ------------------------------------------------------------------

    def _topset(self, node, ctx: Context) -> Sql:
        """__TOPSET(field, expression, n, highest first): a Top N set's
        membership, written by the parser for a set, never by an author.
        Like FIXED, it is only named here; stage 4 builds its step."""
        if len(node.args) != 4:
            raise Untranslatable("TEK-T002", "a Top N set in a form not read")
        key, by = self.expr(node.args[0], ctx), self.expr(node.args[1], ctx)
        if key.agg or not by.agg or key.const:
            raise Untranslatable("TEK-T005", "a Top N set that does not rank a field by a total")
        count, first = node.args[2], literal_int(node.args[3])
        if isinstance(count, calc.Field) and count.qualifier == "Parameters":
            n = self.expr(count, ctx).text
        elif literal_int(count) is not None and literal_int(count) >= 0:
            n = str(literal_int(count))
        else:
            raise Untranslatable("TEK-T005", "a Top N set whose count is not a number or a parameter")
        step = f"__fixed_{len(ctx.fixed) + 1}"
        ctx.fixed.append({"id": step, "kind": "top", "key": key.text, "by": by.text, "n": n,
                          "highest_first": first == 1, "type": "boolean"})
        return Sql(f"`{step}`", "boolean")

    def _condset(self, node, ctx: Context) -> Sql:
        """__CONDSET(field, condition, Null left out): a set by a condition
        on a total, written by the parser for a set. Like FIXED, only named
        here; stage 4 builds its step."""
        if len(node.args) != 3 or literal_int(node.args[2]) not in (0, 1):
            raise Untranslatable("TEK-T002", "a condition set in a form not read")
        key, cond = self.expr(node.args[0], ctx), self.expr(node.args[1], ctx)
        self._need(cond, ("boolean",), "a set's condition")
        if not key.agg and not key.const and not cond.agg and _fields_of(node.args[1]) <= _fields_of(node.args[0]):
            # A condition on the set's own field: each value answers for itself.
            known = f"{b(key)} IS NOT NULL AND " if literal_int(node.args[2]) == 1 else ""
            return Sql(f"({known}COALESCE({cond.text}, FALSE))", "boolean")
        if key.agg or key.const or not cond.agg:
            raise Untranslatable("TEK-T005", "a condition set whose condition is not on a total")
        step = f"__fixed_{len(ctx.fixed) + 1}"
        ctx.fixed.append({"id": step, "kind": "condition", "key": key.text, "condition": cond.text,
                          "null_out": literal_int(node.args[2]) == 1, "type": "boolean"})
        return Sql(f"`{step}`", "boolean")

    def _call(self, node, ctx: Context) -> Sql:
        name = node.name
        if name == "__TOPSET":
            return self._topset(node, ctx)
        if name == "__CONDSET":
            return self._condset(node, ctx)
        handler = getattr(self, "_fn_" + name.lower(), None)
        if handler is None:
            raise Untranslatable("TEK-T001", name)
        ctx.functions.add(name)
        if name in PART_FUNCTIONS and node.args and not isinstance(node.args[0], calc.Str):
            return self._chosen_part(node, handler, ctx)
        return handler(node, ctx)

    def _chosen_part(self, node, handler, ctx: Context) -> Sql:
        """A date function whose part is worked out, as DATETRUNC([Period],
        [Order Date]) with a parameter for the period: BigQuery takes only a
        part written in the query, so there is one branch for each."""
        part = self.expr(node.args[0], ctx)
        self._need(part, ("string",), "a date part")
        before, branches = len(ctx.fixed), []
        for name in DATE_PARTS + TIME_PARTS:
            try:
                x = handler(calc.Call(node.name, (calc.Str(name), *node.args[1:])), ctx)
            except Untranslatable:
                if name in DATE_PARTS:
                    raise           # else choosing it would show nothing
                continue            # an hour of a date with no time
            if not branches or x.kind == branches[0][1].kind:
                branches.append((name, x))
        if len(ctx.fixed) > before:
            raise Untranslatable("TEK-T005", f"{node.name} without a fixed date part, on a level of detail value")
        whens = " ".join(f"WHEN '{name}' THEN {x.text}" for name, x in branches)
        return Sql(f"CASE LOWER(TRIM({part.text})) {whens} END", branches[0][1].kind,
                   mixing([part] + [x for _name, x in branches]), True)

    def _args(self, node, ctx: Context, low: int, high: int | None = None) -> list:
        high = low if high is None else high
        if not low <= len(node.args) <= high:
            raise Untranslatable("TEK-T002", f"{node.name} with {len(node.args)} arguments")
        return [self.expr(a, ctx) for a in node.args]

    @staticmethod
    def _need(x: Sql, kinds: tuple, what: str) -> None:
        if x.kind not in kinds and x.kind != "null":
            raise Untranslatable("TEK-T003", f"{what} on a {x.kind} value")

    # aggregates
    def _aggregate(self, node, ctx: Context, template: str, kinds, result) -> Sql:
        row_before, first_step = ctx.row_level, len(ctx.fixed)
        ctx.row_level = False
        try:
            (x,) = self._args(node, ctx, 1)
        finally:
            row_arg, ctx.row_level = ctx.row_level, row_before or ctx.row_level
        if x.agg:
            raise Untranslatable("TEK-T005", "a total of a total")
        if kinds:
            self._need(x, kinds, node.name)
        kind = result(x.kind) if callable(result) else result
        if ctx.in_total:
            if template == "AVG({})":
                return Sql(f"SAFE_DIVIDE(SUM(SUM({x.text})) OVER ({TC_PART}), "
                           f"SUM(COUNT({x.text})) OVER ({TC_PART}))", kind, True, True, False)
            if template not in TOTAL_OF:
                return Sql(TC_TOTAL + template.format(x.text) + TC_END, kind, True, True, False)
            inner = template.format(x.text)
            return Sql(TOTAL_OF[template].format(inner, p=TC_PART), kind, True, True, False)
        lods = [f for f in ctx.fixed[first_step:] if f.get("kind") is None]
        if lods and not row_arg and ctx.in_lod in ("", "FIXED"):
            # A total of level of detail values only, like AVG({FIXED ...}):
            # Tableau works it out at the expressions' grain, not row by row,
            # so it is named here and built by stage 4 (DESIGN.md 19, v0.15).
            step = f"__fixed_{len(ctx.fixed) + 1}"
            ctx.fixed.append({"id": step, "lod": "total", "template": template, "arg": x.text,
                              "type": kind})
            return Sql(f"`{step}`", kind, True, True, False)
        return Sql(template.format(x.text), kind, True, True, False)

    # table calculations: windows over the view's marks (DESIGN.md 7.4)
    def _over(self, node, ctx: Context, low: int = 1, high: int | None = None) -> Sql:
        """The function's first argument: a total, or a constant."""
        if ctx.in_lod:
            raise Untranslatable("TEK-T005", f"{node.name} inside a level of detail expression")
        if ctx.in_total:
            raise Untranslatable("TEK-T005", f"{node.name} inside TOTAL")
        high = low if high is None else high
        if not low <= len(node.args) <= high:
            raise Untranslatable("TEK-T002", f"{node.name} with {len(node.args)} arguments")
        x = self.expr(node.args[0], ctx)
        if not x.agg:
            # Tableau's rule: a table calculation works on the marks' totals.
            raise Untranslatable("TEK-T005", f"{node.name} of a row value")
        return x

    _RUNNING = {"RUNNING_SUM": "SUM", "RUNNING_AVG": "AVG", "RUNNING_MIN": "MIN",
                "RUNNING_MAX": "MAX", "RUNNING_COUNT": "COUNT"}

    def _running(self, node, ctx):
        x = self._over(node, ctx)
        fn = self._RUNNING[node.name]
        if fn in ("SUM", "AVG"):
            self._need(x, NUMERIC, node.name)
        kind = "integer" if fn == "COUNT" else "real" if fn == "AVG" and x.kind != "decimal" else x.kind
        return Sql(f"{fn}({x.text}) OVER ({TC_PART} {TC_ORDER} ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)",
                   kind, True, True, False)

    _fn_running_sum = _fn_running_avg = _fn_running_min = _fn_running_max = _fn_running_count = _running

    @staticmethod
    def _bound(node, end: bool) -> str:
        """A window's start or end: a whole number of marks from this one,
        FIRST() or LAST()."""
        if isinstance(node, calc.Call) and not node.args and node.name in ("FIRST", "LAST"):
            if (node.name == "FIRST") == end:
                raise Untranslatable("TEK-T002", f"a window that ends at {node.name}()")
            return "UNBOUNDED FOLLOWING" if end else "UNBOUNDED PRECEDING"
        n = literal_int(node)
        if n is None:
            raise Untranslatable("TEK-T002", "a window whose size is not a whole number")
        return "CURRENT ROW" if n == 0 else f"{-n} PRECEDING" if n < 0 else f"{n} FOLLOWING"

    _WINDOW = {"WINDOW_SUM": "SUM", "WINDOW_AVG": "AVG", "WINDOW_MIN": "MIN",
               "WINDOW_MAX": "MAX", "WINDOW_COUNT": "COUNT"}

    def _window(self, node, ctx):
        if len(node.args) == 2:
            raise Untranslatable("TEK-T002", f"{node.name} with 2 arguments")
        x = self._over(node, ctx, 1, 3)
        fn = self._WINDOW[node.name]
        if fn in ("SUM", "AVG"):
            self._need(x, NUMERIC, node.name)
        kind = "integer" if fn == "COUNT" else "real" if fn == "AVG" and x.kind != "decimal" else x.kind
        if len(node.args) == 1:
            return Sql(f"{fn}({x.text}) OVER ({TC_PART})", kind, True, True, False)
        start, end = self._bound(node.args[1], False), self._bound(node.args[2], True)
        return Sql(f"{fn}({x.text}) OVER ({TC_PART} {TC_ORDER} ROWS BETWEEN {start} AND {end})",
                   kind, True, True, False)

    _fn_window_sum = _fn_window_avg = _fn_window_min = _fn_window_max = _fn_window_count = _window

    _SPREAD = {"WINDOW_STDEV": "STDDEV_SAMP", "WINDOW_STDEVP": "STDDEV_POP", "WINDOW_VAR": "VAR_SAMP",
               "WINDOW_VARP": "VAR_POP", "WINDOW_CORR": "CORR", "WINDOW_COVAR": "COVAR_SAMP",
               "WINDOW_COVARP": "COVAR_POP"}

    def _spread_window(self, node, ctx):
        """A spread of the marks' values, or how two of them go together."""
        two = 1 if node.name in ("WINDOW_CORR", "WINDOW_COVAR", "WINDOW_COVARP") else 0
        if len(node.args) == 2 + two:
            raise Untranslatable("TEK-T002", f"{node.name} with {len(node.args)} arguments")
        values = [self._over(calc.Call(node.name, (a,)), ctx) for a in node.args[:1 + two]]
        for x in values:
            self._need(x, NUMERIC, node.name)
        frame = ""
        if len(node.args) == 3 + two:
            start, end = self._bound(node.args[1 + two], False), self._bound(node.args[2 + two], True)
            frame = f" {TC_ORDER} ROWS BETWEEN {start} AND {end}"
        elif len(node.args) != 1 + two:
            raise Untranslatable("TEK-T002", f"{node.name} with {len(node.args)} arguments")
        args = ", ".join(x.text for x in values)
        return Sql(f"{self._SPREAD[node.name]}({args}) OVER ({TC_PART}{frame})", "real", True, True, False)

    _fn_window_stdev = _fn_window_stdevp = _fn_window_var = _fn_window_varp = _spread_window
    _fn_window_corr = _fn_window_covar = _fn_window_covarp = _spread_window

    def _fn_window_median(self, node, ctx):
        if len(node.args) != 1:
            # BigQuery works a median out over the whole partition only.
            raise Untranslatable("TEK-T005", "WINDOW_MEDIAN of some of the marks")
        return self._window_share(node, ctx, "0.5")

    def _fn_window_percentile(self, node, ctx):
        if len(node.args) != 2:
            raise Untranslatable("TEK-T005", "WINDOW_PERCENTILE of some of the marks")
        return self._window_share(node, ctx, self._share(node.args[1]))

    def _window_share(self, node, ctx, share: str):
        x = self._over(calc.Call(node.name, node.args[:1]), ctx)
        self._need(x, NUMERIC, node.name)
        return Sql(f"PERCENTILE_CONT({x.text}, {share}) OVER ({TC_PART})", "real", True, True, False)

    @staticmethod
    def _share(node) -> str:
        """A percentile's share, a number from 0 to 1."""
        if not isinstance(node, calc.Num) or not 0 <= float(node.text) <= 1:
            raise Untranslatable("TEK-T002", "a percentile that is not a number from 0 to 1")
        return node.text

    def _fn_total(self, node, ctx):
        if ctx.in_lod or ctx.in_total:
            raise Untranslatable("TEK-T005", "TOTAL inside a level of detail expression or TOTAL")
        if len(node.args) != 1:
            raise Untranslatable("TEK-T002", f"TOTAL with {len(node.args)} arguments")
        first = len(ctx.fixed)
        ctx.in_total = True
        try:
            x = self.expr(node.args[0], ctx)
        finally:
            ctx.in_total = False
        if len(ctx.fixed) != first:
            raise Untranslatable("TEK-T005", "a level of detail expression inside TOTAL")
        if not x.agg:
            raise Untranslatable("TEK-T005", "TOTAL of a row value")
        return x

    def _rank(self, node, ctx, fn: str) -> Sql:
        x = self._over(node, ctx, 1, 2)
        # RANK_PERCENTILE alone is ascending unless told otherwise.
        direction = "ASC" if fn == "PERCENTILE" else "DESC"
        if len(node.args) == 2:
            d = node.args[1]
            if not isinstance(d, calc.Str) or d.value.lower() not in ("asc", "desc"):
                raise Untranslatable("TEK-T002", f"{node.name} with an order that is not 'asc' or 'desc'")
            direction = d.value.upper()
        if fn == "MODIFIED":
            # Modified competition ranking: the number of marks up to and
            # level with this one. No NULLS LAST: BigQuery refuses it with
            # an ascending RANGE window, and COUNT leaves Null marks out.
            self._need(x, NUMERIC, node.name)
            over = (f"COUNT({x.text}) OVER ({TC_PART} ORDER BY {x.text} {direction} "
                    "RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)")
        elif fn == "PERCENTILE":
            # The share of the other marks at or before this one: Tableau's
            # help gives 6, 9, 9, 14 -> 0, 0.67, 0.67, 1 (the modified rank,
            # less one, over the marks less one).
            self._need(x, NUMERIC, node.name)
            upto = (f"COUNT({x.text}) OVER ({TC_PART} ORDER BY {x.text} {direction} "
                    "RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)")
            over = f"SAFE_DIVIDE({upto} - 1, COUNT({x.text}) OVER ({TC_PART}) - 1)"
            return Sql(f"IF({x.text} IS NULL, NULL, {over})", "real", True, True, False)
        elif fn == "ROW_NUMBER":
            # RANK_UNIQUE: ties are numbered in the order the calculation
            # walks its partition.
            over = f"ROW_NUMBER() OVER ({TC_PART} ORDER BY {x.text} {direction} NULLS LAST{TC_THEN})"
        else:
            over = f"{fn}() OVER ({TC_PART} ORDER BY {x.text} {direction} NULLS LAST)"
        # A mark with no value has no rank.
        return Sql(f"IF({x.text} IS NULL, NULL, {over})", "integer", True, True, False)

    def _fn_rank(self, node, ctx):
        return self._rank(node, ctx, "RANK")

    def _fn_rank_dense(self, node, ctx):
        return self._rank(node, ctx, "DENSE_RANK")

    def _fn_rank_modified(self, node, ctx):
        return self._rank(node, ctx, "MODIFIED")

    def _fn_rank_percentile(self, node, ctx):
        return self._rank(node, ctx, "PERCENTILE")

    def _fn_rank_unique(self, node, ctx):
        return self._rank(node, ctx, "ROW_NUMBER")

    def _position(self, node, ctx) -> None:
        if node.args:
            raise Untranslatable("TEK-T002", f"{node.name} with arguments")
        if ctx.in_lod or ctx.in_total:
            raise Untranslatable("TEK-T005", f"{node.name} inside a level of detail expression or TOTAL")

    def _fn_index(self, node, ctx):
        self._position(node, ctx)
        return Sql(f"ROW_NUMBER() OVER ({TC_PART} {TC_ORDER})", "integer", True, True, False)

    def _fn_size(self, node, ctx):
        self._position(node, ctx)
        return Sql(f"COUNT(*) OVER ({TC_PART})", "integer", True, True, False)

    def _fn_first(self, node, ctx):
        self._position(node, ctx)
        return Sql(f"(1 - ROW_NUMBER() OVER ({TC_PART} {TC_ORDER}))", "integer", True, True, False)

    def _fn_last(self, node, ctx):
        self._position(node, ctx)
        return Sql(f"(COUNT(*) OVER ({TC_PART}) - ROW_NUMBER() OVER ({TC_PART} {TC_ORDER}))",
                   "integer", True, True, False)

    def _fn_lookup(self, node, ctx):
        x = self._over(node, ctx, 2)
        n = literal_int(node.args[1])
        if n is None:
            raise Untranslatable("TEK-T002", "LOOKUP by an offset that is not a whole number")
        if n == 0:
            return x
        fn = "LAG" if n < 0 else "LEAD"
        return Sql(f"{fn}({x.text}, {abs(n)}) OVER ({TC_PART} {TC_ORDER})", x.kind, True, True, False)

    def _fn_sum(self, node, ctx):
        return self._aggregate(node, ctx, "SUM({})", NUMERIC, lambda k: k)

    def _fn_avg(self, node, ctx):
        return self._aggregate(node, ctx, "AVG({})", NUMERIC,
                               lambda k: "decimal" if k == "decimal" else "real")

    def _fn_count(self, node, ctx):
        if len(node.args) == 1 and isinstance(node.args[0], calc.Field) \
                and node.args[0].qualifier == OBJECT_ID:
            if ctx.in_total:
                return Sql(f"SUM(COUNT(*)) OVER ({TC_PART})", "integer", True, True, False)
            return Sql("COUNT(*)", "integer", True, True, False)    # rows of the table
        return self._aggregate(node, ctx, "COUNT({})", None, "integer")

    def _fn_median(self, node, ctx):
        return self._aggregate(node, ctx, MEDIAN, NUMERIC, "real")

    def _fn_percentile(self, node, ctx):
        if len(node.args) != 2:
            raise Untranslatable("TEK-T002", f"PERCENTILE with {len(node.args)} arguments")
        one = calc.Call(node.name, node.args[:1])
        return self._aggregate(one, ctx, percentile_sql(self._share(node.args[1])), NUMERIC, "real")

    def _fn_stdev(self, node, ctx):
        return self._aggregate(node, ctx, "STDDEV_SAMP({})", NUMERIC, "real")

    def _fn_stdevp(self, node, ctx):
        return self._aggregate(node, ctx, "STDDEV_POP({})", NUMERIC, "real")

    def _fn_var(self, node, ctx):
        return self._aggregate(node, ctx, "VAR_SAMP({})", NUMERIC, "real")

    def _fn_varp(self, node, ctx):
        return self._aggregate(node, ctx, "VAR_POP({})", NUMERIC, "real")

    def _fn_attr(self, node, ctx):
        """The value every row shares, else nothing (Tableau shows "*")."""
        return self._aggregate(node, ctx, "CASE WHEN MIN({0}) = MAX({0}) THEN MIN({0}) END", None, lambda k: k)

    def _fn_countd(self, node, ctx):
        return self._aggregate(node, ctx, "COUNT(DISTINCT {})", None, "integer")

    def _min_max(self, node, ctx, one: str, two: str) -> Sql:
        if len(node.args) == 2:
            items = self._args(node, ctx, 2)
            agg = mixing(items)
            items, kind = together(items, node.name)
            # Both give NULL when either value is NULL.
            return Sql(f"{two}({items[0].text}, {items[1].text})", kind, agg, True,
                       all(x.const for x in items))
        return self._aggregate(node, ctx, one + "({})", None, lambda k: k)

    def _fn_min(self, node, ctx):
        return self._min_max(node, ctx, "MIN", "LEAST")

    def _fn_max(self, node, ctx):
        return self._min_max(node, ctx, "MAX", "GREATEST")

    # logic
    def _fn_iif(self, node, ctx):
        items = self._args(node, ctx, 3, 4)
        test, values = items[0], items[1:]
        self._need(test, ("boolean",), "IIF")
        agg = mixing(items)
        values, kind = together(values, "the results of IIF")
        # When the test is NULL, Tableau gives the fourth argument, or NULL.
        # BigQuery's IF would give the "else" value, so IF is not used.
        text = f"CASE WHEN {test.text} THEN {values[0].text} WHEN NOT {b(test)} THEN {values[1].text}"
        if len(values) == 3:
            text += f" ELSE {values[2].text}"
        return Sql(text + " END", kind, agg, True, all(x.const for x in items))

    def _fn_ifnull(self, node, ctx):
        items = self._args(node, ctx, 2)
        agg = mixing(items)
        items, kind = together(items, "IFNULL")
        return Sql(f"IFNULL({items[0].text}, {items[1].text})", kind, agg, True,
                   all(x.const for x in items))

    def _fn_zn(self, node, ctx):
        (x,) = self._args(node, ctx, 1)
        self._need(x, NUMERIC, "ZN")
        return Sql(f"IFNULL({x.text}, 0)", "integer" if x.kind == "null" else x.kind,
                   x.agg, True, x.const)

    def _fn_isnull(self, node, ctx):
        (x,) = self._args(node, ctx, 1)
        return Sql(f"({b(x)} IS NULL)", "boolean", x.agg, True, x.const)

    # dates
    def _part(self, node, allowed) -> str:
        first = node.args[0] if node.args else None
        if not isinstance(first, calc.Str):
            raise Untranslatable("TEK-T005", f"{node.name} without a fixed date part")
        part = first.value.strip().lower()
        if part not in allowed:
            raise Untranslatable("TEK-T005", f"date part {part}")
        return part

    def _week(self, node, index: int) -> str:
        """WEEK needs the day the week starts on: an argument, or the data
        source's own setting. With neither, the week is not guessed."""
        start = None
        if len(node.args) > index:
            arg = node.args[index]
            if not isinstance(arg, calc.Str) or arg.value.strip().lower() not in WEEKDAYS:
                raise Untranslatable("TEK-T005", "a week start that is not a day name")
            start = arg.value.strip().lower()
        start = start or self.week_start
        if start is None:
            raise Untranslatable("TEK-T005", "a week, with no week start set in the data source")
        return f"WEEK({start.upper()})"

    def _unit(self, node, part: str, index: int) -> str:
        return self._week(node, index) if part == "week" else part.upper()

    def _fn_datetrunc(self, node, ctx):
        if not 2 <= len(node.args) <= 3:
            raise Untranslatable("TEK-T002", f"DATETRUNC with {len(node.args)} arguments")
        part = self._part(node, DATE_PARTS + TIME_PARTS)
        d = self.expr(node.args[1], ctx)
        self._need(d, TEMPORAL, "DATETRUNC")
        if d.kind == "date" and part in TIME_PARTS:
            return d
        prefix = TYPE_PREFIX.get(d.kind, "DATE")
        return Sql(f"{prefix}_TRUNC({d.text}, {self._unit(node, part, 2)})", d.kind,
                   d.agg, True, d.const)

    def _extract(self, node, ctx, part: str, value) -> Sql:
        d = self.expr(value, ctx)
        self._need(d, TEMPORAL, node.name)
        if part in TIME_PARTS and d.kind == "date":
            raise Untranslatable("TEK-T003", f"{part} of a date with no time")
        return Sql(f"EXTRACT({part.upper()} FROM {d.text})", "integer", d.agg, True, d.const)

    def _fn_datepart(self, node, ctx):
        if not 2 <= len(node.args) <= 3:
            raise Untranslatable("TEK-T002", f"DATEPART with {len(node.args)} arguments")
        part = self._part(node, ("year", "quarter", "month", "week", "day") + TIME_PARTS)
        if part == "week":
            # Tableau numbers weeks from the one holding 1 January (week_number).
            d = self.expr(node.args[1], ctx)
            self._need(d, TEMPORAL, "DATEPART")
            start = self._week(node, 2)[5:-1].lower()           # WEEK(SUNDAY) -> sunday
            return Sql(week_number(d.text, d.kind, start), "integer", d.agg, True, d.const)
        if len(node.args) == 3:
            raise Untranslatable("TEK-T002", "DATEPART with a week start, for a part that is not a week")
        return self._extract(node, ctx, part, node.args[1])

    def _simple_part(self, node, ctx, part: str) -> Sql:
        if len(node.args) != 1:
            raise Untranslatable("TEK-T002", f"{node.name} with {len(node.args)} arguments")
        return self._extract(node, ctx, part, node.args[0])

    def _fn_year(self, node, ctx):
        return self._simple_part(node, ctx, "year")

    def _fn_quarter(self, node, ctx):
        return self._simple_part(node, ctx, "quarter")

    def _fn_month(self, node, ctx):
        return self._simple_part(node, ctx, "month")

    def _fn_day(self, node, ctx):
        return self._simple_part(node, ctx, "day")

    def _fn_makedate(self, node, ctx):
        y, m, d = self._args(node, ctx, 3)
        for x in (y, m, d):
            self._need(x, ("integer",), "MAKEDATE")
        # NULL for a day that does not exist, where BigQuery raises an error.
        return Sql(f"SAFE.DATE({y.text}, {m.text}, {d.text})", "date", mixing([y, m, d]), True,
                   y.const and m.const and d.const)

    def _fn_maketime(self, node, ctx):
        """A time of day. Tableau has no time alone: its day is 1 January 1899."""
        parts = self._args(node, ctx, 3)
        for x in parts:
            self._need(x, ("integer",), "MAKETIME")
        return Sql(f"SAFE.DATETIME(1899, 1, 1, {', '.join(x.text for x in parts)})", "datetime", mixing(parts), True,
                   all(x.const for x in parts))

    def _fn_makedatetime(self, node, ctx):
        day, time = self._args(node, ctx, 2)
        for x in (day, time):
            self._need(x, TEMPORAL, "MAKEDATETIME")
        self._need(time, ("datetime", "timestamp"), "the time in MAKEDATETIME")
        return Sql(f"DATETIME(DATE({day.text}), TIME({time.text}))", "datetime", mixing([day, time]), True,
                   day.const and time.const)

    def _iso(self, node, ctx, text: str) -> Sql:
        (d,) = self._args(node, ctx, 1)
        self._need(d, TEMPORAL, node.name)
        return Sql(text.format(d.text), "integer", d.agg, True, d.const)

    def _fn_isoyear(self, node, ctx):
        return self._iso(node, ctx, "EXTRACT(ISOYEAR FROM {0})")

    def _fn_isoweek(self, node, ctx):
        return self._iso(node, ctx, "EXTRACT(ISOWEEK FROM {0})")

    def _fn_isoquarter(self, node, ctx):
        # Quarters of 13 weeks; a 53rd week is in the last one.
        return self._iso(node, ctx, "LEAST(4, DIV(EXTRACT(ISOWEEK FROM {0}) - 1, 13) + 1)")

    def _fn_isoweekday(self, node, ctx):
        return self._iso(node, ctx, "(MOD(EXTRACT(DAYOFWEEK FROM {0}) + 5, 7) + 1)")      # Monday is 1

    def _fn_week(self, node, ctx):
        if not 1 <= len(node.args) <= 2:
            raise Untranslatable("TEK-T002", f"WEEK with {len(node.args)} arguments")
        d = self.expr(node.args[0], ctx)
        self._need(d, TEMPORAL, "WEEK")
        start = self._week(node, 1)[5:-1].lower()
        return Sql(week_number(d.text, d.kind, start), "integer", d.agg, True, d.const)

    def _fn_datename(self, node, ctx):
        """A date part's name: the month's and weekday's in English, the
        year's and the quarter's digits ("2" for April, as Tableau answered
        on 2026-12-16). Other parts' names are not confirmed."""
        if len(node.args) != 2:
            raise Untranslatable("TEK-T002", f"DATENAME with {len(node.args)} arguments")
        part = self._part(node, ("year", "quarter", "month", "weekday"))
        d = self.expr(node.args[1], ctx)
        self._need(d, TEMPORAL, "DATENAME")
        if part == "quarter":
            return Sql(f"CAST(EXTRACT(QUARTER FROM {d.text}) AS STRING)", "string", d.agg, True, d.const)
        fmt = {"year": "%Y", "month": "%B", "weekday": "%A"}[part]
        prefix = TYPE_PREFIX.get(d.kind, "DATE")
        return Sql(f"FORMAT_{prefix}('{fmt}', {d.text})", "string", d.agg, True, d.const)

    def _fn_dateparse(self, node, ctx):
        """Text read as a date-time by a fixed Tableau (ICU) pattern; NULL
        when it does not fit, as in Tableau."""
        if len(node.args) != 2 or not isinstance(node.args[0], calc.Str):
            raise Untranslatable("TEK-T005", "DATEPARSE without a fixed pattern")
        fmt = icu_to_strftime(node.args[0].value)
        if fmt is None:
            raise Untranslatable("TEK-T005", f"DATEPARSE pattern {node.args[0].value!r}")
        s = self.expr(node.args[1], ctx)
        self._need(s, ("string",), "DATEPARSE")
        return Sql(f"SAFE.PARSE_DATETIME({quote_string(fmt)}, {s.text})", "datetime", s.agg, True, s.const)

    def _fn_dateadd(self, node, ctx):
        if len(node.args) != 3:
            raise Untranslatable("TEK-T002", f"DATEADD with {len(node.args)} arguments")
        part = self._part(node, DATE_PARTS + TIME_PARTS)
        n = self.expr(node.args[1], ctx)
        d = self.expr(node.args[2], ctx)
        self._need(n, ("integer",), "the amount in DATEADD")
        self._need(d, TEMPORAL, "DATEADD")
        agg = mixing([n, d])
        step = f"INTERVAL {b(n)} {part.upper()}"
        if d.kind == "date" and part in TIME_PARTS:
            return Sql(f"DATETIME_ADD(DATETIME({d.text}), {step})", "datetime", agg)
        if d.kind == "timestamp" and part not in ("day",) + TIME_PARTS:
            # TIMESTAMP_ADD takes no week, month, quarter or year.
            return Sql(f"TIMESTAMP(DATETIME_ADD(DATETIME({d.text}), {step}))", "timestamp", agg)
        prefix = TYPE_PREFIX.get(d.kind, "DATE")
        return Sql(f"{prefix}_ADD({d.text}, {step})", d.kind if d.kind != "null" else "date", agg)

    def _fn_datediff(self, node, ctx):
        if not 3 <= len(node.args) <= 4:
            raise Untranslatable("TEK-T002", f"DATEDIFF with {len(node.args)} arguments")
        part = self._part(node, DATE_PARTS + TIME_PARTS)
        start, end = self.expr(node.args[1], ctx), self.expr(node.args[2], ctx)
        self._need(start, TEMPORAL, "DATEDIFF")
        self._need(end, TEMPORAL, "DATEDIFF")
        agg = mixing([start, end])
        (start, end), kind = together([start, end], "DATEDIFF")
        unit = self._unit(node, part, 3)
        if kind == "date" and part not in TIME_PARTS:
            return Sql(f"DATE_DIFF({end.text}, {start.text}, {unit})", "integer", agg)
        # Tableau counts the boundaries crossed. DATETIME_DIFF does too.
        # TIMESTAMP_DIFF counts whole intervals, so it is not used.
        if kind != "datetime":
            start = Sql(f"DATETIME({start.text})", "datetime")
            end = Sql(f"DATETIME({end.text})", "datetime")
        return Sql(f"DATETIME_DIFF({end.text}, {start.text}, {unit})", "integer", agg)

    def _fn_today(self, node, ctx):
        self._args(node, ctx, 0)
        ctx.uses_clock = True
        return Sql("CURRENT_DATE()", "date", const=True)

    def _fn_now(self, node, ctx):
        self._args(node, ctx, 0)
        ctx.uses_clock = True
        return Sql("CURRENT_DATETIME()", "datetime", const=True)

    def _fn_date(self, node, ctx):
        (x,) = self._args(node, ctx, 1)
        if x.kind == "date":
            return x
        self._need(x, ("datetime", "timestamp"), "DATE")
        return Sql(f"DATE({x.text})", "date", x.agg, True, x.const)

    # strings
    def _strings(self, node, ctx, count: int) -> list:
        items = self._args(node, ctx, count)
        for x in items:
            self._need(x, ("string",), node.name)
        return items

    def _fn_contains(self, node, ctx):
        s, sub = self._strings(node, ctx, 2)
        return Sql(f"STRPOS({s.text}, {sub.text}) > 0", "boolean", mixing([s, sub]), False,
                   s.const and sub.const)

    def _fn_upper(self, node, ctx):
        (s,) = self._strings(node, ctx, 1)
        return Sql(f"UPPER({s.text})", "string", s.agg, True, s.const)

    def _fn_lower(self, node, ctx):
        (s,) = self._strings(node, ctx, 1)
        return Sql(f"LOWER({s.text})", "string", s.agg, True, s.const)

    def _fn_trim(self, node, ctx):
        (s,) = self._strings(node, ctx, 1)
        return Sql(f"TRIM({s.text})", "string", s.agg, True, s.const)

    def _fn_len(self, node, ctx):
        (s,) = self._strings(node, ctx, 1)
        return Sql(f"LENGTH({s.text})", "integer", s.agg, True, s.const)

    def _fn_replace(self, node, ctx):
        s, old, new = self._strings(node, ctx, 3)
        return Sql(f"REPLACE({s.text}, {old.text}, {new.text})", "string",
                   mixing([s, old, new]), True, s.const and old.const and new.const)

    def _count_arg(self, node, index: int, lowest: int, ctx: Context) -> tuple[str, list]:
        """A position or a length for LEFT, RIGHT and MID: a fixed whole
        number as it is; a computed one kept at `lowest` or more, so BigQuery
        never sees a negative length (an error there). Tableau's MID from
        position 0 starts at the first character, as BigQuery's does."""
        n = literal_int(node.args[index])
        if n is not None:
            return str(max(n, lowest)), []
        x = self.expr(node.args[index], ctx)
        self._need(x, NUMERIC, f"the length in {node.name}")
        whole = x.text if x.kind == "integer" else f"SAFE_CAST(TRUNC({x.text}) AS INT64)"
        return f"GREATEST({whole}, {lowest})", [x]

    def _side(self, node, ctx, fn: str) -> Sql:
        if len(node.args) != 2:
            raise Untranslatable("TEK-T002", f"{node.name} with {len(node.args)} arguments")
        s = self.expr(node.args[0], ctx)
        self._need(s, ("string",), node.name)
        n, used = self._count_arg(node, 1, 0, ctx)
        return Sql(f"{fn}({s.text}, {n})", "string", mixing([s] + used), True,
                   s.const and all(x.const for x in used))

    def _fn_left(self, node, ctx):
        return self._side(node, ctx, "LEFT")

    def _fn_right(self, node, ctx):
        return self._side(node, ctx, "RIGHT")

    def _fn_mid(self, node, ctx):
        if not 2 <= len(node.args) <= 3:
            raise Untranslatable("TEK-T002", f"MID with {len(node.args)} arguments")
        s = self.expr(node.args[0], ctx)
        self._need(s, ("string",), "MID")
        start, used = self._count_arg(node, 1, 1, ctx)
        parts = [s.text, start]
        if len(node.args) == 3:
            length, more = self._count_arg(node, 2, 0, ctx)
            parts.append(length)
            used += more
        return Sql(f"SUBSTR({', '.join(parts)})", "string", mixing([s] + used), True,
                   s.const and all(x.const for x in used))

    def _fn_find(self, node, ctx):
        """The position of the first match, from 1; 0 when there is none."""
        if not 2 <= len(node.args) <= 3:
            raise Untranslatable("TEK-T002", f"FIND with {len(node.args)} arguments")
        s, sub = self.expr(node.args[0], ctx), self.expr(node.args[1], ctx)
        self._need(s, ("string",), "FIND")
        self._need(sub, ("string",), "FIND")
        if len(node.args) == 2:
            return Sql(f"STRPOS({s.text}, {sub.text})", "integer", mixing([s, sub]), True,
                       s.const and sub.const)
        start, used = self._count_arg(node, 2, 1, ctx)
        return Sql(f"INSTR({s.text}, {sub.text}, {start})", "integer", mixing([s, sub] + used), True,
                   s.const and sub.const and all(x.const for x in used))

    def _fn_findnth(self, node, ctx):
        if len(node.args) != 3:
            raise Untranslatable("TEK-T002", f"FINDNTH with {len(node.args)} arguments")
        s, sub = self.expr(node.args[0], ctx), self.expr(node.args[1], ctx)
        self._need(s, ("string",), "FINDNTH")
        self._need(sub, ("string",), "FINDNTH")
        n = literal_int(node.args[2])
        if n is None or n < 1:
            raise Untranslatable("TEK-T005", "FINDNTH of an occurrence that is not a fixed whole number")
        return Sql(f"INSTR({s.text}, {sub.text}, 1, {n})", "integer", mixing([s, sub]), True,
                   s.const and sub.const)

    def _fn_startswith(self, node, ctx):
        s, sub = self._strings(node, ctx, 2)
        return Sql(f"STARTS_WITH({s.text}, {sub.text})", "boolean", mixing([s, sub]), True,
                   s.const and sub.const)

    def _fn_endswith(self, node, ctx):
        s, sub = self._strings(node, ctx, 2)
        return Sql(f"ENDS_WITH({s.text}, {sub.text})", "boolean", mixing([s, sub]), True,
                   s.const and sub.const)

    def _fn_ltrim(self, node, ctx):
        (s,) = self._strings(node, ctx, 1)
        return Sql(f"LTRIM({s.text})", "string", s.agg, True, s.const)

    def _fn_rtrim(self, node, ctx):
        (s,) = self._strings(node, ctx, 1)
        return Sql(f"RTRIM({s.text})", "string", s.agg, True, s.const)

    def _fn_space(self, node, ctx):
        (n,) = self._args(node, ctx, 1)
        self._need(n, ("integer",), "SPACE")
        return Sql(f"REPEAT(' ', GREATEST({n.text}, 0))", "string", n.agg, True, n.const)

    def _fn_split(self, node, ctx):
        """The token at a fixed place, counted from the left (1, 2, ...) or
        from the right (-1, -2, ...); an empty string past the last one."""
        if len(node.args) != 3:
            raise Untranslatable("TEK-T002", f"SPLIT with {len(node.args)} arguments")
        s, sep = self.expr(node.args[0], ctx), self.expr(node.args[1], ctx)
        self._need(s, ("string",), "SPLIT")
        self._need(sep, ("string",), "SPLIT")
        n = literal_int(node.args[2])
        if n is None or n == 0:
            raise Untranslatable("TEK-T005", "SPLIT of a token that is not a fixed whole number")
        if isinstance(node.args[1], calc.Str) and node.args[1].value == "":
            raise Untranslatable("TEK-T005", "SPLIT on an empty separator")
        parts = f"SPLIT({s.text}, {sep.text})"
        if n < 0:
            parts = f"ARRAY_REVERSE({parts})"
        token = f"{parts}[SAFE_OFFSET({abs(n) - 1})]"
        return Sql(f"IF({b(s)} IS NULL, NULL, IFNULL({token}, ''))", "string", mixing([s, sep]), True,
                   s.const and sep.const)

    def _fn_str(self, node, ctx):
        """Text of a value, as BigQuery's CAST writes it, which is what
        Tableau showed on 2026-12-16: "1.5", "2" for 2.0, "true",
        "2025-03-07 10:30:00"."""
        (x,) = self._args(node, ctx, 1)
        if x.kind == "string":
            return x
        if x.kind in ("integer", "real", "boolean", "date", "datetime", "null"):
            return Sql(f"CAST({x.text} AS STRING)", "string", x.agg, True, x.const)
        raise Untranslatable("TEK-T003", f"STR of a {x.kind} value")

    def _fn_char(self, node, ctx):
        (n,) = self._args(node, ctx, 1)
        self._need(n, ("integer",), "CHAR")
        return Sql(f"CHR({n.text})", "string", n.agg, True, n.const)

    def _fn_ascii(self, node, ctx):
        (s,) = self._strings(node, ctx, 1)
        return Sql(f"ASCII({s.text})", "integer", s.agg, True, s.const)

    def _fn_proper(self, node, ctx):
        (s,) = self._strings(node, ctx, 1)
        return Sql(f"INITCAP({s.text})", "string", s.agg, True, s.const)

    # Regular expressions. Tableau hands a live connection's to the database,
    # so BigQuery's own (RE2) are what the workbook runs today.
    def _fn_regexp_match(self, node, ctx):
        s, pattern = self._strings(node, ctx, 2)
        return Sql(f"REGEXP_CONTAINS({s.text}, {pattern.text})", "boolean", mixing([s, pattern]), True,
                   s.const and pattern.const)

    def _fn_regexp_extract(self, node, ctx):
        s, pattern = self._strings(node, ctx, 2)
        return Sql(f"REGEXP_EXTRACT({s.text}, {pattern.text})", "string", mixing([s, pattern]), True,
                   s.const and pattern.const)

    def _fn_regexp_replace(self, node, ctx):
        s, pattern, new = self._strings(node, ctx, 3)
        if isinstance(node.args[2], calc.Str):      # a group is $1 in Tableau, \1 in BigQuery
            text = re.sub(r"\$(\d)", r"\\\1", node.args[2].value.replace("\\", "\\\\"))
            new = Sql(quote_string(text), "string", const=True)
        return Sql(f"REGEXP_REPLACE({s.text}, {pattern.text}, {new.text})", "string",
                   mixing([s, pattern, new]), True, s.const and pattern.const and new.const)

    # numbers
    def _fn_random(self, node, ctx):
        self._args(node, ctx, 0)
        ctx.row_level = True            # a number for each row
        return Sql("RAND()", "real")

    def _pair(self, node, ctx, fn: str) -> Sql:
        """A total of two numbers of each row."""
        before = ctx.row_level
        x, y = self._args(node, ctx, 2)
        ctx.row_level = before or ctx.row_level
        for one in (x, y):
            self._need(one, NUMERIC, node.name)
            if one.agg:
                raise Untranslatable("TEK-T005", "a total of a total")
        text = f"{fn}({x.text}, {y.text})"
        return Sql(TC_TOTAL + text + TC_END if ctx.in_total else text, "real", True)

    def _fn_corr(self, node, ctx):
        return self._pair(node, ctx, "CORR")

    def _fn_covar(self, node, ctx):
        return self._pair(node, ctx, "COVAR_SAMP")

    def _fn_covarp(self, node, ctx):
        return self._pair(node, ctx, "COVAR_POP")

    def _fn_abs(self, node, ctx):
        (x,) = self._args(node, ctx, 1)
        self._need(x, NUMERIC, "ABS")
        return Sql(f"ABS({x.text})", x.kind, x.agg, True, x.const)

    def _fn_round(self, node, ctx):
        if not 1 <= len(node.args) <= 2:
            raise Untranslatable("TEK-T002", f"ROUND with {len(node.args)} arguments")
        x = self.expr(node.args[0], ctx)
        self._need(x, NUMERIC, "ROUND")
        if len(node.args) == 1:
            return Sql(f"ROUND({x.text})", x.kind, x.agg, True, x.const)
        places = literal_int(node.args[1])
        if places is None:
            raise Untranslatable("TEK-T005", "ROUND with a number of places that is not fixed")
        return Sql(f"ROUND({x.text}, {places})", x.kind, x.agg, True, x.const)

    def _whole(self, node, ctx, fn: str) -> Sql:
        (x,) = self._args(node, ctx, 1)
        self._need(x, NUMERIC, node.name)
        if x.kind == "integer":
            return x
        # Tableau gives a whole number. BigQuery gives a decimal one, and the
        # cast can fail on a value too large, hence SAFE_CAST.
        return Sql(f"SAFE_CAST({fn}({x.text}) AS INT64)", "integer", x.agg, True, x.const)

    def _fn_ceiling(self, node, ctx):
        return self._whole(node, ctx, "CEIL")

    def _fn_floor(self, node, ctx):
        return self._whole(node, ctx, "FLOOR")

    def _fn_div(self, node, ctx):
        a, c = self._args(node, ctx, 2)
        self._need(a, ("integer",), "DIV")
        self._need(c, ("integer",), "DIV")
        # NULL for a division by zero, as Tableau gives.
        return Sql(f"IF({b(c)} = 0, NULL, DIV({a.text}, {c.text}))", "integer",
                   mixing([a, c]), True, a.const and c.const)

    def _math(self, node, ctx, text: str, count: int = 1, kind: str = "real") -> Sql:
        items = self._args(node, ctx, count)
        for x in items:
            self._need(x, NUMERIC, node.name)
        return Sql(text.format(*(x.text for x in items)), kind, mixing(items), True,
                   all(x.const for x in items))

    # NULL where the answer is not a number (Tableau's), where BigQuery raises an error.
    def _fn_power(self, node, ctx):
        return self._math(node, ctx, "SAFE.POW({}, {})", 2)

    def _fn_sqrt(self, node, ctx):
        return self._math(node, ctx, "SAFE.SQRT({})")

    def _fn_square(self, node, ctx):
        return self._math(node, ctx, "SAFE.POW({}, 2)")

    def _fn_ln(self, node, ctx):
        return self._math(node, ctx, "SAFE.LN({})")

    def _fn_exp(self, node, ctx):
        return self._math(node, ctx, "SAFE.EXP({})")

    def _fn_log(self, node, ctx):
        if len(node.args) == 2:
            return self._math(node, ctx, "SAFE.LOG({}, {})", 2)
        return self._math(node, ctx, "SAFE.LOG10({})")

    def _fn_sin(self, node, ctx):
        return self._math(node, ctx, "SIN({})")

    def _fn_cos(self, node, ctx):
        return self._math(node, ctx, "COS({})")

    def _fn_tan(self, node, ctx):
        return self._math(node, ctx, "TAN({})")

    def _fn_cot(self, node, ctx):
        return self._math(node, ctx, "SAFE_DIVIDE(1, TAN({}))")

    def _fn_asin(self, node, ctx):
        return self._math(node, ctx, "SAFE.ASIN({})")

    def _fn_acos(self, node, ctx):
        return self._math(node, ctx, "SAFE.ACOS({})")

    def _fn_atan(self, node, ctx):
        return self._math(node, ctx, "ATAN({})")

    def _fn_atan2(self, node, ctx):
        return self._math(node, ctx, "ATAN2({}, {})", 2)

    def _fn_radians(self, node, ctx):
        return self._math(node, ctx, "({} * ACOS(-1) / 180)")

    def _fn_degrees(self, node, ctx):
        return self._math(node, ctx, "({} * 180 / ACOS(-1))")

    def _fn_sign(self, node, ctx):
        (x,) = self._args(node, ctx, 1)
        self._need(x, NUMERIC, "SIGN")
        return Sql(f"CAST(SIGN({x.text}) AS INT64)", "integer", x.agg, True, x.const)

    def _fn_pi(self, node, ctx):
        self._args(node, ctx, 0)
        return Sql("ACOS(-1)", "real", const=True)

    def _fn_int(self, node, ctx):
        (x,) = self._args(node, ctx, 1)
        if x.kind == "integer":
            return x
        if x.kind in ("real", "decimal"):
            # Tableau cuts the decimals off. A plain cast in BigQuery rounds.
            return Sql(f"SAFE_CAST(TRUNC({x.text}) AS INT64)", "integer", x.agg, True, x.const)
        if x.kind == "string":
            return Sql(f"SAFE_CAST(TRUNC(SAFE_CAST({x.text} AS FLOAT64)) AS INT64)", "integer",
                       x.agg, True, x.const)
        if x.kind == "boolean":
            return Sql(f"CAST({x.text} AS INT64)", "integer", x.agg, True, x.const)
        raise Untranslatable("TEK-T003", f"INT on a {x.kind} value")

    def _fn_float(self, node, ctx):
        (x,) = self._args(node, ctx, 1)
        if x.kind == "real":
            return x
        if x.kind in ("integer", "decimal"):
            return Sql(f"CAST({x.text} AS FLOAT64)", "real", x.agg, True, x.const)
        if x.kind == "string":
            return Sql(f"SAFE_CAST({x.text} AS FLOAT64)", "real", x.agg, True, x.const)
        raise Untranslatable("TEK-T003", f"FLOAT on a {x.kind} value")


SUPPORTED_FUNCTIONS = tuple(sorted(
    name[4:].upper() for name in dir(Translator) if name.startswith("_fn_")))
