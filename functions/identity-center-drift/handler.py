"""The Lambda entry point: collect the instance's assignments, evaluate, report.

Runs on a schedule (stacks/apps/aws/identity-center-drift), in the account
that administers Identity Center, as a role with read access to the instance
and the identity store, publish access to one SNS topic, and nothing else.

Environment
    INSTANCE_ARN, IDENTITY_STORE_ID   the instance, discovered by the stack
    PARTITION_LABEL                   COM or GOV, the token the convention uses
    DECLARED_PERMISSION_SETS          JSON list of the permission set names the cell declares
    REPORT_TOPIC_ARN                  where the report goes
    REPORT_ALWAYS                     "true" to publish a clean report too (default: findings only)

Output
    One structured log line with the report, one CloudWatch embedded-metric
    line with the counts (namespace IdentityAsCode/IdentityCenter), and an
    SNS message when there are findings. The handler returns the report
    document. Any error is raised, so a failed run lands in the dead-letter
    queue the stack gives the function rather than disappearing.

boto3 is imported inside the functions that need it, so the pure evaluation
in rules.py and this module's own helpers are testable without it.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from rules import Assignment, Inventory, Report, evaluate

METRIC_NAMESPACE = "IdentityAsCode/IdentityCenter"


def _pages(client: Any, operation: str, **kwargs: Any):
    paginator = client.get_paginator(operation)
    for page in paginator.paginate(**kwargs):
        yield page


def collect(sso_admin: Any, identitystore: Any, instance_arn: str, identity_store_id: str) -> Inventory:
    """Everything the evaluation needs, read once. The clients are boto3's or the tests' fakes."""
    inventory = Inventory()

    for page in _pages(sso_admin, "list_permission_sets", InstanceArn=instance_arn):
        for arn in page.get("PermissionSets", []):
            described = sso_admin.describe_permission_set(InstanceArn=instance_arn, PermissionSetArn=arn)
            inventory.permission_sets[described["PermissionSet"]["Name"]] = arn

    for page in _pages(identitystore, "list_groups", IdentityStoreId=identity_store_id):
        for group in page.get("Groups", []):
            inventory.groups[group["GroupId"]] = group.get("DisplayName", "")

    user_names: dict[str, str] = {}
    for name, arn in sorted(inventory.permission_sets.items()):
        for page in _pages(sso_admin, "list_accounts_for_provisioned_permission_set", InstanceArn=instance_arn, PermissionSetArn=arn):
            for account_id in page.get("AccountIds", []):
                for assignments_page in _pages(sso_admin, "list_account_assignments", InstanceArn=instance_arn, AccountId=account_id, PermissionSetArn=arn):
                    for raw in assignments_page.get("AccountAssignments", []):
                        principal_type = raw.get("PrincipalType", "")
                        principal_id = raw.get("PrincipalId", "")
                        principal_name = None
                        if principal_type == "GROUP":
                            principal_name = inventory.groups.get(principal_id)
                        elif principal_type == "USER":
                            if principal_id not in user_names:
                                user = identitystore.describe_user(IdentityStoreId=identity_store_id, UserId=principal_id)
                                user_names[principal_id] = user.get("UserName", principal_id)
                            principal_name = user_names[principal_id]
                        inventory.assignments.append(Assignment(account_id, name, principal_type, principal_id, principal_name))
    return inventory


def metrics_document(report: Report, function_name: str) -> dict[str, Any]:
    """A CloudWatch embedded metric format record: counts as metrics, the function as the dimension."""
    counts = report.counts()
    names = {
        "UnexpectedAssignments": counts["unexpected-assignment"],
        "MissingAssignments": counts["missing-assignment"],
        "UserAssignments": counts["user-assignment"],
        "UndeclaredPermissionSets": counts["undeclared-permission-set"],
        "DeclaredPermissionSetsAbsent": counts["declared-permission-set-absent"],
        "Findings": len(report.findings),
    }
    document: dict[str, Any] = {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": METRIC_NAMESPACE,
                    "Dimensions": [["Function"]],
                    "Metrics": [{"Name": n, "Unit": "Count"} for n in names],
                }
            ],
        },
        "Function": function_name,
    }
    document.update(names)
    return document


def message_text(report: Report) -> str:
    lines = [f"Identity Center assignment check, {report.partition_label} partition: {report.summary()}.", ""]
    for finding in report.findings:
        lines.append(f"[{finding.code}] {finding.subject}: {finding.message}")
    if report.clean:
        lines.append("Nothing to report: every assignment has its group and every convention group has its assignment.")
    return "\n".join(lines)


def _env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"environment variable {name} is not set")
    return value


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    import boto3  # noqa: PLC0415 - imported here so the module imports without it

    instance_arn = _env("INSTANCE_ARN")
    identity_store_id = _env("IDENTITY_STORE_ID")
    partition_label = _env("PARTITION_LABEL")
    declared = json.loads(_env("DECLARED_PERMISSION_SETS"))
    topic_arn = _env("REPORT_TOPIC_ARN")
    report_always = os.environ.get("REPORT_ALWAYS", "false").lower() == "true"
    function_name = getattr(context, "function_name", None) or os.environ.get("AWS_LAMBDA_FUNCTION_NAME", "identity-center-drift")

    inventory = collect(boto3.client("sso-admin"), boto3.client("identitystore"), instance_arn, identity_store_id)
    report = evaluate(inventory, list(declared), partition_label)

    document = report.to_document()
    print(json.dumps({"event": "identity-center-drift", **document}))
    print(json.dumps(metrics_document(report, function_name)))

    if report.findings or report_always:
        subject = f"Identity Center {partition_label}: {len(report.findings)} finding(s)" if report.findings else f"Identity Center {partition_label}: clean"
        boto3.client("sns").publish(TopicArn=topic_arn, Subject=subject[:100], Message=message_text(report))
    return document
