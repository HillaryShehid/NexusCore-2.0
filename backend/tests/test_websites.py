"""Website routes: private lists, honest checks and a reset after a URL change."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.websites import get_website_store
from app.main import create_app
from app.services import site_checks
from app.services import website_store as website_module
from app.services.auth_store import UserStore
from app.services.site_checks import SiteReport
from app.services.website_store import WebsiteStore


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    database = tmp_path / "websites.db"
    app.state.database_path = str(database)
    users = UserStore(database)
    websites = WebsiteStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_website_store] = lambda: websites
    return app, users, websites, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 201, response.text
    return response.json()["user"]


@pytest.mark.anyio
async def test_website_crud_and_check_are_private(tmp_path, monkeypatch) -> None:
    app, _, _, _ = build_hosted(tmp_path)
    monkeypatch.setattr(
        website_module,
        "check_site",
        lambda url, fetch=None: SiteReport(
            url=url, reachable=True, status_code=200, https=True
        ),
    )

    async with (
        client_for(app) as owner,
        client_for(app) as jane,
        client_for(app) as anon,
    ):
        owner_user = await signup(owner, "owner@example.com")
        jane_user = await signup(jane, "jane@example.com")

        created = await owner.post(
            "/api/websites", json={"name": "Nexus", "url": "https://example.com"}
        )
        assert created.status_code == 201, created.text
        site = created.json()
        assert site["status"] == "not_checked"
        assert site["last_checked_at"] is None
        assert "user_id" not in site

        owner_list = await owner.get("/api/websites")
        assert owner_list.status_code == 200
        assert owner_list.headers["cache-control"] == "no-store"
        assert [row["id"] for row in owner_list.json()] == [site["id"]]
        assert (await jane.get("/api/websites")).json() == []
        assert (await anon.get("/api/websites")).status_code == 401

        checked = await owner.post(f"/api/websites/{site['id']}/check")
        assert checked.status_code == 200, checked.text
        assert checked.json()["status"] == "up"
        assert checked.json()["status_code"] == 200
        assert checked.json()["last_checked_at"] is not None

        # A new URL has not been checked, so it must not keep the old "up".
        edited = await owner.patch(
            f"/api/websites/{site['id']}",
            json={"url": "https://example.org"},
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["status"] == "not_checked"
        assert edited.json()["last_checked_at"] is None
        assert edited.json()["status_code"] is None

        monkeypatch.setattr(
            website_module,
            "check_site",
            lambda url, fetch=None: SiteReport(
                url=url, reachable=False, status_code=503, error="HTTP 503"
            ),
        )
        down = await owner.post(f"/api/websites/{site['id']}/check")
        assert down.json()["status"] == "down"
        assert down.json()["status_code"] == 503

        # The other account cannot edit, check or delete the row by ID.
        assert (
            await jane.patch(
                f"/api/websites/{site['id']}", json={"name": "Stolen"}
            )
        ).status_code == 404
        assert (
            await jane.post(f"/api/websites/{site['id']}/check")
        ).status_code == 404
        assert (await jane.delete(f"/api/websites/{site['id']}")).status_code == 404

        deleted = await owner.delete(f"/api/websites/{site['id']}")
        assert deleted.status_code == 204
        assert (await owner.get("/api/websites")).json() == []
        assert owner_user["id"] != jane_user["id"]


@pytest.mark.anyio
async def test_website_validation_never_claims_up(tmp_path) -> None:
    app, _, websites, _ = build_hosted(tmp_path)

    async with client_for(app) as client:
        await signup(client, "owner@example.com")

        local = await client.post(
            "/api/websites", json={"name": "Local", "url": "http://localhost:8000"}
        )
        assert local.status_code == 422
        private = await client.post(
            "/api/websites", json={"name": "Private", "url": "http://192.168.1.4"}
        )
        assert private.status_code == 422
        missing_scheme = await client.post(
            "/api/websites", json={"name": "Bare", "url": "example.com"}
        )
        assert missing_scheme.status_code == 422

        created = await client.post(
            "/api/websites", json={"name": "Real", "url": "https://example.com"}
        )
        site = created.json()
        assert site["status"] == "not_checked"

        # A new store re-reads the same honest state.
        reopened = WebsiteStore(websites.path)
        assert reopened.get(site["id"], "local-owner")["status"] == "not_checked"


def test_a_hostname_that_resolves_private_is_marked_down_without_a_request(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(
        site_checks.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))
        ],
    )
    calls = []
    monkeypatch.setattr(
        site_checks.httpx, "get", lambda *args, **kwargs: calls.append(args)
    )

    store = WebsiteStore(tmp_path / "private.db")
    site = store.create(name="Internal", url="https://internal.example")
    checked = store.check(site["id"])

    assert checked["status"] == "down"
    assert checked["last_checked_at"] is not None
    assert "local or private" in (checked["last_error"] or "")
    assert calls == []
