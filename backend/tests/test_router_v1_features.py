"""Tests for the OpenAI-compatible endpoint and the remaining NexusRoute features."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

import app.services.nexus_router as nexus_router
from app.api import openai_compat
from app.api.auth import AuthUser, get_current_user
from app.db import connect, initialize
from app.main import app
from app.services import omniroute_catalog as oc
from app.services.api_key_store import KeyRateLimiter, RouterApiKeyStore
from app.services.nexus_router import NexusRouter, get_key_pool
from app.services.request_log_store import RequestLogStore

MESSAGES = [{"role": "user", "content": "Hello there"}]
CODING = [
    {
        "role": "user",
        "content": "Write a Python function that reverses a list and explain it briefly.",
    }
]


def ok(
    text: str = "NexusRoute reply",
    *,
    prompt: int = 10,
    completion: int = 5,
    total: int | None = None,
):
    return (
        200,
        {
            "choices": [{"message": {"content": text}}],
            "usage": {
                "prompt_tokens": prompt,
                "completion_tokens": completion,
                "total_tokens": total if total is not None else prompt + completion,
            },
        },
        None,
    )


class ScriptedRouter(NexusRouter):
    def __init__(self, keys_file=None, script=None, **kwargs):
        super().__init__(keys_file, **kwargs)
        self.script = list(script or [])
        self.calls: list[dict] = []

    def _send(self, provider, base_url, api_key, model, messages, tools=None):
        self.calls.append(
            {
                "provider": provider,
                "base_url": base_url,
                "api_key": api_key,
                "model": model,
                "messages": messages,
                "tools": tools,
            }
        )
        if not self.script:
            return 500, None, "unexpected test call"
        return self.script.pop(0)


def make_pool(
    tmp_path,
    script=None,
    *,
    name: str = "pool",
    database_path: str | None = None,
    user_id: str = "owner",
    keyless: bool = False,
) -> ScriptedRouter:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    return ScriptedRouter(
        root / "keys.json",
        script,
        env={},
        catalog_file=root / "free_catalog.json",
        keyless=keyless,
        database_path=database_path,
        user_id=user_id,
        hosted=True,
    )


def make_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def setup_app_memory(monkeypatch, tmp_path):
    """Point app-level key/log stores at a temp database and reset overrides."""
    database_path = str(tmp_path / "nexus-test.db")
    initialize(database_path)
    monkeypatch.setattr(app.state, "database_path", database_path, raising=False)
    for attr in ("router_api_keys", "router_request_logs"):
        if hasattr(app.state, attr):
            monkeypatch.delattr(app.state, attr)
    monkeypatch.setattr(app.state, "v1_rate_limiter", KeyRateLimiter())
    return database_path


def owner_user(user_id: str = "owner") -> AuthUser:
    return AuthUser(
        id=user_id,
        email=f"{user_id}@example.com",
        display_name=user_id.title(),
        is_admin=True,
        local=True,
    )


def use_user(monkeypatch, pool: ScriptedRouter, user_id: str = "owner") -> None:
    app.dependency_overrides[get_current_user] = lambda: owner_user(user_id)
    app.dependency_overrides[get_key_pool] = lambda: pool
    monkeypatch.setattr(
        openai_compat, "pool_for_user_id", lambda _app, _uid: pool
    )


async def create_api_key(
    client: AsyncClient,
    name: str = "Laptop",
    rate_limit: int = 60,
) -> dict:
    response = await client.post(
        "/api/router/api-keys",
        json={"name": name, "rate_limit_per_minute": rate_limit},
    )
    assert response.status_code == 201, response.text
    return response.json()


# --------------------------------------------------------------- key store


def test_api_key_store_hashes_keys_masks_and_revokes(tmp_path) -> None:
    database_path = str(tmp_path / "keys.db")
    store = RouterApiKeyStore(database_path)
    created = store.create("alice", "Laptop", rate_limit_per_minute=30)
    raw = created["key"]
    assert raw.startswith("nr_live_")
    assert created["masked_key"].startswith("nr_live_")
    assert created["masked_key"].endswith(raw[-4:])
    assert raw not in created["masked_key"]

    with connect(database_path) as connection:
        row = connection.execute(
            "SELECT * FROM router_api_keys WHERE id = ?", (created["id"],)
        ).fetchone()
    assert row is not None
    assert raw not in dict(row).values()
    assert row["key_hash"] == hashlib.sha256(raw.encode("utf-8")).hexdigest()

    listed = store.list("alice")
    assert len(listed) == 1
    assert "key" not in listed[0]
    assert raw not in json.dumps(listed)

    authenticated = store.authenticate(raw)
    assert authenticated is not None
    assert authenticated["id"] == created["id"]
    assert authenticated["user_id"] == "alice"
    assert authenticated["requests"] == 1
    assert store.authenticate("nr_live_wrong_key") is None
    assert store.list("bob") == []

    assert store.revoke("bob", created["id"]) is False
    assert store.revoke("alice", created["id"]) is True
    assert store.list("alice") == []
    assert store.authenticate(raw) is None

    with pytest.raises(ValueError):
        store.create("alice", "   ")
    with pytest.raises(ValueError):
        store.create("alice", "Too fast", rate_limit_per_minute=0)
    with pytest.raises(ValueError):
        store.create("alice", "Too slow", rate_limit_per_minute=601)


def test_key_rate_limiter_window_and_independent_buckets() -> None:
    limiter = KeyRateLimiter(window_seconds=60)
    assert limiter.check("a", 2, now=100)[0] is True
    assert limiter.check("a", 2, now=101)[0] is True
    allowed, remaining, retry = limiter.check("a", 2, now=102)
    assert allowed is False
    assert remaining == 0
    assert retry >= 1
    # Another key has its own bucket.
    assert limiter.check("b", 2, now=102)[0] is True
    # After the window slides, the key is allowed again.
    assert limiter.check("a", 2, now=161)[0] is True


# -------------------------------------------------------- OpenAI-compatible API


@pytest.mark.anyio
async def test_v1_requires_bearer_key_and_returns_openai_errors(tmp_path, monkeypatch) -> None:
    setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(tmp_path, [ok()])
    pool.add_key("Groq", "groq", "gsk_test_key_123456789")
    use_user(monkeypatch, pool)

    async with make_client() as client:
        missing = await client.get("/v1/models")
        assert missing.status_code == 401
        assert missing.headers.get("www-authenticate") == "Bearer"
        error = missing.json()["error"]
        assert set(error) == {"message", "type", "param", "code"}
        assert error["code"] == "invalid_api_key"
        assert error["type"] == "authentication_error"

        wrong = await client.get(
            "/v1/models", headers={"Authorization": "Bearer nr_live_wrong"}
        )
        assert wrong.status_code == 401
        assert wrong.json()["error"]["code"] == "invalid_api_key"

        not_bearer = await client.get(
            "/v1/models", headers={"Authorization": "Basic abc"}
        )
        assert not_bearer.status_code == 401

        unknown_route = await client.get("/v1/nope")
        assert unknown_route.status_code == 404
        assert unknown_route.json()["error"]["code"] == "not_found"
        assert set(unknown_route.json()["error"]) == {"message", "type", "param", "code"}

        wrong_method = await client.get("/v1/chat/completions")
        assert wrong_method.status_code == 405
        assert wrong_method.json()["error"]["code"] == "method_not_allowed"


@pytest.mark.anyio
async def test_api_key_endpoints_create_list_revoke_and_isolate_accounts(
    tmp_path, monkeypatch
) -> None:
    database_path = setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(tmp_path, [ok()], database_path=database_path)
    app.dependency_overrides[get_key_pool] = lambda: pool
    monkeypatch.setattr(openai_compat, "pool_for_user_id", lambda _app, _uid: pool)
    holder = {"user": owner_user("alice")}
    app.dependency_overrides[get_current_user] = lambda: holder["user"]

    async with make_client() as client:
        created = await create_api_key(client, "Laptop", 30)
        raw = created["key"]
        assert raw.startswith("nr_live_")
        assert created["masked_key"] != raw
        assert created["rate_limit_per_minute"] == 30
        key_id = created["id"]

        listed = await client.get("/api/router/api-keys")
        assert listed.status_code == 200
        rows = listed.json()
        assert len(rows) == 1
        assert rows[0]["id"] == key_id
        assert "key" not in rows[0]
        assert raw not in listed.text

        # The key works for the OpenAI-compatible endpoint.
        models = await client.get(
            "/v1/models", headers={"Authorization": f"Bearer {raw}"}
        )
        assert models.status_code == 200

        # Another account cannot see or revoke it.
        holder["user"] = owner_user("bob")
        assert (await client.get("/api/router/api-keys")).json() == []
        forbidden = await client.delete(f"/api/router/api-keys/{key_id}")
        assert forbidden.status_code == 404

        holder["user"] = owner_user("alice")
        revoked = await client.delete(f"/api/router/api-keys/{key_id}")
        assert revoked.status_code == 204
        assert (await client.get("/api/router/api-keys")).json() == []

        rejected = await client.get(
            "/v1/models", headers={"Authorization": f"Bearer {raw}"}
        )
        assert rejected.status_code == 401
        assert rejected.json()["error"]["code"] == "invalid_api_key"


@pytest.mark.anyio
async def test_v1_models_lists_auto_and_catalog_models(tmp_path, monkeypatch) -> None:
    setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(tmp_path, [ok()])
    pool.add_key("Groq", "groq", "gsk_test_key_123456789")
    use_user(monkeypatch, pool)

    async with make_client() as client:
        key = await create_api_key(client, "Models key")
        response = await client.get(
            "/v1/models", headers={"Authorization": f"Bearer {key['key']}"}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["object"] == "list"
        ids = [row["id"] for row in body["data"]]
        assert ids[0] == "auto"
        assert "llama-3.3-70b-versatile" in ids
        assert "glm-5.3:free" in ids
        assert all(row["object"] == "model" for row in body["data"])
        assert response.headers["x-ratelimit-limit"] == "60"
        assert int(response.headers["x-ratelimit-remaining"]) == 59


@pytest.mark.anyio
async def test_v1_chat_completions_auto_non_stream(tmp_path, monkeypatch) -> None:
    database_path = setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(tmp_path, [ok("Hello from NexusRoute", prompt=11, completion=4, total=15)], database_path=database_path)
    pool.add_key("Groq", "groq", "gsk_test_key_123456789")
    use_user(monkeypatch, pool)

    async with make_client() as client:
        key = await create_api_key(client, "Chat key")
        response = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key['key']}"},
            json={"model": "auto", "messages": MESSAGES},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["id"].startswith("chatcmpl-")
        assert body["object"] == "chat.completion"
        assert body["model"] == "llama-3.1-8b-instant"
        choice = body["choices"][0]
        assert choice["finish_reason"] == "stop"
        assert choice["message"] == {"role": "assistant", "content": "Hello from NexusRoute"}
        assert body["usage"] == {"prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15}
        assert response.headers["x-nexusroute-provider"] == "groq"
        assert response.headers["x-nexusroute-model"] == "llama-3.1-8b-instant"
        assert response.headers["x-nexusroute-fallback"] == "1"
        assert response.headers["x-nexusroute-request-id"] == body["id"]
        assert response.headers["x-nexusroute-compression"] == "0%"
        # The request was logged under the key owner.
        logs = RequestLogStore(database_path).list("owner")
        assert logs["total"] == 1
        row = logs["items"][0]
        assert row["source"] == "api"
        assert row["provider"] == "groq"
        assert row["status"] == "success"
        assert row["tokens_in"] == 11 and row["tokens_out"] == 4
        assert row["fallback_step"] == 1


@pytest.mark.anyio
async def test_v1_explicit_model_and_error_shapes(tmp_path, monkeypatch) -> None:
    setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(tmp_path, [ok("explicit reply")])
    pool.add_key("Groq", "groq", "gsk_test_key_123456789")
    use_user(monkeypatch, pool)

    async with make_client() as client:
        key = await create_api_key(client, "Explicit key")
        headers = {"Authorization": f"Bearer {key['key']}"}

        explicit = await client.post(
            "/v1/chat/completions",
            headers=headers,
            json={"model": "llama-3.3-70b-versatile", "messages": MESSAGES},
        )
        assert explicit.status_code == 200, explicit.text
        assert pool.calls[-1]["model"] == "llama-3.3-70b-versatile"
        assert explicit.json()["model"] == "llama-3.3-70b-versatile"

        calls_before = len(pool.calls)
        unknown = await client.post(
            "/v1/chat/completions",
            headers=headers,
            json={"model": "not-a-real-model-xyz", "messages": MESSAGES},
        )
        assert unknown.status_code == 404
        assert unknown.json()["error"]["code"] == "model_not_found"
        assert unknown.json()["error"]["param"] == "model"
        assert len(pool.calls) == calls_before

        unavailable = await client.post(
            "/v1/chat/completions",
            headers=headers,
            json={"model": "gemini-3.8-flash", "messages": MESSAGES},
        )
        assert unavailable.status_code == 503
        assert unavailable.json()["error"]["code"] == "model_not_available"
        assert len(pool.calls) == calls_before

        missing_model = await client.post(
            "/v1/chat/completions", headers=headers, json={"messages": MESSAGES}
        )
        assert missing_model.status_code == 400
        assert missing_model.json()["error"]["param"] == "model"

        empty_messages = await client.post(
            "/v1/chat/completions",
            headers=headers,
            json={"model": "auto", "messages": []},
        )
        assert empty_messages.status_code == 400
        assert empty_messages.json()["error"]["param"] == "messages"

        bad_role = await client.post(
            "/v1/chat/completions",
            headers=headers,
            json={"model": "auto", "messages": [{"role": "wizard", "content": "hi"}]},
        )
        assert bad_role.status_code == 400
        assert bad_role.json()["error"]["type"] == "invalid_request_error"

        bad_stream = await client.post(
            "/v1/chat/completions",
            headers=headers,
            json={"model": "auto", "messages": MESSAGES, "stream": "yes"},
        )
        assert bad_stream.status_code == 400
        assert bad_stream.json()["error"]["param"] == "stream"

        bad_n = await client.post(
            "/v1/chat/completions",
            headers=headers,
            json={"model": "auto", "messages": MESSAGES, "n": 2},
        )
        assert bad_n.status_code == 400
        assert bad_n.json()["error"]["param"] == "n"

        bad_tools = await client.post(
            "/v1/chat/completions",
            headers=headers,
            json={"model": "auto", "messages": MESSAGES, "tools": [{"type": "function"}]},
        )
        assert bad_tools.status_code == 400
        assert bad_tools.json()["error"]["param"] == "tools"

        bad_json = await client.post(
            "/v1/chat/completions",
            headers={**headers, "Content-Type": "application/json"},
            content="{not json",
        )
        assert bad_json.status_code == 400
        assert set(bad_json.json()["error"]) == {"message", "type", "param", "code"}


@pytest.mark.anyio
async def test_v1_fallback_and_upstream_error_logging(tmp_path, monkeypatch) -> None:
    database_path = setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(
        tmp_path,
        [(429, None, "slow down; retry after 30s"), ok("Gemini fallback")],
        database_path=database_path,
    )
    pool.add_key("Groq", "groq", "gsk_groq_key_123456789")
    pool.add_key("Gemini", "gemini", "gm_test_key_123456789")
    use_user(monkeypatch, pool)

    async with make_client() as client:
        key = await create_api_key(client, "Fallback key")
        headers = {"Authorization": f"Bearer {key['key']}"}
        response = await client.post(
            "/v1/chat/completions",
            headers=headers,
            json={"model": "auto", "messages": MESSAGES},
        )
        assert response.status_code == 200, response.text
        assert response.json()["choices"][0]["message"]["content"] == "Gemini fallback"
        assert response.headers["x-nexusroute-provider"] == "gemini"
        assert response.headers["x-nexusroute-fallback"] == "2"
        logs = RequestLogStore(database_path).list("owner")
        assert logs["total"] == 1
        row = logs["items"][0]
        assert row["provider"] == "gemini"
        assert row["fallback_step"] == 2
        assert row["status"] == "success"

        # All providers failing returns an OpenAI-shaped upstream error.
        failing = make_pool(
            tmp_path,
            [(500, None, "groq exploded"), (500, None, "gemini exploded")],
            name="failing",
            database_path=database_path,
        )
        failing.add_key("Groq", "groq", "gsk_fail_groq_123456789")
        failing.add_key("Gemini", "gemini", "gm_fail_key_123456789")
        monkeypatch.setattr(openai_compat, "pool_for_user_id", lambda _app, _uid: failing)
        failed = await client.post(
            "/v1/chat/completions",
            headers=headers,
            json={"model": "auto", "messages": MESSAGES},
        )
        assert failed.status_code == 502
        error = failed.json()["error"]
        assert error["type"] == "server_error"
        assert error["code"] == "upstream_error"
        assert "every available key failed" in error["message"].lower()
        logs = RequestLogStore(database_path).list("owner")
        assert logs["total"] == 2
        assert logs["items"][0]["status"] == "error"
        assert logs["items"][0]["fallback_step"] == 2
        assert "every available key failed" in (logs["items"][0]["error"] or "").lower()
        assert len(logs["items"][0]["error"]) <= 240


class FakeStreamResponse:
    def __init__(self, lines=None, *, status_code=200, text=""):
        self.lines = list(lines or [])
        self.status_code = status_code
        self.text = text

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_lines(self):
        yield from self.lines

    def json(self):
        if self.status_code == 200:
            raise ValueError("not json")
        try:
            return json.loads(self.text)
        except ValueError as exc:
            raise ValueError("not json") from exc


@pytest.mark.anyio
async def test_v1_streaming_sse_and_fallback_before_first_token(tmp_path, monkeypatch) -> None:
    database_path = setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(tmp_path, [], database_path=database_path)
    pool.add_key("Groq", "groq", "gsk_stream_groq_123456789")
    pool.add_key("Gemini", "gemini", "gm_stream_key_123456789")
    use_user(monkeypatch, pool)

    calls: list[str] = []

    def fake_stream(method, url, headers=None, json=None, **kwargs):
        model = json["model"]
        calls.append(model)
        if len(calls) == 1:
            return FakeStreamResponse(
                status_code=429,
                text='{"error":{"message":"rate limited; retry after 20s"}}',
            )
        return FakeStreamResponse(
            [
                'data: {"choices":[{"delta":{"role":"assistant","content":"Hel"}}]}',
                'data: {"choices":[{"delta":{"content":"lo "}}]}',
                'data: {"choices":[{"delta":{"content":"stream"}}]}',
                "data: [DONE]",
            ]
        )

    monkeypatch.setattr(nexus_router.httpx, "stream", fake_stream)

    async with make_client() as client:
        key = await create_api_key(client, "Stream key")
        response = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key['key']}"},
            json={"model": "auto", "messages": MESSAGES, "stream": True},
        )
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["x-nexusroute-provider"] == "gemini"
        assert response.headers["x-nexusroute-fallback"] == "2"
        events = [
            line[6:].strip()
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
        assert events[-1] == "[DONE]"
        chunks = [json.loads(item) for item in events if item != "[DONE]"]
        assert all(chunk["object"] == "chat.completion.chunk" for chunk in chunks)
        assert all(chunk["id"].startswith("chatcmpl-") for chunk in chunks)
        content = "".join(
            chunk["choices"][0]["delta"].get("content", "")
            for chunk in chunks
            if chunk["choices"]
        )
        assert content == "Hello stream"
        assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
        assert chunks[-1]["choices"][0]["finish_reason"] == "stop"
        assert len(calls) == 2

        logs = RequestLogStore(database_path).list("owner")
        assert logs["total"] == 1
        row = logs["items"][0]
        assert row["stream"] is True
        assert row["provider"] == "gemini"
        assert row["tokens_out"] > 0
        assert row["status"] == "success"

        # Failure before the first token still returns a JSON OpenAI error.
        def always_fail(method, url, headers=None, json=None, **kwargs):
            return FakeStreamResponse(
                status_code=503, text='{"error":{"message":"provider overloaded"}}'
            )

        failing_pool = make_pool(tmp_path, [], name="streamfail", database_path=database_path)
        failing_pool.add_key("Groq", "groq", "gsk_stream_fail_123456789")
        monkeypatch.setattr(openai_compat, "pool_for_user_id", lambda _app, _uid: failing_pool)
        monkeypatch.setattr(nexus_router.httpx, "stream", always_fail)
        failed = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key['key']}"},
            json={"model": "auto", "messages": MESSAGES, "stream": True},
        )
        assert failed.status_code == 502
        assert failed.headers["content-type"].startswith("application/json")
        assert failed.json()["error"]["code"] == "upstream_error"
        logs = RequestLogStore(database_path).list("owner")
        assert logs["total"] == 2
        assert logs["items"][0]["status"] == "error"


@pytest.mark.anyio
async def test_v1_streaming_with_tools_emits_tool_call_chunks(tmp_path, monkeypatch) -> None:
    setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(
        tmp_path,
        [
            (
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "get_weather",
                                            "arguments": '{"city":"Paris"}',
                                        },
                                    }
                                ],
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11},
                },
                None,
            )
        ],
    )
    pool.add_key("Groq", "groq", "gsk_tools_key_123456789")
    use_user(monkeypatch, pool)

    async with make_client() as client:
        key = await create_api_key(client, "Tools key")
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "get_weather",
                    "description": "Get weather",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ]
        non_stream = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key['key']}"},
            json={"model": "auto", "messages": MESSAGES, "tools": tools},
        )
        assert non_stream.status_code == 200, non_stream.text
        body = non_stream.json()
        assert body["choices"][0]["finish_reason"] == "tool_calls"
        assert body["choices"][0]["message"]["content"] is None
        assert body["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "get_weather"

        pool.script.append(
            (
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "content": "Calling a tool",
                                "tool_calls": [
                                    {
                                        "id": "call_2",
                                        "type": "function",
                                        "function": {"name": "get_weather", "arguments": "{}"},
                                    }
                                ],
                            }
                        }
                    ],
                    "usage": {"total_tokens": 9},
                },
                None,
            )
        )
        streamed = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {key['key']}"},
            json={
                "model": "auto",
                "messages": MESSAGES,
                "tools": tools,
                "stream": True,
                "stream_options": {"include_usage": True},
            },
        )
        assert streamed.status_code == 200, streamed.text
        assert streamed.headers["content-type"].startswith("text/event-stream")
        events = [
            line[6:].strip()
            for line in streamed.text.splitlines()
            if line.startswith("data: ")
        ]
        assert events[-1] == "[DONE]"
        chunks = [json.loads(item) for item in events if item != "[DONE]"]
        deltas = [chunk["choices"][0]["delta"] for chunk in chunks if chunk["choices"]]
        assert any("tool_calls" in delta for delta in deltas)
        tool_delta = next(delta for delta in deltas if "tool_calls" in delta)
        assert tool_delta["tool_calls"][0]["index"] == 0
        assert tool_delta["tool_calls"][0]["function"]["name"] == "get_weather"
        assert chunks[-2]["choices"][0]["finish_reason"] == "tool_calls"
        assert chunks[-1]["choices"] == []
        assert chunks[-1]["usage"]["total_tokens"] == 9


@pytest.mark.anyio
async def test_v1_rate_limit_is_per_key(tmp_path, monkeypatch) -> None:
    setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(tmp_path, [ok()])
    pool.add_key("Groq", "groq", "gsk_rate_key_123456789")
    use_user(monkeypatch, pool)

    async with make_client() as client:
        first = await create_api_key(client, "Small limit", 2)
        second = await create_api_key(client, "Other key", 1)
        first_headers = {"Authorization": f"Bearer {first['key']}"}
        second_headers = {"Authorization": f"Bearer {second['key']}"}
        assert (await client.get("/v1/models", headers=first_headers)).status_code == 200
        assert (await client.get("/v1/models", headers=first_headers)).status_code == 200
        limited = await client.get("/v1/models", headers=first_headers)
        assert limited.status_code == 429
        error = limited.json()["error"]
        assert error["type"] == "rate_limit_error"
        assert error["code"] == "rate_limit_exceeded"
        assert limited.headers["retry-after"]
        assert limited.headers["x-ratelimit-remaining"] == "0"
        # The second key has its own bucket.
        assert (await client.get("/v1/models", headers=second_headers)).status_code == 200


@pytest.mark.anyio
async def test_v1_cors_is_not_open_to_other_origins(tmp_path, monkeypatch) -> None:
    setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(tmp_path, [ok()])
    pool.add_key("Groq", "groq", "gsk_cors_key_123456789")
    use_user(monkeypatch, pool)

    async with make_client() as client:
        key = await create_api_key(client, "CORS key")
        headers = {"Authorization": f"Bearer {key['key']}"}
        allowed = await client.get(
            "/v1/models", headers={**headers, "Origin": "http://localhost:3000"}
        )
        assert allowed.status_code == 200
        assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"

        other = await client.get(
            "/v1/models", headers={**headers, "Origin": "https://evil.example"}
        )
        assert other.status_code == 200
        assert "access-control-allow-origin" not in other.headers

        preflight = await client.options(
            "/v1/chat/completions",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
        assert "access-control-allow-origin" not in preflight.headers


# --------------------------------------------------------------- multi-keys


def test_multi_key_rotation_on_429_and_single_key_delete(tmp_path) -> None:
    pool = make_pool(
        tmp_path,
        [(429, None, "slow down; retry after 30s"), ok("second key worked")],
    )
    first = pool.add_key("Groq one", "groq", "gsk_key_one_123456789")
    second = pool.add_key("Groq two", "groq", "gsk_key_two_123456789")

    result = pool.chat(MESSAGES, compress=False)
    assert result["provider"] == "groq"
    assert result["reply"] == "second key worked"
    assert [call["api_key"] for call in pool.calls] == [
        "gsk_key_one_123456789",
        "gsk_key_two_123456789",
    ]
    assert result["routing"]["attempts"] == 2
    assert result["routing"]["fallback_used"] is True

    keys = {item["id"]: item for item in pool.list_keys()}
    assert keys[first["id"]]["status"] == "cooldown"
    assert keys[first["id"]]["last_error"]
    assert keys[first["id"]]["cooldown_remaining"] > 0
    assert keys[second["id"]]["status"] == "active"
    assert keys[second["id"]]["requests"] == 1
    health = pool.get_provider_health("groq")
    assert health["state"] == "closed"
    assert health["rate_limits"] == 0

    # Remove only the first key; the second stays and still works.
    removed = pool.delete_catalog_provider_key("groq", first["id"])
    assert removed["removed_keys"] == 1
    assert removed["provider"]["connected_keys"] == 1
    assert [item["id"] for item in removed["provider"]["keys"]] == [second["id"]]
    assert [item["id"] for item in pool.list_keys()] == [second["id"]]

    pool.calls.clear()
    pool.script.append(ok("remaining key"))
    again = pool.chat(MESSAGES, compress=False)
    assert again["reply"] == "remaining key"
    assert [call["api_key"] for call in pool.calls] == ["gsk_key_two_123456789"]
    assert removed["provider"]["masked_key"]
    assert "gsk_key_two_123456789" not in json.dumps(removed)


def test_multi_key_rotation_on_stream_and_failure_does_not_block_provider(tmp_path, monkeypatch) -> None:
    pool = make_pool(tmp_path, [])
    pool.add_key("Groq one", "groq", "gsk_stream_one_123456789")
    pool.add_key("Groq two", "groq", "gsk_stream_two_123456789")
    seen_keys: list[str] = []

    def fake_stream(method, url, headers=None, json=None, **kwargs):
        seen_keys.append(headers["Authorization"])
        if len(seen_keys) == 1:
            return FakeStreamResponse(
                status_code=429, text='{"error":{"message":"rate limit reached"}}'
            )
        return FakeStreamResponse(
            [
                'data: {"choices":[{"delta":{"content":"ok"}}]}',
                "data: [DONE]",
            ]
        )

    monkeypatch.setattr(nexus_router.httpx, "stream", fake_stream)
    chunks = list(pool.chat(MESSAGES, stream=True, compress=False))
    assert "".join(chunks) == "ok"
    assert seen_keys == [
        "Bearer gsk_stream_one_123456789",
        "Bearer gsk_stream_two_123456789",
    ]
    assert pool.get_provider_health("groq")["state"] == "closed"


def test_connect_catalog_provider_appends_keys_and_legacy_single_key_migrates(tmp_path) -> None:
    pool = make_pool(tmp_path, [ok("first test"), ok("second test")], name="connect")
    first = pool.connect_catalog_provider("groq", "gsk_connect_one_123456")
    second = pool.connect_catalog_provider("groq", "gsk_connect_two_123456")
    assert first["provider"]["connected_keys"] == 1
    assert second["provider"]["connected_keys"] == 2
    assert {item["label"] for item in second["provider"]["keys"]} == {
        "Groq key",
        "Groq key 2",
    }
    assert len(pool.list_keys()) == 2

    legacy_root = tmp_path / "legacy"
    legacy_root.mkdir()
    keys_file = legacy_root / "keys.json"
    keys_file.write_text(
        json.dumps(
            {
                "mode": "task",
                "routing_v2": True,
                "keys": [
                    {
                        "label": "Old single key",
                        "provider": "groq",
                        "api_key": "gsk_legacy_key_123456",
                        "requests": 2,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    legacy = ScriptedRouter(
        keys_file,
        [ok("legacy reply")],
        env={},
        catalog_file=legacy_root / "free_catalog.json",
        keyless=False,
    )
    listed = legacy.list_keys()
    assert len(listed) == 1
    assert listed[0]["label"] == "Old single key"
    assert listed[0]["id"].startswith("key_legacy_")
    assert listed[0]["status"] == "active"
    assert listed[0]["requests"] == 2
    result = legacy.chat(MESSAGES, compress=False)
    assert result["reply"] == "legacy reply"
    assert legacy.calls[0]["api_key"] == "gsk_legacy_key_123456"

    # Adding a second key keeps the old one, and its generated id is stable.
    legacy.add_key("Groq second", "groq", "gsk_new_second_123456")
    assert len(legacy.list_keys()) == 2
    reloaded = ScriptedRouter(
        keys_file,
        [],
        env={},
        catalog_file=legacy_root / "free_catalog.json",
        keyless=False,
    )
    ids = [item["id"] for item in reloaded.list_keys()]
    assert listed[0]["id"] in ids
    assert len(ids) == 2


@pytest.mark.anyio
async def test_provider_keys_in_catalog_and_delete_endpoint(tmp_path, monkeypatch) -> None:
    setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(tmp_path, [ok("one"), ok("two")])
    app.dependency_overrides[get_key_pool] = lambda: pool
    app.dependency_overrides[get_current_user] = lambda: owner_user("owner")

    async with make_client() as client:
        first = await client.post(
            "/api/router/catalog/providers/groq/connect",
            json={"api_key": "gsk_catalog_key_one_1234"},
        )
        assert first.status_code == 200
        second = await client.post(
            "/api/router/catalog/providers/groq/connect",
            json={"api_key": "gsk_catalog_key_two_1234"},
        )
        assert second.status_code == 200
        body = second.json()
        assert body["provider"]["connected_keys"] == 2
        assert len(body["provider"]["keys"]) == 2
        assert "gsk_catalog_key" not in second.text
        first_key_id = body["provider"]["keys"][0]["id"]

        catalog = await client.get("/api/router/catalog")
        groq = next(item for item in catalog.json()["providers"] if item["id"] == "groq")
        assert len(groq["keys"]) == 2
        assert all("api_key" not in item for item in groq["keys"])

        removed = await client.delete(
            f"/api/router/catalog/providers/groq/keys/{first_key_id}"
        )
        assert removed.status_code == 200
        assert removed.json()["removed_keys"] == 1
        assert removed.json()["provider"]["connected_keys"] == 1
        missing = await client.delete(
            f"/api/router/catalog/providers/groq/keys/{first_key_id}"
        )
        assert missing.status_code == 404
        unknown_provider = await client.delete(
            "/api/router/catalog/providers/nope/keys/whatever"
        )
        assert unknown_provider.status_code == 404


# ----------------------------------------------------------------- task combos


@pytest.mark.anyio
async def test_task_combos_save_reorder_reset_and_respect_strategy(tmp_path, monkeypatch) -> None:
    setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(tmp_path, [ok("gemini first")])
    pool.add_key("Groq", "groq", "gsk_combo_groq_123456789")
    pool.add_key("Gemini", "gemini", "gm_combo_key_123456789")
    app.dependency_overrides[get_key_pool] = lambda: pool
    app.dependency_overrides[get_current_user] = lambda: owner_user("owner")

    async with make_client() as client:
        defaults = await client.get("/api/router/combos")
        assert defaults.status_code == 200
        data = defaults.json()
        task_ids = [item["id"] for item in data["tasks"]]
        assert task_ids == [
            "coding",
            "website",
            "writing",
            "quick_chat",
            "research",
            "reasoning",
            "vision",
        ]
        coding = next(item for item in data["tasks"] if item["id"] == "coding")
        assert coding["customized"] is False
        assert coding["chain"][0]["provider"] == "freellmapi"
        options = {(item["provider"], item["model"]) for item in data["options"]}
        assert ("groq", "llama-3.3-70b-versatile") in options
        assert ("gemini", "gemini-3.8-flash") in options
        assert all(item["provider"] not in {"pollinations", "aihorde"} for item in data["options"])

        saved = await client.put(
            "/api/router/combos/coding",
            json={
                "chain": [
                    {"provider": "gemini", "model": "gemini-3.8-flash"},
                    {"provider": "groq", "model": "openai/gpt-oss-120b"},
                ]
            },
        )
        assert saved.status_code == 200, saved.text
        coding = next(item for item in saved.json()["tasks"] if item["id"] == "coding")
        assert coding["customized"] is True
        assert [(step["provider"], step["model"]) for step in coding["chain"]] == [
            ("gemini", "gemini-3.8-flash"),
            ("groq", "openai/gpt-oss-120b"),
        ]
        assert coding["chain"][0]["available"] is True

        first = pool.chat(CODING, compress=False)
        assert first["provider"] == "gemini"
        assert first["model"] == "gemini-3.8-flash"
        assert first["reply"] == "gemini first"

        # Reorder: groq now comes first.
        pool.calls.clear()
        pool.script.append(ok("groq first"))
        reordered = await client.put(
            "/api/router/combos/coding",
            json={
                "chain": [
                    {"provider": "groq", "model": "openai/gpt-oss-120b"},
                    {"provider": "gemini", "model": "gemini-3.8-flash"},
                ]
            },
        )
        assert reordered.status_code == 200
        second = pool.chat(CODING, compress=False)
        assert second["provider"] == "groq"
        assert second["model"] == "openai/gpt-oss-120b"
        assert second["reply"] == "groq first"

        # Custom chain is tried first; built-in task defaults still fill in.
        pool.calls.clear()
        pool.script.extend([(500, None, "gemini down"), ok("groq default")])
        await client.put(
            "/api/router/combos/coding",
            json={"chain": [{"provider": "gemini", "model": "gemini-3.8-flash"}]},
        )
        fallback = pool.chat(CODING, compress=False)
        assert fallback["provider"] == "groq"
        assert fallback["model"] == "openai/gpt-oss-120b"
        assert fallback["reply"] == "groq default"

        # Strategy chips still win over the saved task chain.
        saved_chain = await client.put(
            "/api/router/combos/coding",
            json={"chain": [{"provider": "gemini", "model": "gemini-3.8-flash"}]},
        )
        assert saved_chain.status_code == 200
        pool.set_mode("priority")
        pool.calls.clear()
        pool.script.append(ok("priority pick"))
        by_priority = pool.chat(CODING, compress=False)
        assert by_priority["mode"] == "priority"
        assert by_priority["provider"] == "groq"
        assert by_priority["reply"] == "priority pick"
        pool.set_mode("task")

        reset = await client.delete("/api/router/combos/coding")
        assert reset.status_code == 200
        coding = next(item for item in reset.json()["tasks"] if item["id"] == "coding")
        assert coding["customized"] is False
        assert coding["chain"][0]["provider"] == "freellmapi"

        bad_task = await client.put(
            "/api/router/combos/nope", json={"chain": []}
        )
        assert bad_task.status_code == 422
        bad_model = await client.put(
            "/api/router/combos/coding",
            json={"chain": [{"provider": "groq", "model": "no-such-model"}]},
        )
        assert bad_model.status_code == 422
        bad_model_reset = await client.delete("/api/router/combos/nope")
        assert bad_model_reset.status_code == 422


def test_task_combos_are_saved_per_account(tmp_path) -> None:
    alice = make_pool(tmp_path, [ok("alice default")], name="alice")
    alice.add_key("Groq", "groq", "gsk_alice_key_123456789")
    alice.add_key("Gemini", "gemini", "gm_alice_key_123456789")
    bob = make_pool(tmp_path, [ok("bob default")], name="bob")
    bob.add_key("Groq", "groq", "gsk_bob_key_123456789")
    bob.add_key("Gemini", "gemini", "gm_bob_key_123456789")

    alice.set_task_combo(
        "coding", [{"provider": "gemini", "model": "gemini-3.8-flash"}]
    )
    alice_coding = next(item for item in alice.get_task_combos()["tasks"] if item["id"] == "coding")
    bob_coding = next(item for item in bob.get_task_combos()["tasks"] if item["id"] == "coding")
    assert alice_coding["customized"] is True
    assert bob_coding["customized"] is False
    assert bob.chat(CODING, compress=False)["provider"] == "groq"


# --------------------------------------------------------------- request log


@pytest.mark.anyio
async def test_request_log_records_routes_and_stats_filters(tmp_path, monkeypatch) -> None:
    database_path = setup_app_memory(monkeypatch, tmp_path)
    pool = make_pool(
        tmp_path,
        [(429, None, "slow down; retry after 30s"), ok("logged fallback", prompt=10, completion=5)],
        database_path=database_path,
    )
    pool.add_key("Groq", "groq", "gsk_log_groq_123456789")
    pool.add_key("Gemini", "gemini", "gm_log_key_123456789")
    app.dependency_overrides[get_key_pool] = lambda: pool
    app.dependency_overrides[get_current_user] = lambda: owner_user("owner")

    success = pool.chat(CODING, compress=False)
    assert success["reply"] == "logged fallback"

    failing = make_pool(
        tmp_path,
        [(500, None, "groq exploded"), (500, None, "gemini exploded")],
        name="failing-log",
        database_path=database_path,
    )
    failing.add_key("Groq", "groq", "gsk_log_fail_groq_123456")
    failing.add_key("Gemini", "gemini", "gm_log_fail_key_123456")
    with pytest.raises(Exception):
        failing.chat(MESSAGES, compress=False)

    # Add compression savings for the same account.
    day = datetime.now(timezone.utc).date().isoformat()
    with connect(database_path) as connection:
        connection.execute(
            "INSERT OR REPLACE INTO compression_usage_daily"
            " (user_id, day, mode, requests, tokens_before, tokens_after, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("owner", day, "light", 2, 1000, 700, datetime.now(timezone.utc).isoformat()),
        )
        connection.commit()

    async with make_client() as client:
        all_rows = await client.get("/api/router/requests")
        assert all_rows.status_code == 200, all_rows.text
        payload = all_rows.json()
        assert payload["total"] == 2
        assert len(payload["items"]) == 2
        newest, older = payload["items"]
        assert newest["status"] == "error"
        assert newest["provider"] == "gemini"
        assert newest["fallback_step"] == 2
        assert "every available key failed" in newest["error"].lower()
        assert older["status"] == "success"
        assert older["task"] == "coding"
        assert older["provider"] == "gemini"
        assert older["model"] == "gemini-3.5-flash-lite"
        assert older["tokens_in"] == 10 and older["tokens_out"] == 5
        assert older["latency_ms"] >= 0
        assert older["compressed_percent"] == 0
        assert older["fallback_step"] == 2
        assert older["error"] is None

        stats = payload["stats"]
        assert stats["requests"] == 2
        assert stats["successes"] == 1
        assert stats["errors"] == 1
        assert stats["success_rate"] == 50.0
        assert stats["avg_latency_ms"] >= 0
        assert stats["tokens_in"] == 10
        assert stats["tokens_out"] == 5
        assert stats["tokens_saved"] == 300
        assert stats["compression_percent"] == 30.0
        providers = {item["provider"]: item for item in stats["providers"]}
        assert providers["gemini"]["requests"] == 2
        assert providers["gemini"]["success_rate"] == 50.0
        assert providers["gemini"]["avg_latency_ms"] >= 0
        assert {item["id"] for item in payload["filters"]["providers"]} == {"gemini"}

        filtered = await client.get(
            "/api/router/requests", params={"status": "success", "provider": "gemini"}
        )
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 1
        assert filtered.json()["items"][0]["status"] == "success"
        assert filtered.json()["stats"]["requests"] == 2

        only_errors = await client.get("/api/router/requests", params={"status": "error"})
        assert only_errors.json()["total"] == 1
        assert only_errors.json()["items"][0]["status"] == "error"

        other_provider = await client.get(
            "/api/router/requests", params={"provider": "groq"}
        )
        assert other_provider.json()["total"] == 0
        assert other_provider.json()["items"] == []

        invalid_status = await client.get(
            "/api/router/requests", params={"status": "bogus"}
        )
        assert invalid_status.status_code == 422

        capped = await client.get("/api/router/requests", params={"limit": 500})
        assert capped.status_code == 422


def test_request_log_store_prunes_to_newest_rows(tmp_path) -> None:
    store = RequestLogStore(tmp_path / "logs.db")
    for index in range(1005):
        store.record(
            "owner",
            task="quick_chat",
            provider="groq",
            provider_name="Groq",
            model="llama-3.3-70b-versatile",
            status="success" if index % 2 == 0 else "error",
            error="short failure" if index % 2 else None,
            latency_ms=10 + index,
            tokens_in=2,
            tokens_out=3,
            fallback_step=1,
            created_at="2026-12-15T12:00:00+00:00",
        )
    listed = store.list("owner", limit=100)
    assert listed["total"] == 1000
    assert len(listed["items"]) == 100
    assert listed["items"][0]["latency_ms"] == 10 + 1004
    assert listed["items"][-1]["latency_ms"] == 10 + 905
    stats = store.stats("owner")
    assert stats["requests"] == 1000
    assert stats["successes"] == 500
    assert stats["success_rate"] == 50.0
    assert store.list("someone-else")["total"] == 0


# ----------------------------------------------------------------- sync apply


class FakeResponse:
    def __init__(self, *, data=None, text="", status_code=200):
        self._data = data
        self.text = text
        self.status_code = status_code

    def json(self):
        if self._data is None:
            raise ValueError("not json")
        return self._data


def fake_github(provider_ts: str):
    def fake_get(url, headers=None, timeout=None):
        if url.endswith("/commits/main"):
            return FakeResponse(
                data={"sha": "feedface123456", "commit": {"committer": {"date": "2026-12-15T10:00:00Z"}}}
            )
        if url.endswith("/releases/latest"):
            return FakeResponse(
                data={"tag_name": "v9.9.10", "name": "OmniRoute 9.9.10", "published_at": "2026-12-14T10:00:00Z"}
            )
        if url.endswith("src/shared/constants/providers/apikey/frontier-labs.ts"):
            return FakeResponse(text=provider_ts)
        if "/raw.githubusercontent.com/" in url:
            if url.endswith("docs/reference/PROVIDER_REFERENCE.md"):
                return FakeResponse(text="---\ntitle: Providers\nversion: 9.9.10\n---\n")
            if url.endswith("docs/reference/FREE_TIERS.md"):
                return FakeResponse(text="---\ntitle: Free Tiers\nversion: 9.9.10\n---\n")
            return FakeResponse(text="export const EMPTY = {};\n")
        return FakeResponse(status_code=404, text="404")

    return fake_get


def test_freellmapi_is_in_free_catalog_and_hosted_only() -> None:
    entry = oc.get_catalog_provider("freellmapi")
    assert entry is not None
    assert entry["name"] == "FreeLLMAPI"
    assert entry["tier"] == "free"
    assert entry["keyless"] is False
    assert entry["base_url"] == "https://freellmapi.co/v1"
    assert entry["key_url"] == "https://freellmapi.co/"
    assert entry["base_url_editable"] is True
    assert entry["allow_custom_models"] is True
    assert entry["fast_model"] in entry["models"]
    assert entry["smart_model"] in entry["models"]
    assert "glm-5.3:free" in entry["models"]
    assert "gpt-6.2-astra" in entry["models"]
    urlsplit(entry["key_url"])
    assert entry["source"] == "curated"
    errors = oc.validate_catalog(oc.effective_catalog())
    assert errors == []


def test_sync_flags_and_applies_base_url_models_limits_and_renames(tmp_path) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    provider_ts = """
export const APIKEY_PROVIDERS_FRONTIER = {
  openai: {
    id: "openai",
    name: "OpenAI (updated)",
    baseUrl: "https://api.openai.com/v2",
    models: ["gpt-5.4", "gpt-5.4-mini", "gpt-5.6"],
    freeLimits: { requestsPerMinute: 30, requestsPerDay: 200, tokensPerDay: 50000 },
    notice: { apiKeyUrl: "https://platform.openai.com/api-keys" },
  },
  groq: {
    id: "groq",
    name: "Groq",
    baseUrl: "https://api.groq.com/openai/v1",
    models: ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"],
  },
}
"""
    original_openai = json.loads(json.dumps(oc.BASE_BY_ID["openai"]))
    parsed = oc.parse_provider_ts(provider_ts)
    assert parsed[0]["free_limits"] == {
        "requests_per_minute": 30,
        "requests_per_day": 200,
        "tokens_per_day": 50000,
    }

    result = oc.sync_omniroute_catalog(
        catalog_path,
        get=fake_github(provider_ts),
        now="2026-12-15T12:00:00+00:00",
    )
    pending = {(item["id"], item["kind"]): item for item in result["pending"]}
    assert ("openai", "base_url_changed") in pending
    assert pending[("openai", "base_url_changed")]["candidate"]["base_url"] == (
        "https://api.openai.com/v2"
    )
    assert ("openai", "models_changed") in pending
    models_candidate = pending[("openai", "models_changed")]["candidate"]
    assert models_candidate["models"] == ["gpt-5.4", "gpt-5.4-mini", "gpt-5.6"]
    assert models_candidate["fast_model"] == "gpt-5.4-mini"
    assert models_candidate["smart_model"] == "gpt-5.4"
    assert "gpt-5.6" in models_candidate["added"]
    assert ("openai", "free_limits_changed") in pending
    assert pending[("openai", "free_limits_changed")]["candidate"]["free_limits"] == {
        "requests_per_minute": 30,
        "requests_per_day": 200,
        "tokens_per_day": 50000,
    }
    assert ("openai", "name_changed") in pending
    assert pending[("openai", "name_changed")]["candidate"]["name"] == "OpenAI (updated)"
    assert ("groq", "models_changed") in pending
    assert result["applyable_count"] == len(result["pending"])

    # Sync alone must not change anything visible.
    before = {item["id"]: item for item in oc.effective_catalog(catalog_path)}
    assert before["openai"]["base_url"] == original_openai["base_url"]
    assert before["openai"]["name"] == original_openai["name"]
    assert before["openai"]["models"] == original_openai["models"]
    assert "gpt-5.6" not in before["openai"]["models"]
    assert before["openai"].get("free_limits") == original_openai.get("free_limits")

    # Apply only openai changes with one call.
    applied = oc.apply_omniroute_updates(catalog_path, ["openai"])
    assert len(applied["applied_now"]) == 4
    assert {item["kind"] for item in applied["applied_now"]} == {
        "base_url_changed",
        "models_changed",
        "free_limits_changed",
        "name_changed",
    }
    after = {item["id"]: item for item in oc.effective_catalog(catalog_path)}
    assert after["openai"]["base_url"] == "https://api.openai.com/v2"
    assert after["openai"]["name"] == "OpenAI (updated)"
    assert after["openai"]["models"] == ["gpt-5.4", "gpt-5.4-mini", "gpt-5.6"]
    assert after["openai"]["fast_model"] == "gpt-5.4-mini"
    assert after["openai"]["smart_model"] == "gpt-5.4"
    assert after["openai"]["free_limits"] == {
        "requests_per_minute": 30,
        "requests_per_day": 200,
        "tokens_per_day": 50000,
    }
    # Curated base constants stay intact.
    assert oc.BASE_BY_ID["openai"]["base_url"] == original_openai["base_url"]
    assert oc.BASE_BY_ID["openai"]["name"] == original_openai["name"]
    assert oc.validate_catalog(list(after.values())) == []

    # The groq model update is still waiting for review.
    remaining = {(item["id"], item["kind"]) for item in applied["pending"]}
    assert ("groq", "models_changed") in remaining
    assert ("openai", "models_changed") not in remaining

    # Applying the remaining update changes only the listed models and keeps a
    # valid fast/smart model.
    applied_groq = oc.apply_omniroute_updates(catalog_path, ["groq"])
    assert [item["id"] for item in applied_groq["applied_now"]] == ["groq"]
    final = {item["id"]: item for item in oc.effective_catalog(catalog_path)}
    assert final["groq"]["models"] == ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"]
    assert final["groq"]["fast_model"] in final["groq"]["models"]
    assert final["groq"]["smart_model"] in final["groq"]["models"]
    assert oc.validate_catalog(list(final.values())) == []


def test_sync_apply_ignores_invalid_limits_and_models(tmp_path) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    state = oc._empty_sync_state()
    state["pending"] = [
        {
            "id": "groq",
            "name": "Groq",
            "kind": "free_limits_changed",
            "summary": "bad limits",
            "current": {},
            "candidate": {"free_limits": {"requests_per_minute": -5}},
            "applyable": True,
        },
        {
            "id": "groq",
            "name": "Groq",
            "kind": "models_changed",
            "summary": "empty models",
            "current": {},
            "candidate": {"models": []},
            "applyable": True,
        },
        {
            "id": "groq",
            "name": "Groq",
            "kind": "base_url_changed",
            "summary": "bad url",
            "current": {},
            "candidate": {"base_url": "http://localhost:1234"},
            "applyable": True,
        },
    ]
    oc.sync_state_path(catalog_path).parent.mkdir(parents=True, exist_ok=True)
    oc._write_sync_state(catalog_path, state)
    with pytest.raises(ValueError):
        oc.apply_omniroute_updates(catalog_path, ["groq"])
    after = {item["id"]: item for item in oc.effective_catalog(catalog_path)}
    assert after["groq"]["models"] == oc.BASE_BY_ID["groq"]["models"]
    assert after["groq"]["base_url"] == oc.BASE_BY_ID["groq"]["base_url"]
    assert oc.validate_catalog(list(after.values())) == []
