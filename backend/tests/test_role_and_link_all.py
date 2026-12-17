from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import get_user_store
from app.api.chat import get_gateway, get_memory_store, get_store
from app.api.status import get_status_gateway
from app.core.config import settings
from app.main import create_app
from app.services import link_all, nexus_router
from app.services.auth_store import LOCAL_USER_ID, UserStore
from app.services.chat_store import ChatStore
from app.services.memory_store import MemoryStore
from app.services.model_gateway import ModelGateway, ModelReply
from app.services.nexus_router import NexusRouter, get_key_pool, pool_for_user_id


class StubGateway:
    def reply(self, history, *, context=None, image=None):
        return ModelReply(text="Stub reply.", source="model")


def build_hosted(tmp_path: Path):
    app = create_app([], auth_required=True)
    app.state.setup_token = "test-setup-code"
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "accounts.db"
    app.state.database_path = str(database)
    store = ChatStore(database)
    memory = MemoryStore(database)
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_memory_store] = lambda: memory
    app.dependency_overrides[get_gateway] = lambda: StubGateway()
    app.dependency_overrides[get_status_gateway] = lambda: ModelGateway(
        base_url="", api_key="", model=""
    )
    app.dependency_overrides[get_user_store] = lambda: UserStore(database)
    return app, database


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def signup(client: AsyncClient, email: str, *, role: str | None = None) -> dict:
    body: dict[str, str] = {
        "email": email,
        "password": "a-good-password",
        "setup_token": "test-setup-code",
    }
    if role is not None:
        body["role"] = role
    response = await client.post("/api/auth/signup", json=body)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture(autouse=True)
def _isolated_pools(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "keys_path", str(tmp_path / "legacy-keys.json"))
    nexus_router._user_pools.clear()
    yield
    nexus_router._user_pools.clear()


def _task_map(pool: NexusRouter) -> dict[str, dict]:
    return {task["id"]: task for task in pool.get_task_combos()["tasks"]}


def _connected_providers(pool: NexusRouter) -> set[str]:
    catalog = pool.get_provider_catalog()
    return {
        provider["id"]
        for provider in catalog["providers"]
        if provider["state"] == "connected"
    }


@pytest.mark.anyio
async def test_signup_role_is_stored_and_sets_the_builder_starting_setup(tmp_path) -> None:
    app, _ = build_hosted(tmp_path)

    async with client_for(app) as client:
        created = await signup(client, "builder@example.com", role="builder")
        token = created["token"]
        me = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        )

    assert created["user"]["role"] == "builder"
    assert created["user"]["role_prompted"] is True
    assert me.status_code == 200
    assert me.json()["role"] == "builder"

    pool = pool_for_user_id(app, created["user"]["id"])
    tasks = _task_map(pool)
    assert tasks["coding"]["customized"] is True
    assert tasks["website"]["customized"] is True
    assert tasks["coding"]["chain"]
    assert tasks["website"]["chain"]
    assert all(step["connected"] for step in tasks["coding"]["chain"])
    assert all(step["connected"] for step in tasks["website"]["chain"])
    assert tasks["quick_chat"]["customized"] is False
    assert tasks["research"]["customized"] is False
    assert tasks["writing"]["customized"] is False

    connected = _connected_providers(pool)
    catalog = pool.get_provider_catalog()["providers"]
    keyless = {provider["id"] for provider in catalog if provider["keyless"]}
    paid = {
        provider["id"]
        for provider in catalog
        if provider["tier"] == "paid" and not provider["keyless"]
    }
    assert keyless <= connected
    assert not (paid & connected)


@pytest.mark.anyio
async def test_role_change_in_settings_updates_the_starting_chains(tmp_path) -> None:
    app, _ = build_hosted(tmp_path)

    async with client_for(app) as client:
        created = await signup(client, "changer@example.com", role="builder")
        headers = {"Authorization": f"Bearer {created['token']}"}
        changed = await client.patch(
            "/api/auth/me", json={"role": "caller"}, headers=headers
        )
        invalid = await client.patch(
            "/api/auth/me", json={"role": "manager"}, headers=headers
        )

    assert changed.status_code == 200
    assert changed.json()["role"] == "caller"
    assert changed.json()["role_prompted"] is True
    assert invalid.status_code == 422

    pool = pool_for_user_id(app, created["user"]["id"])
    tasks = _task_map(pool)
    assert tasks["quick_chat"]["customized"] is True
    assert tasks["research"]["customized"] is True
    assert tasks["writing"]["customized"] is True
    assert tasks["coding"]["customized"] is False
    assert tasks["website"]["customized"] is False
    for task_id in ("quick_chat", "research", "writing"):
        assert tasks[task_id]["chain"]
        assert all(step["connected"] for step in tasks[task_id]["chain"])


