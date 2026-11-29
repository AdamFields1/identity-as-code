"""Every finding code from both directions, through the collector with fake clients and through the rules alone."""

from __future__ import annotations

import json

import pytest

import handler
from rules import Assignment, Inventory, evaluate, parse_group_name

INSTANCE = "arn:aws:sso:::instance/ssoins-1111111111111111"
STORE = "d-1111111111"


class FakePaginator:
    def __init__(self, pages):
        self.pages = pages

    def paginate(self, **kwargs):
        for page in self.pages(**kwargs):
            yield page


class FakeSsoAdmin:
    """Permission sets by name with their provisioned accounts and assignments, served in pages of one."""

    def __init__(self, permission_sets, assignments):
        self.permission_sets = permission_sets  # name -> arn
        self.assignments = assignments  # (arn, account) -> list of {PrincipalType, PrincipalId}
        self.calls = []

    def get_paginator(self, operation):
        if operation == "list_permission_sets":
            return FakePaginator(lambda **kw: [{"PermissionSets": [arn]} for arn in self.permission_sets.values()])
        if operation == "list_accounts_for_provisioned_permission_set":
            def pages(**kw):
                accounts = sorted({account for (arn, account) in self.assignments if arn == kw["PermissionSetArn"]})
                return [{"AccountIds": [a]} for a in accounts] or [{"AccountIds": []}]
            return FakePaginator(pages)
        if operation == "list_account_assignments":
            return FakePaginator(lambda **kw: [{"AccountAssignments": self.assignments.get((kw["PermissionSetArn"], kw["AccountId"]), [])}])
        raise AssertionError(operation)

    def describe_permission_set(self, InstanceArn, PermissionSetArn):
        self.calls.append(("describe_permission_set", PermissionSetArn))
        name = next(n for n, a in self.permission_sets.items() if a == PermissionSetArn)
        return {"PermissionSet": {"Name": name, "PermissionSetArn": PermissionSetArn}}


class FakeIdentityStore:
    def __init__(self, groups, users=None):
        self.groups = groups  # id -> display name
        self.users = users or {}

    def get_paginator(self, operation):
        assert operation == "list_groups"
        items = [{"GroupId": gid, "DisplayName": name} for gid, name in self.groups.items()]
        return FakePaginator(lambda **kw: [{"Groups": items[i:i + 2]} for i in range(0, len(items), 2)] or [{"Groups": []}])

    def describe_user(self, IdentityStoreId, UserId):
        return {"UserId": UserId, "UserName": self.users.get(UserId, UserId)}


def arn(name):
    return f"{INSTANCE.replace('instance', 'permissionSet')}/ps-{name.lower()}"


def test_parse_group_name():
    assert parse_group_name("AWS-COM-111111111111-ReadOnly").account_id == "111111111111"
    assert parse_group_name("AWS-GOV-333333333333-PlatformAdmin").partition_label == "GOV"
    assert parse_group_name("Finance Team") is None
    assert parse_group_name("AWS-COM-1111-ReadOnly") is None
    assert parse_group_name("aws-com-111111111111-readonly") is None


def test_clean_instance_reads_clean():
    groups = {"g1": "AWS-COM-111111111111-ReadOnly", "g2": "AWS-COM-222222222222-PlatformAdmin", "g3": "Finance Team"}
    sso = FakeSsoAdmin(
        {"ReadOnly": arn("ReadOnly"), "PlatformAdmin": arn("PlatformAdmin")},
        {
            (arn("ReadOnly"), "111111111111"): [{"PrincipalType": "GROUP", "PrincipalId": "g1"}],
            (arn("PlatformAdmin"), "222222222222"): [{"PrincipalType": "GROUP", "PrincipalId": "g2"}],
        },
    )
    inventory = handler.collect(sso, FakeIdentityStore(groups), INSTANCE, STORE)
    assert inventory.permission_sets == {"ReadOnly": arn("ReadOnly"), "PlatformAdmin": arn("PlatformAdmin")}
    assert len(inventory.assignments) == 2 and inventory.assignments[0].principal_name == "AWS-COM-222222222222-PlatformAdmin"
    report = evaluate(inventory, ["ReadOnly", "PlatformAdmin"], "COM")
    assert report.clean
    assert report.assignments_checked == 2 and report.groups_checked == 2
    assert report.summary().startswith("2 assignment(s) and 2 convention group(s) checked: 0 unexpected, 0 missing, 0 to users")


