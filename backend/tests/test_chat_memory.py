import pytest
from httpx import ASGITransport, AsyncClient

from app.api.chat import get_gateway, get_memory_store, get_store
from app.main import app
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelReply


class RecordingGateway:
    """Returns a fixed reply and records the memory context it was given."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.contexts: list[str | None] = []

    def reply(self, history, *, context=None, image=None):
        self.contexts.append(context)
        return ModelReply(text=self.text, source="model")


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def wire(tmp_path, gateway) -> None:
    database = tmp_path / "nexuscore.db"
    app.dependency_overrides[get_store] = lambda: ChatStore(database)
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(database)
    app.dependency_overrides[get_gateway] = lambda: gateway


def make_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.anyio
async def test_marked_fact_is_saved_and_hidden_from_the_reply(tmp_path) -> None:
    wire(tmp_path, RecordingGateway("I'll keep that in mind.\n\n[[remember: Hilal runs True North Web.]]"))

    async with make_client() as client:
        response = await client.post(
            "/api/chat", json={"message": "My business is True North Web."}
        )
        memories = await client.get("/api/memories")

    assert response.status_code == 200
    assert response.json()["reply"] == "I'll keep that in mind."
    assert [memory["fact"] for memory in memories.json()] == ["Hilal runs True North Web."]


@pytest.mark.anyio
async def test_remembered_fact_reaches_a_later_conversation(tmp_path) -> None:
    wire(tmp_path, RecordingGateway("Noted.\n\n[[remember: Hilal runs True North Web.]]"))
    async with make_client() as client:
        await client.post("/api/chat", json={"message": "I run True North Web."})

    later = RecordingGateway("It is True North Web.")
    app.dependency_overrides[get_gateway] = lambda: later
    async with make_client() as client:
        await client.post("/api/chat", json={"message": "What does Hilal run?"})

    context = later.contexts[-1]
    assert context is not None
    assert "True North Web" in context


@pytest.mark.anyio
async def test_reply_without_a_marker_stores_no_memory(tmp_path) -> None:
    gateway = RecordingGateway("Just a normal answer.")
    wire(tmp_path, gateway)

    async with make_client() as client:
        await client.post("/api/chat", json={"message": "Hello"})
        memories = await client.get("/api/memories")

    assert memories.json() == []
    assert gateway.contexts[-1] is None


@pytest.mark.anyio
async def test_memories_can_be_listed_and_deleted(tmp_path) -> None:
    wire(tmp_path, RecordingGateway("ok [[remember: Prefers concise answers.]]"))

    async with make_client() as client:
        await client.post("/api/chat", json={"message": "Be brief please."})
        listed = await client.get("/api/memories")
        memory_id = listed.json()[0]["id"]
        deleted = await client.delete(f"/api/memories/{memory_id}")
        after = await client.get("/api/memories")
        missing = await client.delete(f"/api/memories/{memory_id}")

    assert deleted.status_code == 204
    assert after.json() == []
    assert missing.status_code == 404
