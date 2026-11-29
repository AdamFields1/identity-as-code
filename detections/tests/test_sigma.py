"""The matcher implements the Sigma subset the rules use, and refuses what it does not."""

from __future__ import annotations

from pathlib import Path

import pytest

from detections.harness.sigma import Rule, RuleError, compile_rule, field_values, load_rule


def rule_with(detection: dict, path: str = "inline.yml") -> Rule:
    return Rule(
        path=Path(path), title="t", id="11111111-1111-1111-1111-111111111111", status="test", description="d",
        level="low", logsource={"product": "azure", "service": "signinlogs"}, detection=detection,
        condition=detection["condition"], tags=["attack.t1078.004"], falsepositives=["Unknown"],
    )


def fires(detection: dict, event: dict) -> bool:
    return compile_rule(rule_with(detection))(event)


def test_field_values_walk_nested_objects_and_lists_case_insensitively():
    event = {"Status": {"errorCode": 0}, "targetResources": [{"modifiedProperties": [{"newValue": "a"}, {"newValue": "b"}]}, {"modifiedProperties": [{"newValue": "c"}]}]}
    assert field_values(event, "status.errorcode") == [0]
    assert field_values(event, "targetResources.modifiedProperties.newValue") == ["a", "b", "c"]
    assert field_values(event, "missing.path") == []


def test_strings_match_case_insensitively_with_wildcards_and_lists_are_or():
    detection = {"selection": {"clientAppUsed": ["IMAP4", "POP3", "Exchange*"]}, "condition": "selection"}
    assert fires(detection, {"clientAppUsed": "imap4"})
    assert fires(detection, {"clientAppUsed": "Exchange ActiveSync"})
    assert not fires(detection, {"clientAppUsed": "Browser"})
    assert not fires(detection, {})


def test_numbers_booleans_and_null():
    assert fires({"s": {"status.errorCode": 0}, "condition": "s"}, {"status": {"errorCode": 0}})
    assert fires({"s": {"status.errorCode": 0}, "condition": "s"}, {"status": {"errorCode": "0"}})
    assert not fires({"s": {"status.errorCode": 0}, "condition": "s"}, {"status": {"errorCode": 53003}})
    assert fires({"s": {"isInteractive": True}, "condition": "s"}, {"isInteractive": True})
    assert fires({"s": {"isInteractive": True}, "condition": "s"}, {"isInteractive": "true"})
    assert not fires({"s": {"isInteractive": True}, "condition": "s"}, {"isInteractive": False})
    assert fires({"s": {"initiatedBy.app": None}, "condition": "s"}, {"initiatedBy": {"app": None}})
    assert fires({"s": {"initiatedBy.app": None}, "condition": "s"}, {})
    assert not fires({"s": {"initiatedBy.app": None}, "condition": "s"}, {"initiatedBy": {"app": {"appId": "x"}}})


def test_modifiers():
    event = {"activityDisplayName": "Update application - Certificates and secrets management", "ipAddress": "203.0.113.9", "count": 7, "initiatedBy": {"app": {"appId": "x"}, "user": None}}
    assert fires({"s": {"activityDisplayName|contains": "secrets management"}, "condition": "s"}, event)
    assert fires({"s": {"activityDisplayName|startswith": "update application"}, "condition": "s"}, event)
    assert fires({"s": {"activityDisplayName|endswith": "management"}, "condition": "s"}, event)
    assert fires({"s": {"activityDisplayName|contains|all": ["Update", "secrets"]}, "condition": "s"}, event)
    assert not fires({"s": {"activityDisplayName|contains|all": ["Update", "nothing"]}, "condition": "s"}, event)
    assert fires({"s": {"activityDisplayName|re": "Certificates and secrets"}, "condition": "s"}, event)
    assert not fires({"s": {"activityDisplayName|re": "certificates and secrets"}, "condition": "s"}, event)  # re is case-sensitive
    assert fires({"s": {"ipAddress|cidr": "203.0.113.0/24"}, "condition": "s"}, event)
    assert not fires({"s": {"ipAddress|cidr": "198.51.100.0/24"}, "condition": "s"}, event)
    assert fires({"s": {"initiatedBy.app.appId|exists": True}, "condition": "s"}, event)
    assert fires({"s": {"initiatedBy.user.userPrincipalName|exists": False}, "condition": "s"}, event)
    assert fires({"s": {"count|gte": 7, "count|lt": 8}, "condition": "s"}, event)
    assert not fires({"s": {"count|gt": 7}, "condition": "s"}, event)


