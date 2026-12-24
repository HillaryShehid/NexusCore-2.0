"""Focused tests for the honest H7 model check, using fakes only."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import AuthUser, get_current_user
from app.db import connect, initialize
from app.main import app
from app.services import model_check_service as service
from app.services.nexus_router import NexusRouter, get_key_pool

SECRET = "gsk_honest_fake_key_123456"


@pytest.fixture(autouse=True)
def reset_service_state():
    service._JOBS.clear()
    service._LAST_FINISHED.clear()
    yield
    app.dependency_overrides.clear()
    service._JOBS.clear()
    service._LAST_FINISHED.clear()


def _pool(tmp_path: Path, *, keyless: bool = False) -> NexusRouter:
    return NexusRouter(
        tmp_path / "keys.json",
        env={},
        keyless=keyless,
        catalog_file=tmp_path / "free_catalog.json",
    )


def _db(tmp_path: Path) -> Path:
    path = tmp_path / "check.db"
    initialize(path)
    return path


def _answer() -> tuple[int, dict, None]:
    return 200, {"choices": [{"message": {"content": "ok"}}]}, None


def _fake_discover(models: list[str]):
    def discover(pool, target, *, timeout=4.0):
        return list(models), None

    return discover


def test_no_keys_is_an_honest_empty_report(tmp_path: Path) -> None:
    pool = _pool(tmp_path)
    database = _db(tmp_path)

    report = service.run_check("owner", database, pool)

    assert report["summary"] == {
        "models_total": 0,
        "models_answered": 0,
        "models_failed": 0,
        "models_not_tested": 0,
    }
    assert report["keys_saved"] == 0
    assert report["keys_active"] == 0
    assert report["models_unknown"] == 0
    assert report["keys"] == []
    assert report["models"] == []
    assert report["generated_at"]
    assert report["run_id"] and report["run_id"] != service.SEED_RUN_ID
    with connect(database) as connection:
        history = connection.execute(
            "SELECT COUNT(*) AS count FROM model_check_history"
        ).fetchone()["count"]
        runs = connection.execute(
            "SELECT COUNT(*) AS count FROM model_check_runs"
        ).fetchone()["count"]
    assert history == 0
    assert runs == 1


def test_provider_without_a_model_list_says_unknown(tmp_path: Path, monkeypatch) -> None:
    pool = _pool(tmp_path)
    pool.add_key("Groq no list", "groq", SECRET)
    database = _db(tmp_path)
    monkeypatch.setattr(service, "provider_has_model_list", lambda provider: False)
    sent: list[str] = []
    monkeypatch.setattr(
        pool,
        "_send",
        lambda provider, base, key, model, messages: (
            sent.append(model) or (500, None, "must not run")
        ),
    )

    report = service.run_check("owner", database, pool)

    assert sent == []
    assert report["keys_saved"] == 1
    assert report["keys_active"] == 1
    assert report["models_unknown"] == 1
    assert report["summary"]["models_total"] == 0
    row = report["keys"][0]
    assert row["models_unknown"] is True
    assert row["models_listed"] == []
    assert row["answered"] == []
    assert row["failed"] == []
    assert SECRET not in json.dumps(report)


def test_one_answering_model_counts_as_one_and_is_saved(tmp_path: Path, monkeypatch) -> None:
    pool = _pool(tmp_path)
    pool.add_key("Hilal Groq", "groq", SECRET)
    database = _db(tmp_path)
    monkeypatch.setattr(service, "discover_models", _fake_discover(["model-one"]))
    calls: list[str] = []

    def send(provider, base, key, model, messages):
        calls.append(model)
        return _answer()

    monkeypatch.setattr(pool, "_send", send)

    report = service.run_check("owner", database, pool)

    assert calls == ["model-one"]
    assert report["summary"]["models_answered"] == 1
    assert report["summary"]["models_total"] == 1
    assert report["summary"]["models_failed"] == 0
    assert report["keys_saved"] == 1
    assert report["keys_active"] == 1
    assert report["keys_answered"] == 1
    assert report["models_unknown"] == 0
    assert [item["model"] for item in report["models"]] == ["model-one"]
    row = report["keys"][0]
    assert row["key_label"] == "Hilal Groq"
    assert row["provider"] == "groq"
    assert row["models_listed"] == ["model-one"]
    assert row["answered"] == ["model-one"]
    assert row["failed"] == []
    stored = pool._read()["keys"][0]
    assert stored["models"] == ["model-one"]
    assert SECRET not in json.dumps(report)


def test_failed_model_stores_its_exact_error(tmp_path: Path, monkeypatch) -> None:
    pool = _pool(tmp_path)
    pool.add_key("Broken Groq", "groq", SECRET)
    database = _db(tmp_path)
    monkeypatch.setattr(service, "discover_models", _fake_discover(["missing-model"]))
    monkeypatch.setattr(
        pool,
        "_send",
        lambda provider, base, key, model, messages: (404, None, "detail"),
    )

    report = service.run_check("owner", database, pool)

    assert report["summary"]["models_failed"] == 1
    assert report["summary"]["models_answered"] == 0
    model = report["models"][0]
    assert model["status"] == "failed"
    assert model["reason"] == "The model was not found at this provider (HTTP 404)."
    row = report["keys"][0]
    assert row["answered"] == []
    assert row["failed"] == [
        {
            "model": "missing-model",
            "reason": "The model was not found at this provider (HTTP 404).",
        }
    ]
    assert SECRET not in json.dumps(report)


def test_one_retry_only_then_success_or_failure(tmp_path: Path, monkeypatch) -> None:
    pool = _pool(tmp_path)
    pool.add_key("Retry key", "groq", SECRET)
    database = _db(tmp_path)
    monkeypatch.setattr(service, "discover_models", _fake_discover(["flaky-model"]))
    calls: list[str] = []
    script = [
        (0, None, "The provider did not answer in time."),
        _answer(),
    ]

    def send(provider, base, key, model, messages):
        calls.append(model)
        return script.pop(0)

    monkeypatch.setattr(pool, "_send", send)

    report = service.run_check("owner", database, pool)

    assert len(calls) == 2
    assert report["summary"]["models_answered"] == 1

    calls.clear()
    pool2 = _pool(tmp_path / "second")
    (tmp_path / "second").mkdir(parents=True, exist_ok=True)
    pool2.add_key("Always fails", "groq", SECRET)
    database2 = _db(tmp_path / "second")
    monkeypatch.setattr(
        pool2,
        "_send",
        lambda provider, base, key, model, messages: (
            calls.append(model) or (503, None, "server error")
        ),
    )
    report2 = service.run_check("owner", database2, pool2)
    assert len(calls) == 2
    assert report2["summary"]["models_failed"] == 1
    assert "HTTP 503" in report2["models"][0]["reason"]


def test_cooldown_blocks_a_second_run(tmp_path: Path, monkeypatch) -> None:
    pool = _pool(tmp_path)
    database = _db(tmp_path)
    service.run_check("owner", database, pool)
    started: list[bool] = []

    def fake_thread(*args, **kwargs):
        started.append(True)
        raise AssertionError("thread must not start during cooldown")

    monkeypatch.setattr(service.threading, "Thread", fake_thread)
    blocked = service.start_check("owner", database, pool)

    assert started == []
    assert blocked["running"] is False
    assert blocked["blocked"] is True
    assert blocked["cooldown_remaining"] > 0


def test_keyless_route_is_tested_and_zero_active_keys_is_reported(
    tmp_path: Path, monkeypatch
) -> None:
    pool = _pool(tmp_path, keyless=True)
    database = _db(tmp_path)
    monkeypatch.setattr(service, "provider_has_model_list", lambda provider: False)
    monkeypatch.setattr(
        pool,
        "_send",
        lambda provider, base, key, model, messages: _answer(),
    )

    report = service.run_check("owner", database, pool)

    assert report["keys_saved"] == 0
    assert report["keys_active"] == 0
    assert report["keyless_routes_total"] == 1
    assert report["keyless_routes_answered"] == 1
    assert report["summary"]["models_answered"] >= 1
    assert report["keys"][0]["key_kind"] == "keyless"


@pytest.mark.anyio
async def test_check_routes_are_owner_only(tmp_path: Path) -> None:
    pool = _pool(tmp_path)
    database = _db(tmp_path)
    pool.database_path = str(database)
    app.dependency_overrides[get_key_pool] = lambda: pool
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="guest",
        email="guest@example.com",
        display_name="Guest",
        local=False,
        is_admin=False,
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        read = await client.get("/api/router/model-check")
        run = await client.post("/api/router/model-check/run", json={})
    assert read.status_code == 403
    assert run.status_code == 403