def test_every_finding_code_from_both_directions():
    groups = {
        "g1": "AWS-COM-111111111111-ReadOnly",
        "g2": "AWS-COM-222222222222-PlatformAdmin",  # convention group with no assignment
        "g3": "Finance Team",  # hand-made assignment to a non-convention group
        "g4": "AWS-COM-333333333333-ReadOnly",  # assigned in the wrong account
        "g5": "AWS-GOV-111111111111-ReadOnly",  # a GOV group in the COM partition
    }
    sso = FakeSsoAdmin(
        {"ReadOnly": arn("ReadOnly"), "PlatformAdmin": arn("PlatformAdmin"), "BreakGlass": arn("BreakGlass")},
        {
            (arn("ReadOnly"), "111111111111"): [
                {"PrincipalType": "GROUP", "PrincipalId": "g1"},
                {"PrincipalType": "GROUP", "PrincipalId": "g3"},
                {"PrincipalType": "GROUP", "PrincipalId": "g4"},
                {"PrincipalType": "GROUP", "PrincipalId": "g5"},
                {"PrincipalType": "USER", "PrincipalId": "u1"},
            ],
            (arn("BreakGlass"), "111111111111"): [{"PrincipalType": "USER", "PrincipalId": "u2"}],
        },
    )
    store = FakeIdentityStore(groups, users={"u1": "akhan@example.com", "u2": "breakglass1@example.com"})
    report = evaluate(handler.collect(sso, store, INSTANCE, STORE), ["ReadOnly", "PlatformAdmin", "Billing"], "COM")
    counts = report.counts()
    # g4 counts twice, on purpose: its assignment in 111111111111 is unexpected, and
    # the assignment its name promises in 333333333333 is missing.
    assert counts == {
        "user-assignment": 2,
        "unexpected-assignment": 3,
        "missing-assignment": 2,
        "undeclared-permission-set": 1,
        "declared-permission-set-absent": 1,
    }
    by_code = {}
    for f in report.findings:
        by_code.setdefault(f.code, []).append(f)
    assert sorted(f.subject for f in by_code["user-assignment"]) == ["BreakGlass in 111111111111", "ReadOnly in 111111111111"]
    assert any("akhan@example.com" in f.message for f in by_code["user-assignment"])
    assert any("Finance Team" in f.message and "does not follow" in f.message for f in by_code["unexpected-assignment"])
    assert any("333333333333" in f.message and "disagrees" in f.message for f in by_code["unexpected-assignment"])
    assert any("GOV group in the COM partition" in f.message for f in by_code["unexpected-assignment"])
    assert by_code["missing-assignment"][0].subject == "PlatformAdmin in 222222222222"
    assert by_code["undeclared-permission-set"][0].subject == "BreakGlass"
    assert by_code["declared-permission-set-absent"][0].subject == "Billing"
    # Findings are ordered by code, so a reader sees the worst first.
    assert [f.code for f in report.findings][:2] == ["user-assignment", "user-assignment"]


def test_rules_alone_handle_an_assignment_whose_group_is_unknown():
    inventory = Inventory(
        permission_sets={"ReadOnly": arn("ReadOnly")},
        assignments=[Assignment("111111111111", "ReadOnly", "GROUP", "g-deleted", None)],
        groups={},
    )
    report = evaluate(inventory, ["ReadOnly"], "COM")
    assert report.counts()["unexpected-assignment"] == 1 and "g-deleted" in report.findings[0].message


