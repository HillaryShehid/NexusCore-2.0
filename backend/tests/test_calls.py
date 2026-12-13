from datetime import date

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.calls import get_business_store
from app.main import app
from app.services.business_store import BusinessStore


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def store(tmp_path):
    instance = BusinessStore(tmp_path / "calls.db")
    app.dependency_overrides[get_business_store] = lambda: instance
    return instance


def make_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def test_a_business_can_be_added_once(tmp_path) -> None:
    store = BusinessStore(tmp_path / "calls.db")
    business = store.add_business(name="  Maple   Roofing ", phone="403-555-0100")

    assert business["name"] == "Maple Roofing"
    assert business["status"] == "found"
    assert business["call_count"] == 0

    with pytest.raises(ValueError, match="already"):
        store.add_business(name="maple roofing")


def test_logging_a_call_updates_the_business_and_the_summary(tmp_path) -> None:
    store = BusinessStore(tmp_path / "calls.db")
    business = store.add_business(name="Maple Roofing")
    second = store.add_business(name="Cedar Contracting")

    store.log_call(
        business_id=business["id"],
        caller="Talha",
        outcome="interested",
        notes="Wants a five page site.",
        follow_up=date.today().isoformat(),
    )
    store.log_call(business_id=second["id"], caller="Mustafa", outcome="no_answer")

    refreshed = store.get_business(business["id"])
    assert refreshed is not None
    assert refreshed["status"] == "interested"
    assert refreshed["call_count"] == 1
    assert refreshed["last_outcome"] == "interested"

    summary = store.summary()
    assert summary["total_businesses"] == 2
    assert summary["total_calls"] == 2
    assert summary["calls_today"] == 2
    assert summary["interested"] == 1
    assert summary["no_answer"] == 1
    assert summary["follow_ups_due"] == 1

    calls = store.list_calls()
    assert calls[0]["business_name"] == "Cedar Contracting"
    assert calls[1]["notes"] == "Wants a five page site."


def test_bad_outcomes_and_missing_businesses_are_rejected(tmp_path) -> None:
    store = BusinessStore(tmp_path / "calls.db")
    business = store.add_business(name="Maple Roofing")

    with pytest.raises(ValueError, match="Unknown outcome"):
        store.log_call(business_id=business["id"], caller="Talha", outcome="maybe")
    with pytest.raises(LookupError):
        store.log_call(business_id="nope", caller="Talha", outcome="connected")
    with pytest.raises(ValueError, match="follow-up"):
        store.log_call(
            business_id=business["id"],
            caller="Talha",
            outcome="callback",
            follow_up="next tuesday",
        )


def test_follow_ups_clear_once_the_latest_call_resolves_them(tmp_path) -> None:
    store = BusinessStore(tmp_path / "calls.db")
    business = store.add_business(name="Maple Roofing")

    store.log_call(
        business_id=business["id"],
        caller="Talha",
        outcome="callback",
        follow_up="2026-01-01",
    )
    assert store.summary()["follow_ups_due"] == 1

    store.log_call(business_id=business["id"], caller="Talha", outcome="connected")
    assert store.summary()["follow_ups_due"] == 0
    assert store.follow_ups("2026-12-31") == []


def test_interested_does_not_regress_when_a_later_call_is_missed(tmp_path) -> None:
    store = BusinessStore(tmp_path / "calls.db")
    business = store.add_business(name="Maple Roofing")

    store.log_call(business_id=business["id"], caller="Talha", outcome="interested")
    store.log_call(business_id=business["id"], caller="Talha", outcome="no_answer")

    assert store.get_business(business["id"])["status"] == "interested"

    store.log_call(business_id=business["id"], caller="Talha", outcome="not_interested")
    assert store.get_business(business["id"])["status"] == "declined"