@pytest.mark.anyio
async def test_existing_account_gets_a_one_time_skippable_role_prompt(tmp_path) -> None:
    app, database = build_hosted(tmp_path)
    store = UserStore(database)
    store.sign_up("old@example.com", "a-good-password")

    async with client_for(app) as client:
        signed = await client.post(
            "/api/auth/signin",
            json={"email": "old@example.com", "password": "a-good-password"},
        )
        headers = {"Authorization": f"Bearer {signed.json()['token']}"}
        skipped = await client.patch(
            "/api/auth/me", json={"role_prompted": True}, headers=headers
        )
        again = await client.get("/api/auth/session", headers=headers)

    assert signed.status_code == 200
    assert signed.json()["user"]["role"] == ""
    assert signed.json()["user"]["role_prompted"] is False
    assert skipped.status_code == 200
    assert skipped.json()["role"] == ""
    assert skipped.json()["role_prompted"] is True
    assert again.json()["user"]["role_prompted"] is True


def test_link_all_lists_oauth_and_key_page_steps_and_tracks_progress(tmp_path) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})

    status = pool.get_link_all_status()
    assert status["total"] == len(link_all.LINK_PROVIDERS)
    assert status["counts"]["linked"] == 0
    assert status["counts"]["needs_key"] == status["total"]
    by_id = {step["id"]: step for step in status["steps"]}
    assert by_id["openrouter"]["method"] == "oauth"
    assert by_id["gemini"]["method"] == "key_page"
    assert by_id["gemini"]["key_url"].startswith("https://aistudio.google.com")
    assert "cloudflare" not in by_id
    assert status["oauth"]["openrouter"]["ready"] is True

    skipped = pool.skip_link_provider("gemini")
    assert {step["id"]: step for step in skipped["steps"]}["gemini"]["status"] == "skipped"
    assert skipped["counts"]["skipped"] == 1

    retried = pool.retry_link_provider("gemini")
    assert {step["id"]: step for step in retried["steps"]}["gemini"]["status"] == "needs_key"

    pool.mark_link_error("groq", "The key was rejected.")
    errored = pool.get_link_all_status()
    groq = {step["id"]: step for step in errored["steps"]}["groq"]
    assert groq["status"] == "error"
    assert groq["message"] == "The key was rejected."

    pool.clear_link_error("groq")
    assert {step["id"]: step for step in pool.get_link_all_status()["steps"]}["groq"][
        "status"
    ] == "needs_key"


