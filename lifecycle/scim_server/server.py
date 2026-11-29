#!/usr/bin/env python3
"""An in-memory SCIM 2.0 server for Users and Groups.

What this is
------------
The target the lifecycle engine is tested against, and a fixture anyone can
run to watch a provisioning client talk SCIM without a tenant: ``/Users``
and ``/Groups`` with ``GET`` (list with filter and pagination, and by id),
``POST``, ``PUT``, ``PATCH`` (RFC 7644 operations: add, replace, remove,
with and without a path, including the ``members[value eq "..."]`` form),
and ``DELETE``; ``/ServiceProviderConfig``, ``/ResourceTypes``, and
``/Schemas`` so a client that discovers capabilities finds them. Errors are
SCIM error documents with ``status``, ``scimType``, and ``detail``.

Contract
--------
Authentication
    Every request carries ``Authorization: Bearer <token>`` and the token is
    compared in constant time. The server refuses to start without one in
    the environment variable ``--token-env`` names (``SCIM_SERVER_TOKEN`` by
    default): a test target with no authentication is a habit, and habits
    travel.
Uniqueness
    ``userName`` (case-insensitive) and ``externalId`` (case-exact) are
    unique across users; ``displayName`` is unique across groups. A
    conflict is ``409`` with ``scimType`` ``uniqueness``.
Members
    A group member is ``{"value": <user id>}``; the server fills in
    ``display`` from the user and refuses a value that is not a user. A
    user's ``groups`` attribute is read-only and derived from the groups.
Pagination
    ``startIndex`` is 1-based, ``count`` defaults to 100 and is capped at
    200; ``count=0`` answers with ``totalResults`` and no resources.
Binding
    Loopback only. Everything lives in memory and is gone at exit; a
    ``--seed`` file fills it at start.
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import sys
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from .filters import FilterError, parse as parse_filter

BASE_PATH = "/scim/v2"
CORE_USER = "urn:ietf:params:scim:schemas:core:2.0:User"
ENTERPRISE_USER = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"
CORE_GROUP = "urn:ietf:params:scim:schemas:core:2.0:Group"
LIST_RESPONSE = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
PATCH_OP = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
ERROR = "urn:ietf:params:scim:api:messages:2.0:Error"
MAX_COUNT = 200

_FILTER_PATH = re.compile(r"^([A-Za-z0-9:._-]+)\[(.+)\](?:\.([A-Za-z0-9._]+))?$")


class SCIMProblem(Exception):
    def __init__(self, status: int, detail: str, scim_type: str | None = None) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.scim_type = scim_type


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _find_key(container: dict[str, Any], key: str) -> str | None:
    for actual in container:
        if actual.lower() == key.lower():
            return actual
    return None


def _split_path(path: str, document: dict[str, Any]) -> list[str]:
    lowered = path.lower()
    for key in document:
        if key.lower().startswith("urn:") and lowered.startswith(key.lower() + ":"):
            return [key, *path[len(key) + 1 :].split(".")]
    if lowered.startswith("urn:"):
        schema, _, rest = path.rpartition(":")
        return [schema, *rest.split(".")]
    return path.split(".")


def _coerce_active(document: dict[str, Any]) -> None:
    key = _find_key(document, "active")
    if key is None:
        document["active"] = True
        return
    value = document[key]
    if isinstance(value, str):
        if value.lower() not in ("true", "false"):
            raise SCIMProblem(400, f"active must be a boolean, not {value!r}", "invalidValue")
        document[key] = value.lower() == "true"
    elif not isinstance(value, bool):
        raise SCIMProblem(400, "active must be a boolean", "invalidValue")


def apply_operations(document: dict[str, Any], operations: Any) -> None:
    """Apply RFC 7644 PATCH operations in place."""
    if not isinstance(operations, list) or not operations:
        raise SCIMProblem(400, "Operations must be a non-empty array", "invalidSyntax")
    for operation in operations:
        if not isinstance(operation, dict):
            raise SCIMProblem(400, "each operation is an object", "invalidSyntax")
        op = str(operation.get("op", "")).lower()
        if op not in ("add", "replace", "remove"):
            raise SCIMProblem(400, f"op {operation.get('op')!r} is not add, replace, or remove", "invalidSyntax")
        path = operation.get("path")
        value = operation.get("value")
        if path is None:
            if op == "remove":
                raise SCIMProblem(400, "remove needs a path", "noTarget")
            if not isinstance(value, dict):
                raise SCIMProblem(400, "add or replace without a path takes an object value", "invalidValue")
            for key, item in value.items():
                _set(document, _split_path(key, document), item, op)
            continue
        if not isinstance(path, str) or not path:
            raise SCIMProblem(400, "path must be a string", "invalidPath")
        m = _FILTER_PATH.match(path)
        if m:
            _apply_filtered(document, m.group(1), m.group(2), m.group(3), value, op)
        else:
            _set(document, _split_path(path, document), value, op)


def _apply_filtered(document: dict[str, Any], attribute: str, filter_text: str, sub: str | None, value: Any, op: str) -> None:
    key = _find_key(document, attribute)
    elements = document.get(key, []) if key else []
    if not isinstance(elements, list):
        raise SCIMProblem(400, f"{attribute} is not multi-valued", "invalidPath")
    try:
        predicate = parse_filter(filter_text)
    except FilterError as exc:
        raise SCIMProblem(400, str(exc), "invalidFilter") from None
    matched = [e for e in elements if isinstance(e, dict) and predicate(e)]
    if op == "remove":
        if sub is None:
            document[key or attribute] = [e for e in elements if e not in matched]
        else:
            for element in matched:
                found = _find_key(element, sub)
                if found:
                    del element[found]
        return
    if not matched:
        raise SCIMProblem(400, f"no element of {attribute} matches [{filter_text}]", "noTarget")
    for element in matched:
        if sub is None:
            if not isinstance(value, dict):
                raise SCIMProblem(400, "a filtered path without a sub-attribute takes an object value", "invalidValue")
            element.update(value)
        else:
            element[sub] = value


def _set(document: dict[str, Any], keys: list[str], value: Any, op: str) -> None:
    container: Any = document
    for key in keys[:-1]:
        actual = _find_key(container, key) if isinstance(container, dict) else None
        if actual is None:
            if op == "remove":
                return
            container[key] = {}
            actual = key
        container = container[actual]
        if not isinstance(container, dict):
            raise SCIMProblem(400, f"{'.'.join(keys)} does not lead to an object", "invalidPath")
    last = keys[-1]
    actual = _find_key(container, last)
    if op == "remove":
        if actual is not None:
            del container[actual]
        return
    target_key = actual or last
    existing = container.get(target_key)
    if op == "add" and isinstance(existing, list):
        additions = value if isinstance(value, list) else [value]
        for item in additions:
            if isinstance(item, dict) and "value" in item:
                if any(isinstance(e, dict) and e.get("value") == item["value"] for e in existing):
                    continue
            existing.append(item)
        return
    container[target_key] = value


class Store:
    """Users and groups behind one lock. Every public method returns a copy."""

    def __init__(self) -> None:
        self._users: dict[str, dict[str, Any]] = {}
        self._groups: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    # -- users ------------------------------------------------------------

    def _check_user_unique(self, document: dict[str, Any], except_id: str | None) -> None:
        user_name = str(document.get("userName", "")).lower()
        external_id = document.get("externalId")
        for user_id, other in self._users.items():
            if user_id == except_id:
                continue
            if str(other.get("userName", "")).lower() == user_name:
                raise SCIMProblem(409, f"userName {document.get('userName')!r} is already taken", "uniqueness")
            if external_id not in (None, "") and other.get("externalId") == external_id:
                raise SCIMProblem(409, f"externalId {external_id!r} is already taken", "uniqueness")

    def _validate_user(self, document: dict[str, Any]) -> None:
        if not isinstance(document, dict):
            raise SCIMProblem(400, "a user is an object", "invalidSyntax")
        if not str(document.get("userName", "")).strip():
            raise SCIMProblem(400, "userName is required", "invalidValue")
        _coerce_active(document)
        extension = document.get(ENTERPRISE_USER)
        if extension is not None:
            if not isinstance(extension, dict):
                raise SCIMProblem(400, "the enterprise extension is an object", "invalidValue")
            manager = extension.get("manager")
            if manager is not None:
                if not isinstance(manager, dict) or "value" not in manager:
                    raise SCIMProblem(400, "manager is {value: <user id>}", "invalidValue")
                if str(manager["value"]) not in self._users:
                    raise SCIMProblem(400, f"manager {manager['value']!r} is not a user", "invalidValue")

    def _user_groups(self, user_id: str) -> list[dict[str, Any]]:
        out = []
        for group_id, group in self._groups.items():
            if any(m.get("value") == user_id for m in group.get("members", [])):
                out.append({"value": group_id, "display": group.get("displayName"), "$ref": f"{BASE_PATH}/Groups/{group_id}"})
        return out

    def _user_view(self, user_id: str) -> dict[str, Any]:
        document = json.loads(json.dumps(self._users[user_id]))
        document["groups"] = self._user_groups(user_id)
        schemas = list(document.get("schemas", []))
        if CORE_USER not in schemas:
            schemas.insert(0, CORE_USER)
        if ENTERPRISE_USER in document and ENTERPRISE_USER not in schemas:
            schemas.append(ENTERPRISE_USER)
        document["schemas"] = schemas
        return document

    def create_user(self, document: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            document = json.loads(json.dumps(document))
            document.pop("id", None)
            document.pop("groups", None)
            self._validate_user(document)
            self._check_user_unique(document, None)
            user_id = uuid.uuid4().hex
            stamp = _now()
            document["id"] = user_id
            document["meta"] = {"resourceType": "User", "created": stamp, "lastModified": stamp, "location": f"{BASE_PATH}/Users/{user_id}"}
            self._users[user_id] = document
            return self._user_view(user_id)

    def get_user(self, user_id: str) -> dict[str, Any]:
        with self._lock:
            if user_id not in self._users:
                raise SCIMProblem(404, f"User {user_id} not found")
            return self._user_view(user_id)

    def replace_user(self, user_id: str, document: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            current = self.get_user(user_id)
            document = json.loads(json.dumps(document))
            document.pop("groups", None)
            self._validate_user(document)
            self._check_user_unique(document, user_id)
            document["id"] = user_id
            document["meta"] = dict(current["meta"], lastModified=_now())
            self._users[user_id] = document
            return self._user_view(user_id)

    def patch_user(self, user_id: str, operations: Any) -> dict[str, Any]:
        with self._lock:
            if user_id not in self._users:
                raise SCIMProblem(404, f"User {user_id} not found")
            document = json.loads(json.dumps(self._users[user_id]))
            apply_operations(document, operations)
            document["id"] = user_id
            document.pop("groups", None)
            self._validate_user(document)
            self._check_user_unique(document, user_id)
            document["meta"]["lastModified"] = _now()
            self._users[user_id] = document
            return self._user_view(user_id)

    def delete_user(self, user_id: str) -> None:
        with self._lock:
            if user_id not in self._users:
                raise SCIMProblem(404, f"User {user_id} not found")
            del self._users[user_id]
            for group in self._groups.values():
                group["members"] = [m for m in group.get("members", []) if m.get("value") != user_id]

    def list_users(self, filter_text: str | None, start: int, count: int) -> tuple[int, list[dict[str, Any]]]:
        with self._lock:
            views = [self._user_view(uid) for uid in self._users]
            return _page(views, filter_text, start, count)

    # -- groups -----------------------------------------------------------

    def _members(self, raw: Any) -> list[dict[str, Any]]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise SCIMProblem(400, "members is an array", "invalidValue")
        seen: set[str] = set()
        members: list[dict[str, Any]] = []
        for item in raw:
            value = str(item.get("value", "")) if isinstance(item, dict) else str(item)
            if value not in self._users:
                raise SCIMProblem(400, f"member {value!r} is not a user", "invalidValue")
            if value in seen:
                continue
            seen.add(value)
            members.append({"value": value, "display": self._users[value].get("userName"), "$ref": f"{BASE_PATH}/Users/{value}"})
        return members

    def _validate_group(self, document: dict[str, Any], except_id: str | None) -> None:
        if not isinstance(document, dict) or not str(document.get("displayName", "")).strip():
            raise SCIMProblem(400, "displayName is required", "invalidValue")
        name = str(document["displayName"]).lower()
        for group_id, other in self._groups.items():
            if group_id != except_id and str(other.get("displayName", "")).lower() == name:
                raise SCIMProblem(409, f"displayName {document['displayName']!r} is already taken", "uniqueness")
        document["members"] = self._members(document.get("members"))
        document["schemas"] = [CORE_GROUP]

    def create_group(self, document: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            document = json.loads(json.dumps(document))
            document.pop("id", None)
            self._validate_group(document, None)
            group_id = uuid.uuid4().hex
            stamp = _now()
            document["id"] = group_id
            document["meta"] = {"resourceType": "Group", "created": stamp, "lastModified": stamp, "location": f"{BASE_PATH}/Groups/{group_id}"}
            self._groups[group_id] = document
            return json.loads(json.dumps(document))

    def get_group(self, group_id: str) -> dict[str, Any]:
        with self._lock:
            if group_id not in self._groups:
                raise SCIMProblem(404, f"Group {group_id} not found")
            return json.loads(json.dumps(self._groups[group_id]))

    def replace_group(self, group_id: str, document: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            current = self.get_group(group_id)
            document = json.loads(json.dumps(document))
            self._validate_group(document, group_id)
            document["id"] = group_id
            document["meta"] = dict(current["meta"], lastModified=_now())
            self._groups[group_id] = document
            return json.loads(json.dumps(document))

    def patch_group(self, group_id: str, operations: Any) -> dict[str, Any]:
        with self._lock:
            document = self.get_group(group_id)
            apply_operations(document, operations)
            document["id"] = group_id
            self._validate_group(document, group_id)
            document["meta"]["lastModified"] = _now()
            self._groups[group_id] = document
            return json.loads(json.dumps(document))

    def delete_group(self, group_id: str) -> None:
        with self._lock:
            if group_id not in self._groups:
                raise SCIMProblem(404, f"Group {group_id} not found")
            del self._groups[group_id]

    def list_groups(self, filter_text: str | None, start: int, count: int) -> tuple[int, list[dict[str, Any]]]:
        with self._lock:
            views = [json.loads(json.dumps(g)) for g in self._groups.values()]
            return _page(views, filter_text, start, count)

    # -- seed -------------------------------------------------------------

    def seed(self, document: dict[str, Any]) -> None:
        """Load users then groups. A seed user's manager may be given as an externalId."""
        with self._lock:
            by_external: dict[str, str] = {}
            by_name: dict[str, str] = {}
            deferred_managers: list[tuple[str, str]] = []
            for raw in document.get("users", []):
                user = json.loads(json.dumps(raw))
                manager = (user.get(ENTERPRISE_USER) or {}).get("manager")
                if manager is not None:
                    deferred_managers.append((str(user.get("externalId") or user.get("userName")), str(manager["value"])))
                    del user[ENTERPRISE_USER]["manager"]
                created = self.create_user(user)
                if created.get("externalId") not in (None, ""):
                    by_external[str(created["externalId"])] = created["id"]
                by_name[str(created["userName"]).lower()] = created["id"]
            for subject, manager_ref in deferred_managers:
                subject_id = by_external.get(subject) or by_name.get(subject.lower())
                manager_id = by_external.get(manager_ref) or by_name.get(manager_ref.lower()) or (manager_ref if manager_ref in self._users else None)
                if subject_id is None or manager_id is None:
                    raise SCIMProblem(400, f"seed: manager {manager_ref!r} of {subject!r} is not a seeded user", "invalidValue")
                self._users[subject_id].setdefault(ENTERPRISE_USER, {})["manager"] = {"value": manager_id}
            for raw in document.get("groups", []):
                members = []
                for ref in raw.get("members", []):
                    member_id = by_external.get(str(ref)) or by_name.get(str(ref).lower())
                    if member_id is None:
                        raise SCIMProblem(400, f"seed: member {ref!r} of {raw.get('displayName')!r} is not a seeded user", "invalidValue")
                    members.append({"value": member_id})
                self.create_group({"displayName": raw["displayName"], "members": members})