def test_a_call_can_be_deleted_and_the_stage_is_rebuilt(tmp_path) -> None:
    store = BusinessStore(tmp_path / "calls.db")
    business = store.add_business(name="Maple Roofing")
    first = store.log_call(business_id=business["id"], caller="Talha", outcome="interested")
    second = store.log_call(business_id=business["id"], caller="Talha", outcome="connected")

    assert store.delete_call(second["id"]) is True
    assert store.delete_call(second["id"]) is False
    assert store.get_business(business["id"])["status"] == "interested"

    assert store.delete_call(first["id"]) is True
    assert store.get_business(business["id"])["status"] == "found"
    assert store.summary()["total_calls"] == 0


def test_follow_up_list_names_the_business(tmp_path) -> None:
    store = BusinessStore(tmp_path / "calls.db")
    business = store.add_business(name="Cedar Contracting")
    store.log_call(
        business_id=business["id"],
        caller="Mustafa",
        outcome="callback",
        follow_up="2026-12-01",
    )

    due = store.follow_ups("2026-12-13")
    assert len(due) == 1
    assert due[0]["business_name"] == "Cedar Contracting"
    assert store.follow_ups("2026-11-30") == []


def test_calls_survive_a_restart(tmp_path) -> None:
    database = tmp_path / "calls.db"
    first = BusinessStore(database)
    business = first.add_business(name="Maple Roofing")
    first.log_call(business_id=business["id"], caller="Hilal", outcome="connected")

    reopened = BusinessStore(database)
    assert len(reopened.list_businesses()) == 1
    assert len(reopened.list_calls()) == 1


@pytest.mark.anyio
async def test_api_adds_a_business_and_logs_a_call(store) -> None:
    async with make_client() as client:
        created = await client.post(
            "/api/businesses",
            json={"name": "Maple Roofing", "phone": "403-555-0100", "category": "Roofing"},
        )
        duplicate = await client.post("/api/businesses", json={"name": "Maple Roofing"})
        empty = await client.post("/api/businesses", json={"name": ""})

    assert created.status_code == 201
    business = created.json()
    assert business["name"] == "Maple Roofing"
    assert duplicate.status_code == 409
    assert empty.status_code == 422

    async with make_client() as client:
        logged = await client.post(
            "/api/calls",
            json={
                "business_id": business["id"],
                "caller": "Talha",
                "outcome": "interested",
                "notes": "Asked for a quote.",
                "follow_up": "2026-12-20",
            },
        )
        listed = await client.get("/api/calls")
        summary = await client.get("/api/calls/summary")
        businesses = await client.get("/api/businesses")

    assert logged.status_code == 201
    assert logged.json()["business_name"] == "Maple Roofing"
    assert listed.json()[0]["caller"] == "Talha"
    assert summary.json()["total_calls"] == 1
    assert summary.json()["interested"] == 1
    assert businesses.json()[0]["status"] == "interested"
    assert businesses.json()[0]["call_count"] == 1


@pytest.mark.anyio
async def test_api_deletes_a_call_and_lists_follow_ups(store) -> None:
    business = store.add_business(name="Maple Roofing")
    call = store.log_call(
        business_id=business["id"],
        caller="Talha",
        outcome="callback",
        follow_up="2026-12-01",
    )

    async with make_client() as client:
        due = await client.get("/api/calls/follow-ups", params={"today": "2026-12-13"})
        bad_date = await client.get("/api/calls/follow-ups", params={"today": "soon"})
        removed = await client.delete(f"/api/calls/{call['id']}")
        missing = await client.delete(f"/api/calls/{call['id']}")
        summary = await client.get("/api/calls/summary", params={"offset_minutes": 300})

    assert due.status_code == 200
    assert due.json()[0]["business_name"] == "Maple Roofing"
    assert bad_date.status_code == 422
    assert removed.status_code == 204
    assert missing.status_code == 404
    assert summary.status_code == 200
    assert summary.json()["total_calls"] == 0


@pytest.mark.anyio
async def test_api_rejects_unknown_business_and_outcome(store) -> None:
    async with make_client() as client:
        missing = await client.post(
            "/api/calls",
            json={"business_id": "nope", "caller": "Talha", "outcome": "connected"},
        )
        bad_outcome = await client.post(
            "/api/calls",
            json={"business_id": "nope", "caller": "Talha", "outcome": "maybe"},
        )

    assert missing.status_code == 404
    assert bad_outcome.status_code == 422
