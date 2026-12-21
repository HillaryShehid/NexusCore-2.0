"""Speed regressions: pooled connections and short in-memory caches."""

from __future__ import annotations

import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import db, libsql_adapter
from app.core.config import settings
from app.main import create_app
from app.services import free_catalog, pipeline_store
from app.services.auth_store import UserStore
from app.services.key_store import DatabaseKeyStore
from app.services.key_vault import EncryptedKeyCodec
from app.services.nexus_router import NexusRouter
from app.services.usage_store import UsageStore


def test_unknown_route_404_and_hosted_401_do_not_touch_the_database(monkeypatch) -> None:
    import app.api.auth as auth_api

    def fail_store():
        raise AssertionError("unauthenticated requests must not build a user store")

    monkeypatch.setattr(auth_api, "get_user_store", fail_store)
    client = TestClient(create_app([], auth_required=True))

    assert client.get("/api/zzz").status_code == 404
    assert client.get("/api/conversations").status_code == 401


def test_turso_pool_reuses_one_connection_across_queries(monkeypatch) -> None:
    import libsql

    state = {"opened": 0, "closed": 0, "executes": 0}

    class FakeCursor:
        description = ()
        lastrowid = 1
        rowcount = 1

        def fetchone(self):
            return (1,)

        def fetchall(self):
            return [(1,)]

    class FakeConnection:
        def execute(self, sql, parameters=()):
            state["executes"] += 1
            return FakeCursor()

        def executemany(self, sql, parameters):
            state["executes"] += 1
            return FakeCursor()

        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            state["closed"] += 1

    def fake_connect(*args, **kwargs):
        state["opened"] += 1
        return FakeConnection()

    monkeypatch.setattr(libsql, "connect", fake_connect)
    libsql_adapter.reset_connection_pools()
    url = f"libsql://pool-test-{time.time_ns()}.turso.io"
    try:
        for _ in range(3):
            with closing(libsql_adapter.connect_remote(url, "token")) as connection:
                connection.execute("SELECT 1").fetchone()
        assert state["opened"] == 1
        assert state["executes"] == 3
        assert state["closed"] == 0
    finally:
        libsql_adapter.reset_connection_pools()
    assert state["closed"] == 1


def test_provider_pool_state_is_cached_and_write_invalidates(tmp_path, monkeypatch) -> None:
    database = tmp_path / "router.db"
    UserStore(database)
    codec = EncryptedKeyCodec(settings.secret_key)
    store = DatabaseKeyStore(database, "local-owner", codec)
    store.write({"mode": "task", "keys": []})
    reads = {"count": 0}
    original = store.read_optional

    def counted_read():
        reads["count"] += 1
        return original()

    monkeypatch.setattr(store, "read_optional", counted_read)
    pool = NexusRouter(
        None,
        store=store,
        env={},
        catalog_file=tmp_path / "free_catalog.json",
        database_path=database,
        user_id="local-owner",
    )

    assert pool._read()["mode"] == "task"
    assert pool._read()["mode"] == "task"
    assert reads["count"] == 1

    pool.set_mode("smart")
    assert pool._read()["mode"] == "smart"
    assert reads["count"] == 2


def test_compression_summary_is_cached_and_invalidated_on_record(
    tmp_path, monkeypatch
) -> None:
    database = tmp_path / "usage.db"
    store = UsageStore(database)
    pool = NexusRouter(
        tmp_path / "keys.json",
        env={},
        database_path=database,
        user_id="local-owner",
        timezone_name="UTC",
    )
    reads = {"count": 0}
    original = store.compression_week

    def counted_week(*args, **kwargs):
        reads["count"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(store, "compression_week", counted_week)
    monkeypatch.setattr(pool, "_usage_store", store)

    pool._compression_summary()
    pool._compression_summary()
    assert reads["count"] == 1

    pool.record_usage_after_response(
        [],
        {"mode": "light", "before_tokens": 100, "after_tokens": 80},
    )
    pool._compression_summary()
    assert reads["count"] == 2


def test_pipeline_settings_are_read_once_until_write(tmp_path, monkeypatch) -> None:
    database = tmp_path / "pipeline.db"
    pipeline_store.set_pipeline_settings(
        database, {"paused": False, "sending_paused": False, "daily_send_cap": 7}
    )
    pipeline_store._invalidate_settings_cache(database)
    real_connect = pipeline_store.connect
    connects = {"count": 0}

    def counted_connect(path):
        connects["count"] += 1
        return real_connect(path)

    monkeypatch.setattr(pipeline_store, "connect", counted_connect)

    assert pipeline_store.get_pipeline_settings(database)["daily_send_cap"] == 7
    assert pipeline_store.get_pipeline_settings(database)["daily_send_cap"] == 7
    assert connects["count"] == 1

    saved = pipeline_store.set_pipeline_settings(database, {"daily_send_cap": 9})
    assert saved["daily_send_cap"] == 9
    assert pipeline_store.get_pipeline_settings(database)["daily_send_cap"] == 9
    # One connection for the write and one fresh read after invalidation.
    assert connects["count"] == 3


def test_catalog_file_is_cached_and_write_invalidates(tmp_path, monkeypatch) -> None:
    path = tmp_path / "free_catalog.json"
    free_catalog._write_atomic(path, {"version": 1})
    calls = {"count": 0}
    original_loads = free_catalog.json.loads

    def counted_loads(raw):
        calls["count"] += 1
        return original_loads(raw)

    monkeypatch.setattr(free_catalog.json, "loads", counted_loads)

    assert free_catalog.read_catalog(path)["version"] == 1
    assert free_catalog.read_catalog(path)["version"] == 1
    assert calls["count"] == 1

    free_catalog._write_atomic(path, {"version": 2})
    assert free_catalog.read_catalog(path)["version"] == 2
    assert calls["count"] == 2


def test_fresh_session_does_not_write_expiry_on_every_request(
    tmp_path, monkeypatch
) -> None:
    database = tmp_path / "auth.db"
    monkeypatch.setattr(settings, "database_path", str(database))
    db.initialize(database)
    users = UserStore(database)
    account = users.sign_up("speed@example.com", "a-good-password")
    token = users.create_session(account.id)

    def fail_renew(*args, **kwargs):
        raise AssertionError("a fresh session must not be renewed on every request")

    monkeypatch.setattr(UserStore, "renew_session", fail_renew)
    client = TestClient(create_app([], auth_required=True))
    response = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    assert response.json()["email"] == "speed@example.com"
    assert response.headers.get("set-cookie", "").startswith("nexus_session=")