def _page(views: list[dict[str, Any]], filter_text: str | None, start: int, count: int) -> tuple[int, list[dict[str, Any]]]:
    if filter_text:
        try:
            predicate = parse_filter(filter_text)
        except FilterError as exc:
            raise SCIMProblem(400, str(exc), "invalidFilter") from None
        views = [v for v in views if predicate(v)]
    total = len(views)
    if start < 1:
        start = 1
    count = max(0, min(count, MAX_COUNT))
    return total, views[start - 1 : start - 1 + count]


_SERVICE_PROVIDER_CONFIG = {
    "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
    "patch": {"supported": True},
    "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
    "filter": {"supported": True, "maxResults": MAX_COUNT},
    "changePassword": {"supported": False},
    "sort": {"supported": False},
    "etag": {"supported": False},
    "authenticationSchemes": [
        {"type": "oauthbearertoken", "name": "OAuth Bearer Token", "description": "Authorization: Bearer <token>", "primary": True}
    ],
}

_RESOURCE_TYPES = [
    {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"], "id": "User", "name": "User", "endpoint": "/Users", "schema": CORE_USER,
     "schemaExtensions": [{"schema": ENTERPRISE_USER, "required": False}]},
    {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"], "id": "Group", "name": "Group", "endpoint": "/Groups", "schema": CORE_GROUP},
]

_SCHEMAS = [
    {"id": CORE_USER, "name": "User", "description": "User Account"},
    {"id": ENTERPRISE_USER, "name": "EnterpriseUser", "description": "Enterprise User"},
    {"id": CORE_GROUP, "name": "Group", "description": "Group"},
]


class SCIMServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], token: str, verbose: bool = False) -> None:
        super().__init__(address, Handler)
        self.store = Store()
        self.token = token
        self.verbose = verbose

    @property
    def base_url(self) -> str:
        host, port = self.server_address[0], self.server_address[1]
        return f"http://{host}:{port}{BASE_PATH}"