def test_unknown_modifier_is_refused_at_compile():
    with pytest.raises(RuleError, match="modifier 'base64' on x is not supported"):
        compile_rule(rule_with({"s": {"x|base64": "a"}, "condition": "s"}))


def test_selection_lists_of_maps_are_or_and_keyword_lists_search_everything():
    detection = {"s": [{"a": 1}, {"b": 2}], "condition": "s"}
    assert fires(detection, {"b": 2}) and not fires(detection, {"c": 3})
    keywords = {"k": ["password spray", "PT24H"], "condition": "k"}
    assert fires(keywords, {"targetResources": [{"modifiedProperties": [{"newValue": "\"PT24H\""}]}]})
    assert not fires(keywords, {"x": "nothing here"})


def test_conditions_and_or_not_parens_and_of():
    detection = {
        "selection": {"a": 1},
        "filter_one": {"b": 1},
        "filter_two": {"c": 1},
        "extra": {"d": 1},
        "condition": "selection and not (filter_one or filter_two)",
    }
    assert fires(detection, {"a": 1})
    assert not fires(detection, {"a": 1, "b": 1})
    assert not fires(detection, {"a": 1, "c": 1})
    detection["condition"] = "1 of filter_*"
    assert fires(detection, {"c": 1}) and not fires(detection, {"d": 1})
    detection["condition"] = "all of filter_*"
    assert fires(detection, {"b": 1, "c": 1}) and not fires(detection, {"b": 1})
    detection["condition"] = "2 of them"
    assert fires(detection, {"a": 1, "d": 1}) and not fires(detection, {"a": 1})
    detection["condition"] = "all of them"
    assert fires(detection, {"a": 1, "b": 1, "c": 1, "d": 1})


def test_condition_errors_are_named():
    with pytest.raises(RuleError, match="names 'nope', which is not a selection"):
        compile_rule(rule_with({"s": {"a": 1}, "condition": "nope"}))
    with pytest.raises(RuleError, match="'of zzz\\*' names no selection"):
        compile_rule(rule_with({"s": {"a": 1}, "condition": "1 of zzz*"}))
    with pytest.raises(RuleError, match="ends early"):
        compile_rule(rule_with({"s": {"a": 1}, "condition": "(s"}))
    with pytest.raises(RuleError, match="missing \\)"):
        compile_rule(rule_with({"s": {"a": 1}, "condition": "(s s"}))
    with pytest.raises(RuleError, match="aggregations are not supported"):
        compile_rule(rule_with({"s": {"a": 1}, "condition": "s | count() > 5"}))
    with pytest.raises(RuleError, match="has no selections"):
        compile_rule(rule_with({"condition": "s"}))


def test_load_rule_validates_the_document(tmp_path):
    good = tmp_path / "good.yml"
    good.write_text(
        "title: T\nid: 11111111-1111-1111-1111-111111111111\nstatus: experimental\ndescription: D\nauthor: A\n"
        "date: 2026-11-29\ntags: [attack.persistence, attack.t1098.001]\nlogsource: {product: okta, service: okta}\n"
        "detection:\n  selection:\n    eventType: system.api_token.create\n  condition: selection\n"
        "falsepositives: [Unknown]\nlevel: medium\n",
        encoding="utf-8",
    )
    rule = load_rule(good)
    assert rule.name == "good" and compile_rule(rule)({"eventType": "system.api_token.create"})

    def broken(text: str, message: str) -> None:
        path = tmp_path / "bad.yml"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(RuleError, match=message):
            load_rule(path)

    base = good.read_text(encoding="utf-8")
    broken(base.replace("level: medium", "level: severe"), "level 'severe'")
    broken(base.replace("id: 11111111-1111-1111-1111-111111111111", "id: not-a-uuid"), "lower-case UUID")
    broken(base.replace("tags: [attack.persistence, attack.t1098.001]", "tags: [persistence]"), "tags not in attack")
    broken(base.replace("falsepositives: [Unknown]\n", ""), "missing falsepositives")
    broken(base.replace("  condition: selection\n", "  condition: nothing\n"), "not a selection")
    broken("title: [\n", "not YAML")
