"""Apply a plan to the directory, in an order that always works.

Managers are created before the people who report to them, so a joiner's
manager attribute can be set on creation when the manager is also a joiner.
Every created name is recorded in the ledger and the ledger is saved before
the next create, so a run that dies half way leaves a ledger that knows
every name the directory already holds. Groups the plan references are
created when the directory lacks them. Deactivations go last.

The first error stops the run. What was applied stays applied, the same way
a Terraform apply that fails half way leaves state behind for the next plan
to read: the next plan starts from the directory as it is, and a create that
succeeded is an update the second time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from .attributes import ENTERPRISE_USER
from .naming import Ledger
from .plan import Create, Plan
from .scim import SCIMClient, SCIMError, quote_filter_value


class ApplyError(RuntimeError):
    """The plan could not be applied. The message says how far it got."""


@dataclass
class ApplyResult:
    created: int = 0
    updated: int = 0
    reactivated: int = 0
    deactivated: int = 0
    groups_created: int = 0
    members_added: int = 0
    members_removed: int = 0
    new_ids: dict[str, str] = field(default_factory=dict)

    def summary(self) -> str:
        return (
            f"{self.created} created, {self.updated} updated, {self.reactivated} reactivated, "
            f"{self.deactivated} deactivated; {self.groups_created} group(s) created, "
            f"{self.members_added} membership(s) added, {self.members_removed} removed"
        )


def order_creates(creates: list[Create]) -> list[Create]:
    """Managers first. The feed reader refused loops, so this always finishes."""
    by_ext = {c.worker.external_id: c for c in creates}
    ordered: list[Create] = []
    placed: set[str] = set()

    def place(create: Create) -> None:
        if create.worker.external_id in placed:
            return
        manager = create.manager_external_id
        if manager is not None and manager in by_ext:
            place(by_ext[manager])
        placed.add(create.worker.external_id)
        ordered.append(create)

    for create in creates:
        place(create)
    return ordered


def _member_add(user_id: str) -> dict[str, Any]:
    return {"op": "add", "path": "members", "value": [{"value": user_id}]}


def _member_remove(user_id: str) -> dict[str, Any]:
    return {"op": "remove", "path": f"members[value eq {quote_filter_value(user_id)}]"}


def apply_plan(plan: Plan, client: SCIMClient, ledger: Ledger, ledger_path: str | Path, as_of: date) -> ApplyResult:
    if plan.refusal:
        raise ApplyError(f"refused: {plan.refusal}")
    result = ApplyResult()

    group_ids: dict[str, str] = {str(g.get("displayName", "")): str(g["id"]) for g in client.list_groups()}
    wanted_groups: set[str] = set()
    for create in plan.creates:
        wanted_groups |= set(create.groups)
    for update in plan.updates:
        wanted_groups |= set(update.group_add) | set(update.group_remove)
    for name in sorted(wanted_groups - set(group_ids)):
        created = client.create_group(name)
        group_ids[name] = str(created["id"])
        result.groups_created += 1

    def membership(user_id: str, add: set[str] | frozenset[str], remove: set[str] | frozenset[str]) -> None:
        for name in sorted(add):
            client.patch_group(group_ids[name], [_member_add(user_id)])
            result.members_added += 1
        for name in sorted(remove):
            if name in group_ids:
                client.patch_group(group_ids[name], [_member_remove(user_id)])
                result.members_removed += 1

    try:
        for create in order_creates(plan.creates):
            document = dict(create.document)
            if create.manager_external_id is not None and create.manager_external_id in result.new_ids:
                extension = dict(document.get(ENTERPRISE_USER, {}))
                extension["manager"] = {"value": result.new_ids[create.manager_external_id]}
                document[ENTERPRISE_USER] = extension
            created = client.create_user(document)
            user_id = str(created["id"])
            result.new_ids[create.worker.external_id] = user_id
            ledger.record(create.worker.worker_id, create.user_name, as_of)
            ledger.save(ledger_path)
            result.created += 1
            membership(user_id, create.groups, frozenset())

        for update in plan.updates:
            operations = list(update.operations)
            if update.manager_external_id is not None and update.manager_external_id in result.new_ids:
                operations.append({"op": "replace", "path": f"{ENTERPRISE_USER}:manager", "value": {"value": result.new_ids[update.manager_external_id]}})
            if operations:
                client.patch_user(update.target_id, operations)
            membership(update.target_id, update.group_add, update.group_remove)
            if update.reactivate:
                result.reactivated += 1
            else:
                result.updated += 1

        for deactivate in plan.deactivates:
            client.patch_user(deactivate.target_id, [{"op": "replace", "path": "active", "value": False}])
            result.deactivated += 1
    except SCIMError as exc:
        raise ApplyError(f"{exc}; applied so far: {result.summary()}") from exc
    return result
