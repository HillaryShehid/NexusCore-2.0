import pytest
from httpx import ASGITransport, AsyncClient

from app.api.chat import get_gateway, get_memory_store, get_store
from app.main import app
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.model_gateway import (
    ModelGateway,
    ModelReply,
    ProviderBusyError,
    ProviderError,
)


class StubGateway:
    """Stands in for the real gateway so API tests never touch the network."""

    def __init__(self, reply: ModelReply | None = None, error: Exception | None = None) -> None:
        self.reply_value = reply or ModelReply(text="Stub reply.", source="model")
        self.error = error
        self.seen_history: list[dict[str, str]] = []
        self.seen_context: str | None = None
        self.seen_image: str | None = None

    def reply(self, history, *, context=None, image=None):
        self.seen_history = list(history)
        self.seen_context = context
        self.seen_image = image
        if self.error is not None:
            raise self.error
        return self.reply_value


def make_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def use_store(tmp_path) -> ChatStore:
    store = ChatStore(tmp_path / "nexuscore-test.db")
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: MemoryStore(
        tmp_path / "nexuscore-memory-test.db"
    )
    return store


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_mock_mode_replies_and_persists_messages(tmp_path) -> None:
    store = use_store(tmp_path)
    app.dependency_overrides[get_gateway] = lambda: ModelGateway(
        base_url="https://api.example.test/v1",
        api_key="",
        model="test-model",
    )

    async with make_client() as client:
        response = await client.post("/api/chat", json={"message": "Hello Nexus"})

    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "mock"
    assert "placeholder reply" in body["reply"].lower()
    assert "Hello Nexus" in body["reply"]
    assert body["routing"]["task"] == "quick_chat"
    assert body["routing"]["strategy"] == "mock"

    stored = store.get_conversation(body["conversation_id"])
    assert stored is not None
    assert [message["role"] for message in stored["messages"]] == ["user", "assistant"]
    assert stored["messages"][0]["content"] == "Hello Nexus"


@pytest.mark.anyio
async def test_conversation_history_survives_a_restart(tmp_path) -> None:
    database = tmp_path / "restart.db"
    first = ChatStore(database)
    app.dependency_overrides[get_store] = lambda: first
    app.dependency_overrides[get_gateway] = lambda: StubGateway()

    async with make_client() as client:
        created = (await client.post("/api/chat", json={"message": "Remember this"})).json()

    # A fresh store on the same file stands in for a process restart.
    reopened = ChatStore(database)
    conversation = reopened.get_conversation(created["conversation_id"])

    assert conversation is not None
    assert [message["role"] for message in conversation["messages"]] == ["user", "assistant"]
    assert conversation["title"] == "Remember this"


@pytest.mark.anyio
async def test_configured_gateway_reply_is_stored_as_model_output(tmp_path) -> None:
    store = use_store(tmp_path)
    gateway = StubGateway(reply=ModelReply(text="A real model reply.", source="model"))
    app.dependency_overrides[get_gateway] = lambda: gateway

    async with make_client() as client:
        response = await client.post("/api/chat", json={"message": "What is NexusCore?"})
        conversation_id = response.json()["conversation_id"]
        retrieved = await client.get(f"/api/conversations/{conversation_id}")

    assert response.json()["source"] == "model"
    assert retrieved.status_code == 200
    messages = retrieved.json()["messages"]
    assert messages[-1]["content"] == "A real model reply."
    assert messages[-1]["source"] == "model"
    assert gateway.seen_history[-1] == {"role": "user", "content": "What is NexusCore?"}


@pytest.mark.anyio
async def test_provider_failure_returns_502_and_keeps_the_user_message(tmp_path) -> None:
    store = use_store(tmp_path)
    app.dependency_overrides[get_gateway] = lambda: StubGateway(
        error=ProviderError("The provider rejected the request (401).")
    )

    async with make_client() as client:
        response = await client.post("/api/chat", json={"message": "Are you awake?"})
        conversations = await client.get("/api/conversations")

    assert response.status_code == 502
    assert "401" in response.json()["detail"]
    assert conversations.json()[0]["message_count"] == 1
    assert store.list_conversations()[0]["message_count"] == 1


