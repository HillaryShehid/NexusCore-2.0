"""Service connections: status, live tests, local secret files and no leaks."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app import db
from app.db import DatabaseStatus, LOCAL_USER_ID
from app.main import create_app
from app.services import cloudflare_service, google_oauth, service_connections
from app.services.auth_store import UserStore


def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    database = tmp_path / "connections.db"
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(database)
    monkeypatch.setattr(settings, "database_path", str(database))
    UserStore(database)
    state = {
        "user": AuthUser(
            id=LOCAL_USER_ID, display_name="Hilal Shahid", is_admin=True, local=True
        )
    }
    app.dependency_overrides[get_current_user] = lambda: state["user"]
    return app, state


class _FakeResponse:
    def __init__(self, status_code: int, body: dict | None = None) -> None:
        self.status_code = status_code
        self._body = body or {}

    def json(self):
        return self._body


def test_connections_list_reports_status_and_never_leaks_secrets(
    tmp_path: Path, monkeypatch
) -> None:
    app, _ = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "google_client_id", "google-id-not-a-secret")
    monkeypatch.setattr(settings, "google_client_secret", "google-secret-value")
    monkeypatch.setattr(settings, "cloudflare_api_token", "cf-secret-value")
    monkeypatch.setattr(settings, "github_token", "github-secret-value")
    monkeypatch.setattr(settings, "turso_database_url", "libsql://nexus-test.turso.io")
    monkeypatch.setattr(settings, "turso_auth_token", "turso-secret-value")

    with TestClient(app) as client:
        response = client.get("/api/connections")
    assert response.status_code == 200, response.text
    body = response.json()
    by_id = {item["id"]: item for item in body["connections"]}
    assert set(by_id) == {"google", "github", "cloudflare", "turso"}
    for item in by_id.values():
        assert item["status"] == "ready"
        assert item["configured"] is True
    assert "HillaryShehid/NexusCore-2.0" in by_id["github"]["detail"]
    text = response.text
    for secret in (
        "google-secret-value",
        "cf-secret-value",
        "github-secret-value",
        "turso-secret-value",
    ):
        assert secret not in text


def test_connections_test_endpoints_use_the_real_services(tmp_path: Path, monkeypatch) -> None:
    app, _ = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "google_client_id", "google-id")
    monkeypatch.setattr(settings, "google_client_secret", "google-secret")
    monkeypatch.setattr(settings, "cloudflare_api_token", "cf-secret")
    monkeypatch.setattr(settings, "turso_database_url", "libsql://nexus-test.turso.io")
    monkeypatch.setattr(settings, "turso_auth_token", "turso-secret")

    def fake_get(url, **kwargs):
        if "google" in url:
            return _FakeResponse(200, {})
        return _FakeResponse(200, {"full_name": "HillaryShehid/NexusCore-2.0"})

    monkeypatch.setattr(service_connections.httpx, "get", fake_get)
    monkeypatch.setattr(
        cloudflare_service,
        "verify_token",
        lambda: {"status": "active", "account_id": "acct-123"},
    )
    monkeypatch.setattr(
        db,
        "database_health",
        lambda: DatabaseStatus(backend="turso", connected=True),
    )

    with TestClient(app) as client:
        for connection_id in ("google", "github", "cloudflare", "turso"):
            response = client.post(f"/api/connections/{connection_id}/test")
            assert response.status_code == 200, response.text
            result = response.json()
            assert result["ok"] is True, result
            assert "secret" not in result["message"]
        missing = client.post("/api/connections/discord/test")
        assert missing.status_code == 404


def test_google_credentials_read_from_local_client_json(tmp_path: Path, monkeypatch) -> None:
    client_file = tmp_path / "google-oauth.json"
    client_file.write_text(
        '{"installed": {"client_id": "file-client-id", "client_secret": "file-client-secret"}}',
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "google_client_id", "")
    monkeypatch.setattr(settings, "google_client_secret", "")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_FILE", str(client_file))

    assert google_oauth.google_credentials() == ("file-client-id", "file-client-secret")

    app, _ = _setup(tmp_path, monkeypatch)
    with TestClient(app) as client:
        started = client.get(
            "/api/auth/google/start",
            params={"return_to": "http://localhost:5173"},
            follow_redirects=False,
        )
    assert started.status_code == 302
    location = started.headers["location"]
    assert location.startswith("https://accounts.google.com/")
    assert "client_id=file-client-id" in location
    assert "file-client-secret" not in location


def test_turso_credentials_read_from_saved_file(tmp_path: Path, monkeypatch) -> None:
    turso_file = tmp_path / "turso-nexuscore.txt"
    turso_file.write_text(
        "Turso database: nexuscore\n"
        "URL: libsql://nexuscore-hillaryshehid.aws-us-east-2.turso.io\n"
        "TOKEN: test-token-value\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "turso_database_url", "")
    monkeypatch.setattr(settings, "turso_auth_token", "")
    monkeypatch.setenv("NEXUS_TURSO_CREDENTIALS_FILE", str(turso_file))

    assert db.turso_credentials() == (
        "libsql://nexuscore-hillaryshehid.aws-us-east-2.turso.io",
        "test-token-value",
    )
    assert db.database_backend() == "turso"


def test_cloudflare_credentials_read_from_env_settings(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "")
    monkeypatch.setattr(settings, "cloudflare_api_token", "from-dotenv-token")
    assert cloudflare_service.cloudflare_api_token() == "from-dotenv-token"
