"""A SCIM 2.0 client with exactly the calls the engine makes.

Standard library only (``urllib``). The bearer token is held in memory and
sent in one header; it is never logged, never written to a report, and never
part of an error message. Errors come back as ``SCIMError`` with the HTTP
status and the ``detail`` the server gave, so a 409 on a duplicate userName
reads as what it is.

Filter values are quoted with the two escapes RFC 7644 defines (backslash and
double quote), so a name with a quote in it is a filter and not an injection.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .plan import DirectorySnapshot, DirectoryUser

PATCH_OP = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
PAGE_SIZE = 100


class SCIMError(Exception):
    def __init__(self, status: int, detail: str, scim_type: str | None = None) -> None:
        super().__init__(f"HTTP {status}: {detail}" if status else detail)
        self.status = status
        self.detail = detail
        self.scim_type = scim_type


def quote_filter_value(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


class SCIMClient:
    def __init__(self, base_url: str, token: str, timeout: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._token = token
        self.timeout = timeout

    def _request(self, method: str, path: str, body: Any = None, query: dict[str, Any] | None = None) -> Any:
        url = self.base_url + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = None
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/scim+json"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/scim+json"
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            detail, scim_type = f"{method} {path} failed", None
            try:
                parsed = json.loads(raw.decode("utf-8")) if raw else {}
                detail = str(parsed.get("detail", detail))
                scim_type = parsed.get("scimType")
            except ValueError:
                pass
            raise SCIMError(exc.code, detail, scim_type) from None
        except urllib.error.URLError as exc:
            raise SCIMError(0, f"cannot reach {self.base_url}: {exc.reason}") from None
        if not raw:
            return None
        return json.loads(raw.decode("utf-8"))

    def _list(self, path: str, filter_expr: str | None = None) -> list[dict[str, Any]]:
        resources: list[dict[str, Any]] = []
        start = 1
        while True:
            query: dict[str, Any] = {"startIndex": start, "count": PAGE_SIZE}
            if filter_expr:
                query["filter"] = filter_expr
            page = self._request("GET", path, query=query) or {}
            batch = page.get("Resources", [])
            resources.extend(batch)
            total = int(page.get("totalResults", len(resources)))
            if not batch or len(resources) >= total:
                return resources
            start += len(batch)

    def list_users(self, filter_expr: str | None = None) -> list[dict[str, Any]]:
        return self._list("/Users", filter_expr)

    def list_groups(self, filter_expr: str | None = None) -> list[dict[str, Any]]:
        return self._list("/Groups", filter_expr)

    def get_user(self, user_id: str) -> dict[str, Any]:
        return self._request("GET", f"/Users/{urllib.parse.quote(user_id)}")

    def create_user(self, document: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/Users", body=document)

    def patch_user(self, user_id: str, operations: list[dict[str, Any]]) -> dict[str, Any]:
        return self._request("PATCH", f"/Users/{urllib.parse.quote(user_id)}", body={"schemas": [PATCH_OP], "Operations": operations})

    def create_group(self, display_name: str) -> dict[str, Any]:
        return self._request("POST", "/Groups", body={"schemas": ["urn:ietf:params:scim:schemas:core:2.0:Group"], "displayName": display_name, "members": []})

    def patch_group(self, group_id: str, operations: list[dict[str, Any]]) -> dict[str, Any]:
        return self._request("PATCH", f"/Groups/{urllib.parse.quote(group_id)}", body={"schemas": [PATCH_OP], "Operations": operations})

    def snapshot(self) -> DirectorySnapshot:
        """Every user and every group, with memberships folded onto the users."""
        groups = self.list_groups()
        group_ids: dict[str, str] = {}
        member_groups: dict[str, set[str]] = {}
        for group in groups:
            name = str(group.get("displayName", ""))
            group_ids[name] = str(group["id"])
            for member in group.get("members", []) or []:
                member_groups.setdefault(str(member.get("value")), set()).add(name)
        users: list[DirectoryUser] = []
        for user in self.list_users():
            user_id = str(user["id"])
            active = user.get("active", True)
            if isinstance(active, str):
                active = active.lower() == "true"
            users.append(
                DirectoryUser(
                    target_id=user_id,
                    external_id=(None if user.get("externalId") in (None, "") else str(user["externalId"])),
                    user_name=str(user.get("userName", "")),
                    active=bool(active),
                    document=user,
                    groups=frozenset(member_groups.get(user_id, set())),
                )
            )
        return DirectorySnapshot(users=users, groups=group_ids)
