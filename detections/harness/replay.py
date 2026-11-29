#!/usr/bin/env python3
"""Replay events through the rules: check the cases, match a file, or lint the rules.

    python -m detections.harness.replay check --rules DIR --cases DIR
        Every case file names a rule and lists events with the verdict each
        one expects. Exit 1 when a verdict disagrees, when a rule has no
        case file, or when a case file has no positive or no negative event.
    python -m detections.harness.replay match --rules DIR --events FILE [FILE ...]
        Print, per event, the rules that fire. Exit 0 always; this is a reader.
    python -m detections.harness.replay lint --rules DIR
        Load every rule (which validates it) and report what is wrong. Exit 1
        on any finding.

Exit 2 is an input that could not be read.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .sigma import Rule, RuleError, compile_rule, load_rule, load_rules


def _load_events(path: Path) -> list[dict[str, Any]]:
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(document, dict) and "events" in document:
        document = document["events"]
    if not isinstance(document, list):
        raise ValueError(f"{path}: expected a list of events or an object with an events list")
    return document


def cmd_lint(args: argparse.Namespace) -> int:
    findings = 0
    for path in sorted(Path(args.rules).rglob("*.yml")):
        try:
            load_rule(path)
        except RuleError as exc:
            findings += 1
            print(f"lint  {exc}")
    try:
        rules = load_rules(args.rules)
    except RuleError as exc:
        findings += 1
        print(f"lint  {exc}")
        rules = []
    if findings == 0:
        print(f"replay lint: {len(rules)} rule(s) load and compile")
    return 1 if findings else 0


def cmd_match(args: argparse.Namespace) -> int:
    rules = load_rules(args.rules)
    compiled = [(rule, compile_rule(rule)) for rule in rules]
    for file in args.events:
        for index, event in enumerate(_load_events(Path(file)), start=1):
            hits = [rule.name for rule, predicate in compiled if predicate(event)]
            label = event.get("id") or event.get("uuid") or f"#{index}"
            print(f"{Path(file).name} {label}: {', '.join(hits) if hits else '-'}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    rules = {rule.name: rule for rule in load_rules(args.rules)}
    failures = 0
    covered: set[str] = set()
    for case_path in sorted(Path(args.cases).glob("*.json")):
        document = json.loads(case_path.read_text(encoding="utf-8-sig"))
        rule_name = str(document.get("rule", case_path.stem))
        rule: Rule | None = rules.get(rule_name)
        if rule is None:
            failures += 1
            print(f"FAIL  {case_path.name}: names rule {rule_name!r}, which does not exist")
            continue
        covered.add(rule_name)
        predicate = compile_rule(rule)
        events = document.get("events", [])
        expectations = [bool(c.get("expect")) for c in events]
        if True not in expectations or False not in expectations:
            failures += 1
            print(f"FAIL  {case_path.name}: a case file needs at least one event that fires and one that does not")
        for index, case in enumerate(events, start=1):
            got = predicate(case["event"])
            want = bool(case.get("expect"))
            note = case.get("note", "")
            if got != want:
                failures += 1
                print(f"FAIL  {rule_name} event {index}: expected {'fire' if want else 'quiet'}, got {'fire' if got else 'quiet'}: {note}")
            elif args.verbose:
                print(f"ok    {rule_name} event {index}: {'fire' if got else 'quiet'}: {note}")
    for name in sorted(set(rules) - covered):
        failures += 1
        print(f"FAIL  {name}: no case file under {args.cases}")
    total_cases = sum(len(json.loads(p.read_text(encoding='utf-8-sig')).get("events", [])) for p in Path(args.cases).glob("*.json"))
    if failures:
        print(f"replay check: {failures} failure(s) over {len(rules)} rule(s), {total_cases} event(s)")
        return 1
    print(f"replay check: {len(rules)} rule(s), {total_cases} event(s), every verdict as expected")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="replay", description="Replay events through Sigma rules.")
    sub = parser.add_subparsers(dest="command", required=True)
    lint = sub.add_parser("lint")
    lint.add_argument("--rules", required=True)
    match = sub.add_parser("match")
    match.add_argument("--rules", required=True)
    match.add_argument("--events", nargs="+", required=True)
    check = sub.add_parser("check")
    check.add_argument("--rules", required=True)
    check.add_argument("--cases", required=True)
    check.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    try:
        return {"lint": cmd_lint, "match": cmd_match, "check": cmd_check}[args.command](args)
    except (RuleError, ValueError, OSError, KeyError) as exc:
        print(f"replay: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