@pytest.mark.anyio
async def test_link_all_key_step_saves_tests_skips_and_retries(tmp_path) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})
    app = create_app([], auth_required=False)
    app.dependency_overrides[get_key_pool] = lambda: pool
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(pool, "_ensure_live_models", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        pool,
        "_run_provider_test",
        lambda *args, **kwargs: {
            "worked": True,
            "error": None,
            "reply": "ok",
            "model": "gemini-2.5-flash",
            "latency_ms": 12,
            "tokens": 4,
        },
    )
    try:
        async with client_for(app) as client:
            initial = await client.get("/api/router/link-all")
            skipped = await client.post("/api/router/link-all/groq/skip")
            retried = await client.post("/api/router/link-all/groq/retry")
            saved = await client.post(
                "/api/router/link-all/gemini/key",
                json={"api_key": "AIza-test-key-1234567890"},
            )
            after = await client.get("/api/router/link-all")

            def fake_failed_connect(provider_id, api_key, *, label=None, **kwargs):
                provider = next(
                    item
                    for item in pool.get_provider_catalog()["providers"]
                    if item["id"] == provider_id
                )
                return {
                    "provider_id": provider_id,
                    "provider": provider,
                    "worked": False,
                    "error": "The provider rejected the key.",
                    "reply": None,
                    "model": "llama-3.3-70b-versatile",
                    "model_count": 1,
                    "live_model_count": 1,
                    "latency_ms": 20,
                    "tokens": 0,
                    "message": "Groq failed the test: The provider rejected the key.",
                }

            monkeypatch.setattr(pool, "connect_catalog_provider", fake_failed_connect)
            failed = await client.post(
                "/api/router/link-all/groq/key",
                json={"api_key": "gsk-test-key-1234567890"},
            )
            pool.add_key("Groq retry", "groq", "gsk-retry-key-1234567890")
            monkeypatch.setattr(
                pool,
                "test_catalog_provider",
                lambda provider_id: {"worked": True, "error": None, "message": "ok"},
            )
            retried_failed = await client.post("/api/router/link-all/groq/retry")
    finally:
        monkeypatch.undo()

    assert initial.status_code == 200
    assert initial.json()["total"] == len(link_all.LINK_PROVIDERS)
    assert skipped.status_code == 200
    assert {s["id"]: s for s in skipped.json()["steps"]}["groq"]["status"] == "skipped"
    assert retried.status_code == 200
    assert {s["id"]: s for s in retried.json()["steps"]}["groq"]["status"] == "needs_key"

    assert saved.status_code == 200
    assert saved.json()["action"]["worked"] is True
    gemini = {s["id"]: s for s in saved.json()["link_all"]["steps"]}["gemini"]
    assert gemini["status"] == "linked"
    assert gemini["masked_key"] and "AIza-test-key-1234567890" not in saved.text
    assert {s["id"]: s for s in after.json()["steps"]}["gemini"]["status"] == "linked"

    assert failed.status_code == 200
    assert failed.json()["action"]["worked"] is False
    groq_failed = {s["id"]: s for s in failed.json()["link_all"]["steps"]}["groq"]
    assert groq_failed["status"] == "error"
    assert "rejected" in groq_failed["message"].lower()

    assert retried_failed.status_code == 200
    groq_retried = {s["id"]: s for s in retried_failed.json()["steps"]}["groq"]
    assert groq_retried["status"] == "linked"


@pytest.mark.anyio
async def test_openrouter_oauth_start_and_callback_create_and_test_a_key(
    tmp_path, monkeypatch
) -> None:
    app, database = build_hosted(tmp_path)
    async with client_for(app) as client:
        created = await signup(client, "oauth@example.com", role="builder")
    token = created["token"]
    user_id = created["user"]["id"]
    pool = pool_for_user_id(app, user_id)
    captured: dict[str, str] = {}

    def fake_complete(provider_id: str, api_key: str, *, label: str | None = None):
        captured["provider"] = provider_id
        captured["key"] = api_key
        captured["label"] = label or ""
        return {"action": {"worked": True}, "link_all": pool.get_link_all_status()}

    monkeypatch.setattr(pool, "complete_link_key", fake_complete)
    monkeypatch.setattr(
        link_all,
        "exchange_openrouter_code",
        lambda code, verifier: f"sk-or-v1-{code}-{verifier[:8]}",
    )

    async with client_for(app) as client:
        headers = {"Authorization": f"Bearer {token}"}
        started = await client.post(
            "/api/router/link-all/oauth/openrouter/start",
            json={"return_url": "https://nexus-web-guvo.onrender.com/router"},
            headers=headers,
        )
        gemini_start = await client.post(
            "/api/router/link-all/oauth/gemini/start",
            json={"return_url": "https://nexus-web-guvo.onrender.com/router"},
            headers=headers,
        )
        assert started.status_code == 200, started.text
        authorize = urlsplit(started.json()["authorize_url"])
        query = parse_qs(authorize.query)
        state = query["state"][0]
        assert authorize.netloc == "openrouter.ai"
        assert query["code_challenge_method"] == ["S256"]
        assert query["callback_url"][0].endswith(
            "/api/router/link-all/oauth/openrouter/callback"
        )
        assert query["code_challenge"][0]
        assert started.json()["state"] == state

        callback = await client.get(
            "/api/router/link-all/oauth/openrouter/callback",
            params={"code": "real-code", "state": state},
            follow_redirects=False,
        )
        completed = await client.post(
            "/api/router/link-all/oauth/openrouter/complete",
            json={"state": state, "code": "real-code"},
            headers=headers,
        )
        reused = await client.post(
            "/api/router/link-all/oauth/openrouter/complete",
            json={"state": state, "code": "real-code"},
            headers=headers,
        )
        replayed_callback = await client.get(
            "/api/router/link-all/oauth/openrouter/callback",
            params={"code": "real-code", "state": state},
            follow_redirects=False,
        )

    assert gemini_start.status_code == 409
    assert callback.status_code == 303
    location = callback.headers["location"]
    assert location.startswith("https://nexus-web-guvo.onrender.com/?")
    callback_query = parse_qs(urlsplit(location).query)
    assert callback_query["link_all"] == ["openrouter"]
    assert callback_query["oauth_state"] == [state]
    assert callback_query["oauth_code"] == ["real-code"]
    assert completed.status_code == 200, completed.text
    assert captured["provider"] == "openrouter"
    assert captured["key"].startswith("sk-or-v1-real-code-")
    assert captured["label"] == "OpenRouter (OAuth)"
    assert reused.status_code == 400
    assert replayed_callback.status_code == 303
    assert "link_status=error" in replayed_callback.headers["location"]

    with closing(sqlite3.connect(database)) as connection:
        remaining = connection.execute("SELECT COUNT(*) FROM oauth_states").fetchone()[0]
    assert remaining == 0


