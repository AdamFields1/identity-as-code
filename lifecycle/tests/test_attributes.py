"""The attribute flow writes what the contract says and diffs only what it owns."""

from __future__ import annotations

from lifecycle.engine.attributes import (
    ENTERPRISE_USER,
    GROUP_ALL,
    GROUP_CONTRACTORS,
    GROUP_EMPLOYEES,
    desired_groups,
    desired_user,
    diff_user,
    is_managed_group,
)
from lifecycle.engine.feed import parse_feed


def workers():
    doc = {
        "workers": [
            {"worker_id": 1001, "worker_type": "employee", "given_name": "Priya", "family_name": "Natarajan",
             "preferred_name": "Pri", "status": "active", "hire_date": "2019-03-04", "department": "Engineering",
             "title": "Director", "location": "Albuquerque"},
            {"worker_id": -2001, "worker_type": "contractor", "given_name": "Omar", "family_name": "Haddad",
             "status": "active", "hire_date": "2026-06-01", "end_date": "2027-05-31", "department": "Finance",
             "manager_id": 1001},
        ]
    }
    return parse_feed(doc).by_id()


def test_desired_user_shape():
    w = workers()[-2001]
    doc = desired_user(w, "ohaddad", "example.com", "abc123")
    assert doc["externalId"] == "-2001"
    assert doc["userName"] == "ohaddad"
    assert doc["emails"] == [{"value": "ohaddad@example.com", "type": "work", "primary": True}]
    assert doc["userType"] == "Contractor"
    assert doc["displayName"] == "Omar Haddad"
    assert doc[ENTERPRISE_USER] == {"employeeNumber": "-2001", "department": "Finance", "manager": {"value": "abc123"}}
    assert doc["active"] is True


def test_preferred_name_drives_display_name_and_no_manager_means_no_manager_key():
    w = workers()[1001]
    doc = desired_user(w, "pnatarajan", "example.com", None)
    assert doc["displayName"] == "Pri Natarajan"
    assert "manager" not in doc[ENTERPRISE_USER]


def test_desired_groups_and_managed_groups():
    ws = workers()
    assert desired_groups(ws[1001]) == {GROUP_ALL, GROUP_EMPLOYEES, "Department - Engineering"}
    assert desired_groups(ws[-2001]) == {GROUP_ALL, GROUP_CONTRACTORS, "Department - Finance"}
    assert is_managed_group("Department - Anything") and is_managed_group(GROUP_ALL)
    assert not is_managed_group("VPN Users")


def test_diff_replaces_only_owned_attributes_that_differ():
    w = workers()[1001]
    desired = desired_user(w, "pnatarajan", "example.com", None)
    current = {
        "userName": "pnatarajan",
        "name": {"givenName": "Priya", "familyName": "Natarajan"},
        "displayName": "Priya Natarajan",
        "title": "Manager",
        "userType": "Employee",
        "active": "True",  # a string, as some targets return it
        "phoneNumbers": [{"value": "555-0100"}],  # not owned, never touched
        ENTERPRISE_USER: {"department": "Engineering", "manager": {"value": "old-manager"}},
    }
    ops = diff_user(current, desired)
    assert ops == [
        {"op": "replace", "path": "displayName", "value": "Pri Natarajan"},
        {"op": "replace", "path": "title", "value": "Director"},
        {"op": "remove", "path": f"{ENTERPRISE_USER}:manager"},
    ]


def test_diff_sets_a_manager_as_an_object_and_is_empty_when_nothing_differs():
    w = workers()[-2001]
    desired = desired_user(w, "ohaddad", "example.com", "mgr1")
    current = dict(desired)
    current[ENTERPRISE_USER] = {"employeeNumber": "-2001", "department": "Finance"}
    assert diff_user(current, desired) == [{"op": "replace", "path": f"{ENTERPRISE_USER}:manager", "value": {"value": "mgr1"}}]
    assert diff_user(desired, desired) == []