class Handler(BaseHTTPRequestHandler):
    server_version = "scim-fixture/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003 - BaseHTTPRequestHandler's name
        if getattr(self.server, "verbose", False):
            super().log_message(fmt, *args)

    # -- plumbing ---------------------------------------------------------

    def _send(self, status: int, body: Any = None, location: str | None = None) -> None:
        payload = b"" if body is None else json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/scim+json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        if location:
            self.send_header("Location", location)
        if status == 401:
            self.send_header("WWW-Authenticate", 'Bearer realm="scim"')
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def _error(self, status: int, detail: str, scim_type: str | None = None) -> None:
        body: dict[str, Any] = {"schemas": [ERROR], "status": str(status), "detail": detail}
        if scim_type:
            body["scimType"] = scim_type
        self._send(status, body)

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization", "")
        expected = f"Bearer {self.server.token}"  # type: ignore[attr-defined]
        return hmac.compare_digest(header.encode("utf-8"), expected.encode("utf-8"))

    def _read_json(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            raise SCIMProblem(400, "a request body is required", "invalidSyntax")
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise SCIMProblem(400, f"the body is not JSON: {exc}", "invalidSyntax") from None

    def _handle(self, method: str) -> None:
        try:
            if not self._authorized():
                self._error(401, "a bearer token is required")
                return
            self._route(method)
        except SCIMProblem as exc:
            self._error(exc.status, exc.detail, exc.scim_type)
        except Exception:  # noqa: BLE001 - the client gets a 500, the traceback stays on the server
            if getattr(self.server, "verbose", False):
                import traceback

                traceback.print_exc()
            self._error(500, "internal error")

    def _route(self, method: str) -> None:
        parts = urlsplit(self.path)
        path = parts.path
        if not path.startswith(BASE_PATH):
            raise SCIMProblem(404, f"{path} is outside {BASE_PATH}")
        path = path[len(BASE_PATH):].rstrip("/") or "/"
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        store: Store = self.server.store  # type: ignore[attr-defined]

        if method == "GET" and path == "/ServiceProviderConfig":
            self._send(200, _SERVICE_PROVIDER_CONFIG)
            return
        if method == "GET" and path == "/ResourceTypes":
            self._send(200, _list_document(len(_RESOURCE_TYPES), 1, _RESOURCE_TYPES))
            return
        if method == "GET" and path == "/Schemas":
            self._send(200, _list_document(len(_SCHEMAS), 1, _SCHEMAS))
            return

        m = re.match(r"^/(Users|Groups)(?:/([^/]+))?$", path)
        if not m:
            raise SCIMProblem(404, f"{path} is not a resource")
        kind, resource_id = m.group(1), (unquote(m.group(2)) if m.group(2) else None)
        is_user = kind == "Users"

        if resource_id is None:
            if method == "GET":
                start = int(query.get("startIndex", 1) or 1)
                count = int(query.get("count", 100) if query.get("count") is not None else 100)
                total, items = (store.list_users if is_user else store.list_groups)(query.get("filter"), start, count)
                self._send(200, _list_document(total, start, items))
                return
            if method == "POST":
                body = self._read_json()
                created = (store.create_user if is_user else store.create_group)(body)
                self._send(201, created, location=created["meta"]["location"])
                return
            raise SCIMProblem(405, f"{method} is not allowed on /{kind}")

        if method == "GET":
            self._send(200, (store.get_user if is_user else store.get_group)(resource_id))
        elif method == "PUT":
            self._send(200, (store.replace_user if is_user else store.replace_group)(resource_id, self._read_json()))
        elif method == "PATCH":
            body = self._read_json()
            if not isinstance(body, dict) or PATCH_OP not in body.get("schemas", []):
                raise SCIMProblem(400, f"a PATCH body carries the {PATCH_OP} schema", "invalidSyntax")
            self._send(200, (store.patch_user if is_user else store.patch_group)(resource_id, body.get("Operations")))
        elif method == "DELETE":
            (store.delete_user if is_user else store.delete_group)(resource_id)
            self._send(204)
        else:
            raise SCIMProblem(405, f"{method} is not allowed on /{kind}/{resource_id}")

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler's names
        self._handle("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._handle("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._handle("PUT")

    def do_PATCH(self) -> None:  # noqa: N802
        self._handle("PATCH")

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle("DELETE")


def _list_document(total: int, start: int, items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"schemas": [LIST_RESPONSE], "totalResults": total, "startIndex": start, "itemsPerPage": len(items), "Resources": items}


def make_server(host: str, port: int, token: str, seed_path: str | Path | None = None, verbose: bool = False) -> SCIMServer:
    if not token:
        raise ValueError("a bearer token is required")
    server = SCIMServer((host, port), token, verbose)
    if seed_path is not None:
        server.store.seed(json.loads(Path(seed_path).read_text(encoding="utf-8-sig")))
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scim-server", description="An in-memory SCIM 2.0 server for Users and Groups.")
    parser.add_argument("--host", default="127.0.0.1", help="loopback by default; this is a fixture, not a service")
    parser.add_argument("--port", type=int, default=8080, help="0 picks a free port and prints it")
    parser.add_argument("--seed", help="a JSON file of users and groups to load at start")
    parser.add_argument("--token-env", default="SCIM_SERVER_TOKEN", help="environment variable holding the bearer token clients must present")
    parser.add_argument("--verbose", action="store_true", help="log every request")
    args = parser.parse_args(argv)
    token = os.environ.get(args.token_env)
    if not token:
        print(f"refusing to start: no bearer token in ${args.token_env}", file=sys.stderr)
        return 2
    try:
        server = make_server(args.host, args.port, token, args.seed, args.verbose)
    except (OSError, ValueError, SCIMProblem) as exc:
        print(f"cannot start: {exc}", file=sys.stderr)
        return 2
    print(f"listening on {server.base_url}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
