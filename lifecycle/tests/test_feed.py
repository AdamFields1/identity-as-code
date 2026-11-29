"""The feed reader accepts the fixture and refuses each thing the contract says it refuses."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from lifecycle.engine.feed import FeedError, load_feed, parse_feed

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def worker(**overrides):
    base = {
        "worker_id": 1001,
        "worker_type": "employee",
        "given_name": "Priya",
        "family_name": "Natarajan",
        "status": "active",
        "hire_date": "2019-03-04",
        "department": "Engineering",
        "title": "Director",
        "location": "Albuquerque",
        "manager_id": None,
    }
    base.update(overrides)
    return base


def feed(*workers):
    return {"as_of": "2026-11-30", "workers": list(workers)}


def test_fixture_feed_loads():
    loaded = load_feed(FIXTURES / "hcm-feed.json")
    assert loaded.as_of == date(2026, 11, 30)
    assert len(loaded.workers) == 16
    by_id = loaded.by_id()
    assert by_id[-2001].is_contractor and by_id[-2001].external_id == "-2001"
    assert by_id[1006].termination_date == date(2026, 11, 28)


def test_refuses_sign_that_disagrees_with_type():
    with pytest.raises(FeedError, match="negative id is a contingent worker"):
        parse_feed(feed(worker(worker_id=-5)))
    with pytest.raises(FeedError, match="positive id is an employee"):
        parse_feed(feed(worker(worker_id=5, worker_type="contractor", end_date="2027-01-01")))


def test_refuses_zero_and_non_integer_ids():
    with pytest.raises(FeedError, match="non-zero integer"):
        parse_feed(feed(worker(worker_id=0)))
    with pytest.raises(FeedError, match="non-zero integer"):
        parse_feed(feed(worker(worker_id="1001")))


def test_refuses_duplicate_ids():
    with pytest.raises(FeedError, match="appears twice"):
        parse_feed(feed(worker(), worker(given_name="Other")))


def test_refuses_terminated_without_date_and_contractor_without_end():
    with pytest.raises(FeedError, match="termination_date is missing"):
        parse_feed(feed(worker(status="terminated")))
    with pytest.raises(FeedError, match="end_date is missing"):
        parse_feed(feed(worker(worker_id=-7, worker_type="contractor")))


def test_refuses_unknown_manager_self_manager_and_loops():
    with pytest.raises(FeedError, match="is not a worker in the feed"):
        parse_feed(feed(worker(manager_id=4242)))
    with pytest.raises(FeedError, match="own manager"):
        parse_feed(feed(worker(manager_id=1001)))
    with pytest.raises(FeedError, match="loops"):
        parse_feed(feed(worker(worker_id=1, manager_id=2), worker(worker_id=2, manager_id=1)))


def test_refuses_bad_dates_statuses_and_empty_names():
    with pytest.raises(FeedError, match="not a YYYY-MM-DD date"):
        parse_feed(feed(worker(hire_date="03/04/2019")))
    with pytest.raises(FeedError, match="status 'retired' is not one of"):
        parse_feed(feed(worker(status="retired")))
    with pytest.raises(FeedError, match="family_name is empty"):
        parse_feed(feed(worker(family_name="  ")))
    with pytest.raises(FeedError, match="termination_date is before hire_date"):
        parse_feed(feed(worker(status="terminated", termination_date="2010-01-01")))


def test_refuses_a_document_that_is_not_a_feed(tmp_path):
    not_json = tmp_path / "feed.json"
    not_json.write_text("{not json", encoding="utf-8")
    with pytest.raises(FeedError, match="is not JSON"):
        load_feed(not_json)
    with pytest.raises(FeedError, match='"workers" array'):
        parse_feed({"workers": "nope"})
    with pytest.raises(FeedError, match="cannot read feed"):
        load_feed(tmp_path / "missing.json")


def test_extra_fields_are_ignored_and_optional_fields_default(tmp_path):
    record = worker(cost_center="CC-12", preferred_name="  ")
    del record["title"]
    parsed = parse_feed(feed(record))
    w = parsed.workers[0]
    assert w.title == "" and w.preferred_name is None
    path = tmp_path / "feed.json"
    path.write_text(json.dumps(feed(record)), encoding="utf-8")
    assert load_feed(path).workers[0].worker_id == 1001
