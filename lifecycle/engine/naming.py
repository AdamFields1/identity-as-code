"""Issue an account name once, against every authority that holds one.

What this is
------------
A directory's uniqueness check answers one question: is this name free in
this directory. That is the wrong question. A name is free when nobody
holds it anywhere a sign-in or a mailbox could resolve it: the directory,
yes, but also the ledger of every name ever issued (a departed user's name
is never given to somebody else, because logs, mailboxes, and file shares
still say it), and the downstream systems that keep their own copy of
account names and would route a new person's mail or tickets to an old
account. This module asks every authority before it issues a name, and it
records what it issued so the next run asks the ledger too.

Contract
--------
Candidates
    Names are built from the worker's given and family names, folded to
    ASCII letters and digits (``Zoe Muller-Smith`` is ``zmullersmith``),
    lower-cased, and cut to ``max_length`` (20, the sAMAccountName limit,
    so the same name fits every directory downstream). The order is the
    first letter of the given name plus the family name, then two letters,
    then three, up to the whole given name; then the first form with a
    numeric suffix from 2 to 99, the suffix kept whole when truncation is
    needed. The first candidate no authority holds is issued.

Authorities
    Anything with ``holder(name) -> str | None``: the identifier of whoever
    holds the name, or None when it is free. The ledger answers with the
    worker id; the directory answers with the externalId of the account; a
    reserved-names list answers with the system that reserved it. A name is
    free when every authority says None, with one exception: a holder equal
    to the worker's own id is the worker's own earlier account, which is
    what makes a rehire get their old name back.

Reuse before issue
    If the ledger already has a name for this worker id, that name is the
    only candidate. Held by the worker: reused. Held by anyone else: a
    NamingError, because two people cannot be the same account and no
    program should pick which one wins.

Refusals
    A given or family name that folds to nothing; a ledger name held by a
    different worker; every candidate taken.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Iterator, Protocol

from .feed import Worker

MAX_LENGTH = 20
MAX_SUFFIX = 99


class NamingError(ValueError):
    """No name could be issued. The message says why."""


class Authority(Protocol):
    def holder(self, name: str) -> str | None: ...


def normalize(text: str) -> str:
    """Fold to lower-case ASCII letters and digits. Everything else is dropped."""
    folded = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in folded.lower() if ("a" <= ch <= "z") or ("0" <= ch <= "9"))


def candidates(given_name: str, family_name: str, max_length: int = MAX_LENGTH) -> Iterator[str]:
    """Yield candidate names in issue order. Never repeats a value."""
    given = normalize(given_name)
    family = normalize(family_name)
    if not given or not family:
        raise NamingError(f"cannot build a name from {given_name!r} {family_name!r}: a part folds to nothing")
    seen: set[str] = set()
    for n in range(1, len(given) + 1):
        candidate = (given[:n] + family)[:max_length]
        if candidate not in seen:
            seen.add(candidate)
            yield candidate
    base = given[:1] + family
    for suffix in range(2, MAX_SUFFIX + 1):
        tail = str(suffix)
        candidate = base[: max_length - len(tail)] + tail
        if candidate not in seen:
            seen.add(candidate)
            yield candidate


@dataclass(frozen=True)
class LedgerEntry:
    worker_id: int
    user_name: str
    issued_on: date


class Ledger:
    """Every name ever issued, by whom it is held. Append-only; saved after every record."""

    def __init__(self, entries: Iterable[LedgerEntry] = ()) -> None:
        self._entries: list[LedgerEntry] = list(entries)
        self._by_worker: dict[int, str] = {}
        self._by_name: dict[str, int] = {}
        for entry in self._entries:
            self._index(entry)

    def _index(self, entry: LedgerEntry) -> None:
        if entry.user_name in self._by_name and self._by_name[entry.user_name] != entry.worker_id:
            raise NamingError(f"ledger holds {entry.user_name!r} for two workers: {self._by_name[entry.user_name]} and {entry.worker_id}")
        self._by_worker[entry.worker_id] = entry.user_name
        self._by_name[entry.user_name] = entry.worker_id

    @classmethod
    def load(cls, path: str | Path) -> "Ledger":
        file = Path(path)
        if not file.exists():
            return cls()
        document = json.loads(file.read_text(encoding="utf-8-sig"))
        entries = []
        for raw in document.get("entries", []):
            entries.append(LedgerEntry(int(raw["worker_id"]), str(raw["user_name"]), date.fromisoformat(raw["issued_on"])))
        return cls(entries)

    def save(self, path: str | Path) -> None:
        document: dict[str, Any] = {
            "entries": [
                {"worker_id": e.worker_id, "user_name": e.user_name, "issued_on": e.issued_on.isoformat()}
                for e in self._entries
            ]
        }
        Path(path).write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")

    def __len__(self) -> int:
        return len(self._entries)

    def name_for(self, worker_id: int) -> str | None:
        return self._by_worker.get(worker_id)

    def holder(self, name: str) -> str | None:
        worker_id = self._by_name.get(name)
        return None if worker_id is None else str(worker_id)

    def record(self, worker_id: int, user_name: str, issued_on: date) -> None:
        existing = self._by_worker.get(worker_id)
        if existing == user_name:
            return
        if existing is not None:
            raise NamingError(f"worker {worker_id} already holds {existing!r}; a name is issued once")
        entry = LedgerEntry(worker_id, user_name, issued_on)
        self._index(entry)
        self._entries.append(entry)


class ReservedNames:
    """Names downstream systems keep for themselves, keyed by the system that reserved them."""

    def __init__(self, reserved: dict[str, str]) -> None:
        self._reserved = {name.lower(): system for name, system in reserved.items()}

    @classmethod
    def load(cls, path: str | Path | None) -> "ReservedNames":
        if path is None:
            return cls({})
        document = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        reserved: dict[str, str] = {}
        for raw in document.get("reserved", []):
            reserved[str(raw["user_name"])] = str(raw.get("system", "reserved"))
        return cls(reserved)

    def holder(self, name: str) -> str | None:
        system = self._reserved.get(name.lower())
        return None if system is None else f"reserved:{system}"


class NameSet:
    """An authority built from a mapping of name to holder, for directories and tests."""

    def __init__(self, holders: dict[str, str]) -> None:
        self._holders = {name.lower(): holder for name, holder in holders.items()}

    def holder(self, name: str) -> str | None:
        return self._holders.get(name.lower())


@dataclass(frozen=True)
class Issued:
    user_name: str
    reason: str  # "reused" or "issued"
    tried: int


def _free_for(worker: Worker, name: str, authorities: Iterable[Authority]) -> tuple[bool, str | None]:
    for authority in authorities:
        held_by = authority.holder(name)
        if held_by is not None and held_by != worker.external_id:
            return False, held_by
    return True, None


def issue_name(worker: Worker, ledger: Ledger, authorities: Iterable[Authority], max_length: int = MAX_LENGTH) -> Issued:
    """The name this worker signs in with: reused from the ledger, or the first free candidate."""
    others = list(authorities)
    prior = ledger.name_for(worker.worker_id)
    if prior is not None:
        free, held_by = _free_for(worker, prior, others)
        if not free:
            raise NamingError(f"worker {worker.worker_id} was issued {prior!r} but it is now held by {held_by}; resolve by hand")
        return Issued(prior, "reused", 1)
    tried = 0
    for candidate in candidates(worker.given_name, worker.family_name, max_length):
        tried += 1
        free, _ = _free_for(worker, candidate, [ledger, *others])
        if free:
            return Issued(candidate, "issued", tried)
    raise NamingError(f"worker {worker.worker_id}: every candidate name for {worker.given_name} {worker.family_name} is held")
