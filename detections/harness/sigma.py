"""A Sigma rule loader and matcher for the subset of the specification these rules use.

What this is
------------
Enough of Sigma (the generic signature format for log events) to load a rule
file, check it says what a rule has to say, compile its ``detection`` into a
predicate, and run that predicate over JSON events in the shape the log
source emits. It is the engine behind the replay harness, which is how a
rule in this repository proves it fires on the event it was written for and
stays quiet on the ones it was not.

Contract
--------
Rule file
    YAML with ``title``, ``id`` (a UUID; in this repository a placeholder of
    one repeated hex digit), ``status``, ``description``, ``author``,
    ``date``, ``logsource`` (``product`` and ``service``), ``detection``
    (named selections and a ``condition``), ``falsepositives``, ``level``
    (informational, low, medium, high, critical), and ``tags`` in the
    ``attack.<tactic>`` and ``attack.t<id>`` forms.

Selections
    A map is a conjunction: every field must match. A field value that is a
    list is a disjunction unless the field carries ``|all``. A selection
    that is a list of maps is a disjunction of maps; a list of strings is a
    keyword search over every string in the event.

Field names
    Dotted names walk nested objects (``status.errorCode``); a list on the
    way contributes each element (``targetResources.modifiedProperties.newValue``
    matches any property of any target). Names are matched case-insensitively.

Values
    Strings compare case-insensitively with ``*`` and ``?`` wildcards.
    Numbers compare as numbers, booleans as booleans, ``null`` matches an
    absent or null field.

Modifiers
    ``contains``, ``startswith``, ``endswith``, ``all``, ``re`` (a search,
    case-sensitive, as the specification says), ``cidr`` (the value is an IP
    address inside the network), ``exists`` (true or false), and ``lt``,
    ``lte``, ``gt``, ``gte``. Anything else is a RuleError, never a silent
    pass.

Conditions
    ``and``, ``or``, ``not``, parentheses, ``1 of <pattern>``, ``all of
    <pattern>``, ``1 of them``, ``all of them``; ``N of`` for any count.
    Aggregations and correlation rules are out of scope and refused.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Callable

import yaml

Predicate = Callable[[dict[str, Any]], bool]

LEVELS = ("informational", "low", "medium", "high", "critical")
REQUIRED = ("title", "id", "status", "description", "author", "date", "logsource", "detection", "falsepositives", "level", "tags")
MODIFIERS = ("contains", "startswith", "endswith", "all", "re", "cidr", "exists", "lt", "lte", "gt", "gte")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_TAG = re.compile(r"^attack\.(?:t\d{4}(?:\.\d{3})?|[a-z_]+)$")


class RuleError(ValueError):
    """The rule cannot be used. The message names the file and the problem."""


@dataclass
class Rule:
    path: Path
    title: str
    id: str
    status: str
    description: str
    level: str
    logsource: dict[str, Any]
    detection: dict[str, Any]
    condition: str
    tags: list[str] = field(default_factory=list)
    falsepositives: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.path.stem


# ---------------------------------------------------------------------------
# Loading and validation
# ---------------------------------------------------------------------------


def load_rule(path: str | Path) -> Rule:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RuleError(f"{path}: not YAML: {exc}") from None
    if not isinstance(raw, dict):
        raise RuleError(f"{path}: a rule is a mapping")
    missing = [k for k in REQUIRED if k not in raw]
    if missing:
        raise RuleError(f"{path}: missing {', '.join(missing)}")
    if not isinstance(raw["id"], str) or not _UUID.match(raw["id"]):
        raise RuleError(f"{path}: id must be a lower-case UUID")
    if raw["level"] not in LEVELS:
        raise RuleError(f"{path}: level {raw['level']!r} is not one of {', '.join(LEVELS)}")
    logsource = raw["logsource"]
    if not isinstance(logsource, dict) or "product" not in logsource or "service" not in logsource:
        raise RuleError(f"{path}: logsource needs product and service")
    detection = raw["detection"]
    if not isinstance(detection, dict) or "condition" not in detection:
        raise RuleError(f"{path}: detection needs named selections and a condition")
    if not isinstance(detection["condition"], str):
        raise RuleError(f"{path}: condition must be one string")
    tags = raw.get("tags") or []
    if not isinstance(tags, list) or not tags:
        raise RuleError(f"{path}: tags must be a non-empty list")
    bad_tags = [t for t in tags if not isinstance(t, str) or not _TAG.match(t)]
    if bad_tags:
        raise RuleError(f"{path}: tags not in attack.<tactic> or attack.t<id> form: {bad_tags}")
    falsepositives = raw.get("falsepositives") or []
    if not isinstance(falsepositives, list) or not falsepositives:
        raise RuleError(f"{path}: falsepositives must name at least one, or say Unknown")
    rule = Rule(
        path=path,
        title=str(raw["title"]),
        id=raw["id"],
        status=str(raw["status"]),
        description=str(raw["description"]).strip(),
        level=raw["level"],
        logsource=logsource,
        detection=detection,
        condition=detection["condition"],
        tags=list(tags),
        falsepositives=[str(f) for f in falsepositives],
        raw=raw,
    )
    compile_rule(rule)  # a rule that does not compile is refused at load
    return rule


def load_rules(directory: str | Path) -> list[Rule]:
    files = sorted(p for p in Path(directory).rglob("*.yml")) + sorted(p for p in Path(directory).rglob("*.yaml"))
    rules = [load_rule(p) for p in files]
    seen: dict[str, Path] = {}
    for rule in rules:
        if rule.id in seen:
            raise RuleError(f"{rule.path}: id {rule.id} is also used by {seen[rule.id]}")
        seen[rule.id] = rule.path
    return rules


# ---------------------------------------------------------------------------
# Field access
# ---------------------------------------------------------------------------


def field_values(event: Any, path: str) -> list[Any]:
    """Every value at a dotted path; lists on the way contribute each element."""
    return _walk(event, path.split("."))


def _walk(value: Any, keys: list[str]) -> list[Any]:
    if not keys:
        return [value]
    if isinstance(value, list):
        out: list[Any] = []
        for element in value:
            out.extend(_walk(element, keys))
        return out
    if isinstance(value, dict):
        key = keys[0].lower()
        for actual, inner in value.items():
            if str(actual).lower() == key:
                return _walk(inner, keys[1:])
    return []


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        out: list[str] = []
        for inner in value.values():
            out.extend(_strings(inner))
        return out
    if isinstance(value, list):
        out = []
        for inner in value:
            out.extend(_strings(inner))
        return out
    return []


# ---------------------------------------------------------------------------
# Value matching
# ---------------------------------------------------------------------------


def _glob_match(actual: str, pattern: str) -> bool:
    # fnmatchcase on lower-cased text: * and ? are wildcards, [ is literal.
    escaped = pattern.replace("[", "[[]")
    return fnmatchcase(actual.lower(), escaped.lower())


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _match_one(actual: Any, pattern: Any, modifiers: list[str]) -> bool:
    text_mods = [m for m in modifiers if m in ("contains", "startswith", "endswith")]
    if "re" in modifiers:
        return isinstance(actual, str) and re.search(str(pattern), actual) is not None
    if "cidr" in modifiers:
        try:
            return ipaddress.ip_address(str(actual)) in ipaddress.ip_network(str(pattern), strict=False)
        except ValueError:
            return False
    for mod in ("lt", "lte", "gt", "gte"):
        if mod in modifiers:
            a, p = _number(actual), _number(pattern)
            if a is None or p is None:
                return False
            return {"lt": a < p, "lte": a <= p, "gt": a > p, "gte": a >= p}[mod]
    if pattern is None:
        return actual is None
    if isinstance(pattern, bool):
        if isinstance(actual, str):
            return actual.lower() == str(pattern).lower()
        return actual is pattern
    if isinstance(pattern, (int, float)) and not text_mods:
        a = _number(actual)
        return a is not None and a == float(pattern)
    if actual is None or isinstance(actual, (dict, list)):
        return False
    actual_text = str(actual)
    pattern_text = str(pattern)
    if "contains" in text_mods:
        pattern_text = f"*{pattern_text}*"
    elif "startswith" in text_mods:
        pattern_text = f"{pattern_text}*"
    elif "endswith" in text_mods:
        pattern_text = f"*{pattern_text}"
    return _glob_match(actual_text, pattern_text)


def _match_field(event: dict[str, Any], spec: str, pattern: Any) -> bool:
    name, *modifiers = spec.split("|")
    for mod in modifiers:
        if mod not in MODIFIERS:
            raise RuleError(f"modifier {mod!r} on {name} is not supported")
    values = field_values(event, name)
    if "exists" in modifiers:
        present = any(v is not None for v in values)
        return present if bool(pattern) else not present
    patterns = pattern if isinstance(pattern, list) else [pattern]
    if not values:
        values = [None]
    if "all" in modifiers:
        return all(any(_match_one(v, p, modifiers) for v in values) for p in patterns)
    return any(_match_one(v, p, modifiers) for p in patterns for v in values)


def _match_selection(event: dict[str, Any], selection: Any) -> bool:
    if isinstance(selection, dict):
        return all(_match_field(event, str(spec), pattern) for spec, pattern in selection.items())
    if isinstance(selection, list):
        if all(isinstance(s, dict) for s in selection):
            return any(_match_selection(event, s) for s in selection)
        haystack = _strings(event)
        return any(any(_glob_match(text, f"*{keyword}*") for text in haystack) for keyword in selection if isinstance(keyword, str))
    raise RuleError(f"a selection is a mapping or a list, not {type(selection).__name__}")


# ---------------------------------------------------------------------------
# Conditions
# ---------------------------------------------------------------------------

_COND_TOKEN = re.compile(r"\s*(?:(?P<lp>\()|(?P<rp>\))|(?P<word>[A-Za-z0-9_*.-]+))")


class _ConditionParser:
    def __init__(self, text: str, selections: dict[str, Predicate]) -> None:
        self.tokens: list[str] = []
        pos = 0
        text = text.strip()
        while pos < len(text):
            m = _COND_TOKEN.match(text, pos)
            if not m or m.end() == pos:
                raise RuleError(f"cannot read condition at {text[pos:pos + 15]!r}")
            pos = m.end()
            self.tokens.append(m.group("lp") or m.group("rp") or m.group("word"))
        self.pos = 0
        self.selections = selections

    def peek(self) -> str | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self) -> str:
        token = self.peek()
        if token is None:
            raise RuleError("condition ends early")
        self.pos += 1
        return token

    def parse(self) -> Predicate:
        predicate = self.expr_or()
        if self.peek() is not None:
            raise RuleError(f"unexpected {self.peek()!r} in condition")
        return predicate

    def expr_or(self) -> Predicate:
        left = self.expr_and()
        while (self.peek() or "").lower() == "or":
            self.take()
            right = self.expr_and()
            left = (lambda l, r: (lambda e: l(e) or r(e)))(left, right)
        return left

    def expr_and(self) -> Predicate:
        left = self.expr_not()
        while (self.peek() or "").lower() == "and":
            self.take()
            right = self.expr_not()
            left = (lambda l, r: (lambda e: l(e) and r(e)))(left, right)
        return left

    def expr_not(self) -> Predicate:
        if (self.peek() or "").lower() == "not":
            self.take()
            inner = self.expr_not()
            return lambda e: not inner(e)
        return self.expr_atom()

    def expr_atom(self) -> Predicate:
        token = self.take()
        if token == "(":
            inner = self.expr_or()
            if self.take() != ")":
                raise RuleError("missing ) in condition")
            return inner
        lowered = token.lower()
        if lowered in ("all", "1") or lowered.isdigit():
            if (self.peek() or "").lower() != "of":
                raise RuleError(f"expected 'of' after {token!r}")
            self.take()
            pattern = self.take()
            names = list(self.selections) if pattern == "them" else [n for n in self.selections if fnmatchcase(n, pattern)]
            if not names:
                raise RuleError(f"'of {pattern}' names no selection")
            preds = [self.selections[n] for n in names]
            if lowered == "all":
                return lambda e, ps=preds: all(p(e) for p in ps)
            needed = int(lowered)
            return lambda e, ps=preds, n=needed: sum(1 for p in ps if p(e)) >= n
        if token in ("and", "or", "not", "of", "them"):
            raise RuleError(f"unexpected keyword {token!r} in condition")
        if token not in self.selections:
            raise RuleError(f"condition names {token!r}, which is not a selection")
        return self.selections[token]


def compile_rule(rule: Rule) -> Predicate:
    detection = rule.detection
    selections: dict[str, Predicate] = {}
    for name, body in detection.items():
        if name == "condition":
            continue
        if not isinstance(name, str):
            raise RuleError(f"{rule.path}: selection names are strings")
        # Validate the selection shape and its modifiers once, against an empty event.
        try:
            _match_selection({}, body)
        except RuleError as exc:
            raise RuleError(f"{rule.path}: selection {name}: {exc}") from None
        selections[name] = (lambda b: (lambda e: _match_selection(e, b)))(body)
    if not selections:
        raise RuleError(f"{rule.path}: detection has no selections")
    if "|" in rule.condition and "count" in rule.condition:
        raise RuleError(f"{rule.path}: aggregations are not supported")
    try:
        return _ConditionParser(rule.condition, selections).parse()
    except RuleError as exc:
        raise RuleError(f"{rule.path}: {exc}") from None


def matches(rule: Rule, event: dict[str, Any]) -> bool:
    return compile_rule(rule)(event)
