"""The backend must boot with no auth environment variables on the host.

A bare Render deploy sets none of these. The defaults must be safe, visible in
the log, and persist the generated encryption key.
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app import db
from app.core import secret_key
from app.core.config import DEFAULT_SECRET_KEY_PATH, Settings, settings
from app.libsql_adapter import DatabaseUnavailable, RemoteConnection
from app.main import create_app

AUTH_ENV_VARS = [
    "NEXUS_SECRET_KEY",
    "NEXUS_SETUP_TOKEN",
    "NEXUS_AUTH_REQUIRED",
    "NEXUS_AUTH_COOKIE_SECURE",
    "NEXUS_ALLOWED_ORIGINS",
    "NEXUSCORE_SECRET_KEY_PATH",
    "VAPID_PUBLIC_KEY",
    "VAPID_PRIVATE_KEY",
    "VAPID_SUBJECT",
    "TURSO_DATABASE_URL",
    "TURSO_AUTH_TOKEN",
]
HOST_MARKERS = [
    "RENDER",
    "RENDER_EXTERNAL_URL",
    "FLY_APP_NAME",
    "RAILWAY_ENVIRONMENT",
    "K_SERVICE",
    "DYNO",
    "WEBSITE_SITE_NAME",
    "SPACE_ID",
    "CONTAINER_APP_NAME",
]


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture
def bare_host(tmp_path, monkeypatch):
    """A host with every optional auth and secret variable unset."""
    for name in AUTH_ENV_VARS + HOST_MARKERS:
        monkeypatch.delenv(name, raising=False)

    monkeypatch.setattr(settings, "secret_key", "")
    monkeypatch.setattr(settings, "setup_token", "")
    monkeypatch.setattr(settings, "auth_required", False)
    monkeypatch.setattr(settings, "auth_cookie_secure", False)
    monkeypatch.setattr(settings, "vapid_public_key", "")
    monkeypatch.setattr(settings, "vapid_private_key", "")
    monkeypatch.setattr(settings, "vapid_subject", "")
    monkeypatch.setattr(settings, "turso_database_url", "")
    monkeypatch.setattr(settings, "turso_auth_token", "")
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "nexus.db"))
    monkeypatch.setattr(settings, "secret_key_path", str(tmp_path / "secret_key"))
    monkeypatch.setattr(settings, "keys_dir", str(tmp_path / "keys"))
    monkeypatch.setattr(settings, "keys_path", str(tmp_path / "keys.json"))
    monkeypatch.setattr(settings, "catalog_path", str(tmp_path / "catalog.json"))

    secret_key.reset_cache()
    db._INITIALIZED.clear()
    yield tmp_path
    secret_key.reset_cache()
    db._INITIALIZED.clear()


def test_boot_with_every_auth_env_var_unset(bare_host, caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="nexuscore.secret"):
        app = create_app([], auth_required=None)

    path = bare_host / "secret_key"
    assert app.state.auth_required is False
    assert len(app.state.secret_key) >= 32
    assert app.state.secret_source == "file"
    assert path.is_file()
    assert path.read_text(encoding="utf-8").strip() == app.state.secret_key
    assert path.stat().st_mode & 0o777 == 0o600
    assert "Generated one and saved it to" in caplog.text
    assert app.state.secret_key not in caplog.text


def test_a_generated_key_survives_a_second_start(bare_host, caplog) -> None:
    first = create_app([], auth_required=None)
    stored = (bare_host / "secret_key").read_text(encoding="utf-8").strip()

    secret_key.reset_cache()
    caplog.clear()
    second = create_app([], auth_required=None)

    assert second.state.secret_key == first.state.secret_key == stored
    assert "Generated one" not in caplog.text


@pytest.mark.parametrize("contents", ["", "   \n"])
def test_an_empty_leftover_key_file_is_replaced(bare_host, contents) -> None:
    path = bare_host / "secret_key"
    path.write_text(contents, encoding="utf-8")

    app = create_app([], auth_required=None)

    assert app.state.secret_key
    assert path.read_text(encoding="utf-8").strip() == app.state.secret_key
    assert path.stat().st_mode & 0o777 == 0o600


def test_blank_environment_values_are_treated_as_unset(monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_AUTH_REQUIRED", "")
    monkeypatch.setenv("NEXUS_AUTH_COOKIE_SECURE", "")
    monkeypatch.setenv("NEXUSCORE_SECRET_KEY_PATH", "   ")

    parsed = Settings(_env_file=None)

    assert parsed.auth_required is False
    assert parsed.auth_cookie_secure is False
    assert parsed.secret_key_path == DEFAULT_SECRET_KEY_PATH


def test_a_blank_secret_path_uses_the_default(monkeypatch) -> None:
    monkeypatch.setattr(settings, "secret_key_path", "  ")
    assert secret_key._file_path() == Path(DEFAULT_SECRET_KEY_PATH)


def test_a_too_short_environment_secret_is_a_real_error(
    bare_host, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "secret_key", "short")
    secret_key.reset_cache()

    with pytest.raises(secret_key.SecretKeyError, match="too short"):
        create_app([], auth_required=None)


def test_the_environment_wins_over_the_stored_key(bare_host, monkeypatch) -> None:
    create_app([], auth_required=None)
    monkeypatch.setattr(
        settings, "secret_key", "an-environment-secret-that-is-long-enough"
    )
    secret_key.reset_cache()

    app = create_app([], auth_required=None)

    assert app.state.secret_key == "an-environment-secret-that-is-long-enough"
    assert app.state.secret_source == "environment"
    assert (bare_host / "secret_key").read_text(encoding="utf-8").strip() != (
        app.state.secret_key
    )


def test_the_generated_key_is_saved_in_the_database_with_turso(
    bare_host, monkeypatch
) -> None:
    remote = bare_host / "remote.db"

    monkeypatch.setattr(settings, "turso_database_url", "libsql://secret-test.turso.io")
    monkeypatch.setattr(settings, "turso_auth_token", "test-remote-token")
    monkeypatch.setattr(
        db,
        "connect_remote",
        lambda url, token: RemoteConnection(sqlite3.connect(remote), token),
    )
    db._INITIALIZED.clear()
    secret_key.reset_cache()

    first = create_app([], auth_required=None)
    assert first.state.secret_source == "database"
    assert not (bare_host / "secret_key").exists()

    secret_key.reset_cache()
    db._INITIALIZED.clear()
    second = create_app([], auth_required=None)

    assert second.state.secret_key == first.state.secret_key
    with closing(sqlite3.connect(remote)) as connection:
        row = connection.execute(
            "SELECT value FROM app_settings WHERE name = ?",
            (secret_key.SETTING_NAME,),
        ).fetchone()
    assert row is not None
    assert row[0] == first.state.secret_key

    # A different key file must not override the key already stored.
    (bare_host / "secret_key").write_text(
        "a-different-file-secret-value-1234\n", encoding="utf-8"
    )
    secret_key.reset_cache()
    third = create_app([], auth_required=None)
    assert third.state.secret_source == "database"
    assert third.state.secret_key == first.state.secret_key

    # A blank stored row holds no key, so it is replaced, never cached.
    with closing(sqlite3.connect(remote)) as connection:
        connection.execute(
            "UPDATE app_settings SET value = '' WHERE name = ?",
            (secret_key.SETTING_NAME,),
        )
        connection.commit()
    secret_key.reset_cache()
    fourth = create_app([], auth_required=None)
    assert fourth.state.secret_key == "a-different-file-secret-value-1234"
    with closing(sqlite3.connect(remote)) as connection:
        saved = connection.execute(
            "SELECT value FROM app_settings WHERE name = ?",
            (secret_key.SETTING_NAME,),
        ).fetchone()[0]
    assert saved == "a-different-file-secret-value-1234"


@pytest.mark.anyio
async def test_a_bare_hosted_start_makes_the_first_account_and_reports_health(
    bare_host,
) -> None:
    app = create_app([], auth_required=True)

    async with client_for(app) as client:
        session = await client.get("/api/auth/session")
        before = await client.get("/api/health")
        created = await client.post(
            "/api/auth/signup",
            json={"email": "owner@example.com", "password": "a-good-password"},
        )
        after = await client.get("/api/health")
        agent = await client.get("/api/conversations")

    assert session.json()["setup_required"] is False
    assert created.status_code == 201, created.text

    assert before.status_code == 200
    assert before.json()["status"] == "ok"
    assert before.json()["accounts"] == 0

    body = after.json()
    assert after.status_code == 200
    assert body["status"] == "ok"
    assert body["database"] == {"backend": "local", "connected": True}
    assert body["accounts"] == 1
    assert app.state.secret_key not in after.text
    assert "password" not in after.text

    # The cookie from signup is a real session, so the app is usable at once.
    assert agent.status_code == 200


def test_a_host_variable_turns_auth_on_without_an_env_flag(bare_host, monkeypatch) -> None:
    monkeypatch.setenv("RENDER", "true")

    app = create_app([], auth_required=None)

    assert app.state.auth_required is True
    assert "RENDER" in app.state.auth_reason


def test_a_partly_configured_database_does_not_stop_startup(
    bare_host, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "turso_database_url", "libsql://partial.turso.io")
    monkeypatch.setattr(settings, "turso_auth_token", "")

    app = create_app([], auth_required=None)

    assert app.state.secret_source == "file"
    assert (bare_host / "secret_key").is_file()


@pytest.mark.anyio
async def test_health_answers_200_when_the_database_is_down(
    bare_host, monkeypatch
) -> None:
    def unavailable(*_args):
        raise DatabaseUnavailable("Turso database is not reachable. test refusal")

    monkeypatch.setattr(settings, "turso_database_url", "libsql://down.turso.io")
    monkeypatch.setattr(settings, "turso_auth_token", "a-secret-token")
    monkeypatch.setattr(db, "connect_remote", unavailable)

    app = create_app([], auth_required=None)
    async with client_for(app) as client:
        response = await client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database"]["backend"] == "turso"
    assert body["database"]["connected"] is False
    assert body["accounts"] is None
    assert "not reachable" in body["database"]["detail"]
    assert "a-secret-token" not in response.text
    assert app.state.secret_key not in response.text