@pytest.mark.anyio
async def test_openrouter_oauth_callback_records_a_failed_test(tmp_path, monkeypatch) -> None:
    app, _ = build_hosted(tmp_path)
    async with client_for(app) as client:
        created = await signup(client, "oauth-fail@example.com", role="both")
    pool = pool_for_user_id(app, created["user"]["id"])
    monkeypatch.setattr(
        pool,
        "complete_link_key",
        lambda provider_id, api_key, *, label=None: {
            "action": {"worked": False, "error": "The new key failed the test."},
            "link_all": pool.get_link_all_status(),
        },
    )
    monkeypatch.setattr(
        link_all, "exchange_openrouter_code", lambda code, verifier: "sk-or-v1-failing-key"
    )

    async with client_for(app) as client:
        headers = {"Authorization": f"Bearer {created['token']}"}
        started = await client.post(
            "/api/router/link-all/oauth/openrouter/start",
            json={"return_url": "https://nexus-web-guvo.onrender.com/router"},
            headers=headers,
        )
        state = parse_qs(urlsplit(started.json()["authorize_url"]).query)["state"][0]
        callback = await client.get(
            "/api/router/link-all/oauth/openrouter/callback",
            params={"code": "code", "state": state},
            follow_redirects=False,
        )
        completed = await client.post(
            "/api/router/link-all/oauth/openrouter/complete",
            json={"state": state, "code": "code"},
            headers=headers,
        )
        status = await client.get("/api/router/link-all", headers=headers)

    assert callback.status_code == 303
    assert "oauth_state=" in callback.headers["location"]
    assert completed.status_code == 400
    assert "failed the test" in completed.text.lower()
    openrouter = {s["id"]: s for s in status.json()["steps"]}["openrouter"]
    assert openrouter["status"] == "error"
    assert "failed the test" in openrouter["message"].lower()


