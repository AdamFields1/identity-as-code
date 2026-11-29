"""The Identity Center assignment convention, checked from both sides. Pure functions, no AWS.

What this is
------------
The repository assigns Identity Center access by group name:
``AWS-<PARTITION>-<accountId>-<PermissionSetName>`` is assigned that
permission set in that account and nowhere else (modules/aws/account-assignment,
ADR 0008). Terraform writes those assignments. This module is the other
half: given what the instance holds right now, it says what does not fit
the convention, in either direction.

Contract
--------
Input
    An ``Inventory``: the permission sets in the instance by name, every
    account assignment the instance holds (account, permission set,
    principal type, principal id, principal name), and the groups the
    identity store holds by id. How it was collected is handler.py's
    business; the tests build it by hand.

Findings, each with a stable code
    user-assignment
        an assignment whose principal is a user. Principals are groups only.
    unexpected-assignment
        a group assignment whose group name does not parse, names another
        partition, or names a different account or permission set than the
        one it is assigned: an assignment made by hand.
    missing-assignment
        a convention group of this partition with no assignment for the
        account and permission set its name says: a group SCIM provisioned
        that Terraform has not applied yet, or an assignment removed by hand.
    undeclared-permission-set
        a permission set in the instance that the declared list does not
        name: created by hand.
    declared-permission-set-absent
        a declared permission set the instance does not hold: the cell and
        the instance disagree.

The report counts each code and says ``clean`` when there is nothing to
say, in the same spirit as a plan that reads no changes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

CONVENTION = re.compile(r"^AWS-(GOV|COM)-([0-9]{12})-([A-Za-z0-9]+)$")
CODES = (
    "user-assignment",
    "unexpected-assignment",
    "missing-assignment",
    "undeclared-permission-set",
    "declared-permission-set-absent",
)


@dataclass(frozen=True)
class Parsed:
    partition_label: str
    account_id: str
    permission_set_name: str


@dataclass(frozen=True)
class Assignment:
    account_id: str
    permission_set_name: str
    principal_type: str  # GROUP or USER
    principal_id: str
    principal_name: str | None = None


@dataclass
class Inventory:
    permission_sets: dict[str, str] = field(default_factory=dict)  # name -> ARN
    assignments: list[Assignment] = field(default_factory=list)
    groups: dict[str, str] = field(default_factory=dict)  # group id -> display name


@dataclass(frozen=True)
class Finding:
    code: str
    subject: str
    message: str


@dataclass
class Report:
    partition_label: str
    findings: list[Finding] = field(default_factory=list)
    assignments_checked: int = 0
    groups_checked: int = 0

    @property
    def clean(self) -> bool:
        return not self.findings

    def counts(self) -> dict[str, int]:
        counts = {code: 0 for code in CODES}
        for finding in self.findings:
            counts[finding.code] += 1
        return counts

    def summary(self) -> str:
        c = self.counts()
        return (
            f"{self.assignments_checked} assignment(s) and {self.groups_checked} convention group(s) checked: "
            f"{c['unexpected-assignment']} unexpected, {c['missing-assignment']} missing, "
            f"{c['user-assignment']} to users, {c['undeclared-permission-set']} undeclared permission set(s), "
            f"{c['declared-permission-set-absent']} declared but absent"
        )

    def to_document(self) -> dict[str, Any]:
        return {
            "partition": self.partition_label,
            "clean": self.clean,
            "summary": self.summary(),
            "counts": self.counts(),
            "findings": [{"code": f.code, "subject": f.subject, "message": f.message} for f in self.findings],
        }


def parse_group_name(name: str) -> Parsed | None:
    match = CONVENTION.match(name or "")
    if not match:
        return None
    return Parsed(match.group(1), match.group(2), match.group(3))


def evaluate(inventory: Inventory, declared_permission_sets: list[str], partition_label: str) -> Report:
    report = Report(partition_label=partition_label)
    declared = set(declared_permission_sets)
    present = set(inventory.permission_sets)

    for name in sorted(present - declared):
        report.findings.append(Finding("undeclared-permission-set", name, f"permission set {name} exists in the instance and is not in the declared list; it was created outside the cell"))
    for name in sorted(declared - present):
        report.findings.append(Finding("declared-permission-set-absent", name, f"permission set {name} is declared and the instance does not hold it"))

    expected_from_groups: dict[tuple[str, str], str] = {}
    for group_id, display_name in inventory.groups.items():
        parsed = parse_group_name(display_name)
        if parsed is None or parsed.partition_label != partition_label:
            continue
        report.groups_checked += 1
        expected_from_groups[(parsed.account_id, parsed.permission_set_name)] = display_name

    seen_pairs: set[tuple[str, str]] = set()
    for assignment in inventory.assignments:
        report.assignments_checked += 1
        subject = f"{assignment.permission_set_name} in {assignment.account_id}"
        if assignment.principal_type != "GROUP":
            who = assignment.principal_name or assignment.principal_id
            report.findings.append(Finding("user-assignment", subject, f"assigned directly to user {who}; principals are groups only, and a person's access lives in the directory of record"))
            continue
        group_name = assignment.principal_name or inventory.groups.get(assignment.principal_id)
        parsed = parse_group_name(group_name or "")
        if parsed is None:
            report.findings.append(Finding("unexpected-assignment", subject, f"assigned to group {group_name or assignment.principal_id}, whose name does not follow AWS-<PARTITION>-<accountId>-<PermissionSetName>; made by hand"))
            continue
        if parsed.partition_label != partition_label:
            report.findings.append(Finding("unexpected-assignment", subject, f"assigned to {group_name}, an {parsed.partition_label} group in the {partition_label} partition"))
            continue
        if (parsed.account_id, parsed.permission_set_name) != (assignment.account_id, assignment.permission_set_name):
            report.findings.append(Finding("unexpected-assignment", subject, f"assigned to {group_name}, whose name says {parsed.permission_set_name} in {parsed.account_id}; the name is the assignment, and this one disagrees with it"))
            continue
        seen_pairs.add((assignment.account_id, assignment.permission_set_name))

    for pair, group_name in sorted(expected_from_groups.items(), key=lambda item: item[1]):
        if pair not in seen_pairs:
            account_id, permission_set_name = pair
            report.findings.append(Finding("missing-assignment", f"{permission_set_name} in {account_id}", f"group {group_name} exists in the identity store and has no assignment; the cell has not been applied for it, or the assignment was removed by hand"))

    report.findings.sort(key=lambda f: (CODES.index(f.code), f.subject, f.message))
    return report
