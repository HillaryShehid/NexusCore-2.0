from __future__ import annotations

import base64
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from httpx import ASGITransport, AsyncClient

from app.api import auth as auth_api
from app.api.auth import get_user_store
from app.core.config import settings
from app.main import create_app
from app.services import google_oauth
from app.services.auth_store import UserStore

CLIENT_ID = "test-client.apps.googleusercontent.com"
CLIENT_SECRET = "test-google-secret"
BACKEND = "https://backend.example.com"
SITE = "https://site.example.com"


def build_app(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", CLIENT_ID)
    monkeypatch.setattr(settings, "google_client_secret", CLIENT_SECRET)
    monkeypatch.setattr(settings, "public_backend_url", BACKEND)
    monkeypatch.setattr(settings, "public_web_url", SITE)
    app = create_app([SITE], auth_required=True)
    app.state.setup_token = ""
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "accounts.db"
    app.state.database_path = str(database)
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    return app, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _test_key():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "google-test")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    x5c = base64.b64encode(
        cert.public_bytes(serialization.Encoding.DER)
    ).decode("ascii")
    return key, {"kid-1": {"kty": "RSA", "kid": "kid-1", "x5c": [x5c]}}


def _make_token(key, kid: str, claims: dict) -> str:
    header = {"alg": "RS256", "kid": kid, "typ": "JWT"}
    head_b64 = _b64(json.dumps(header).encode("utf-8"))
    body_b64 = _b64(json.dumps(claims).encode("utf-8"))
    signature = key.sign(
        f"{head_b64}.{body_b64}".encode("ascii"),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    return f"{head_b64}.{body_b64}.{_b64(signature)}"


def _claims(**overrides) -> dict:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "google-subject-1",
        "email": "mohammedhilal.shahid@gmail.com",
        "email_verified": True,
        "name": "Mohammed Hilal Shahid",
        "picture": "https://example.com/picture.png",
        "iat": now - 5,
        "exp": now + 300,
        "nonce": "test-nonce",
    }
    claims.update(overrides)
    return claims


def test_state_round_trip_and_tamper_check() -> None:
    state = google_oauth.build_state("server-secret", SITE, "nonce-1")
    payload = google_oauth.read_state("server-secret", state)
    assert payload["return_to"] == SITE
    assert payload["nonce"] == "nonce-1"
    with pytest.raises(ValueError):
        google_oauth.read_state("other-secret", state)
    body, _, signature = state.partition(".")
    with pytest.raises(ValueError):
        google_oauth.read_state("server-secret", f"{body}.{signature[:-2]}xx")
    expired = google_oauth.build_state("server-secret", SITE, "nonce-1", ttl=1, now=1)
    with pytest.raises(ValueError):
        google_oauth.read_state("server-secret", expired)


def test_verify_id_token_accepts_a_valid_token() -> None:
    key, keys = _test_key()
    token = _make_token(key, "kid-1", _claims())
    claims = google_oauth.verify_id_token(
        token, CLIENT_ID, nonce="test-nonce", keys=keys
    )
    assert claims["email"] == "mohammedhilal.shahid@gmail.com"


@pytest.mark.parametrize(
    "override",
    [
        {"aud": "another-client"},
        {"email_verified": False},
        {"iss": "https://evil.example.com"},
        {"exp": int(time.time()) - 60},
        {"nonce": "other-nonce"},
    ],
)
def test_verify_id_token_rejects_bad_claims(override: dict) -> None:
    key, keys = _test_key()
    token = _make_token(key, "kid-1", _claims(**override))
    with pytest.raises(ValueError):
        google_oauth.verify_id_token(token, CLIENT_ID, nonce="test-nonce", keys=keys)


def test_verify_id_token_rejects_a_bad_signature() -> None:
    key, keys = _test_key()
    other_key, _ = _test_key()
    token = _make_token(other_key, "kid-1", _claims())
    with pytest.raises(ValueError):
        google_oauth.verify_id_token(token, CLIENT_ID, nonce="test-nonce", keys=keys)


@pytest.mark.anyio
async def test_google_start_redirects_to_google_with_the_right_parameters(
    tmp_path, monkeypatch
) -> None:
    app, _ = build_app(tmp_path, monkeypatch)
    async with client_for(app) as client:
        response = await client.get(
            "/api/auth/google/start", params={"return_to": SITE}
        )
    assert response.status_code == 302
    location = urlparse(response.headers["location"])
    query = parse_qs(location.query)
    assert location.scheme == "https"
    assert location.netloc == "accounts.google.com"
    assert location.path == "/o/oauth2/v2/auth"
    assert query["client_id"] == [CLIENT_ID]
    assert query["redirect_uri"] == [f"{BACKEND}/api/auth/google/callback"]
    assert query["response_type"] == ["code"]
    assert query["scope"] == ["openid email profile"]
    assert query["prompt"] == ["select_account"]
    assert query["state"][0] and query["nonce"][0]


