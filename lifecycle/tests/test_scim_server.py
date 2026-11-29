"""The fixture server behaves like a SCIM 2.0 service where the engine, and a reviewer, would notice."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from lifecycle.engine.scim import SCIMClient, SCIMError
from lifecycle.scim_server.filters import FilterError, parse
from lifecycle.scim_server.server import ENTERPRISE_USER, Store, apply_operations
from lifecycle.tests.conftest import BEARER


def client_for(server) -> SCIMClient:
    return SCIMClient(server.base_url, BEARER)


def raw_get(url: str, token: str | None):
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if token else {})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"null")


# -- filters --------------------------------------------------------------


def test_filter_subset():
    user = {"userName": "JDoe", "externalId": "A1", "name": {"givenName": "Jane"}, "emails": [{"value": "jdoe@example.com", "type": "work"}],
            "active": True, ENTERPRISE_USER: {"department": "Finance"}}
    assert parse('userName eq "jdoe"')(user)  # not caseExact
    assert not parse('externalId eq "a1"')(user)  # caseExact
    assert parse('name.givenName sw "Ja" and active eq true')(user)
    assert parse('emails.value co "@example.com"')(user)
    assert parse(f'{ENTERPRISE_USER}:department eq "finance"')(user)
    assert parse('title pr')(user) is False and parse('userName pr')(user)
    assert parse('(userName eq "x" or userName eq "jdoe") and not (active eq false)')(user)
    assert parse('userName ne "jdoe"')(user) is False
    with pytest.raises(FilterError):
        parse('userName gt "a"')
    with pytest.raises(FilterError):
        parse('userName eq')


# -- patch operations ----------------------------------------------------


def test_patch_operations_by_path_without_path_and_with_a_filter():
    doc = {"userName": "a", "name": {"givenName": "A"}, "members": [{"value": "1"}, {"value": "2"}], ENTERPRISE_USER: {"department": "X"}}
    apply_operations(doc, [
        {"op": "replace", "path": "name.givenName", "value": "B"},
        {"op": "add", "path": f"{ENTERPRISE_USER}:manager", "value": {"value": "m"}},
        {"op": "add", "path": "members", "value": [{"value": "2"}, {"value": "3"}]},
        {"op": "remove", "path": 'members[value eq "1"]'},
        {"op": "replace", "value": {"title": "T"}},
        {"op": "remove", "path": f"{ENTERPRISE_USER}:department"},
    ])
    assert doc["name"] == {"givenName": "B"}
    assert doc[ENTERPRISE_USER] == {"manager": {"value": "m"}}
    assert [m["value"] for m in doc["members"]] == ["2", "3"]
    assert doc["title"] == "T"


def test_patch_refuses_what_it_cannot_do():
    from lifecycle.scim_server.server import SCIMProblem

    with pytest.raises(SCIMProblem, match="not add, replace, or remove"):
        apply_operations({}, [{"op": "move", "path": "x"}])
    with pytest.raises(SCIMProblem, match="remove needs a path"):
        apply_operations({}, [{"op": "remove"}])
    with pytest.raises(SCIMProblem, match="no element of members matches"):
        apply_operations({"members": []}, [{"op": "replace", "path": 'members[value eq "9"]', "value": {"display": "x"}}])


# -- the server over HTTP -------------------------------------------------


def test_requires_a_bearer_token(empty_server):
    status, body = raw_get(f"{empty_server.base_url}/Users", None)
    assert status == 401 and body["schemas"] == ["urn:ietf:params:scim:api:messages:2.0:Error"]
    status, _ = raw_get(f"{empty_server.base_url}/Users", "wrong")
    assert status == 401
    status, body = raw_get(f"{empty_server.base_url}/ServiceProviderConfig", BEARER)
    assert status == 200 and body["patch"]["supported"] is True


def test_refuses_to_start_without_a_token():
    from lifecycle.scim_server.server import make_server

    with pytest.raises(ValueError, match="bearer token is required"):
        make_server("127.0.0.1", 0, "", None)


def test_users_create_get_filter_patch_conflict_delete(empty_server):
    client = client_for(empty_server)
    created = client.create_user({"userName": "JDoe", "externalId": "100", "active": "True", "name": {"givenName": "Jane", "familyName": "Doe"}})
    assert created["active"] is True and created["meta"]["resourceType"] == "User" and created["groups"] == []
    assert client.get_user(created["id"])["userName"] == "JDoe"
    assert [u["id"] for u in client.list_users('userName eq "jdoe"')] == [created["id"]]
    assert client.list_users('externalId eq "999"') == []

    with pytest.raises(SCIMError) as conflict:
        client.create_user({"userName": "jdoe"})
    assert conflict.value.status == 409 and conflict.value.scim_type == "uniqueness"
    with pytest.raises(SCIMError) as conflict:
        client.create_user({"userName": "other", "externalId": "100"})
    assert conflict.value.status == 409

    patched = client.patch_user(created["id"], [{"op": "replace", "path": "active", "value": "False"}, {"op": "replace", "path": "title", "value": "Analyst"}])
    assert patched["active"] is False and patched["title"] == "Analyst"

    with pytest.raises(SCIMError) as missing:
        client.get_user("nope")
    assert missing.value.status == 404

    with pytest.raises(SCIMError) as bad_manager:
        client.patch_user(created["id"], [{"op": "replace", "path": f"{ENTERPRISE_USER}:manager", "value": {"value": "ghost"}}])
    assert bad_manager.value.status == 400 and bad_manager.value.scim_type == "invalidValue"

    request = urllib.request.Request(f"{empty_server.base_url}/Users/{created['id']}", method="DELETE", headers={"Authorization": f"Bearer {BEARER}"})
    with urllib.request.urlopen(request, timeout=5) as response:
        assert response.status == 204
    with pytest.raises(SCIMError) as gone:
        client.get_user(created["id"])
    assert gone.value.status == 404


def test_groups_membership_and_derived_user_groups(empty_server):
    client = client_for(empty_server)
    a = client.create_user({"userName": "a"})
    b = client.create_user({"userName": "b"})
    group = client.create_group("All Workforce")
    assert group["members"] == []
    with pytest.raises(SCIMError) as dup:
        client.create_group("all workforce")
    assert dup.value.status == 409
    with pytest.raises(SCIMError) as ghost:
        client.patch_group(group["id"], [{"op": "add", "path": "members", "value": [{"value": "ghost"}]}])
    assert ghost.value.status == 400

    client.patch_group(group["id"], [{"op": "add", "path": "members", "value": [{"value": a["id"]}, {"value": b["id"]}, {"value": a["id"]}]}])
    members = client.list_groups('displayName eq "All Workforce"')[0]["members"]
    assert sorted(m["display"] for m in members) == ["a", "b"]
    assert client.get_user(a["id"])["groups"][0]["display"] == "All Workforce"

    client.patch_group(group["id"], [{"op": "remove", "path": f'members[value eq "{a["id"]}"]'}])
    assert [m["value"] for m in client.list_groups()[0]["members"]] == [b["id"]]
    assert client.get_user(a["id"])["groups"] == []


def test_pagination_and_count_zero(empty_server):
    client = client_for(empty_server)
    for i in range(7):
        client.create_user({"userName": f"user{i}"})
    status, body = raw_get(f"{empty_server.base_url}/Users?startIndex=3&count=2", BEARER)
    assert status == 200 and body["totalResults"] == 7 and body["itemsPerPage"] == 2 and body["startIndex"] == 3
    status, body = raw_get(f"{empty_server.base_url}/Users?count=0", BEARER)
    assert body["totalResults"] == 7 and body["Resources"] == []
    assert len(client.list_users()) == 7  # the client walks every page
    status, body = raw_get(f"{empty_server.base_url}/Users?filter=userName%20gt%20%22a%22", BEARER)
    assert status == 400 and body["scimType"] == "invalidFilter"


def test_seed_resolves_managers_and_members_by_external_id(seeded_server):
    client = client_for(seeded_server)
    users = {u["userName"]: u for u in client.list_users()}
    assert users["dokafor"][ENTERPRISE_USER]["manager"]["value"] == users["pnatarajan"]["id"]
    assert users["mgarcia"]["active"] is False
    vpn = client.list_groups('displayName eq "VPN Users"')[0]
    assert sorted(m["display"] for m in vpn["members"]) == ["akhan", "dokafor", "svc-backup"]
    snapshot = client.snapshot()
    assert snapshot.by_external_id()["1002"].groups == {"All Workforce", "Employees", "Department - Support", "VPN Users"}
    assert snapshot.active_count == 11


def test_store_seed_refuses_an_unknown_member():
    from lifecycle.scim_server.server import SCIMProblem

    store = Store()
    with pytest.raises(SCIMProblem, match="is not a seeded user"):
        store.seed({"users": [{"userName": "a"}], "groups": [{"displayName": "G", "members": ["nobody"]}]})