@pytest.mark.anyio
async def test_keyless_cooldown_returns_429_with_retry_and_conversation(tmp_path) -> None:
    use_store(tmp_path)
    app.dependency_overrides[get_gateway] = lambda: StubGateway(
        error=ProviderBusyError("Keyless limit reached.", 31)
    )

    async with make_client() as client:
        response = await client.post("/api/chat", json={"message": "Are you there?"})
        detail = response.json()["detail"]
        conversation = await client.get(f"/api/conversations/{detail['conversation_id']}")

    assert response.status_code == 429
    assert detail["message"] == "Keyless limit reached."
    assert detail["retry_after"] == 31
    assert conversation.status_code == 200
    assert conversation.json()["messages"][0]["content"] == "Are you there?"


@pytest.mark.anyio
async def test_empty_message_is_rejected_and_unknown_conversation_is_404(tmp_path) -> None:
    use_store(tmp_path)
    app.dependency_overrides[get_gateway] = lambda: StubGateway()

    async with make_client() as client:
        empty = await client.post("/api/chat", json={"message": "   "})
        missing = await client.post(
            "/api/chat", json={"message": "Hi", "conversation_id": "does-not-exist"}
        )
        missing_get = await client.get("/api/conversations/does-not-exist")

    assert empty.status_code == 422
    assert missing.status_code == 404
    assert missing_get.status_code == 404


@pytest.mark.anyio
async def test_an_image_reaches_the_gateway_and_is_marked_in_history(tmp_path) -> None:
    store = use_store(tmp_path)
    gateway = StubGateway()
    app.dependency_overrides[get_gateway] = lambda: gateway
    image = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg=="

    async with make_client() as client:
        response = await client.post(
            "/api/chat", json={"message": "What is in this screenshot?", "image": image}
        )

    assert response.status_code == 200
    assert gateway.seen_image == image
    stored = store.get_conversation(response.json()["conversation_id"])
    assert stored is not None
    assert stored["messages"][0]["content"] == (
        "What is in this screenshot?\n\n[image attached]"
    )


@pytest.mark.anyio
async def test_an_image_alone_uses_a_default_question(tmp_path) -> None:
    store = use_store(tmp_path)
    gateway = StubGateway()
    app.dependency_overrides[get_gateway] = lambda: gateway

    async with make_client() as client:
        response = await client.post(
            "/api/chat", json={"image": "data:image/jpeg;base64,/9j/4AAQ"}
        )

    assert response.status_code == 200
    assert gateway.seen_image is not None
    stored = store.get_conversation(response.json()["conversation_id"])
    assert stored["messages"][0]["content"].startswith("What is in this image?")


@pytest.mark.anyio
async def test_a_non_data_image_is_rejected(tmp_path) -> None:
    use_store(tmp_path)
    app.dependency_overrides[get_gateway] = lambda: StubGateway()

    async with make_client() as client:
        response = await client.post(
            "/api/chat", json={"message": "Look", "image": "http://example.test/a.png"}
        )

    assert response.status_code == 422
    assert "data URL" in response.json()["detail"]


@pytest.mark.anyio
async def test_conversations_are_listed_most_recent_first(tmp_path) -> None:
    use_store(tmp_path)
    app.dependency_overrides[get_gateway] = lambda: StubGateway()

    async with make_client() as client:
        await client.post("/api/chat", json={"message": "First question"})
        await client.post("/api/chat", json={"message": "Second question"})
        listing = await client.get("/api/conversations")

    titles = [item["title"] for item in listing.json()]
    assert titles[0] == "Second question"
    assert set(titles) == {"First question", "Second question"}


@pytest.mark.anyio
async def test_chat_response_exposes_routing_metadata(tmp_path) -> None:
    use_store(tmp_path)
    routing = {
        "task": "coding",
        "task_label": "Coding",
        "task_reason": "code words: python, function",
        "strategy": "task",
        "provider": "openrouter",
        "provider_name": "OpenRouter",
        "model": "qwen/qwen3-coder:free",
    }
    gateway = StubGateway(
        reply=ModelReply(
            text="Here is the function.",
            source="model",
            routing=routing,
        )
    )
    app.dependency_overrides[get_gateway] = lambda: gateway

    async with make_client() as client:
        response = await client.post(
            "/api/chat", json={"message": "Write a Python function to reverse a list"}
        )

    assert response.status_code == 200
    assert response.json()["routing"] == routing
