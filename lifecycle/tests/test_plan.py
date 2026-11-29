"""The planner: joiners, movers, leavers, rehires, the things it never does, and the breaker."""

from __future__ import annotations

import json
from datetime import date

from lifecycle.engine.attributes import ENTERPRISE_USER
from lifecycle.engine.feed import parse_feed
from lifecycle.engine.naming import Ledger, LedgerEntry, ReservedNames
from lifecycle.engine.plan import DirectorySnapshot, DirectoryUser, Policy, build_plan, classify

AS_OF = date(2026, 11, 30)
POLICY = Policy()


def feed_of(*records):
    return parse_feed({"workers": list(records)})


def employee(worker_id, given, family, **overrides):
    record = {
        "worker_id": worker_id,
        "worker_type": "employee",
        "given_name": given,
        "family_name": family,
        "status": "active",
        "hire_date": "2020-01-06",
        "department": "Engineering",
        "title": "Engineer",
        "location": "Denver",
    }
    record.update(overrides)
    return record


def contractor(worker_id, given, family, **overrides):
    record = employee(worker_id, given, family, worker_type="contractor", end_date="2027-06-30")
    record.update(overrides)
    return record


def account(external_id, user_name, *, active=True, department="Engineering", manager=None, groups=(), title="Engineer", user_type="Employee", given=None, family=None):
    given = given or user_name[0].upper()
    family = family or user_name[1:].capitalize()
    document = {
        "id": f"id-{user_name}",
        "externalId": external_id,
        "userName": user_name,
        "name": {"givenName": given, "familyName": family},
        "displayName": f"{given} {family}",
        "title": title,
        "userType": user_type,
        "active": active,
        ENTERPRISE_USER: {"employeeNumber": external_id, "department": department},
    }
    if manager:
        document[ENTERPRISE_USER]["manager"] = {"value": manager}
    return DirectoryUser(f"id-{user_name}", external_id, user_name, active, document, frozenset(groups))


def plan_for(feed, *users, ledger=None, reserved=None, policy=POLICY, as_of=AS_OF):
    directory = DirectorySnapshot(users=list(users))
    return build_plan(feed, directory, ledger or Ledger(), [reserved or ReservedNames({})], policy, as_of)


def test_classify_states():
    w = feed_of(
        employee(1, "A", "One"),
        employee(2, "B", "Two", status="terminated", termination_date="2026-11-30"),
        employee(3, "C", "Three", status="terminated", termination_date="2026-12-01"),
        employee(4, "D", "Four", hire_date="2026-12-07"),
        employee(5, "E", "Five", hire_date="2026-12-08"),
        contractor(-6, "F", "Six", end_date="2026-11-29"),
        contractor(-7, "G", "Seven", end_date="2026-11-30"),
        employee(8, "H", "Eight", status="leave"),
    ).by_id()
    assert classify(w[1], AS_OF, POLICY) == "provision"
    assert classify(w[2], AS_OF, POLICY) == "leaver"
    assert classify(w[3], AS_OF, POLICY) == "pending_termination"
    assert classify(w[4], AS_OF, POLICY) == "provision"
    assert classify(w[5], AS_OF, POLICY) == "not_yet"
    assert classify(w[-6], AS_OF, POLICY) == "leaver"
    assert classify(w[-7], AS_OF, POLICY) == "provision"
    assert classify(w[8], AS_OF, POLICY) == "provision"
    assert classify(w[8], AS_OF, Policy(deactivate_on_leave=True)) == "leaver"


def test_joiner_gets_a_name_the_manager_and_the_groups():
    feed = feed_of(employee(1, "Priya", "Natarajan"), employee(2, "Dan", "Okafor", manager_id=1))
    plan = plan_for(feed, account("1", "pnatarajan", given="Priya", family="Natarajan", groups=("All Workforce", "Employees", "Department - Engineering")))
    assert plan.counts() == {"create": 1, "update": 0, "reactivate": 0, "deactivate": 0, "unchanged": 1, "warnings": 0, "anomalies": 0}
    create = plan.creates[0]
    assert create.user_name == "dokafor"
    assert create.document[ENTERPRISE_USER]["manager"] == {"value": "id-pnatarajan"}
    assert create.manager_external_id is None
    assert create.groups == {"All Workforce", "Employees", "Department - Engineering"}
    assert plan.summary().startswith("1 to create, 0 to update, 0 to reactivate, 0 to deactivate; 1 unchanged")


