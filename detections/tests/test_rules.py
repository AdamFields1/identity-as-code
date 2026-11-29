"""Every rule in the tree loads, has a placeholder id, has a case file, and every case verdict holds."""

from __future__ import annotations

import json
import shutil

from detections.harness import replay
from detections.harness.sigma import compile_rule, load_rules
from detections.tests.conftest import CASES, RULES


def test_every_rule_loads_with_a_unique_placeholder_id():
    rules = load_rules(RULES)
    assert len(rules) == 11
    ids = [r.id for r in rules]
    assert len(set(ids)) == len(ids)
    for rule in rules:
        assert len(set(rule.id.replace("-", ""))) == 1, f"{rule.name}: id is not a placeholder"
        assert rule.level in ("medium", "high", "critical")
        assert any(t.startswith("attack.t") for t in rule.tags), f"{rule.name}: no technique tag"
        assert rule.logsource["product"] in ("azure", "okta")


def test_every_rule_has_a_case_file_with_both_verdicts():
    names = {r.name for r in load_rules(RULES)}
    case_files = {p.stem: p for p in CASES.glob("*.json")}
    assert names == set(case_files), f"rules without cases: {names - set(case_files)}; cases without rules: {set(case_files) - names}"
    for name, path in case_files.items():
        document = json.loads(path.read_text(encoding="utf-8"))
        assert document["rule"] == name
        verdicts = [bool(c["expect"]) for c in document["events"]]
        assert True in verdicts and False in verdicts, f"{name}: needs a firing and a quiet event"
        for case in document["events"]:
            assert case.get("note"), f"{name}: every event says what it shows"


def test_every_case_verdict_holds():
    rules = {r.name: compile_rule(r) for r in load_rules(RULES)}
    for path in CASES.glob("*.json"):
        document = json.loads(path.read_text(encoding="utf-8"))
        predicate = rules[document["rule"]]
        for index, case in enumerate(document["events"], start=1):
            assert predicate(case["event"]) is bool(case["expect"]), f"{document['rule']} event {index}: {case['note']}"


def test_cli_check_lint_and_match(capsys, tmp_path):
    assert replay.main(["check", "--rules", str(RULES), "--cases", str(CASES)]) == 0
    out = capsys.readouterr().out
    assert "every verdict as expected" in out and "11 rule(s)" in out

    assert replay.main(["lint", "--rules", str(RULES)]) == 0
    assert "11 rule(s) load and compile" in capsys.readouterr().out

    events = tmp_path / "events.json"
    events.write_text(json.dumps([
        {"id": "e1", "userPrincipalName": "breakglass1@example.com", "status": {"errorCode": 0}},
        {"id": "e2", "userPrincipalName": "akhan@example.com", "clientAppUsed": "Browser", "status": {"errorCode": 0}},
    ]), encoding="utf-8")
    assert replay.main(["match", "--rules", str(RULES), "--events", str(events)]) == 0
    out = capsys.readouterr().out
    assert "e1: break_glass_account_sign_in" in out and "e2: -" in out


def test_cli_check_fails_on_a_wrong_verdict_and_a_missing_case(capsys, tmp_path):
    cases = tmp_path / "cases"
    shutil.copytree(CASES, cases)
    wrong = cases / "api_token_created.json"
    document = json.loads(wrong.read_text(encoding="utf-8"))
    document["events"][0]["expect"] = False
    wrong.write_text(json.dumps(document), encoding="utf-8")
    (cases / "break_glass_account_sign_in.json").unlink()
    assert replay.main(["check", "--rules", str(RULES), "--cases", str(cases)]) == 1
    out = capsys.readouterr().out
    assert "api_token_created event 1: expected quiet, got fire" in out
    assert "break_glass_account_sign_in: no case file" in out


def test_cli_lint_names_a_broken_rule(capsys, tmp_path):
    rules = tmp_path / "rules"
    shutil.copytree(RULES, rules)
    bad = rules / "okta" / "api_token_created.yml"
    bad.write_text(bad.read_text(encoding="utf-8").replace("eventType:", "eventType|base64:"), encoding="utf-8")
    assert replay.main(["lint", "--rules", str(rules)]) == 1
    assert "modifier 'base64'" in capsys.readouterr().out
