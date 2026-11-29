"""Read the HCM feed and refuse what does not add up.

What this is
------------
The feed is the list of workers the HCM platform publishes: one record per
worker, employees and contingent workers alike, with the facts the identity
lifecycle depends on. It is the only input that says who exists and in what
state. The engine never invents a worker and never guesses a field the feed
left out.

Contract
--------
Shape
    A JSON document ``{"as_of": "YYYY-MM-DD", "workers": [...]}``. Each
    worker carries ``worker_id`` (a non-zero integer: positive for employees,
    negative for contingent workers, the convention this feed inherits from
    the HCM), ``worker_type`` (``employee`` or ``contractor``),
    ``given_name``, ``family_name``, optional ``preferred_name``, ``status``
    (``active``, ``leave``, or ``terminated``), ``hire_date``, optional
    ``termination_date``, optional ``end_date`` (the contract end, required
    for a contractor), ``department``, ``title``, ``location``, and optional
    ``manager_id``. Fields the engine does not read are ignored.

Refusals
    A duplicate ``worker_id``; a ``worker_type`` that disagrees with the sign
    of the id; a terminated worker without a ``termination_date``; a
    contractor without an ``end_date``; a ``manager_id`` that is not a worker
    in the feed, or a chain of managers that loops; a date that does not
    parse; a status or type outside the allowed values; an empty name or
    department. Each refusal names the worker and the field. The engine
    refuses the whole feed rather than skipping a record, because a feed with
    one bad record is a feed whose producer changed something, and the right
    response to that is a person, not a partial run.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

STATUSES: tuple[str, ...] = ("active", "leave", "terminated")
WORKER_TYPES: tuple[str, ...] = ("employee", "contractor")


class FeedError(ValueError):
    """The feed cannot be used. The message names the worker and the field."""


@dataclass(frozen=True)
class Worker:
    worker_id: int
    worker_type: str
    given_name: str
    family_name: str
    preferred_name: str | None
    status: str
    hire_date: date
    termination_date: date | None
    end_date: date | None
    department: str
    title: str
    location: str
    manager_id: int | None

    @property
    def is_contractor(self) -> bool:
        return self.worker_type == "contractor"

    @property
    def external_id(self) -> str:
        """The value written to the directory's externalId: the id as text, sign included."""
        return str(self.worker_id)


@dataclass(frozen=True)
class Feed:
    as_of: date | None
    workers: tuple[Worker, ...]

    def by_id(self) -> dict[int, Worker]:
        return {w.worker_id: w for w in self.workers}


def _text(record: dict[str, Any], key: str, who: str, *, required: bool = True) -> str | None:
    value = record.get(key)
    if value is None:
        if required:
            raise FeedError(f"worker {who}: {key} is missing")
        return None
    if not isinstance(value, str):
        raise FeedError(f"worker {who}: {key} must be a string")
    value = value.strip()
    if required and not value:
        raise FeedError(f"worker {who}: {key} is empty")
    return value or None


def _date(record: dict[str, Any], key: str, who: str, *, required: bool) -> date | None:
    value = record.get(key)
    if value is None:
        if required:
            raise FeedError(f"worker {who}: {key} is missing")
        return None
    if not isinstance(value, str):
        raise FeedError(f"worker {who}: {key} must be a YYYY-MM-DD string")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise FeedError(f"worker {who}: {key} {value!r} is not a YYYY-MM-DD date") from exc


def _worker(record: Any, position: int) -> Worker:
    if not isinstance(record, dict):
        raise FeedError(f"worker at position {position}: not an object")
    raw_id = record.get("worker_id")
    if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id == 0:
        raise FeedError(f"worker at position {position}: worker_id must be a non-zero integer")
    who = str(raw_id)

    worker_type = _text(record, "worker_type", who)
    if worker_type not in WORKER_TYPES:
        raise FeedError(f"worker {who}: worker_type {worker_type!r} is not one of {', '.join(WORKER_TYPES)}")
    if worker_type == "employee" and raw_id < 0:
        raise FeedError(f"worker {who}: an employee carries a positive worker_id; a negative id is a contingent worker")
    if worker_type == "contractor" and raw_id > 0:
        raise FeedError(f"worker {who}: a contractor carries a negative worker_id; a positive id is an employee")

    status = _text(record, "status", who)
    if status not in STATUSES:
        raise FeedError(f"worker {who}: status {status!r} is not one of {', '.join(STATUSES)}")

    hire_date = _date(record, "hire_date", who, required=True)
    termination_date = _date(record, "termination_date", who, required=(status == "terminated"))
    end_date = _date(record, "end_date", who, required=(worker_type == "contractor"))
    if termination_date is not None and hire_date is not None and termination_date < hire_date:
        raise FeedError(f"worker {who}: termination_date is before hire_date")

    manager_id = record.get("manager_id")
    if manager_id is not None and (isinstance(manager_id, bool) or not isinstance(manager_id, int)):
        raise FeedError(f"worker {who}: manager_id must be an integer worker_id or null")
    if manager_id == raw_id:
        raise FeedError(f"worker {who}: a worker cannot be their own manager")

    return Worker(
        worker_id=raw_id,
        worker_type=worker_type,
        given_name=_text(record, "given_name", who) or "",
        family_name=_text(record, "family_name", who) or "",
        preferred_name=_text(record, "preferred_name", who, required=False),
        status=status,
        hire_date=hire_date,  # type: ignore[arg-type]
        termination_date=termination_date,
        end_date=end_date,
        department=_text(record, "department", who) or "",
        title=_text(record, "title", who, required=False) or "",
        location=_text(record, "location", who, required=False) or "",
        manager_id=manager_id,
    )


def _check_managers(workers: dict[int, Worker]) -> None:
    for worker in workers.values():
        if worker.manager_id is not None and worker.manager_id not in workers:
            raise FeedError(f"worker {worker.worker_id}: manager_id {worker.manager_id} is not a worker in the feed")
    # A chain of managers that loops would never finish ordering at apply.
    for start in workers.values():
        seen: set[int] = set()
        current: Worker | None = start
        while current is not None and current.manager_id is not None:
            if current.worker_id in seen:
                raise FeedError(f"worker {start.worker_id}: the chain of managers loops through {current.worker_id}")
            seen.add(current.worker_id)
            current = workers.get(current.manager_id)


def parse_feed(document: Any) -> Feed:
    """Turn the decoded JSON document into a Feed, or raise FeedError."""
    if not isinstance(document, dict) or not isinstance(document.get("workers"), list):
        raise FeedError('the feed must be an object with a "workers" array')
    as_of: date | None = None
    if document.get("as_of") is not None:
        as_of = _date(document, "as_of", "feed", required=False)
    workers: dict[int, Worker] = {}
    for position, record in enumerate(document["workers"]):
        worker = _worker(record, position)
        if worker.worker_id in workers:
            raise FeedError(f"worker {worker.worker_id}: worker_id appears twice")
        workers[worker.worker_id] = worker
    _check_managers(workers)
    return Feed(as_of=as_of, workers=tuple(workers.values()))


def load_feed(path: str | Path) -> Feed:
    """Read a feed file. A document that is not JSON is a FeedError, not a traceback."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise FeedError(f"cannot read feed {path}: {exc.strerror}") from exc
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FeedError(f"feed {path} is not JSON: {exc.msg} at line {exc.lineno}") from exc
    return parse_feed(document)