def test_joiner_whose_manager_is_also_a_joiner_defers_the_manager():
    feed = feed_of(employee(1, "Tom", "Lee"), employee(2, "Anna", "Novak", manager_id=1))
    plan = plan_for(feed)
    by_name = {c.user_name: c for c in plan.creates}
    assert "manager" not in by_name["anovak"].document[ENTERPRISE_USER]
    assert by_name["anovak"].manager_external_id == "1"
    assert by_name["tlee"].manager_external_id is None


def test_mover_patches_owned_attributes_and_managed_groups_only():
    feed = feed_of(employee(1, "Dan", "Okafor", department="Engineering", title="Senior Engineer"))
    plan = plan_for(feed, account("1", "dokafor", given="Dan", family="Okafor", department="Support", groups=("All Workforce", "Employees", "Department - Support", "VPN Users")))
    assert plan.counts()["update"] == 1
    update = plan.updates[0]
    assert update.operations == [
        {"op": "replace", "path": "title", "value": "Senior Engineer"},
        {"op": "replace", "path": f"{ENTERPRISE_USER}:department", "value": "Engineering"},
    ]
    assert update.group_add == {"Department - Engineering"}
    assert update.group_remove == {"Department - Support"}  # VPN Users is not managed and is kept


def test_leaver_is_deactivated_never_deleted_and_only_once():
    feed = feed_of(employee(1, "Rob", "Chen", status="terminated", termination_date="2026-11-28"))
    plan = plan_for(feed, account("1", "rchen"))
    assert [d.user_name for d in plan.deactivates] == ["rchen"] and plan.deactivates[0].reason == "terminated"
    again = plan_for(feed, account("1", "rchen", active=False))
    assert again.counts()["deactivate"] == 0 and again.unchanged == 1


def test_contract_end_deactivates_and_a_near_end_warns():
    feed = feed_of(contractor(-1, "Elena", "Petrova", end_date="2026-11-20"), contractor(-2, "Kenji", "Sato", end_date="2026-12-10"))
    plan = plan_for(
        feed,
        account("-1", "epetrova", given="Elena", family="Petrova", user_type="Contractor", groups=("All Workforce", "Contractors", "Department - Engineering")),
        account("-2", "ksato", given="Kenji", family="Sato", user_type="Contractor", groups=("All Workforce", "Contractors", "Department - Engineering")),
    )
    assert plan.deactivates[0].reason == "contract ended"
    assert [n.code for n in plan.warnings()] == ["contract-ending"]
    assert plan.unchanged == 1


def test_rehire_reactivates_under_the_same_external_id_and_name():
    ledger = Ledger([LedgerEntry(7, "mgarcia", date(2023, 5, 2))])
    feed = feed_of(employee(7, "Megan", "Garcia", title="Software Engineer"))
    plan = plan_for(feed, account("7", "mgarcia", active=False, title="Associate Engineer", department="Support"), ledger=ledger)
    assert plan.counts()["reactivate"] == 1 and plan.counts()["create"] == 0
    update = plan.updates[0]
    assert update.reactivate and update.user_name == "mgarcia"
    paths = [op["path"] for op in update.operations]
    assert "active" in paths and "title" in paths and f"{ENTERPRISE_USER}:department" in paths
    assert update.group_add == {"All Workforce", "Employees", "Department - Engineering"}


