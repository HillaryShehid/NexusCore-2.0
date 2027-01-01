"""Test-only environment.

Tests pin a fixed local encryption secret before any application module is
imported, so no test writes a generated key into the repository. It is never
used by a real deployment.
"""

import os

import pytest

os.environ.setdefault(
    "NEXUS_SECRET_KEY",
    "nexus-test-only-secret-do-not-use-in-production-2026",
)
# Tests must never touch a developer's real Turso database.
os.environ["TURSO_DATABASE_URL"] = ""
os.environ["TURSO_AUTH_TOKEN"] = ""
# Tests must never read the developer's real AgentMail key file or call the
# live mailbox. AgentMail tests opt in by setting AGENTMAIL_API_KEY themselves.
os.environ["AGENTMAIL_API_KEY"] = ""
os.environ["NEXUS_AGENTMAIL_KEY_FILE"] = "/nonexistent/agentmail-test-key.txt"
os.environ["NEXUS_EMAIL_SCHEDULER"] = "0"
os.environ["NEXUS_SALE_WATCH_SCHEDULER"] = "0"
# Tests start background workers explicitly; the app lifespan must not claim
# jobs in the shared test process.
os.environ["NEXUS_LONG_JOB_WORKER"] = "0"
# Tests must never read the developer's real Cloudflare token or call the
# live Workers API. Cloudflare tests opt in with monkeypatch.
os.environ["CLOUDFLARE_API_TOKEN"] = ""
os.environ["NEXUS_CLOUDFLARE_TOKEN_FILE"] = "/nonexistent/cloudflare-test-token.txt"
# Tests must never read the developer's Google, GitHub or Turso secret files.
os.environ["GOOGLE_CLIENT_ID"] = ""
os.environ["GOOGLE_CLIENT_SECRET"] = ""
os.environ["GOOGLE_OAUTH_CLIENT_FILE"] = "/nonexistent/google-oauth-test.json"
os.environ["GITHUB_TOKEN"] = ""
os.environ["NEXUS_GITHUB_TOKEN_FILE"] = "/nonexistent/github-test-token.txt"
os.environ["NEXUS_TURSO_CREDENTIALS_FILE"] = "/nonexistent/turso-test.txt"
os.environ.setdefault(
    "NEXUS_ALLOWED_ORIGINS",
    "http://localhost:3000,http://127.0.0.1:3000,"
    "http://localhost:5173,http://127.0.0.1:5173",
)


@pytest.fixture(autouse=True)
def offline_free_catalog(monkeypatch):
    """Keep on-demand live model refreshes from touching the network in tests."""
    import types

    import httpx as real_httpx

    from app.services import free_catalog

    def offline_get(*args, **kwargs):
        raise real_httpx.ConnectError("offline in tests")

    stub = types.SimpleNamespace(
        get=offline_get,
        HTTPError=real_httpx.HTTPError,
        ConnectError=real_httpx.ConnectError,
        TimeoutException=real_httpx.TimeoutException,
    )
    monkeypatch.setattr(free_catalog, "httpx", stub)
    yield


@pytest.fixture(autouse=True)
def offline_contact_lookup(monkeypatch):
    """Keep Researcher contact lookups offline unless a test injects fakes."""
    from app.services import contact_finder

    def offline(*args, **kwargs):
        raise contact_finder.ContactLookupError("offline in tests")

    def offline_search(*args, **kwargs):
        raise contact_finder.ContactLookupError("offline in tests")

    monkeypatch.setattr(contact_finder, "fetch_html", offline)
    monkeypatch.setattr(contact_finder, "_default_search", offline_search)
    yield
