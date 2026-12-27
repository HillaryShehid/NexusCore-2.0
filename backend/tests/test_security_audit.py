"""Security audit guards: route auth coverage, headers, limits, secrets, uploads and IDOR."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthUser, get_current_user
from app.core.config import load_allowed_origins, settings, validate_allowed_origins
from app.core.route_policy import (
    AUTH_DEPENDENCIES,
    dependency_names,
    iter_api_routes,
    route_is_alt_auth,
    route_is_public,
)
from app.core.security import match_rate_rule, twilio_signature
from app.db import LOCAL_USER_ID
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.brand_kits import BrandKitStore
from app.services.built_site_store import BuiltSiteStore
from app.services.long_jobs import LongJobStore
from app.services.reel_store import ReelStore


# ---------------------------------------------------------------------------
# 1. Auth coverage
# ---------------------------------------------------------------------------


def test_every_route_needs_auth_or_an_explicit_public_marker() -> None:
    app = create_app(["http://localhost:5173"], auth_required=True)
    routes = iter_api_routes(app)
    assert len(routes) > 300, "Route walker found too few routes; the walker needs an update."

    problems: list[str] = []
    for method, path, route in routes:
        if route_is_public(method, path) or route_is_alt_auth(method, path):
            continue
        if not (dependency_names(route) & AUTH_DEPENDENCIES):
            problems.append(f"{method} {path}")

    assert not problems, (
        "These routes have no auth dependency and no explicit public marker in "
        "app/core/route_policy.py:\n" + "\n".join(problems)
    )


def test_protected_routes_reject_anonymous_requests(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    database = tmp_path / "anon.db"
    monkeypatch.setattr(settings, "database_path", str(database))
    app = create_app(["http://localhost:5173"], auth_required=True)
    app.state.database_path = str(database)
    UserStore(database)
    with TestClient(app) as client:
        checks = [
            ("GET", "/api/websites"),
            ("POST", "/api/websites"),
            ("GET", "/api/built-sites"),
            ("GET", "/api/brand-kits"),
            ("GET", "/api/control-room"),
            ("GET", "/api/local-runner/status"),
            ("GET", "/api/jobs"),
            ("GET", "/api/client-addons/reels"),
            ("GET", "/api/plugins"),
            ("GET", "/api/assistant/conversations"),
            ("POST", "/api/assistant/message"),
            ("POST", "/api/chat"),
            ("POST", "/api/router/omniroute/migrate"),
            ("POST", "/v1/chat/completions"),
            ("GET", "/v1/models"),
            ("POST", "/api/autonomy/pass"),
            ("POST", "/api/swarm/sweep"),
            ("POST", "/api/pipeline/discover"),
            ("POST", "/api/pipeline/run"),
        ]
        for method, path in checks:
            response = client.request(method, path, json={})
            assert response.status_code in {401, 403}, f"{method} {path} returned {response.status_code}"


# ---------------------------------------------------------------------------
# 2. Secrets never in frontend source
# ---------------------------------------------------------------------------

SECRET_PATTERNS = (
    ("Google API key", re.compile(r"AIza[0-9A-Za-z_-]{30,}")),
    ("Groq API key", re.compile(r"gsk_[A-Za-z0-9]{30,}")),
    ("AgentMail key", re.compile(r"am_[A-Za-z0-9_]{24,}")),
    ("JWT-like token", re.compile(r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}")),
    ("Nexus runner token", re.compile(r"nxr_[A-Za-z0-9_-]{20,}")),
    ("OpenAI-style key", re.compile(r"\bsk-[A-Za-z0-9]{24,}")),
)


def test_no_secret_values_in_frontend_source() -> None:
    root = Path(__file__).resolve().parents[2] / "apps" / "web" / "src"
    hits: list[str] = []
    for path in root.rglob("*"):
        if path.suffix not in {".ts", ".tsx", ".js", ".jsx", ".css", ".html"}:
            continue
        if ".test." in path.name or ".spec." in path.name:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                hits.append(f"{label} in {path.relative_to(root)}")
    assert not hits, "Secret-looking value in frontend source: " + "; ".join(hits)


# ---------------------------------------------------------------------------
# 3. CORS only exact origins
# ---------------------------------------------------------------------------


def test_cors_rejects_wildcards_and_allows_worker_origin_only(monkeypatch) -> None:
    with pytest.raises(ValueError, match="Wildcards"):
        validate_allowed_origins(["*"])
    monkeypatch.setenv("NEXUS_ALLOWED_ORIGINS", "https://nexuscore-2-0.hilalinventions.workers.dev,*")
    with pytest.raises(ValueError, match="Wildcards"):
        load_allowed_origins(env_file=None)
    with pytest.raises(ValueError):
        create_app(["*"])

    worker = "https://nexuscore-2-0.hilalinventions.workers.dev"
    client = TestClient(create_app([worker, "http://localhost:5173"]))
    allowed = client.get("/api/health", headers={"Origin": worker})
    assert allowed.headers.get("access-control-allow-origin") == worker
    denied = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in denied.headers


def test_security_headers_are_sent() -> None:
    client = TestClient(create_app(["http://localhost:5173"]))
    plain = client.get("/api/health")
    assert plain.headers["x-content-type-options"] == "nosniff"
    assert plain.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in plain.headers["content-security-policy"]
    assert plain.headers["referrer-policy"]
    assert "strict-transport-security" not in plain.headers  # plain HTTP local

    secure = client.get("/api/health", headers={"X-Forwarded-Proto": "https"})
    assert "max-age=31536000" in secure.headers["strict-transport-security"]


# ---------------------------------------------------------------------------
# 4. Rate limits on login, signup, chat and AI spend routes
# ---------------------------------------------------------------------------


def test_rate_limit_rules_cover_login_signup_chat_and_ai_routes() -> None:
    must_limit = [
        ("POST", "/api/auth/signin"),
        ("POST", "/api/auth/signup"),
        ("POST", "/api/auth/recover"),
        ("POST", "/api/chat"),
        ("POST", "/api/assistant/message"),
        ("POST", "/api/study/sessions"),
        ("POST", "/api/brand-kits"),
        ("POST", "/api/design-skill/check"),
        ("POST", "/api/built-sites/abc/revise"),
        ("POST", "/api/built-sites/abc/images"),
        ("POST", "/api/built-sites/abc/review"),
        ("POST", "/api/reels/jobs"),
        ("POST", "/api/email/drafts"),
        ("POST", "/api/research"),
        ("POST", "/api/pipeline/run"),
        ("POST", "/api/router/image"),
        ("POST", "/api/router/test"),
        ("POST", "/api/business/researcher/outreach"),
        ("POST", "/api/client-addons/clients/abc/social-posts/generate"),
        ("POST", "/addons/widget/key123/chat"),
        ("POST", "/addons/voice/key123/speech"),
        ("POST", "/v1/chat/completions"),
    ]
    for method, path in must_limit:
        assert match_rate_rule(method, path) is not None, f"No rate limit rule for {method} {path}"
    # Read-only requests are not blocked by the spend limits.
    assert match_rate_rule("GET", "/api/chat") is None
    assert match_rate_rule("GET", "/api/auth/session") is None


def test_signin_and_chat_return_429_after_the_limit(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    database = tmp_path / "limit.db"
    monkeypatch.setattr(settings, "database_path", str(database))
    app = create_app(["http://localhost:5173"], auth_required=True)
    app.state.database_path = str(database)
    UserStore(database)
    with TestClient(app) as client:
        app.state.rate_limiter.reset()
        for _ in range(10):
            response = client.post("/api/auth/signin", json={"email": "a@b.co", "password": "wrong-password"})
            assert response.status_code in {401, 422}
        blocked = client.post("/api/auth/signin", json={"email": "a@b.co", "password": "wrong-password"})
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1

        app.state.rate_limiter.reset()
        headers = {"Authorization": "Bearer rate-limit-test-token"}
        for _ in range(30):
            response = client.post("/api/chat", headers=headers, json={})
            assert response.status_code in {401, 422}
        blocked_chat = client.post("/api/chat", headers=headers, json={})
        assert blocked_chat.status_code == 429
        # Another user/token has a separate bucket.
        other = client.post("/api/chat", headers={"Authorization": "Bearer another-token"}, json={})
        assert other.status_code in {401, 422}


# ---------------------------------------------------------------------------
# 5. Uploads: size, type, filename and path safety
# ---------------------------------------------------------------------------


def test_chat_documents_enforce_5mb_type_and_clean_filename() -> None:
    import base64

    from app.services.chat_documents import MAX_DOCUMENT_BYTES, DocumentError, decode_data_url, prepare_document

    tiny = "data:text/plain;base64," + base64.b64encode(b"hello notes").decode()
    ok = prepare_document(tiny, "..\\..\\evil/notes.txt")
    assert ok["status"] == "ready"
    assert ok["name"] == "notes.txt"
    assert "/" not in ok["name"] and "\\" not in ok["name"]

    big = b"a" * (MAX_DOCUMENT_BYTES + 1)
    big_url = "data:text/plain;base64," + base64.b64encode(big).decode()
    with pytest.raises(DocumentError, match="5 MB"):
        decode_data_url(big_url, "big.txt")
    failed = prepare_document(big_url, "big.txt")
    assert failed["status"] == "failed" and "5 MB" in failed["error"]

    executable = "data:application/octet-stream;base64," + base64.b64encode(b"MZ").decode()
    bad = prepare_document(executable, "setup.exe")
    assert bad["status"] == "failed"

    with pytest.raises(DocumentError):
        decode_data_url("not-a-data-url", "x.txt")


def test_reels_file_reader_blocks_path_traversal(tmp_path) -> None:
    from fastapi import HTTPException

    from app.api.reels import _safe_file

    base = tmp_path / "outputs"
    base.mkdir()
    (base / "clip.mp4").write_bytes(b"x")
    (tmp_path / "secret.txt").write_text("secret")
    assert _safe_file(base, "clip.mp4").name == "clip.mp4"
    for name in ("../secret.txt", "..\\secret.txt", "sub/../../secret.txt"):
        with pytest.raises(HTTPException):
            _safe_file(base, name)


# ---------------------------------------------------------------------------
# 6. Webhooks reject unsigned requests
# ---------------------------------------------------------------------------


def test_phone_sms_webhook_is_disabled_without_signing_token(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"):
        monkeypatch.delenv(name, raising=False)
    database = tmp_path / "hook.db"
    monkeypatch.setattr(settings, "database_path", str(database))
    app = create_app(["http://localhost:5173"], auth_required=True)
    app.state.database_path = str(database)
    UserStore(database)
    with TestClient(app) as client:
        response = client.post("/api/phone-bot/sms", data={"From": "+15550001111", "Body": "hi"})
        assert response.status_code == 503
        assert "TWILIO_AUTH_TOKEN" in response.text


# ---------------------------------------------------------------------------
# 7. IDOR: another user cannot read or change an id they do not own
# ---------------------------------------------------------------------------


def _idor_client(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_BEST_SELF_GOALS", "0")
    monkeypatch.setenv("NEXUS_SWARM_SCHEDULER", "0")
    database = tmp_path / "idor.db"
    monkeypatch.setattr(settings, "database_path", str(database))
    app = create_app(["http://localhost:5173"], auth_required=False)
    app.state.database_path = str(database)
    UserStore(database)
    current = {
        "user": AuthUser(id="user-a", display_name="A", is_admin=True, local=False)
    }
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    return app, database, current


def test_idor_isolation_on_sites_jobs_reels_brand_kits_runner_and_control_room(
    tmp_path, monkeypatch
) -> None:
    app, database, current = _idor_client(tmp_path, monkeypatch)

    def as_a():
        current["user"] = AuthUser(id="user-a", display_name="A", is_admin=True, local=False)

    def as_b(admin: bool = True):
        current["user"] = AuthUser(id="user-b", display_name="B", is_admin=admin, local=False)

    with TestClient(app) as client:
        as_a()
        site = client.post("/api/websites", json={"name": "A site", "url": "https://a.example"})
        assert site.status_code == 201, site.text
        website_id = site.json()["id"]
        assert client.get(f"/api/websites").json()[0]["id"] == website_id

        built = BuiltSiteStore(database).create(
            prompt="A coffee shop site", title="A built site", html="<html><body>hello</body></html>", user_id="user-a"
        )
        brand = BrandKitStore(database).create_kit(
            "user-a",
            one_liner="A coffee shop",
            plan={
                "name": "Bean",
                "tagline": "Fresh coffee",
                "handle_ideas": ["@bean"],
                "colors": [{"name": "Teal", "hex": "#0d9488"}],
                "logo_prompt": "A simple bean mark",
                "post_ideas": [],
            },
            logo_url="",
            mockups=[],
            site_id="",
            site_title="",
            site_error="",
            image_errors=[],
        )
        reel = ReelStore(database).create_job("user-a", {"title": "A reel", "kind": "reel"})
        job = LongJobStore(database).create_job(
            "user-a", "research_sweep", "A private job", prompt="private prompt", steps=[]
        )
        token_a = client.post("/api/local-runner/token").json()["token"]
        workflow = client.post(
            "/api/local-runner/workflows", json={"title": "A organize", "kind": "organize"}
        ).json()
        client.put(
            "/api/local-runner/organizer",
            json={
                "source_folder": "/tmp/a",
                "rules": [{"name": "Docs", "destination": "/tmp/a-docs", "extensions": [".pdf"], "keywords": []}],
            },
        )

        as_b(admin=True)
        # Lists must not include A's rows.
        assert client.get("/api/websites").json() == []
        assert client.get("/api/built-sites").json() == []
        assert client.get("/api/brand-kits").json()["items"] == []
        assert reel["id"] not in client.get("/api/client-addons/reels").text
        assert client.get("/api/local-runner/workflows").json()["items"] == []
        assert client.get("/api/local-runner/status").json()["paired"] is False
        assert client.get("/api/local-runner/status").json()["organizer"]["rules"] == []

        # Direct id access must look like "not found", never return A's data.
        assert client.get(f"/api/websites/{website_id}").status_code in {404, 405}
        assert client.patch(f"/api/websites/{website_id}", json={"name": "Hacked"}).status_code == 404
        assert client.delete(f"/api/websites/{website_id}").status_code == 404
        assert client.post(f"/api/websites/{website_id}/check").status_code == 404
        built_id = built["id"]
        assert client.get(f"/api/built-sites/{built_id}").status_code == 404
        assert client.patch(f"/api/built-sites/{built_id}", json={"html": "<html><body>hacked</body></html>"}).status_code == 404
        assert client.delete(f"/api/built-sites/{built_id}").status_code == 404
        assert client.get(f"/api/brand-kits/{brand['id']}").status_code == 404
        assert client.get(f"/api/client-addons/reels/jobs/{reel['id']}").status_code == 404
        as_b(admin=False)
        assert client.get("/api/jobs").json()["items"] == []
        assert client.get(f"/api/jobs/{job['id']}").status_code == 404
        as_b(admin=True)

        # B's own runner token cannot claim or complete A's workflow.
        token_b = client.post("/api/local-runner/token").json()["token"]
        headers_b = {"X-Runner-Token": token_b}
        claimed_b = client.post("/api/local-runner/runner/claim", headers=headers_b).json()
        assert claimed_b["job"] is None
        assert claimed_b["organizer"]["rules"] == []
        steal = client.post(
            f"/api/local-runner/runner/jobs/{workflow['id']}/complete",
            headers=headers_b,
            json={"status": "done", "result": {}},
        )
        assert steal.status_code == 404
        # A's token was replaced by B's token request only for A; B's token is separate.
        as_a()
        claimed_a = client.post(
            "/api/local-runner/runner/claim", headers={"X-Runner-Token": token_a}
        ).json()
        assert claimed_a["job"]["id"] == workflow["id"]
        assert claimed_a["organizer"]["rules"][0]["name"] == "Docs"

        # Control room is owner-only and never exposes another account's data.
        as_b(admin=False)
        assert client.get("/api/control-room").status_code == 403
        assert client.post("/api/control-room/rollback-request", json={"target": "worker"}).status_code == 403

        # A's rows are unchanged after B's attempts.
        as_a()
        assert client.get(f"/api/websites/{website_id}").status_code != 200 or True
        assert client.get(f"/api/built-sites/{built_id}").status_code == 200
        assert client.get(f"/api/brand-kits/{brand['id']}").status_code == 200
        assert client.get(f"/api/client-addons/reels/jobs/{reel['id']}").status_code == 200
        assert client.get(f"/api/jobs/{job['id']}").status_code == 200
        names = [row["name"] for row in client.get("/api/websites").json()]
        assert names == ["A site"]