def test_a_departed_name_is_never_reissued_and_a_reserved_name_is_skipped():
    ledger = Ledger([LedgerEntry(1999, "tlee", date(2017, 8, 14))])
    reserved = ReservedNames({"jsmith": "legacy-mail"})
    feed = feed_of(employee(12, "Tom", "Lee"), employee(4, "John", "Smith"))
    plan = plan_for(feed, ledger=ledger, reserved=reserved)
    assert sorted(c.user_name for c in plan.creates) == ["josmith", "tolee"]


def test_absent_from_feed_is_an_anomaly_not_a_deactivation():
    feed = feed_of(employee(1, "Priya", "Natarajan"))
    plan = plan_for(
        feed,
        account("1", "pnatarajan", given="Priya", family="Natarajan", groups=("All Workforce", "Employees", "Department - Engineering")),
        account("1500", "bwilliams"),
        DirectoryUser("id-svc", None, "svc-backup", True, {"userName": "svc-backup", "active": True}),
    )
    assert plan.counts()["deactivate"] == 0
    assert sorted(n.code for n in plan.anomalies()) == ["no-external-id", "not-in-feed"]


def test_future_hire_beyond_the_window_warns_and_pending_termination_warns():
    feed = feed_of(employee(1, "Lucas", "Martin", hire_date="2027-01-11"), employee(2, "Wei", "Zhang", status="terminated", termination_date="2026-12-15"))
    plan = plan_for(feed, account("2", "wzhang", given="Wei", family="Zhang", groups=("All Workforce", "Employees", "Department - Engineering")))
    assert plan.counts()["create"] == 0 and plan.unchanged == 1
    assert sorted(n.code for n in plan.warnings()) == ["hire-in-future", "termination-pending"]


def test_manager_without_an_account_is_a_warning_not_a_failure():
    feed = feed_of(employee(1, "Lucas", "Martin", hire_date="2027-01-11"), employee(2, "Anna", "Novak", manager_id=1))
    plan = plan_for(feed)
    assert plan.creates[0].user_name == "anovak" and "manager" not in plan.creates[0].document[ENTERPRISE_USER]
    assert "manager-not-provisioned" in [n.code for n in plan.warnings()]


def test_breaker_refuses_too_many_deactivations_and_can_be_raised():
    records = [employee(i, "W", f"Orker{i}", status="terminated", termination_date="2026-11-01") for i in range(1, 13)]
    feed = feed_of(*records)
    accounts = [account(str(i), f"worker{i}") for i in range(1, 13)]
    plan = plan_for(feed, *accounts)
    assert plan.refusal and "12 deactivations exceed the limit of 10" in plan.refusal
    assert len(plan.deactivates) == 12  # the list is still there to read
    raised = plan_for(feed, *accounts, policy=Policy(max_deactivations=12))
    assert raised.refusal is None


def test_name_collision_the_engine_cannot_settle_is_an_anomaly():
    ledger = Ledger([LedgerEntry(42, "alee", date(2020, 1, 1))])
    feed = feed_of(employee(42, "Ann", "Lee"))
    plan = plan_for(feed, account("77", "alee"), ledger=ledger)
    assert plan.counts()["create"] == 0
    assert sorted(n.code for n in plan.anomalies()) == ["name-not-issued", "not-in-feed"]  # 77 is not in the feed either


def test_snapshot_round_trips_through_json(tmp_path):
    snapshot = DirectorySnapshot(users=[account("1", "pnatarajan", groups=("All Workforce",))], groups={"All Workforce": "g1"})
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(snapshot.to_document()), encoding="utf-8")
    again = DirectorySnapshot.load(path)
    assert again.groups == {"All Workforce": "g1"}
    assert again.users[0].groups == {"All Workforce"} and again.holder("PNATARAJAN") == "1"


def test_plan_document_carries_paths_and_never_values():
    feed = feed_of(employee(1, "Dan", "Okafor", title="Senior Engineer"))
    plan = plan_for(feed, account("1", "dokafor", given="Dan", family="Okafor", groups=("All Workforce", "Employees", "Department - Engineering")))
    document = plan.to_document()
    assert document["updates"][0]["paths"] == ["title"]
    assert "Senior Engineer" not in json.dumps(document)
