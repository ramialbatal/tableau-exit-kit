"""Read a Tableau formula into a tree (stage 3).

Only what the translation rules can use is accepted. Anything else raises
FormulaError, and the field is reported as not translated. Nothing is guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .formula import KEYWORDS, tokenize

# Tableau also writes "50." (a set's condition, for one), meaning 50.0.
_NUMBER = re.compile(r"\d+(\.\d*)?|\.\d+")
MAX_DEPTH = 100


class FormulaError(Exception):
    """The formula is not in a form this version reads."""


@dataclass(frozen=True)
class Num:
    text: str


@dataclass(frozen=True)
class Str:
    value: str


@dataclass(frozen=True)
class DateLit:
    text: str        # the text between the # marks


@dataclass(frozen=True)
class Bool:
    value: bool


@dataclass(frozen=True)
class Null:
    pass


@dataclass(frozen=True)
class Field:
    qualifier: str | None
    name: str


@dataclass(frozen=True)
class Call:
    name: str        # upper case
    args: tuple


@dataclass(frozen=True)
class Unary:
    op: str          # "-" | "NOT"
    arg: object


@dataclass(frozen=True)
class Binary:
    op: str          # + - * / % ^ = != < > <= >= AND OR
    left: object
    right: object


@dataclass(frozen=True)
class In:
    expr: object
    items: tuple


@dataclass(frozen=True)
class If:
    branches: tuple  # ((condition, value), ...)
    default: object | None


@dataclass(frozen=True)
class Case:
    subject: object
    whens: tuple     # ((value, result), ...)
    default: object | None


@dataclass(frozen=True)
class Lod:
    kind: str        # FIXED | INCLUDE | EXCLUDE
    dims: tuple
    expr: object


_COMPARISONS = {"=": "=", "==": "=", "<>": "!=", "!=": "!=",
                "<": "<", ">": ">", "<=": "<=", ">=": ">="}


class _Parser:
    def __init__(self, text: str):
        self.toks = [t for t in tokenize(text or "") if t.kind != "comment"]
        self.i = 0
        self.depth = 0

    # -- token helpers ------------------------------------------------------
    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def is_op(self, *ops) -> bool:
        t = self.peek()
        return t is not None and t.kind == "op" and t.text in ops

    def is_kw(self, *kws) -> bool:
        t = self.peek()
        return t is not None and t.kind == "ident" and t.text.upper() in kws

    def take(self):
        t = self.peek()
        if t is None:
            raise FormulaError("the formula ends too early")
        self.i += 1
        return t

    def expect_op(self, op: str) -> None:
        if not self.is_op(op):
            raise FormulaError(f"expected {op!r}")
        self.i += 1

    def expect_kw(self, kw: str) -> None:
        if not self.is_kw(kw):
            raise FormulaError(f"expected {kw}")
        self.i += 1

    # -- grammar, lowest precedence first ---------------------------------------
    def parse(self):
        if not self.toks:
            raise FormulaError("the formula is empty")
        node = self.expr()
        if self.peek() is not None:
            raise FormulaError(f"unexpected {self.peek().text!r}")
        return node

    def expr(self):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise FormulaError("the formula is nested too deeply")
        try:
            return self.or_()
        finally:
            self.depth -= 1

    def or_(self):
        node = self.and_()
        while self.is_kw("OR"):
            self.i += 1
            node = Binary("OR", node, self.and_())
        return node

    def and_(self):
        node = self.not_()
        while self.is_kw("AND"):
            self.i += 1
            node = Binary("AND", node, self.not_())
        return node

    def not_(self):
        if self.is_kw("NOT"):
            self.i += 1
            self.depth += 1
            if self.depth > MAX_DEPTH:
                raise FormulaError("the formula is nested too deeply")
            try:
                return Unary("NOT", self.not_())
            finally:
                self.depth -= 1
        return self.comparison()

    def comparison(self):
        node = self.additive()
        if self.is_op(*_COMPARISONS):
            op = _COMPARISONS[self.take().text]
            return Binary(op, node, self.additive())
        if self.is_kw("IN"):
            self.i += 1
            self.expect_op("(")
            items = [self.expr()]
            while self.is_op(","):
                self.i += 1
                items.append(self.expr())
            self.expect_op(")")
            return In(node, tuple(items))
        return node

    def additive(self):
        node = self.multiplicative()
        while self.is_op("+", "-"):
            op = self.take().text
            node = Binary(op, node, self.multiplicative())
        return node

    def multiplicative(self):
        node = self.unary()
        while self.is_op("*", "/", "%"):
            op = self.take().text
            node = Binary(op, node, self.unary())
        return node

    def unary(self):
        """A power. Tableau negates first and reads powers left to right
        (help: "Operator precedence"): -2 ^ 2 is 4, and 2 ^ 3 ^ 2 is 64."""
        node = self.negated()
        while self.is_op("^"):
            self.i += 1
            node = Binary("^", node, self.negated())
        return node

    def negated(self):
        if self.is_op("-"):
            self.i += 1
            self.depth += 1
            if self.depth > MAX_DEPTH:
                raise FormulaError("the formula is nested too deeply")
            try:
                return Unary("-", self.negated())
            finally:
                self.depth -= 1
        return self.primary()

    def primary(self):
        t = self.take()
        if t.kind == "number":
            if not _NUMBER.fullmatch(t.text):
                raise FormulaError(f"a number in a form not read: {t.text!r}")
            return Num(t.text + "0" if t.text.endswith(".") else t.text)
        if t.kind == "string":
            q = t.text[0]
            if len(t.text) < 2 or t.text[-1] != q:
                raise FormulaError("a text value is not closed")
            # A backslash is a character like any other: '\\n' is two letters.
            return Str(t.text[1:-1].replace(q * 2, q))
        if t.kind == "date":
            if len(t.text) < 3 or t.text[-1] != "#":
                raise FormulaError("a date value is not closed")
            return DateLit(t.text[1:-1].strip())
        if t.kind == "field":
            if self.is_op(".") and self.i + 1 < len(self.toks) \
                    and self.toks[self.i + 1].kind == "field":
                self.i += 1
                return Field(t.text, self.take().text)
            return Field(None, t.text)
        if t.kind == "op" and t.text == "(":
            node = self.expr()
            self.expect_op(")")
            return node
        if t.kind == "op" and t.text == "{":
            return self.lod()
        if t.kind == "ident":
            upper = t.text.upper()
            if upper == "IF":
                return self.if_()
            if upper == "CASE":
                return self.case()
            if upper == "TRUE":
                return Bool(True)
            if upper == "FALSE":
                return Bool(False)
            if upper == "NULL":
                return Null()
            if upper in KEYWORDS:
                raise FormulaError(f"unexpected {upper}")
            if self.is_op("("):
                self.i += 1
                args = []
                if not self.is_op(")"):
                    args.append(self.expr())
                    while self.is_op(","):
                        self.i += 1
                        args.append(self.expr())
                self.expect_op(")")
                return Call(upper, tuple(args))
            return Field(None, t.text)      # a one-word name without its brackets
        raise FormulaError(f"unexpected {t.text!r}")

    def if_(self):
        branches = []
        cond = self.expr()
        self.expect_kw("THEN")
        branches.append((cond, self.expr()))
        while self.is_kw("ELSEIF"):
            self.i += 1
            cond = self.expr()
            self.expect_kw("THEN")
            branches.append((cond, self.expr()))
        default = None
        if self.is_kw("ELSE"):
            self.i += 1
            default = self.expr()
        self.expect_kw("END")
        return If(tuple(branches), default)

    def case(self):
        subject = self.expr()
        whens = []
        while self.is_kw("WHEN"):
            self.i += 1
            value = self.expr()
            self.expect_kw("THEN")
            whens.append((value, self.expr()))
        if not whens:
            raise FormulaError("CASE without WHEN")
        default = None
        if self.is_kw("ELSE"):
            self.i += 1
            default = self.expr()
        self.expect_kw("END")
        return Case(subject, tuple(whens), default)

    def lod(self):
        kind = "FIXED"
        dims = []
        if self.is_kw("FIXED", "INCLUDE", "EXCLUDE"):
            kind = self.take().text.upper()
            if not self.is_op(":"):
                dims.append(self.expr())
                while self.is_op(","):
                    self.i += 1
                    dims.append(self.expr())
            self.expect_op(":")
        node = self.expr()
        self.expect_op("}")
        return Lod(kind, tuple(dims), node)


def parse(text: str):
    """The formula as a tree. Raises FormulaError if it cannot be read."""
    try:
        return _Parser(text).parse()
    except RecursionError:
        raise FormulaError("the formula is nested too deeply") from None
