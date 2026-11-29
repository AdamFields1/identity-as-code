"""The subset of SCIM 2.0 filters (RFC 7644 section 3.4.2.2) a provisioning client uses.

Supported: ``eq``, ``ne``, ``co``, ``sw``, ``ew``, ``pr``; ``and``, ``or``,
``not``; parentheses; attribute paths with dots (``name.givenName``), with a
schema URN prefix (``urn:...:User:department``), and through multi-valued
attributes (``emails.value`` matches any element; ``members.value`` likewise).
String comparison is case-insensitive except for ``id`` and ``externalId``,
which the specification marks caseExact. Anything else is a FilterError.
"""

from __future__ import annotations

import re
from typing import Any, Callable

Predicate = Callable[[dict[str, Any]], bool]

_TOKEN = re.compile(
    r"""\s*(?:
        (?P<lparen>\()|(?P<rparen>\))|
        (?P<string>"(?:[^"\\]|\\.)*")|
        (?P<word>[A-Za-z0-9:._$-]+)
    )""",
    re.VERBOSE,
)
_CASE_EXACT = ("id", "externalid")


class FilterError(ValueError):
    pass


def _tokens(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    pos = 0
    text = text.strip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise FilterError(f"cannot read filter at position {pos}: {text[pos:pos + 20]!r}")
        pos = m.end()
        for kind in ("lparen", "rparen", "string", "word"):
            if m.group(kind) is not None:
                out.append((kind, m.group(kind)))
                break
    return out


def _unquote(token: str) -> str:
    body = token[1:-1]
    return body.replace('\\"', '"').replace("\\\\", "\\")


def _split_path(path: str, resource: dict[str, Any]) -> list[str]:
    """``urn:...:User:department`` -> [urn, "department"]; ``name.givenName`` -> ["name", "givenName"]."""
    lowered = path.lower()
    for key in resource:
        if key.lower().startswith("urn:") and lowered.startswith(key.lower() + ":"):
            return [key, *path[len(key) + 1 :].split(".")]
    if lowered.startswith("urn:"):
        # An extension the resource does not carry: everything up to the last colon is the schema.
        schema, _, rest = path.rpartition(":")
        return [schema, *rest.split(".")]
    return path.split(".")


def _lookup(value: Any, keys: list[str]) -> list[Any]:
    """Every value at the path; a multi-valued attribute contributes each element."""
    if not keys:
        return [value] if value is not None else []
    key = keys[0]
    if isinstance(value, list):
        found: list[Any] = []
        for element in value:
            found.extend(_lookup(element, keys))
        return found
    if isinstance(value, dict):
        for actual in value:
            if actual.lower() == key.lower():
                return _lookup(value[actual], keys[1:])
    return []


def values_at(resource: dict[str, Any], path: str) -> list[Any]:
    return _lookup(resource, _split_path(path, resource))


def _coerce(token_kind: str, token: str) -> Any:
    if token_kind == "string":
        return _unquote(token)
    lowered = token.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if lowered == "null":
        return None
    try:
        return int(token)
    except ValueError:
        raise FilterError(f"unquoted value {token!r} is not a number or boolean")


def _compare(op: str, have: Any, want: Any, case_exact: bool) -> bool:
    if isinstance(have, bool) or isinstance(want, bool):
        if op == "eq":
            return have == want
        if op == "ne":
            return have != want
        raise FilterError(f"{op} is not defined for booleans")
    if isinstance(have, (int, float)) and isinstance(want, (int, float)):
        return {"eq": have == want, "ne": have != want}.get(op, False)
    if have is None or want is None:
        return op == "ne"
    a, b = str(have), str(want)
    if not case_exact:
        a, b = a.lower(), b.lower()
    return {
        "eq": a == b,
        "ne": a != b,
        "co": b in a,
        "sw": a.startswith(b),
        "ew": a.endswith(b),
    }[op]


class _Parser:
    def __init__(self, tokens: list[tuple[str, str]]) -> None:
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self) -> tuple[str, str]:
        token = self.peek()
        if token is None:
            raise FilterError("filter ends early")
        self.pos += 1
        return token

    def parse(self) -> Predicate:
        predicate = self.expr_or()
        if self.peek() is not None:
            raise FilterError(f"unexpected {self.peek()[1]!r} after the filter")
        return predicate

    def expr_or(self) -> Predicate:
        left = self.expr_and()
        while self.peek() and self.peek()[0] == "word" and self.peek()[1].lower() == "or":
            self.take()
            right = self.expr_and()
            left = (lambda l, r: (lambda res: l(res) or r(res)))(left, right)
        return left

    def expr_and(self) -> Predicate:
        left = self.expr_not()
        while self.peek() and self.peek()[0] == "word" and self.peek()[1].lower() == "and":
            self.take()
            right = self.expr_not()
            left = (lambda l, r: (lambda res: l(res) and r(res)))(left, right)
        return left

    def expr_not(self) -> Predicate:
        token = self.peek()
        if token and token[0] == "word" and token[1].lower() == "not":
            self.take()
            inner = self.expr_atom()
            return lambda res: not inner(res)
        return self.expr_atom()

    def expr_atom(self) -> Predicate:
        kind, text = self.take()
        if kind == "lparen":
            inner = self.expr_or()
            close = self.take()
            if close[0] != "rparen":
                raise FilterError("missing )")
            return inner
        if kind != "word":
            raise FilterError(f"expected an attribute, got {text!r}")
        attribute = text
        op_kind, op = self.take()
        if op_kind != "word":
            raise FilterError(f"expected an operator after {attribute}")
        op = op.lower()
        case_exact = attribute.lower() in _CASE_EXACT
        if op == "pr":
            return lambda res, a=attribute: bool(values_at(res, a))
        if op not in ("eq", "ne", "co", "sw", "ew"):
            raise FilterError(f"operator {op!r} is not supported")
        value_kind, value_text = self.take()
        if value_kind not in ("string", "word"):
            raise FilterError(f"expected a value after {op}")
        want = _coerce(value_kind, value_text)

        def predicate(res: dict[str, Any], a: str = attribute, o: str = op, w: Any = want, ce: bool = case_exact) -> bool:
            found = values_at(res, a)
            if not found:
                return o == "ne"
            if o == "ne":
                return all(_compare("ne", v, w, ce) for v in found)
            return any(_compare(o, v, w, ce) for v in found)

        return predicate


def parse(text: str) -> Predicate:
    tokens = _tokens(text)
    if not tokens:
        raise FilterError("empty filter")
    return _Parser(tokens).parse()
