"""Two days of feed against the seeded directory: plan, apply, converge, then the next day.

The numbers here are the fixture's story. Day one: five joiners (two of them
renamed around names the ledger or a downstream system holds, one with a
manager who is also a joiner), one mover who changes department, one rehire,
two leavers (a termination and a contract end), six accounts untouched, three
warnings, two anomalies. A second plan against the applied directory changes
nothing. Day two: the pending termination lands, a contract ends, one mover,
and nothing else.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from lifecycle.engine.apply import apply_plan
from lifecycle.engine.attributes import ENTERPRISE_USER
from lifecycle.engine.feed import load_feed
from lifecycle.engine.naming import Ledger, ReservedNames
from lifecycle.engine.plan import Policy, build_plan
from lifecycle.engine.scim import SCIMClient
from lifecycle.tests.conftest import BEARER, FIXTURES, REPO_ROOT

DAY1 = date(2026, 11, 30)
DAY2 = date(2026, 12, 16)


def setup(tmp_path: Path):
    ledger_path = tmp_path / "ledger.json"
    shutil.copy(FIXTURES / "username-history.json", ledger_path)
    return ledger_path, Ledger.load(ledger_path), ReservedNames.load(FIXTURES / "reserved-names.json")


def test_day_one_plan_apply_and_convergence(seeded_server, tmp_path):
    client = SCIMClient(seeded_server.base_url, BEARER)
    ledger_path, ledger, reserved = setup(tmp_path)
    feed = load_feed(FIXTURES / "hcm-feed.json")

    plan = build_plan(feed, client.snapshot(), ledger, [reserved], Policy(), DAY1)
    assert plan.counts() == {"create": 5, "update": 1, "reactivate": 1, "deactivate": 2, "unchanged": 6, "warnings": 3, "anomalies": 2}
    assert sorted(c.user_name for c in plan.creates) == ["anovak", "josmith", "magarcia", "nlindqvist", "tolee"]
    assert plan.refusal is None

    result = apply_plan(plan, client, ledger, ledger_path, DAY1)
    assert (result.created, result.updated, result.reactivated, result.deactivated) == (5, 1, 1, 2)
    assert result.groups_created == 0

    users = {u["userName"]: u for u in client.list_users()}
    assert users["anovak"][ENTERPRISE_USER]["manager"]["value"] == users["tolee"]["id"]  # set after the manager was created
    assert users["rchen"]["active"] is False and users["epetrova"]["active"] is False
    assert users["mgarcia"]["active"] is True and users["mgarcia"]["title"] == "Software Engineer"
    assert users["dokafor"][ENTERPRISE_USER]["department"] == "Engineering"
    assert users["dokafor"]["phoneNumbers"] == [{"value": "555-0100", "type": "work"}]  # not owned, untouched
    groups = {g["displayName"]: sorted(m["display"] for m in g["members"]) for g in client.list_groups()}
    assert "dokafor" in groups["Department - Engineering"] and "dokafor" not in groups["Department - Support"]
    assert groups["VPN Users"] == ["akhan", "dokafor", "svc-backup"]
    assert "nlindqvist" in groups["Contractors"] and "josmith" in groups["Employees"]

    saved = Ledger.load(ledger_path)
    assert saved.name_for(1004) == "josmith" and saved.name_for(1003) == "magarcia" and saved.name_for(-2004) == "nlindqvist"
    assert len(saved) == 12 + 5

    again = build_plan(feed, client.snapshot(), saved, [reserved], Policy(), DAY1)
    assert not again.has_changes
    assert again.counts()["unchanged"] == 15
    assert again.summary().startswith("0 to create, 0 to update, 0 to reactivate, 0 to deactivate; 15 unchanged")


def test_day_two_after_day_one(seeded_server, tmp_path):
    client = SCIMClient(seeded_server.base_url, BEARER)
    ledger_path, ledger, reserved = setup(tmp_path)
    apply_plan(build_plan(load_feed(FIXTURES / "hcm-feed.json"), client.snapshot(), ledger, [reserved], Policy(), DAY1), client, ledger, ledger_path, DAY1)

    feed = load_feed(FIXTURES / "hcm-feed-day2.json")
    plan = build_plan(feed, client.snapshot(), ledger, [reserved], Policy(), DAY2)
    assert plan.counts() == {"create": 0, "update": 1, "reactivate": 0, "deactivate": 2, "unchanged": 12, "warnings": 1, "anomalies": 2}
    assert sorted(d.user_name for d in plan.deactivates) == ["ksato", "wzhang"]
    mover = plan.updates[0]
    assert mover.user_name == "magarcia"
    assert sorted(op["path"] for op in mover.operations) == sorted(["title", f"{ENTERPRISE_USER}:department", f"{ENTERPRISE_USER}:manager"])
    assert mover.group_add == {"Department - Engineering"} and mover.group_remove == {"Department - Finance"}

    result = apply_plan(plan, client, ledger, ledger_path, DAY2)
    assert (result.updated, result.deactivated) == (1, 2)
    assert not build_plan(feed, client.snapshot(), ledger, [reserved], Policy(), DAY2).has_changes


def run_cli(*args: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("SCIM_TOKEN", None)
    env.update(env_extra or {})
    return subprocess.run([sys.executable, "-m", "lifecycle.engine.run", *args], cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=60)


def test_cli_plan_apply_and_exit_codes(seeded_server, tmp_path):
    ledger_path, _, _ = setup(tmp_path)
    common = ["--feed", str(FIXTURES / "hcm-feed.json"), "--ledger", str(ledger_path), "--reserved", str(FIXTURES / "reserved-names.json"), "--target", seeded_server.base_url]
    env = {"SCIM_TOKEN": BEARER}

    no_token = run_cli("plan", *common)
    assert no_token.returncode == 2 and "SCIM_TOKEN" in no_token.stderr

    report = tmp_path / "plan.json"
    planned = run_cli("plan", *common, "--fail-on-changes", "--report", str(report), env_extra=env)
    assert planned.returncode == 1, planned.stderr
    assert "5 to create, 1 to update, 1 to reactivate, 2 to deactivate; 6 unchanged" in planned.stdout
    assert "+ create     josmith" in planned.stdout and "- deactivate rchen" in planned.stdout
    assert BEARER not in planned.stdout + planned.stderr
    document = json.loads(report.read_text(encoding="utf-8"))
    assert document["plan"]["counts"]["create"] == 5 and "apply" not in document

    applied = run_cli("apply", *common, "--report", str(report), env_extra=env)
    assert applied.returncode == 0, applied.stderr
    assert "Applied: 5 created, 1 updated, 1 reactivated, 2 deactivated" in applied.stdout
    assert json.loads(report.read_text(encoding="utf-8"))["apply"]["created"] == 5

    converged = run_cli("plan", *common, "--fail-on-changes", "--quiet", env_extra=env)
    assert converged.returncode == 0, converged.stdout + converged.stderr
    assert converged.stdout.strip().endswith("15 unchanged; 3 warning(s), 2 anomaly(ies)")


def test_cli_offline_plan_refusal_and_feed_errors(seeded_server, tmp_path):
    client = SCIMClient(seeded_server.base_url, BEARER)
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text(json.dumps(client.snapshot().to_document()), encoding="utf-8")
    ledger_path, _, _ = setup(tmp_path)

    offline = run_cli("plan", "--feed", str(FIXTURES / "hcm-feed.json"), "--ledger", str(ledger_path), "--reserved", str(FIXTURES / "reserved-names.json"), "--directory", str(snapshot))
    assert offline.returncode == 0 and "5 to create" in offline.stdout

    many = {"as_of": "2026-11-30", "workers": [
        {"worker_id": i, "worker_type": "employee", "given_name": "W", "family_name": f"Orker{i}", "status": "terminated",
         "hire_date": "2020-01-01", "termination_date": "2026-11-01", "department": "X"} for i in range(1, 13)]}
    feed_path = tmp_path / "many.json"
    feed_path.write_text(json.dumps(many), encoding="utf-8")
    directory = {"users": [{"id": f"id{i}", "externalId": str(i), "userName": f"worker{i}", "active": True, "document": {"userName": f"worker{i}", "active": True}} for i in range(1, 13)], "groups": {}}
    directory_path = tmp_path / "directory.json"
    directory_path.write_text(json.dumps(directory), encoding="utf-8")
    refused = run_cli("plan", "--feed", str(feed_path), "--ledger", str(ledger_path), "--directory", str(directory_path))
    assert refused.returncode == 3 and "REFUSED: 12 deactivations exceed the limit of 10" in refused.stdout
    raised = run_cli("plan", "--feed", str(feed_path), "--ledger", str(ledger_path), "--directory", str(directory_path), "--max-deactivations", "12")
    assert raised.returncode == 0

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"workers": [{"worker_id": -3, "worker_type": "employee", "given_name": "A", "family_name": "B", "status": "active", "hire_date": "2020-01-01", "department": "X"}]}), encoding="utf-8")
    broken = run_cli("plan", "--feed", str(bad), "--ledger", str(ledger_path), "--directory", str(directory_path))
    assert broken.returncode == 2 and "negative id is a contingent worker" in broken.stderr

    nothing = run_cli("plan", "--feed", str(feed_path), "--ledger", str(ledger_path))
    assert nothing.returncode == 2 and "--target" in nothing.stderr
