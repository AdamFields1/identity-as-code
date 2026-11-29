"""Attribute flow: what a worker record becomes in the directory, and what is owned.

What this is
------------
The mapping from an HCM worker to a SCIM user, written once, and the list of
attributes the engine owns on an existing account. Ownership is the point:
an attribute the engine owns is overwritten from the feed on every run and
a hand edit to it is reverted; an attribute it does not own is never
touched, so a help desk can set a phone number without the next run
clearing it.

Contract
--------
Owned on create and on every run
    ``name.givenName``, ``name.familyName``, ``displayName`` (the preferred
    name when the feed has one), ``title``, ``userType``, ``active``, the
    enterprise extension's ``department`` and ``manager``.

Set on create, never changed
    ``userName`` (issued once, see naming.py), ``externalId`` (the worker
    id, sign included), ``emails`` (derived from the user name and the
    mail domain), and the extension's ``employeeNumber``. A name change is
    a new account by policy, not a rename, because every downstream system
    keyed on the old name would otherwise fork.

Groups
    Every provisioned worker is in ``All Workforce`` and in ``Employees``
    or ``Contractors``; each is in ``Department - <department>``. These
    are the only groups the engine manages: it adds and removes members in
    them and in no other group, so a group somebody manages by hand keeps
    its members.
"""

from __future__ import annotations

from typing import Any

from .feed import Worker

CORE_USER = "urn:ietf:params:scim:schemas:core:2.0:User"
ENTERPRISE_USER = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"
CORE_GROUP = "urn:ietf:params:scim:schemas:core:2.0:Group"

GROUP_ALL = "All Workforce"
GROUP_EMPLOYEES = "Employees"
GROUP_CONTRACTORS = "Contractors"
GROUP_DEPARTMENT_PREFIX = "Department - "


def display_name(worker: Worker) -> str:
    return f"{worker.preferred_name or worker.given_name} {worker.family_name}"


def desired_user(worker: Worker, user_name: str, domain: str, manager_target_id: str | None) -> dict[str, Any]:
    """The SCIM user a provisioned worker should be."""
    extension: dict[str, Any] = {
        "employeeNumber": worker.external_id,
        "department": worker.department,
    }
    if manager_target_id is not None:
        extension["manager"] = {"value": manager_target_id}
    return {
        "schemas": [CORE_USER, ENTERPRISE_USER],
        "externalId": worker.external_id,
        "userName": user_name,
        "name": {"givenName": worker.given_name, "familyName": worker.family_name},
        "displayName": display_name(worker),
        "title": worker.title,
        "userType": "Contractor" if worker.is_contractor else "Employee",
        "active": True,
        "emails": [{"value": f"{user_name}@{domain}", "type": "work", "primary": True}],
        ENTERPRISE_USER: extension,
    }


def desired_groups(worker: Worker) -> frozenset[str]:
    return frozenset({
        GROUP_ALL,
        GROUP_CONTRACTORS if worker.is_contractor else GROUP_EMPLOYEES,
        GROUP_DEPARTMENT_PREFIX + worker.department,
    })


def is_managed_group(display: str) -> bool:
    return display in (GROUP_ALL, GROUP_EMPLOYEES, GROUP_CONTRACTORS) or display.startswith(GROUP_DEPARTMENT_PREFIX)


# (SCIM path, how to read the value from a user document)
_OWNED: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("name.givenName", ("name", "givenName")),
    ("name.familyName", ("name", "familyName")),
    ("displayName", ("displayName",)),
    ("title", ("title",)),
    ("userType", ("userType",)),
    ("active", ("active",)),
    (f"{ENTERPRISE_USER}:department", (ENTERPRISE_USER, "department")),
    (f"{ENTERPRISE_USER}:manager", (ENTERPRISE_USER, "manager", "value")),
)


def _read(document: dict[str, Any], keys: tuple[str, ...]) -> Any:
    current: Any = document
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _as_bool(value: Any) -> Any:
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    return value


def diff_user(current: dict[str, Any], desired: dict[str, Any]) -> list[dict[str, Any]]:
    """PATCH operations that bring the owned attributes of ``current`` to ``desired``."""
    operations: list[dict[str, Any]] = []
    for path, keys in _OWNED:
        have = _read(current, keys)
        want = _read(desired, keys)
        if path == "active":
            have, want = _as_bool(have), _as_bool(want)
        if have == want or (have in (None, "") and want in (None, "")):
            continue
        if want is None:
            operations.append({"op": "remove", "path": path})
        elif path.endswith(":manager"):
            operations.append({"op": "replace", "path": path, "value": {"value": want}})
        else:
            operations.append({"op": "replace", "path": path, "value": want})
    return operations