@pytest.mark.anyio
async def test_openrouter_oauth_binds_state_to_user_and_safe_return_url(
    tmp_path, monkeypatch
) -> None:
    app, _ = build_hosted(tmp_path)
    async with client_for(app) as client:
        alice = await signup(client, "oauth-alice@example.com", role="builder")
        bob = await signup(client, "oauth-bob@example.com", role="builder")
    pool = pool_for_user_id(app, alice["user"]["id"])
    captured: list[str] = []
    monkeypatch.setattr(
        pool,
        "complete_link_key",
        lambda provider_id, api_key, *, label=None: (
            captured.append(api_key)
            or {"action": {"worked": True}, "link_all": pool.get_link_all_status()}
        ),
    )
    monkeypatch.setattr(
        link_all, "exchange_openrouter_code", lambda code, verifier: "sk-or-v1-safe-key"
    )
    headers_a = {"Authorization": f"Bearer {alice['token']}"}
    headers_b = {"Authorization": f"Bearer {bob['token']}"}

    async with client_for(app) as browser:
        invalid = await browser.get(
            "/api/router/link-all/oauth/openrouter/callback",
            params={"code": "code", "state": "not-a-real-state"},
            follow_redirects=False,
        )
        assert invalid.status_code == 303
        assert invalid.headers["location"].startswith(
            "https://nexus-web-guvo.onrender.com/?"
        )
        assert "link_status=error" in invalid.headers["location"]

        started = await browser.post(
            "/api/router/link-all/oauth/openrouter/start",
            json={"return_url": "https://evil.example/router"},
            headers=headers_a,
        )
        state = started.json()["state"]
        callback = await browser.get(
            "/api/router/link-all/oauth/openrouter/callback",
            params={"code": "code", "state": state},
            follow_redirects=False,
        )
        assert callback.status_code == 303
        assert callback.headers["location"].startswith(
            "https://nexus-web-guvo.onrender.com/?"
        )
        assert "evil.example" not in callback.headers["location"]

        # Another signed-in account cannot finish Alice's state.
        stolen = await browser.post(
            "/api/router/link-all/oauth/openrouter/complete",
            json={"state": state, "code": "code"},
            headers=headers_b,
        )
        assert stolen.status_code == 400
        assert captured == []

        # The allowed origin is normalized to its root.
        second = await browser.post(
            "/api/router/link-all/oauth/openrouter/start",
            json={"return_url": "https://nexus-web-guvo.onrender.com/router"},
            headers=headers_a,
        )
        state2 = second.json()["state"]
        callback2 = await browser.get(
            "/api/router/link-all/oauth/openrouter/callback",
            params={"code": "code2", "state": state2},
            follow_redirects=False,
        )
        assert callback2.status_code == 303
        assert callback2.headers["location"].startswith(
            "https://nexus-web-guvo.onrender.com/?"
        )
        query2 = parse_qs(urlsplit(callback2.headers["location"]).query)
        assert query2["oauth_state"] == [state2]
        assert query2["oauth_code"] == ["code2"]
        completed = await browser.post(
            "/api/router/link-all/oauth/openrouter/complete",
            json={"state": state2, "code": "code2"},
            headers=headers_a,
        )

    assert completed.status_code == 200, completed.text
    assert captured == ["sk-or-v1-safe-key"]


@pytest.mark.anyio
async def test_existing_hosted_custom_chain_survives_pool_rebuild(tmp_path) -> None:
    app, _ = build_hosted(tmp_path)
    async with client_for(app) as client:
        created = await signup(client, "kept-chain@example.com", role="builder")
    user_id = created["user"]["id"]
    pool = pool_for_user_id(app, user_id)
    pool.set_task_combo("coding", [{"provider": "pollinations", "model": "openai"}])
    state = pool._read()
    state["role_setup"] = ""
    pool._write(state)

    nexus_router._user_pools.clear()
    rebuilt = pool_for_user_id(app, user_id)
    coding = _task_map(rebuilt)["coding"]
    assert coding["customized"] is True
    assert [step["provider"] for step in coding["chain"]] == ["pollinations"]
    assert rebuilt._read().get("role_setup") == ""


def test_local_owner_gets_the_both_role_starting_setup(tmp_path) -> None:
    app = create_app([], auth_required=False)
    app.state.keys_dir = str(tmp_path / "keys")
    database = tmp_path / "local.db"
    app.state.database_path = str(database)
    UserStore(database)

    pool = pool_for_user_id(app, LOCAL_USER_ID)
    tasks = _task_map(pool)
    for task_id in ("coding", "website", "quick_chat", "research", "writing"):
        assert tasks[task_id]["customized"] is True
        assert tasks[task_id]["chain"]
        assert all(step["connected"] for step in tasks[task_id]["chain"])
    connected = _connected_providers(pool)
    catalog = pool.get_provider_catalog()["providers"]
    keyless = {provider["id"] for provider in catalog if provider["keyless"]}
    assert keyless <= connected
    assert pool._read().get("role_setup") == "both"
