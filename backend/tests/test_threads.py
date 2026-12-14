"""Threads: visibility, membership, unread counts and private data."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.threads import get_thread_store
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.thread_store import ThreadStore


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "threads.db"
    app.state.database_path = str(database)
    users = UserStore(database)
    threads = ThreadStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_thread_store] = lambda: threads
    return app, users, threads, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "a-good-password"},
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.anyio
async def test_shared_threads_are_readable_to_all_and_writable_by_members(
    tmp_path,
) -> None:
    app, _, _, _ = build_hosted(tmp_path)

    async with (
        client_for(app) as owner,
        client_for(app) as jane,
        client_for(app) as sam,
        client_for(app) as anon,
    ):
        await signup(owner, "owner@example.com")
        await signup(jane, "jane.doe@example.com")
        await signup(sam, "sam@example.com")

        created = await owner.post(
            "/api/threads",
            json={
                "name": "  Launch   room ",
                "kind": "shared",
                "member_emails": ["jane.doe@example.com"],
            },
        )
        assert created.status_code == 201, created.text
        thread = created.json()
        assert thread["name"] == "Launch room"
        assert thread["kind"] == "shared"
        assert [member["display_name"] for member in thread["members"]] == [
            "Hilal",
            "Jane Doe",
        ]
        jane_member = next(
            member for member in thread["members"] if member["email"] == "jane.doe@example.com"
        )
        assert jane_member["role"] == "member"
        assert jane_member["joined_at"]
        assert thread["members"][0]["role"] == "owner"
        assert "password_hash" not in created.text

        jane_list = await jane.get("/api/threads?kind=shared")
        sam_list = await sam.get("/api/threads?kind=shared")
        assert jane_list.status_code == 200
        assert jane_list.headers["cache-control"] == "no-store"
        assert jane_list.json()[0]["is_member"] is True
        assert sam_list.json()[0]["is_member"] is False

        # A non-member may read a shared thread, but never write to it.
        sam_read = await sam.get(f"/api/threads/{thread['id']}")
        assert sam_read.status_code == 200
        assert sam_read.json()["messages"] == []
        refused = await sam.post(
            f"/api/threads/{thread['id']}/messages", json={"body": "Not allowed"}
        )
        assert refused.status_code == 403

        sent = await owner.post(
            f"/api/threads/{thread['id']}/messages",
            json={"body": "The launch is on Friday."},
        )
        assert sent.status_code == 201, sent.text
        assert sent.json()["author_name"] == "Hilal"

        unread = await jane.get("/api/threads?kind=shared")
        assert unread.json()[0]["unread_count"] == 1
        detail = await jane.get(f"/api/threads/{thread['id']}")
        assert detail.json()["messages"][0]["body"] == "The launch is on Friday."
        assert detail.headers["cache-control"] == "no-store"

        read = await jane.post(f"/api/threads/{thread['id']}/read")
        assert read.status_code == 204
        cleared = await jane.get("/api/threads?kind=shared")
        assert cleared.json()[0]["unread_count"] == 0

        anonymous = await anon.get("/api/threads")
        assert anonymous.status_code == 401


@pytest.mark.anyio
async def test_direct_threads_are_private_to_their_members(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)

    async with (
        client_for(app) as owner,
        client_for(app) as jane,
        client_for(app) as sam,
    ):
        await signup(owner, "owner@example.com")
        await signup(jane, "jane.doe@example.com")
        await signup(sam, "sam@example.com")

        created = await owner.post(
            "/api/threads",
            json={
                "name": "Budget",
                "kind": "direct",
                "member_emails": ["jane.doe@example.com"],
            },
        )
        assert created.status_code == 201, created.text
        thread_id = created.json()["id"]

        assert (await jane.get("/api/threads?kind=direct")).json()[0]["id"] == thread_id
        assert (await sam.get("/api/threads?kind=direct")).json() == []
        assert (await sam.get(f"/api/threads/{thread_id}")).status_code == 403
        assert (
            await sam.post(
                f"/api/threads/{thread_id}/messages", json={"body": "Hello"}
            )
        ).status_code == 403

        jane_sent = await jane.post(
            f"/api/threads/{thread_id}/messages", json={"body": "It is approved."}
        )
        assert jane_sent.status_code == 201
        owner_list = await owner.get("/api/threads?kind=direct")
        assert owner_list.json()[0]["unread_count"] == 1

        third = await owner.post(
            f"/api/threads/{thread_id}/members", json={"email": "sam@example.com"}
        )
        assert third.status_code == 422
        assert "only two members" in third.text


@pytest.mark.anyio
async def test_invites_and_validation_are_clear(tmp_path) -> None:
    app, _, threads, _ = build_hosted(tmp_path)

    async with client_for(app) as owner, client_for(app) as jane, client_for(app) as sam:
        await signup(owner, "owner@example.com")
        await signup(jane, "jane.doe@example.com")
        await signup(sam, "sam@example.com")

        created = await owner.post(
            "/api/threads", json={"name": "Team room", "kind": "shared"}
        )
        assert created.status_code == 201
        thread_id = created.json()["id"]

        invited = await owner.post(
            f"/api/threads/{thread_id}/members", json={"email": "JANE.DOE@example.com"}
        )
        assert invited.status_code == 201
        assert invited.json()["display_name"] == "Jane Doe"

        duplicate = await owner.post(
            f"/api/threads/{thread_id}/members", json={"email": "jane.doe@example.com"}
        )
        assert duplicate.status_code == 422
        unknown = await owner.post(
            f"/api/threads/{thread_id}/members", json={"email": "nobody@example.com"}
        )
        assert unknown.status_code == 422
        assert "No account uses" in unknown.text

        outsider_invite = await sam.post(
            f"/api/threads/{thread_id}/members", json={"email": "sam@example.com"}
        )
        assert outsider_invite.status_code == 403

        direct_without_invite = await owner.post(
            "/api/threads", json={"name": "Solo", "kind": "direct"}
        )
        assert direct_without_invite.status_code == 422
        empty = await owner.post(
            f"/api/threads/{thread_id}/messages", json={"body": "   "}
        )
        assert empty.status_code == 422
        missing = await owner.get("/api/threads/not-a-thread")
        assert missing.status_code == 404

    # The same tables survive a new store instance.
    reopened = ThreadStore(threads.path)
    assert reopened.list_threads("local-owner")[0]["name"] == "Team room"


@pytest.mark.anyio
async def test_member_details_and_removal_are_scoped(tmp_path) -> None:
    app, _, _, _ = build_hosted(tmp_path)

    async with (
        client_for(app) as owner,
        client_for(app) as jane,
        client_for(app) as sam,
    ):
        await signup(owner, "owner@example.com")
        await signup(jane, "jane.doe@example.com")
        await signup(sam, "sam@example.com")

        created = await owner.post(
            "/api/threads",
            json={
                "name": "Partner room",
                "kind": "shared",
                "member_emails": ["jane.doe@example.com"],
            },
        )
        assert created.status_code == 201, created.text
        thread = created.json()
        thread_id = thread["id"]
        owner_member = next(
            member for member in thread["members"] if member["role"] == "owner"
        )
        jane_member = next(
            member for member in thread["members"] if member["email"] == "jane.doe@example.com"
        )
        assert owner_member["joined_at"]
        assert jane_member["joined_at"]

        # An outsider cannot remove anyone.
        refused = await sam.delete(
            f"/api/threads/{thread_id}/members/{jane_member['id']}"
        )
        assert refused.status_code == 403

        # A missing member is not a silent success.
        missing = await owner.delete(
            f"/api/threads/{thread_id}/members/not-a-member"
        )
        assert missing.status_code == 404

        # The creator stays, even if the creator asks.
        creator = await owner.delete(
            f"/api/threads/{thread_id}/members/{owner_member['id']}"
        )
        assert creator.status_code == 422
        assert "creator cannot be removed" in creator.text

        # A member removes the other member.
        removed = await owner.delete(
            f"/api/threads/{thread_id}/members/{jane_member['id']}"
        )
        assert removed.status_code == 204

        detail = await owner.get(f"/api/threads/{thread_id}")
        assert [member["id"] for member in detail.json()["members"]] == [
            owner_member["id"]
        ]

        # A removed account can read a shared thread, but cannot remove anyone.
        jane_view = await jane.get(f"/api/threads/{thread_id}")
        assert jane_view.status_code == 200
        assert jane_view.json()["is_member"] is False
        after = await jane.delete(
            f"/api/threads/{thread_id}/members/{owner_member['id']}"
        )
        assert after.status_code == 403

        # A member may leave when they are not the creator.
        again = await owner.post(
            f"/api/threads/{thread_id}/members",
            json={"email": "jane.doe@example.com"},
        )
        assert again.status_code == 201
        left = await jane.delete(
            f"/api/threads/{thread_id}/members/{jane_member['id']}"
        )
        assert left.status_code == 204
