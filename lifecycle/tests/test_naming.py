"""Names are folded, ordered, issued once, and refused when any authority holds them.

The non-ASCII characters these tests fold are built with chr() so this file
stays plain ASCII like every other text file in the repository (the ascii
lint check reads test files too).
"""

from __future__ import annotations

from datetime import date
from itertools import islice

import pytest

from lifecycle.engine.feed import parse_feed
from lifecycle.engine.naming import (
    Ledger,
    LedgerEntry,
    NameSet,
    NamingError,
    ReservedNames,
    candidates,
    issue_name,
    normalize,
)

AS_OF = date(2026, 11, 30)
E_DIAERESIS = chr(0xEB)
U_DIAERESIS = chr(0xFC)
CJK_ZHONG = chr(0x4E2D)


def make_worker(worker_id=1001, given="Ann", family="Lee"):
    doc = {
        "workers": [
            {
                "worker_id": worker_id,
                "worker_type": "employee" if worker_id > 0 else "contractor",
                "given_name": given,
                "family_name": family,
                "status": "active",
                "hire_date": "2026-01-01",
                "end_date": None if worker_id > 0 else "2027-01-01",
                "department": "Engineering",
            }
        ]
    }
    return parse_feed(doc).workers[0]


def test_normalize_folds_to_ascii_letters_and_digits():
    assert normalize("Zo" + E_DIAERESIS + " M" + U_DIAERESIS + "ller-Smith") == "zoemullersmith"
    assert normalize("O'Brien") == "obrien"
    assert normalize("  Jean Luc ") == "jeanluc"
    assert normalize(CJK_ZHONG) == ""  # a character with no ASCII fold is dropped; a name of nothing but those is refused


def test_candidate_order_grows_the_given_name_then_adds_a_suffix():
    first = list(islice(candidates("Ann", "Lee"), 6))
    assert first == ["alee", "anlee", "annlee", "alee2", "alee3", "alee4"]


def test_candidates_respect_the_length_limit_and_keep_the_suffix_whole():
    got = list(islice(candidates("Alexander", "Vanderbiltwhitakerson"), 12))
    assert all(len(c) <= 20 for c in got)
    assert got[0] == "avanderbiltwhitakers"
    assert any(c.endswith("2") and len(c) == 20 for c in got)
    assert len(set(got)) == len(got)


def test_candidates_refuse_a_part_that_folds_to_nothing():
    with pytest.raises(NamingError, match="folds to nothing"):
        list(candidates(CJK_ZHONG, "Lee"))


def test_issue_takes_the_first_free_name_across_every_authority():
    worker = make_worker()
    ledger = Ledger([LedgerEntry(7, "alee", date(2020, 1, 1))])
    directory = NameSet({"anlee": "8"})
    reserved = ReservedNames({"annlee": "legacy-mail"})
    issued = issue_name(worker, ledger, [directory, reserved])
    assert (issued.user_name, issued.reason, issued.tried) == ("alee2", "issued", 4)


def test_issue_reuses_the_ledger_name_for_the_same_worker():
    worker = make_worker(worker_id=42)
    ledger = Ledger([LedgerEntry(42, "alee", date(2020, 1, 1))])
    directory = NameSet({"alee": "42"})  # the worker's own earlier account
    issued = issue_name(worker, ledger, [directory])
    assert (issued.user_name, issued.reason) == ("alee", "reused")


def test_issue_refuses_a_ledger_name_now_held_by_someone_else():
    worker = make_worker(worker_id=42)
    ledger = Ledger([LedgerEntry(42, "alee", date(2020, 1, 1))])
    directory = NameSet({"alee": "77"})
    with pytest.raises(NamingError, match="now held by 77"):
        issue_name(worker, ledger, [directory])


def test_issue_gives_up_when_every_candidate_is_held():
    worker = make_worker(given="A", family="B")
    held = {c: "x" for c in islice(candidates("A", "B"), 500)}
    with pytest.raises(NamingError, match="every candidate name"):
        issue_name(worker, Ledger(), [NameSet(held)])


def test_ledger_records_once_saves_and_reloads(tmp_path):
    ledger = Ledger()
    ledger.record(1, "alee", AS_OF)
    ledger.record(1, "alee", AS_OF)  # the same fact twice is not an error
    with pytest.raises(NamingError, match="issued once"):
        ledger.record(1, "other", AS_OF)
    path = tmp_path / "ledger.json"
    ledger.save(path)
    again = Ledger.load(path)
    assert again.name_for(1) == "alee" and again.holder("ALEE") is None and again.holder("alee") == "1"
    assert len(again) == 1


def test_ledger_refuses_two_workers_on_one_name():
    with pytest.raises(NamingError, match="for two workers"):
        Ledger([LedgerEntry(1, "alee", AS_OF), LedgerEntry(2, "alee", AS_OF)])


def test_reserved_names_answer_case_insensitively_and_load(tmp_path):
    path = tmp_path / "reserved.json"
    path.write_text('{"reserved": [{"user_name": "JSmith", "system": "legacy-mail"}]}', encoding="utf-8")
    reserved = ReservedNames.load(path)
    assert reserved.holder("jsmith") == "reserved:legacy-mail"
    assert ReservedNames.load(None).holder("jsmith") is None