def test_metrics_document_and_message_text():
    inventory = Inventory(permission_sets={"ReadOnly": arn("ReadOnly")}, assignments=[Assignment("111111111111", "ReadOnly", "USER", "u1", "akhan@example.com")], groups={})
    report = evaluate(inventory, ["ReadOnly"], "COM")
    metrics = handler.metrics_document(report, "identity-center-drift-prod")
    assert metrics["_aws"]["CloudWatchMetrics"][0]["Namespace"] == "IdentityAsCode/IdentityCenter"
    assert metrics["Function"] == "identity-center-drift-prod" and metrics["UserAssignments"] == 1 and metrics["Findings"] == 1
    assert json.dumps(metrics)  # serialisable as one log line
    text = handler.message_text(report)
    assert text.startswith("Identity Center assignment check, COM partition:") and "[user-assignment] ReadOnly in 111111111111" in text
    clean = handler.message_text(evaluate(Inventory(permission_sets={"ReadOnly": arn("ReadOnly")}), ["ReadOnly"], "COM"))
    assert "Nothing to report" in clean


def test_handler_refuses_a_missing_environment_variable(monkeypatch):
    for name in ("INSTANCE_ARN", "IDENTITY_STORE_ID", "PARTITION_LABEL", "DECLARED_PERMISSION_SETS", "REPORT_TOPIC_ARN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(__import__("sys").modules, "boto3", type("boto3", (), {"client": staticmethod(lambda *_a, **_k: None)}))
    with pytest.raises(RuntimeError, match="INSTANCE_ARN is not set"):
        handler.lambda_handler({}, None)


def test_handler_end_to_end_with_fake_boto3(monkeypatch, capsys):
    groups = {"g1": "AWS-COM-111111111111-ReadOnly"}
    sso = FakeSsoAdmin({"ReadOnly": arn("ReadOnly")}, {(arn("ReadOnly"), "111111111111"): [{"PrincipalType": "GROUP", "PrincipalId": "g1"}, {"PrincipalType": "USER", "PrincipalId": "u1"}]})
    store = FakeIdentityStore(groups, users={"u1": "akhan@example.com"})
    published = []

    class FakeSns:
        def publish(self, **kwargs):
            published.append(kwargs)
            return {"MessageId": "m"}

    clients = {"sso-admin": sso, "identitystore": store, "sns": FakeSns()}
    monkeypatch.setitem(__import__("sys").modules, "boto3", type("boto3", (), {"client": staticmethod(lambda name, **_k: clients[name])}))
    monkeypatch.setenv("INSTANCE_ARN", INSTANCE)
    monkeypatch.setenv("IDENTITY_STORE_ID", STORE)
    monkeypatch.setenv("PARTITION_LABEL", "COM")
    monkeypatch.setenv("DECLARED_PERMISSION_SETS", json.dumps(["ReadOnly"]))
    monkeypatch.setenv("REPORT_TOPIC_ARN", "arn:aws:sns:us-east-1:111111111111:identity-center-drift-prod-reports")

    document = handler.lambda_handler({}, type("Context", (), {"function_name": "identity-center-drift-prod"})())
    assert document["clean"] is False and document["counts"]["user-assignment"] == 1
    assert len(published) == 1 and published[0]["Subject"] == "Identity Center COM: 1 finding(s)"
    lines = capsys.readouterr().out.strip().splitlines()
    assert json.loads(lines[0])["event"] == "identity-center-drift"
    assert json.loads(lines[1])["UserAssignments"] == 1

    # A clean run publishes nothing unless asked to.
    sso.assignments[(arn("ReadOnly"), "111111111111")] = [{"PrincipalType": "GROUP", "PrincipalId": "g1"}]
    published.clear()
    assert handler.lambda_handler({}, None)["clean"] is True and published == []
    monkeypatch.setenv("REPORT_ALWAYS", "true")
    handler.lambda_handler({}, None)
    assert published and published[0]["Subject"] == "Identity Center COM: clean"
