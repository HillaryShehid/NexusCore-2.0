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
