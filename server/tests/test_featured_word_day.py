"""GET /api/featured-word?day= — the word-of-day slot turns at the reader's local midnight.

The browser sends its own calendar date; the API accepts only dates a real time zone can be
sitting on (±1 of today's UTC date) and otherwise keeps the pipeline's own pick. DB only.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from cain.api import feeds
from cain.glossary import featured, seed


@pytest.fixture()
def client(clean_db) -> TestClient:
    from cain.api.app import create_app

    return TestClient(create_app(), raise_server_exceptions=True)


def _today() -> date:
    return datetime.now(UTC).date()


def test_day_param_picks_that_days_word(client):
    seed.load_seed()
    today = _today()
    picked_ids = set()
    for offset in (-1, 0, 1):  # the whole range any reader's local calendar can be in
        day = today + timedelta(days=offset)
        res = client.get("/api/featured-word", params={"day": day.isoformat()})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["day"] == day.isoformat()
        assert body["entry"]["id"] == featured.pick_for_day(day)["entry"]["id"]
        picked_ids.add(body["entry"]["id"])
    # The param really drives the choice: consecutive days don't repeat the same word.
    assert len(picked_ids) == 3


def test_no_day_param_keeps_the_previous_behaviour(client):
    seed.load_seed()
    res = client.get("/api/featured-word")
    assert res.status_code == 200
    assert res.json()["day"] == featured.pick_for_day()["day"]


def test_day_param_is_cached_publicly(client):
    seed.load_seed()
    res = client.get("/api/featured-word", params={"day": _today().isoformat()})
    assert res.headers["cache-control"] == "public, max-age=60"


@pytest.mark.parametrize("offset", [-2, 2, 30, -400])
def test_days_outside_the_range_are_rejected(client, offset):
    seed.load_seed()
    day = (_today() + timedelta(days=offset)).isoformat()
    res = client.get("/api/featured-word", params={"day": day})
    assert res.status_code == 422, res.text
    err = res.json()["error"]
    assert err["code"] == "validation_error"
    assert err["message"] == "day out of range"


@pytest.mark.parametrize("raw", ["2026-13-45", "yesterday", "2026-1-2", "0000-00-00", "20260102"])
def test_malformed_day_is_a_validation_error(client, raw):
    seed.load_seed()
    res = client.get("/api/featured-word", params={"day": raw})
    assert res.status_code == 422, res.text
    assert res.json()["error"]["code"] == "validation_error"


def test_empty_glossary_answers_null_not_an_error(client):
    """No approved entries at all: the slot disappears instead of breaking the page."""
    res = client.get("/api/featured-word", params={"day": _today().isoformat()})
    assert res.status_code == 200
    assert res.json() is None


def test_feeds_helper_passes_the_day_through(client, monkeypatch):
    seen: list = []

    def fake_pick_for_day(day=None):
        seen.append(day)
        raise LookupError("stop here - only the argument matters")

    monkeypatch.setattr(featured, "pick_for_day", fake_pick_for_day)
    day = _today() - timedelta(days=1)
    assert feeds._featured_word(day) is None
    assert feeds._featured_word() is None
    assert seen == [day, None]
