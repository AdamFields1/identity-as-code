"""Plan the joiners, movers, and leavers: a pure function of the feed and the directory.

What this is
------------
The plan is what Terraform's plan is to a stack: every change the engine
would make, counted and listed, before anything is written. It is computed
from four inputs that are all files or reads (the feed, a snapshot of the
directory, the name ledger, the reserved names) and a policy, so the same
inputs give the same plan on a workstation, in a pull request, and on the
schedule, and a run that changes nothing says ``0 to create, 0 to update,
0 to deactivate`` in those words.

Contract
--------
States, decided per worker from the feed and the as-of date
    provision
        ``active`` or ``leave`` and the hire date is within ``preboard_days``
        of today or in the past: the account exists and is active.
    leaver
        ``terminated`` with a termination date on or before today, or a
        contractor whose ``end_date`` has passed. The account is
        deactivated, never deleted; retention is the directory's.
    pending termination
        ``terminated`` with a future date: nothing changes, a warning says
        when.
    not yet
        a hire date beyond the preboard window: nothing is created, a
        warning says when it will be.

Joiner
    No account for the worker's externalId and the state is provision: a
    name is issued (naming.py) and a create is planned, with the manager
    set when the manager already has an account and deferred to apply when
    the manager is being created in the same run.
Mover
    An account exists and an owned attribute or a managed group membership
    differs from the feed: a patch with exactly the differing paths.
Leaver
    An active account and the state is leaver: a deactivation.
Rehire
    An inactive account under the worker's externalId and the state is
    provision: a reactivation that also brings the owned attributes current.
    The name comes back with the account.

What is never done
    Nobody is deactivated for being absent from the feed. An account whose
    externalId the feed does not mention is reported as an anomaly and left
    alone, because a feed that lost a department is more likely than a
    department that left. Deletion is not an action this engine has.

Breaker
    If the plan would deactivate more than ``max_deactivations`` accounts, or
    more than ``max_deactivation_fraction`` of the active ones, whichever is
    larger, the plan is refused as a whole. The list is still printed, so a
    person can read it and raise the limit for one run on purpose.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

from .attributes import ENTERPRISE_USER, desired_groups, desired_user, diff_user, is_managed_group
from .feed import Feed, Worker
from .naming import Authority, Ledger, NamingError, issue_name


@dataclass(frozen=True)
class Policy:
    domain: str = "example.com"
    preboard_days: int = 7
    contractor_notice_days: int = 14
    max_deactivations: int = 10
    max_deactivation_fraction: float = 0.05
    deactivate_on_leave: bool = False
    name_max_length: int = 20


@dataclass
class DirectoryUser:
    target_id: str
    external_id: str | None
    user_name: str
    active: bool
    document: dict[str, Any]
    groups: frozenset[str] = frozenset()


@dataclass
class DirectorySnapshot:
    """What the directory holds right now: users with their group names, and the groups by name."""

    users: list[DirectoryUser] = field(default_factory=list)
    groups: dict[str, str] = field(default_factory=dict)

    def by_external_id(self) -> dict[str, DirectoryUser]:
        return {u.external_id: u for u in self.users if u.external_id is not None}

    def holder(self, name: str) -> str | None:
        wanted = name.lower()
        for user in self.users:
            if user.user_name.lower() == wanted:
                return user.external_id if user.external_id is not None else f"directory:{user.target_id}"
        return None

    @property
    def active_count(self) -> int:
        return sum(1 for u in self.users if u.active)

    def to_document(self) -> dict[str, Any]:
        return {
            "users": [
                {
                    "id": u.target_id,
                    "externalId": u.external_id,
                    "userName": u.user_name,
                    "active": u.active,
                    "document": u.document,
                    "groups": sorted(u.groups),
                }
                for u in self.users
            ],
            "groups": dict(sorted(self.groups.items())),
        }

    @classmethod
    def from_document(cls, document: dict[str, Any]) -> "DirectorySnapshot":
        users = [
            DirectoryUser(
                target_id=str(u["id"]),
                external_id=(None if u.get("externalId") is None else str(u["externalId"])),
                user_name=str(u["userName"]),
                active=bool(u.get("active", True)),
                document=dict(u.get("document", {})),
                groups=frozenset(u.get("groups", [])),
            )
            for u in document.get("users", [])
        ]
        return cls(users=users, groups=dict(document.get("groups", {})))

    @classmethod
    def load(cls, path: str | Path) -> "DirectorySnapshot":
        return cls.from_document(json.loads(Path(path).read_text(encoding="utf-8-sig")))


@dataclass
class Create:
    worker: Worker
    user_name: str
    name_reason: str
    document: dict[str, Any]
    manager_external_id: str | None
    groups: frozenset[str]


@dataclass
class Update:
    worker: Worker
    target_id: str
    user_name: str
    operations: list[dict[str, Any]]
    group_add: frozenset[str]
    group_remove: frozenset[str]
    manager_external_id: str | None
    reactivate: bool = False


@dataclass
class Deactivate:
    worker: Worker
    target_id: str
    user_name: str
    reason: str


@dataclass
class Notice:
    level: str  # "warning" or "anomaly"
    code: str
    subject: str
    message: str


@dataclass
class Plan:
    as_of: date
    creates: list[Create] = field(default_factory=list)
    updates: list[Update] = field(default_factory=list)
    deactivates: list[Deactivate] = field(default_factory=list)
    unchanged: int = 0
    never_provisioned: int = 0
    notices: list[Notice] = field(default_factory=list)
    refusal: str | None = None

    @property
    def reactivates(self) -> list[Update]:
        return [u for u in self.updates if u.reactivate]

    @property
    def plain_updates(self) -> list[Update]:
        return [u for u in self.updates if not u.reactivate]

    @property
    def has_changes(self) -> bool:
        return bool(self.creates or self.updates or self.deactivates)

    def warnings(self) -> list[Notice]:
        return [n for n in self.notices if n.level == "warning"]

    def anomalies(self) -> list[Notice]:
        return [n for n in self.notices if n.level == "anomaly"]

    def counts(self) -> dict[str, int]:
        return {
            "create": len(self.creates),
            "update": len(self.plain_updates),
            "reactivate": len(self.reactivates),
            "deactivate": len(self.deactivates),
            "unchanged": self.unchanged,
            "warnings": len(self.warnings()),
            "anomalies": len(self.anomalies()),
        }

    def summary(self) -> str:
        c = self.counts()
        return (
            f"{c['create']} to create, {c['update']} to update, {c['reactivate']} to reactivate, "
            f"{c['deactivate']} to deactivate; {c['unchanged']} unchanged; "
            f"{c['warnings']} warning(s), {c['anomalies']} anomaly(ies)"
        )

    def to_document(self) -> dict[str, Any]:
        """A report with worker ids, names, and paths. Never attribute values."""
        return {
            "as_of": self.as_of.isoformat(),
            "counts": self.counts(),
            "refusal": self.refusal,
            "creates": [
                {"worker_id": a.worker.worker_id, "user_name": a.user_name, "name": a.name_reason, "groups": sorted(a.groups)}
                for a in self.creates
            ],
            "updates": [
                {
                    "worker_id": a.worker.worker_id,
                    "user_name": a.user_name,
                    "reactivate": a.reactivate,
                    "paths": [op.get("path", "") for op in a.operations],
                    "group_add": sorted(a.group_add),
                    "group_remove": sorted(a.group_remove),
                    "manager_deferred": a.manager_external_id is not None,
                }
                for a in self.updates
            ],
            "deactivates": [
                {"worker_id": a.worker.worker_id, "user_name": a.user_name, "reason": a.reason} for a in self.deactivates
            ],
            "notices": [{"level": n.level, "code": n.code, "subject": n.subject, "message": n.message} for n in self.notices],
        }


def classify(worker: Worker, as_of: date, policy: Policy) -> str:
    if worker.status == "terminated":
        assert worker.termination_date is not None
        return "leaver" if worker.termination_date <= as_of else "pending_termination"
    if worker.is_contractor and worker.end_date is not None and worker.end_date < as_of:
        return "leaver"
    if worker.status == "leave" and policy.deactivate_on_leave:
        return "leaver"
    if worker.hire_date > as_of + timedelta(days=policy.preboard_days):
        return "not_yet"
    return "provision"


def build_plan(
    feed: Feed,
    directory: DirectorySnapshot,
    ledger: Ledger,
    authorities: Iterable[Authority],
    policy: Policy,
    as_of: date,
) -> Plan:
    plan = Plan(as_of=as_of)
    by_ext = directory.by_external_id()
    feed_ids = {w.external_id for w in feed.workers}
    extra_authorities = list(authorities)

    def notice(level: str, code: str, worker: Worker, message: str) -> None:
        plan.notices.append(Notice(level, code, f"worker {worker.worker_id}", message))

    decisions: list[tuple[Worker, str, DirectoryUser | None]] = []
    creating: set[str] = set()
    for worker in feed.workers:
        state = classify(worker, as_of, policy)
        existing = by_ext.get(worker.external_id)
        if existing is not None and state == "not_yet":
            state = "provision"  # an account that already exists is kept current, whatever the hire date says
        decisions.append((worker, state, existing))
        if existing is None and state == "provision":
            creating.add(worker.external_id)

    def manager_ref(worker: Worker) -> tuple[str | None, str | None]:
        """(manager target id now, or the external id to resolve at apply)."""
        if worker.manager_id is None:
            return None, None
        ext = str(worker.manager_id)
        if ext in by_ext:
            return by_ext[ext].target_id, None
        if ext in creating:
            return None, ext
        notice("warning", "manager-not-provisioned", worker, f"manager {ext} has no account; the manager attribute is left unset")
        return None, None

    for worker, state, existing in decisions:
        if state == "provision" and worker.is_contractor and worker.end_date is not None:
            days_left = (worker.end_date - as_of).days
            if 0 <= days_left <= policy.contractor_notice_days:
                notice("warning", "contract-ending", worker, f"contract ends {worker.end_date.isoformat()}, in {days_left} day(s)")
        if state == "pending_termination":
            assert worker.termination_date is not None
            notice("warning", "termination-pending", worker, f"terminated effective {worker.termination_date.isoformat()}; the account stays active until then")
        if state == "not_yet":
            notice("warning", "hire-in-future", worker, f"hire date {worker.hire_date.isoformat()} is beyond the {policy.preboard_days}-day preboard window; nothing created yet")
            continue

        if existing is None:
            if state == "leaver":
                plan.never_provisioned += 1
                continue
            if state != "provision":
                continue
            try:
                issued = issue_name(worker, ledger, [directory, *extra_authorities], policy.name_max_length)
            except NamingError as exc:
                notice("anomaly", "name-not-issued", worker, str(exc))
                continue
            manager_now, manager_later = manager_ref(worker)
            document = desired_user(worker, issued.user_name, policy.domain, manager_now)
            plan.creates.append(Create(worker, issued.user_name, issued.reason, document, manager_later, desired_groups(worker)))
            continue

        if state == "leaver":
            if existing.active:
                reason = "contract ended" if (worker.is_contractor and worker.status != "terminated") else "terminated"
                plan.deactivates.append(Deactivate(worker, existing.target_id, existing.user_name, reason))
            else:
                plan.unchanged += 1
            continue

        manager_now, manager_later = manager_ref(worker)
        desired = desired_user(worker, existing.user_name, policy.domain, manager_now)
        current = dict(existing.document)
        if manager_later is not None:
            # The manager is created later in this run; apply sets it. Do not plan a removal now.
            current.setdefault(ENTERPRISE_USER, {})
            desired[ENTERPRISE_USER]["manager"] = current[ENTERPRISE_USER].get("manager")
            if desired[ENTERPRISE_USER]["manager"] is None:
                desired[ENTERPRISE_USER].pop("manager", None)
        operations = diff_user(current, desired)
        wanted_groups = desired_groups(worker)
        managed_now = frozenset(g for g in existing.groups if is_managed_group(g))
        group_add = wanted_groups - existing.groups
        group_remove = managed_now - wanted_groups
        if not existing.active:
            plan.updates.append(Update(worker, existing.target_id, existing.user_name, operations, group_add, group_remove, manager_later, reactivate=True))
        elif operations or group_add or group_remove or manager_later is not None:
            plan.updates.append(Update(worker, existing.target_id, existing.user_name, operations, group_add, group_remove, manager_later))
        else:
            plan.unchanged += 1

    for user in directory.users:
        if user.external_id is None:
            plan.notices.append(Notice("anomaly", "no-external-id", f"account {user.user_name}", "the account carries no externalId, so no worker can claim it; left alone"))
        elif user.external_id not in feed_ids and user.active:
            plan.notices.append(Notice("anomaly", "not-in-feed", f"account {user.user_name}", f"externalId {user.external_id} is not in the feed; left active, never deactivated for absence"))

    limit = max(policy.max_deactivations, int(directory.active_count * policy.max_deactivation_fraction))
    if len(plan.deactivates) > limit:
        plan.refusal = (
            f"{len(plan.deactivates)} deactivations exceed the limit of {limit} "
            f"(the larger of max_deactivations={policy.max_deactivations} and "
            f"{policy.max_deactivation_fraction:.0%} of {directory.active_count} active accounts); "
            "read the list, then raise --max-deactivations for one run if every entry is right"
        )
    return plan
