"""Research notes: model answer, real source extraction and account isolation."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.chat import get_gateway
from app.api.research import get_research_note_store
from app.main import create_app
from app.services.auth_store import UserStore
from app.services.model_gateway import ModelReply, ProviderError
from app.services.research_notes_store import ResearchNoteStore


class StubGateway:
    def __init__(self, text: str, source: str = "model") -> None:
        self.text = text
        self.source = source

    def reply(self, history, *, context=None, image=None):
        return ModelReply(text=self.text, source=self.source)


class FailingGateway:
    def reply(self, history, *, context=None, image=None):
        raise ProviderError("The provider is not reachable.")


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = ""
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "research-notes.db"
    app.state.database_path = str(database)
    users = UserStore(database)
    notes = ResearchNoteStore(database)
    app.dependency_overrides[get_user_store] = lambda: users
    app.dependency_overrides[get_research_note_store] = lambda: notes
    return app, notes, database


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
async def test_a_question_is_answered_with_only_real_model_sources(tmp_path) -> None:
    app, _, _ = build_hosted(tmp_path)
    app.dependency_overrides[get_gateway] = lambda: StubGateway(
        "The launch is on Friday according to the release note.\n"
        "https://docs.example.com/releases/launch.\n"
        "See also https://status.example.com."
    )
    async with client_for(app) as owner:
        await signup(owner, "owner@example.com")

        created = await owner.post(
            "/api/research/notes",
            json={"question": "When is the launch?"},
        )
        assert created.status_code == 201, created.text
        note = created.json()
        assert note["question"] == "When is the launch?"
        assert "Friday" in note["answer"]
        assert note["sources"] == [
            {
                "title": "docs.example.com",
                "url": "https://docs.example.com/releases/launch",
            },
            {"title": "status.example.com", "url": "https://status.example.com"},
        ]

        listed = await owner.get("/api/research/notes")
        assert listed.status_code == 200
        assert listed.headers["cache-control"] == "no-store"
        assert [item["id"] for item in listed.json()] == [note["id"]]

        for query in ("launch", "Friday", "when"):
            found = await owner.get(f"/api/research/notes?q={query}")
            assert [item["id"] for item in found.json()] == [note["id"]]
        missing = await owner.get("/api/research/notes?q=unrelated")
        assert missing.json() == []

        deleted = await owner.delete(f"/api/research/notes/{note['id']}")
        assert deleted.status_code == 204
        assert (await owner.get("/api/research/notes")).json() == []


@pytest.mark.anyio
async def test_no_model_and_no_sources_are_handled_honestly(tmp_path) -> None:
    app, notes, _ = build_hosted(tmp_path)
    app.dependency_overrides[get_gateway] = lambda: StubGateway(
        "There is no answer yet.", source="mock"
    )
    async with client_for(app) as owner:
        await signup(owner, "owner@example.com")
        refused = await owner.post(
            "/api/research/notes", json={"question": "Can you check this?"}
        )
        assert refused.status_code == 503
        assert "No model is connected" in refused.text
        assert notes.list_notes("local-owner") == []

        app.dependency_overrides[get_gateway] = lambda: StubGateway(
            "An answer without any link."
        )
        saved = await owner.post(
            "/api/research/notes", json={"question": "What is a ledger?"}
        )
        assert saved.status_code == 201, saved.text
        assert saved.json()["sources"] == []

        app.dependency_overrides[get_gateway] = lambda: FailingGateway()
        failed = await owner.post(
            "/api/research/notes", json={"question": "Any source?"}
        )
        assert failed.status_code == 503
        assert "not reachable" in failed.text


@pytest.mark.anyio
async def test_the_existing_lead_finder_route_still_works(tmp_path, monkeypatch) -> None:
    app, _, _ = build_hosted(tmp_path)
    monkeypatch.setattr(
        "app.api.research.research_leads", lambda city, niche, limit: ([], 0)
    )
    async with client_for(app) as owner:
        await signup(owner, "owner@example.com")
        found = await owner.post(
            "/api/research",
            json={"city": "Calgary", "niche": "roofing", "limit": 5},
        )
        assert found.status_code == 200, found.text
        assert found.json()["found"] == 0
        assert found.json()["leads"] == []


@pytest.mark.anyio
async def test_one_account_cannot_read_or_delete_another_account_s_note(tmp_path) -> None:
    app, _, database = build_hosted(tmp_path)
    app.dependency_overrides[get_gateway] = lambda: StubGateway(
        "A stored answer with https://example.com/source."
    )
    async with client_for(app) as owner, client_for(app) as jane:
        await signup(owner, "owner@example.com")
        await signup(jane, "jane@example.com")

        created = await owner.post(
            "/api/research/notes", json={"question": "Owner only question"}
        )
        assert created.status_code == 201, created.text
        note_id = created.json()["id"]

        assert (await jane.get("/api/research/notes")).json() == []
        assert (await jane.get("/api/research/notes?q=Owner")).json() == []
        deleted = await jane.delete(f"/api/research/notes/{note_id}")
        assert deleted.status_code == 404
        assert len(ResearchNoteStore(database).list_notes("local-owner")) == 1


@pytest.mark.anyio
async def test_research_notes_require_sign_in(tmp_path) -> None:
    app, _, _ = build_hosted(tmp_path)
    async with client_for(app) as anon:
        assert (await anon.get("/api/research/notes")).status_code == 401
        assert (
            await anon.post("/api/research/notes", json={"question": "Hello?"})
        ).status_code == 401