@pytest.mark.anyio
async def test_google_start_ignores_a_foreign_return_target(
    tmp_path, monkeypatch
) -> None:
    app, _ = build_app(tmp_path, monkeypatch)
    async with client_for(app) as client:
        response = await client.get(
            "/api/auth/google/start",
            params={"return_to": "https://evil.example.com/steal"},
        )
    query = parse_qs(urlparse(response.headers["location"]).query)
    payload = google_oauth.read_state(
        app.state.secret_key, query["state"][0]
    )
    assert payload["return_to"] == SITE


@pytest.mark.anyio
async def test_google_start_is_503_without_client_secrets(
    tmp_path, monkeypatch
) -> None:
    app, _ = build_app(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "google_client_id", "")
    async with client_for(app) as client:
        response = await client.get("/api/auth/google/start")
    assert response.status_code == 503


@pytest.mark.anyio
async def test_google_callback_creates_the_account_sets_cookie_and_returns_to_site(
    tmp_path, monkeypatch
) -> None:
    app, database = build_app(tmp_path, monkeypatch)
    seen: dict = {}

    def fake_exchange(client_id, client_secret, code, redirect_uri):
        seen["exchange"] = (client_id, client_secret, code, redirect_uri)
        return "google-id-token"

    def fake_verify(token, client_id, nonce=None):
        seen["verify"] = (token, client_id, nonce)
        return _claims(nonce=nonce)

    monkeypatch.setattr(auth_api, "exchange_code", fake_exchange)
    monkeypatch.setattr(auth_api, "verify_id_token", fake_verify)

    async with client_for(app) as client:
        start = await client.get(
            "/api/auth/google/start", params={"return_to": SITE}
        )
        query = parse_qs(urlparse(start.headers["location"]).query)
        callback = await client.get(
            "/api/auth/google/callback",
            params={"code": "auth-code", "state": query["state"][0]},
        )
        location = callback.headers["location"]
        token = location.split("#nexus_oauth_token=", 1)[1]
        me = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        )

    assert callback.status_code == 302
    assert location == f"{SITE}/#nexus_oauth_token={token}"
    assert "nexus_session=" in callback.headers.get("set-cookie", "")
    assert seen["exchange"] == (
        CLIENT_ID,
        CLIENT_SECRET,
        "auth-code",
        f"{BACKEND}/api/auth/google/callback",
    )
    assert seen["verify"] == ("google-id-token", CLIENT_ID, query["nonce"][0])
    assert me.status_code == 200
    profile = me.json()
    assert profile["email"] == "mohammedhilal.shahid@gmail.com"
    assert profile["display_name"] == "Mohammed Hilal Shahid"
    assert profile["picture"] == "https://example.com/picture.png"

    store = UserStore(database)
    assert store.count_registered() == 1


@pytest.mark.anyio
async def test_google_callback_signs_into_an_existing_email_account(
    tmp_path, monkeypatch
) -> None:
    app, database = build_app(tmp_path, monkeypatch)
    store = UserStore(database)
    existing = store.sign_up("mohammedhilal.shahid@gmail.com", "a-good-password")

    monkeypatch.setattr(auth_api, "exchange_code", lambda *a, **k: "token")
    monkeypatch.setattr(
        auth_api,
        "verify_id_token",
        lambda token, client_id, nonce=None: _claims(
            nonce=nonce, name="Different Name"
        ),
    )
    async with client_for(app) as client:
        start = await client.get(
            "/api/auth/google/start", params={"return_to": SITE}
        )
        query = parse_qs(urlparse(start.headers["location"]).query)
        callback = await client.get(
            "/api/auth/google/callback",
            params={"code": "auth-code", "state": query["state"][0]},
        )
        token = callback.headers["location"].split("#nexus_oauth_token=", 1)[1]
        me = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
    assert me.status_code == 200
    assert me.json()["id"] == existing.id
    assert me.json()["display_name"] == existing.display_name
    assert UserStore(database).count_registered() == 1


@pytest.mark.anyio
async def test_google_callback_rejects_a_bad_state(tmp_path, monkeypatch) -> None:
    app, _ = build_app(tmp_path, monkeypatch)
    async with client_for(app) as client:
        response = await client.get(
            "/api/auth/google/callback",
            params={"code": "auth-code", "state": "tampered.state"},
        )
    assert response.status_code == 400


@pytest.mark.anyio
async def test_google_callback_redirects_errors_back_to_the_login_page(
    tmp_path, monkeypatch
) -> None:
    app, _ = build_app(tmp_path, monkeypatch)
    async with client_for(app) as client:
        start = await client.get(
            "/api/auth/google/start", params={"return_to": SITE}
        )
        query = parse_qs(urlparse(start.headers["location"]).query)
        response = await client.get(
            "/api/auth/google/callback",
            params={"state": query["state"][0], "error": "access_denied"},
        )
    assert response.status_code == 302
    assert response.headers["location"] == f"{SITE}/login?error=google"
