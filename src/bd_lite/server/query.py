"""bd query: a small filter language turned into a SQL WHERE part with bound parameters.

Grammar: expr = term (OR term)*, term = factor (AND factor)*, factor = NOT factor | ( expr ) | field op value.
Field names come from a fixed table and values are always parameters, so no user text reaches the SQL itself.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from . import clock
from .errors import BdError

_TOKEN = re.compile(r"""\s*(?:(?P<paren>[()])|(?P<op><=|>=|!=|=|<|>)|"(?P<dq>[^"]*)"|'(?P<sq>[^']*)'|(?P<word>[^\s()<>=!"']+))""")
_DURATION = re.compile(r"(\d+)([hdw])")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_UNITS = {"h": "hours", "d": "days", "w": "weeks"}
_COMPARE = ("=", "!=", "<", "<=", ">", ">=")

# Plain columns: field -> (column, kind). kind picks how the value is read and which operators make sense.
_COLUMNS = {
    "status": ("i.status", "text"), "type": ("i.issue_type", "text"), "assignee": ("i.assignee", "text"),
    "id": ("i.id", "text"), "priority": ("i.priority", "int"),
    "title": ("i.title", "contains"), "description": ("i.description", "contains"), "notes": ("i.notes", "contains"),
    "created": ("i.created_at", "time"), "updated": ("i.updated_at", "time"), "closed": ("i.closed_at", "time"),
}
_SETS = {
    "label": "EXISTS (SELECT 1 FROM labels l WHERE l.issue_id = i.id AND l.label = ?)",
    "parent": "EXISTS (SELECT 1 FROM deps d WHERE d.issue_id = i.id AND d.type = 'parent-child' AND d.depends_on_id = ?)",
}
FIELDS = (*_COLUMNS, *_SETS)


@dataclass(frozen=True)
class Where:
    sql: str
    params: tuple
    names_status: bool


def _fail(message: str) -> BdError:
    return BdError(f"invalid query: {message}")


def _tokens(expr: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    while pos < len(expr):
        if expr[pos:].strip() == "":
            break
        match = _TOKEN.match(expr, pos)
        if match is None:
            raise _fail(f"cannot read {expr[pos:].strip()!r}")
        kind = match.lastgroup
        value = match.group(kind)
        if kind in ("dq", "sq"):
            out.append(("value", value))
        elif kind == "word" and value.upper() in ("AND", "OR", "NOT"):
            # Kept as typed: after an operator the parser reads it as a plain value, so label=not works.
            out.append(("keyword", value))
        else:
            out.append((kind, value))
        pos = match.end()
    return out


def _moment(value: str) -> str:
    # A duration like 30d means that long ago, so updated<30d reads as "not touched in 30 days".
    duration = _DURATION.fullmatch(value)
    if duration:
        try:
            return clock.ago(**{_UNITS[duration[2]]: int(duration[1])})
        except OverflowError:
            raise _fail(f"duration {value} is too long") from None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise _fail(f"bad date {value!r}, use 2026-01-31, an ISO time or a duration like 30d") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime(clock.FORMAT)


def _day(column: str, op: str, value: str) -> tuple[str, list]:
    # A bare date is the whole day, so created=2026-01-31 finds a bead made at 10:00 that day.
    start = _moment(value)
    end = (datetime.strptime(start, clock.FORMAT) + timedelta(days=1)).strftime(clock.FORMAT)
    within = {"=": (f"{column} >= ? AND {column} < ?", [start, end]),
              "!=": (f"({column} < ? OR {column} >= ?)", [start, end]),
              "<": (f"{column} < ?", [start]), "<=": (f"{column} < ?", [end]),
              ">": (f"{column} >= ?", [end]), ">=": (f"{column} >= ?", [start])}[op]
    return f"({column} != '' AND {within[0]})", within[1]


def _compare(field: str, op: str, value: str) -> tuple[str, list]:
    if field in _SETS:
        if op not in ("=", "!="):
            raise _fail(f"{field} takes = or != only")
        return (_SETS[field] if op == "=" else f"NOT {_SETS[field]}"), [value]
    column, kind = _COLUMNS[field]
    if kind == "contains":
        if op not in ("=", "!="):
            raise _fail(f"{field} takes = or != only")
        found = f"instr(lower({column}), lower(?)) > 0"
        return (found if op == "=" else f"NOT {found}"), [value]
    if kind == "int":
        number = value[1:] if value[:1].upper() == "P" else value
        if not number.isdigit():
            raise _fail(f"{field} needs a number, got {value!r}")
        return f"{column} {op} ?", [int(number)]
    if kind == "time":
        if _DATE.fullmatch(value):
            return _day(column, op, value)
        # An empty closed_at means not closed, so it never matches a date.
        return f"({column} != '' AND {column} {op} ?)", [_moment(value)]
    return f"{column} {op} ?", [value]


class _Parser:
    def __init__(self, tokens: list[tuple[str, str]]):
        self.tokens, self.pos, self.names_status = tokens, 0, False

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def keyword(self, word: str) -> bool:
        token = self.peek()
        return token is not None and token[0] == "keyword" and token[1].upper() == word

    def next(self, what: str) -> tuple[str, str]:
        token = self.peek()
        if token is None:
            raise _fail(f"expected {what} at the end")
        self.pos += 1
        return token

    def expr(self) -> tuple[str, list]:
        sql, params = self.term()
        while self.keyword("OR"):
            self.pos += 1
            more, more_params = self.term()
            sql, params = f"{sql} OR {more}", params + more_params
        return sql, params

    def term(self) -> tuple[str, list]:
        sql, params = self.factor()
        while self.keyword("AND"):
            self.pos += 1
            more, more_params = self.factor()
            sql, params = f"{sql} AND {more}", params + more_params
        return sql, params

    def factor(self) -> tuple[str, list]:
        kind, value = self.next("a field")
        if kind == "keyword" and value.upper() == "NOT":
            sql, params = self.factor()
            return f"NOT ({sql})", params
        if (kind, value) == ("paren", "("):
            sql, params = self.expr()
            if self.next("')'") != ("paren", ")"):
                raise _fail("expected ')'")
            return f"({sql})", params
        field = value.lower()
        if kind not in ("word", "keyword") or field not in FIELDS:
            raise _fail(f"unknown field {value!r}, use one of {', '.join(FIELDS)}")
        op_kind, op = self.next("an operator")
        if op_kind != "op" or op not in _COMPARE:
            raise _fail(f"expected an operator after {value}, got {op!r}")
        value_kind, text = self.next("a value")
        if value_kind not in ("word", "value", "keyword"):
            raise _fail(f"expected a value after {value}{op}")
        self.names_status = self.names_status or field == "status"
        sql, params = _compare(field, op, text)
        return f"({sql})", params


def parse(expr: str) -> Where:
    tokens = _tokens(expr)
    if not tokens:
        raise _fail("empty expression")
    parser = _Parser(tokens)
    sql, params = parser.expr()
    if parser.peek() is not None:
        raise _fail(f"unexpected {parser.peek()[1]!r}")
    return Where(sql, tuple(params), parser.names_status)
