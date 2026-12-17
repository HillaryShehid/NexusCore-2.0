"""Tests for the hosted provider catalog, connect flow and OmniRoute sync."""

from __future__ import annotations

import json
from urllib.parse import urlsplit

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.auth import AuthUser, get_current_user
from app.db import connect
from app.main import app
from app.services import omniroute_catalog as oc
from app.services.auth_store import UserStore
from app.services.key_store import DatabaseKeyStore
from app.services.key_vault import MAGIC, EncryptedKeyCodec
from app.services.nexus_router import NexusRouter, RouterError, get_key_pool

MESSAGES = [{"role": "user", "content": "Hello"}]
SECRET = "test-router-catalog-secret-long-enough"


def ok(text: str = "OK", tokens: int = 4):
    return (
        200,
        {"choices": [{"message": {"content": text}}], "usage": {"total_tokens": tokens}},
        None,
    )


class FakeCatalogRouter(NexusRouter):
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


class FakeResponse:
    def __init__(self, *, data=None, text="", status_code=200):
        self._data = data
        self.text = text
        self.status_code = status_code

    def json(self):
        if self._data is None:
            raise ValueError("not json")
        return self._data


def make_router(tmp_path, script=None, *, keyless=False) -> FakeCatalogRouter:
    return FakeCatalogRouter(
        tmp_path / "keys.json",
        script,
        env={},
        catalog_file=tmp_path / "free_catalog.json",
        keyless=keyless,
    )


def catalog_provider(catalog: dict, provider_id: str) -> dict:
    return next(item for item in catalog["providers"] if item["id"] == provider_id)


# --------------------------------------------------------------- catalog data


def test_catalog_integrity_groups_and_key_urls() -> None:
    providers = oc.effective_catalog()
    errors = oc.validate_catalog(providers)
    assert errors == []

    groups = oc.catalog_groups(providers)
    assert [group["title"] for group in groups] == [
        "Ready with one click (no key)",
        "Free tier — add a key",
        "Paid — add a key",
    ]
    counts = {
        tier: sum(1 for item in providers if item["tier"] == tier)
        for tier in oc.GROUP_ORDER
    }
    assert counts == {"keyless": 4, "free": 12, "paid": 7}
    assert {item["id"] for item in providers if item["keyless"]} == {
        "pollinations",
        "aihorde",
        "kilo",
        "ovh",
    }

    for provider in providers:
        assert provider["name"]
        assert "http" not in provider["name"].lower()
        if provider["keyless"]:
            assert provider["key_url"] is None
            assert provider["base_url"].startswith("https://")
        else:
            url = urlsplit(provider["key_url"])
            assert url.scheme == "https"
            assert url.netloc
            assert provider["key_url"].strip() == provider["key_url"]
            assert provider["base_url"].startswith("https://")
        assert not any(ord(character) > 0x1F000 for character in provider["name"])


def test_catalog_excludes_web_cookie_oauth_cli_and_local_types() -> None:
    assert {"web_cookie", "oauth_subscription", "cli", "local_install"} <= set(
        oc.EXCLUDED_KINDS
    )
    catalog_ids = {item["id"] for item in oc.effective_catalog()}
    assert catalog_ids.isdisjoint(set(oc.EXCLUDED_PROVIDER_IDS))
    assert not catalog_ids & {
        "ollama",
        "lm-studio",
        "duckduckgo-web",
        "cloudflare-playground",
        "devin-cli-agentic",
        "auggie",
        "xai-oauth",
        "anthropic",
    }
    assert "hosted" in oc.HOSTED_ONLY_RULE.lower()
    assert "web-cookie" in oc.HOSTED_ONLY_RULE.lower()
    assert "oauth" in oc.HOSTED_ONLY_RULE.lower()
    assert "local" in oc.HOSTED_ONLY_RULE.lower()

    parsed = oc.parse_provider_ts(
        """
export const SAMPLE = {
  localcli: { id: "localcli", name: "Local CLI", noAuth: true, isLocalCli: true, serviceKinds: ["llm"] },
  browser: { id: "browser", name: "Browser Web", noAuth: true, browserBacked: true, serviceKinds: ["llm"] },
  hosted: { id: "hosted", name: "Hosted Keyless", noAuth: true, serviceKinds: ["llm"], baseUrl: "https://api.hosted.example/v1" },
  subscribed: { id: "subscribed", name: "Subscription", serviceKinds: ["llm"], subscriptionRisk: true },
}
"""
    )
    by_id = {item["id"]: item for item in parsed}
    assert oc._eligible_new_provider(by_id["localcli"]) is False
    assert oc._eligible_new_provider(by_id["browser"]) is False
    assert oc._eligible_new_provider(by_id["subscribed"]) is False
    assert oc._eligible_new_provider(by_id["hosted"]) is True


def test_keyless_fallback_still_answers_when_nothing_is_connected(tmp_path) -> None:
    pool = make_router(tmp_path, [ok("Fallback reply")], keyless=True)
    catalog = pool.get_provider_catalog()
    assert catalog_provider(catalog, "pollinations")["state"] == "connected"
    assert catalog_provider(catalog, "aihorde")["state"] == "not_connected"

    result = pool.chat(MESSAGES, compress=False)

    assert result["provider"] == "pollinations"
    assert result["reply"] == "Fallback reply"
    assert pool.get_dashboard_stats()["total_keys"] == 0


def test_removing_pollinations_disables_the_fallback_until_enabled_again(tmp_path) -> None:
    pool = make_router(tmp_path, [ok("Fallback reply"), ok("Back again")], keyless=True)
    assert catalog_provider(pool.get_provider_catalog(), "pollinations")["state"] == "connected"

    removed = pool.remove_catalog_provider("pollinations")
    assert removed["disabled_keyless"] is True
    assert removed["provider"]["state"] == "not_connected"
    assert catalog_provider(pool.get_provider_catalog(), "pollinations")["state"] == "not_connected"
    assert pool.get_dashboard_stats()["keyless"] == []
    with pytest.raises(RouterError, match="empty"):
        pool.chat(MESSAGES, compress=False)

    reopened = make_router(tmp_path, [ok("Back again")], keyless=True)
    assert catalog_provider(reopened.get_provider_catalog(), "pollinations")["state"] == "not_connected"
    with pytest.raises(RouterError, match="empty"):
        reopened.chat(MESSAGES, compress=False)

    enabled = reopened.enable_keyless_provider("pollinations")
    assert enabled["provider"]["state"] == "connected"
    assert catalog_provider(reopened.get_provider_catalog(), "pollinations")["state"] == "connected"
    routed = reopened.chat(MESSAGES, compress=False)
    assert routed["provider"] == "pollinations"
    assert routed["reply"] == "Back again"


# ---------------------------------------------------------- connect/remove flow


def test_connect_tests_key_marks_working_and_remove_clears_it(tmp_path) -> None:
    pool = make_router(tmp_path, [ok("OK", 2)])
    key = "gsk_catalog_secret_123456789"
    result = pool.connect_catalog_provider("groq", key)

    assert result["worked"] is True
    assert result["error"] is None
    assert result["provider"]["state"] == "connected"
    assert result["provider"]["working"] is True
    assert result["provider"]["masked_key"] == "gsk_…6789"
    assert key not in json.dumps(result)

    catalog = pool.get_provider_catalog()
    groq = catalog_provider(catalog, "groq")
    assert groq["state"] == "connected"
    assert groq["working"] is True
    assert key not in json.dumps(catalog)
    assert pool.get_dashboard_stats()["total_keys"] == 1

    # The connected key is in the pool that normal auto-routing uses.
    pool.script = [ok("Routed", 5)]
    routed = pool.chat(MESSAGES, compress=False)
    assert routed["provider"] == "groq"
    assert routed["reply"] == "Routed"
    assert pool.calls[-1]["api_key"] == key

    removed = pool.remove_catalog_provider("groq")
    assert removed["removed_keys"] == 1
    assert removed["provider"]["state"] == "not_connected"
    assert pool.get_dashboard_stats()["total_keys"] == 0
    assert catalog_provider(pool.get_provider_catalog(), "groq")["state"] == "not_connected"


def test_failed_connect_is_marked_error_with_reason_and_can_be_removed(tmp_path) -> None:
    pool = make_router(tmp_path, [(401, None, "That key was rejected.")])
    key = "sk_broken_secret_987654321"
    result = pool.connect_catalog_provider("openai", key)

    assert result["worked"] is False
    assert result["error"] == "That key was rejected."
    assert result["provider"]["state"] == "error"
    assert result["provider"]["last_error"] == "That key was rejected."
    assert result["provider"]["masked_key"] == "sk_b…4321"
    assert key not in json.dumps(result)

    catalog = pool.get_provider_catalog()
    provider = catalog_provider(catalog, "openai")
    assert provider["state"] == "error"
    assert provider["last_error"] == "That key was rejected."
    assert key not in json.dumps(catalog)

    removed = pool.remove_catalog_provider("openai")
    assert removed["removed_keys"] == 1
    assert removed["provider"]["state"] == "not_connected"


def test_keyless_enable_uses_no_key_persists_and_routes(tmp_path) -> None:
    pool = make_router(tmp_path, [ok()])
    catalog = pool.get_provider_catalog()
    assert catalog_provider(catalog, "aihorde")["state"] == "not_connected"

    enabled = pool.enable_keyless_provider("aihorde")
    assert enabled["worked"] is True
    assert enabled["provider"]["state"] == "connected"
    assert enabled["provider"]["keyless"] is True
    assert pool.get_dashboard_stats()["total_keys"] == 0

    state = json.loads((tmp_path / "keys.json").read_text("utf-8"))
    assert state["keyless_providers"] == ["aihorde"]

    reopened = make_router(tmp_path, [ok("Horde reply")])
    reopened.catalog_file = pool.catalog_file
    assert catalog_provider(reopened.get_provider_catalog(), "aihorde")["state"] == "connected"
    routed = reopened.chat(MESSAGES, compress=False)
    assert routed["provider"] == "aihorde"
    assert routed["reply"] == "Horde reply"
    assert reopened.calls[0]["api_key"] == "0000000000"
    assert reopened.calls[0]["model"] == "koboldcpp/Apertus-v1.5-8B"

    with pytest.raises(ValueError, match="keyless"):
        reopened.add_key("No key", "aihorde", "some_key_12345678")

    removed = reopened.remove_catalog_provider("aihorde")
    assert removed["disabled_keyless"] is True
    assert removed["provider"]["state"] == "not_connected"
    with pytest.raises(RouterError, match="empty"):
        reopened.chat(MESSAGES, compress=False)


# --------------------------------------------------------------- user isolation


def test_two_accounts_have_isolated_encrypted_provider_keys(tmp_path) -> None:
    database = tmp_path / "nexus.db"
    store = UserStore(database)
    alice = store.sign_up("alice@example.com", "alice-password")
    bob = store.sign_up("bob@example.com", "bob-password")
    codec = EncryptedKeyCodec(SECRET)
    alice_key = "gsk_alice_private_key_123456"
    bob_key = "gsk_bob_private_key_987654"

    alice_pool = FakeCatalogRouter(
        None,
        [ok()],
        store=DatabaseKeyStore(database, alice.id, codec),
        env={},
        catalog_file=tmp_path / "free_catalog.json",
    )
    bob_pool = FakeCatalogRouter(
        None,
        [ok()],
        store=DatabaseKeyStore(database, bob.id, codec),
        env={},
        catalog_file=tmp_path / "free_catalog.json",
    )

    connected = alice_pool.connect_catalog_provider("groq", alice_key)
    assert connected["worked"] is True

    # Bob sees no connected provider and cannot remove Alice's key.
    bob_catalog = bob_pool.get_provider_catalog()
    assert catalog_provider(bob_catalog, "groq")["state"] == "not_connected"
    assert alice_key not in json.dumps(bob_catalog)
    assert bob_pool.get_dashboard_stats()["total_keys"] == 0
    assert bob_pool.remove_catalog_provider("groq")["removed_keys"] == 0

    assert catalog_provider(alice_pool.get_provider_catalog(), "groq")["state"] == "connected"
    assert DatabaseKeyStore(database, alice.id, codec).read()["keys"][0]["api_key"] == alice_key

    # Bob's own key does not replace or expose Alice's key.
    assert bob_pool.connect_catalog_provider("groq", bob_key)["worked"] is True
    assert DatabaseKeyStore(database, alice.id, codec).read()["keys"][0]["api_key"] == alice_key
    assert DatabaseKeyStore(database, bob.id, codec).read()["keys"][0]["api_key"] == bob_key
    assert alice_key not in json.dumps(bob_pool.get_provider_catalog())
    assert bob_key not in json.dumps(alice_pool.get_provider_catalog())

    with connect(database) as connection:
        rows = connection.execute(
            "SELECT user_id, payload FROM provider_key_pools ORDER BY user_id"
        ).fetchall()
    assert {row["user_id"] for row in rows} == {alice.id, bob.id}
    for row in rows:
        payload = bytes(row["payload"])
        assert payload.startswith(MAGIC)
        assert alice_key.encode() not in payload
        assert bob_key.encode() not in payload

    assert bob_pool.remove_catalog_provider("groq")["removed_keys"] == 1
    assert catalog_provider(bob_pool.get_provider_catalog(), "groq")["state"] == "not_connected"
    assert catalog_provider(alice_pool.get_provider_catalog(), "groq")["state"] == "connected"


# ------------------------------------------------------------------ sync diff


def _fake_github(provider_ts: str, noauth_ts: str = ""):
    def fake_get(url, headers=None, timeout=None):
        if url.endswith("/commits/main"):
            return FakeResponse(
                data={
                    "sha": "abc123newcommit456",
                    "commit": {"committer": {"date": "2026-12-15T10:00:00Z"}},
                }
            )
        if url.endswith("/releases/latest"):
            return FakeResponse(
                data={
                    "tag_name": "v9.9.9",
                    "name": "OmniRoute 9.9.9",
                    "published_at": "2026-12-14T10:00:00Z",
                }
            )
        if url.endswith("src/shared/constants/providers/apikey/frontier-labs.ts"):
            return FakeResponse(text=provider_ts)
        if url.endswith("src/shared/constants/providers/noauth.ts"):
            return FakeResponse(text=noauth_ts)
        if "/raw.githubusercontent.com/" in url:
            if url.endswith("docs/reference/PROVIDER_REFERENCE.md"):
                return FakeResponse(
                    text='---\ntitle: "Provider Reference"\nversion: 9.9.9\n---\nTotal providers: **999**\n'
                )
            if url.endswith("docs/reference/FREE_TIERS.md"):
                return FakeResponse(text='---\ntitle: "Free Tiers"\nversion: 9.9.9\n---\n')
            return FakeResponse(text="export const EMPTY = {};\n")
        return FakeResponse(status_code=404, text="404")

    return fake_get


PROVIDER_TS = """
export const APIKEY_PROVIDERS_FRONTIER = {
  openai: {
    id: "openai",
    name: "OpenAI",
    hasFree: true,
    freeNote: "Now with a free tier",
    notice: { text: "Use the new key page.", apiKeyUrl: "https://platform.openai.com/new-keys" },
  },
  groq: {
    id: "groq",
    name: "Groq",
    hasFree: false,
    freeNote: "Free plan retired",
  },
  gemini: {
    id: "gemini",
    name: "Gemini (Google AI Studio)",
    hasFree: true,
  },
  newlab: {
    id: "newlab",
    name: "New Lab",
    hasFree: false,
    baseUrl: "https://api.newlab.example/v1",
    defaultModel: "newlab-model-1",
    notice: { apiKeyUrl: "https://newlab.example/keys" },
  },
  badnew: {
    id: "badnew",
    name: "Bad New",
    hasFree: false,
  },
  webby: {
    id: "webby",
    name: "Webby",
    noAuth: true,
    browserBacked: true,
    hasFree: true,
  },
  cliagent: {
    id: "cliagent",
    name: "CLI Agent",
    noAuth: true,
    isLocalCli: true,
  },
  localprofile: {
    id: "localprofile",
    name: "Local Profile",
    noAuth: true,
    serviceKinds: ["llm"],
    authHint: "Reads the local MiniMax Code profile on this machine.",
  },
  videokeyless: {
    id: "videokeyless",
    name: "Video Keyless",
    noAuth: true,
    serviceKinds: ["video"],
  },
  incomplete: {
    id: "incomplete",
    name: "Incomplete New",
    hasFree: false,
    notice: { text: "No routing config yet.", apiKeyUrl: "https://incomplete.example/keys" },
  },
  hinted: {
    id: "hinted",
    name: "Hinted AI",
    hasFree: false,
    authHint: "Create an API key at https://hinted.example/dashboard/api-keys, then paste it.",
    apiHint: "OpenAI-compatible base URL: https://api.hinted.example/v1. Models vary.",
  },
}
"""

NOAUTH_TS = """
export const NOAUTH_PROVIDERS = {
  newkeyless: {
    id: "newkeyless",
    name: "New Keyless",
    noAuth: true,
    serviceKinds: ["llm"],
    hasFree: true,
    baseUrl: "https://api.newkeyless.example/v1",
    defaultModel: "free-model-1",
    freeNote: "No key needed.",
  },
}
"""


def test_sync_diff_flags_changes_and_never_overwrites_curated_entries(tmp_path) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    original_openai_url = oc.BASE_BY_ID["openai"]["key_url"]
    original_groq_tier = oc.BASE_BY_ID["groq"]["tier"]

    result = oc.sync_omniroute_catalog(
        catalog_path,
        get=_fake_github(PROVIDER_TS, NOAUTH_TS),
        now="2026-12-15T12:00:00+00:00",
    )

    assert result["last_checked_at"] == "2026-12-15T12:00:00+00:00"
    assert result["source_commit"] == "abc123newcommit456"
    assert result["source_tag"] == "v9.9.9"
    assert result["docs"]["PROVIDER_REFERENCE.md"]["total_providers"] == 999
    pending = {(item["id"], item["kind"]): item for item in result["pending"]}
    assert ("openai", "key_url_changed") in pending
    assert pending[("openai", "key_url_changed")]["candidate"]["key_url"] == (
        "https://platform.openai.com/new-keys"
    )
    assert ("openai", "free_tier_changed") in pending
    assert pending[("openai", "free_tier_changed")]["candidate"]["tier"] == "free"
    assert ("groq", "free_tier_changed") in pending
    assert pending[("groq", "free_tier_changed")]["candidate"]["tier"] == "paid"
    assert ("gemini", "name_changed") in pending
    assert ("newlab", "new_provider") in pending
    assert pending[("newlab", "new_provider")]["applyable"] is True
    assert pending[("newlab", "new_provider")]["candidate"]["key_url"] == (
        "https://newlab.example/keys"
    )
    assert ("badnew", "new_provider") in pending
    assert pending[("badnew", "new_provider")]["applyable"] is False
    assert ("newkeyless", "new_provider") in pending
    assert pending[("newkeyless", "new_provider")]["candidate"]["keyless"] is True
    assert ("webby", "new_provider") not in pending
    assert ("cliagent", "new_provider") not in pending
    assert ("localprofile", "new_provider") not in pending
    assert ("videokeyless", "new_provider") not in pending
    assert ("incomplete", "new_provider") in pending
    assert pending[("incomplete", "new_provider")]["applyable"] is False
    assert "Needs manual review" in pending[("incomplete", "new_provider")]["summary"]
    assert pending[("hinted", "new_provider")]["applyable"] is False
    assert pending[("hinted", "new_provider")]["candidate"]["key_url"] == (
        "https://hinted.example/dashboard/api-keys"
    )
    assert pending[("hinted", "new_provider")]["candidate"]["base_url"] == (
        "https://api.hinted.example/v1"
    )

    # Sync alone must not change the curated catalog.
    assert oc.BASE_BY_ID["openai"]["key_url"] == original_openai_url
    assert oc.BASE_BY_ID["groq"]["tier"] == original_groq_tier
    before = {item["id"]: item for item in oc.effective_catalog(catalog_path)}
    assert before["openai"]["key_url"] == original_openai_url
    assert before["groq"]["tier"] == original_groq_tier
    assert "newlab" not in before

    saved = json.loads(oc.sync_state_path(catalog_path).read_text("utf-8"))
    assert saved["source_commit"] == "abc123newcommit456"
    assert saved["pending"]

    with pytest.raises(ValueError, match="manual review"):
        oc.apply_omniroute_updates(catalog_path, ["badnew"])

    applied = oc.apply_omniroute_updates(
        catalog_path, ["openai", "gemini", "newlab", "newkeyless"]
    )
    assert len(applied["applied_now"]) == 5  # key URL + tier for openai, name, 2 new providers
    after = {item["id"]: item for item in oc.effective_catalog(catalog_path)}
    assert after["openai"]["key_url"] == "https://platform.openai.com/new-keys"
    assert after["openai"]["tier"] == "free"
    assert after["groq"]["tier"] == original_groq_tier
    assert after["gemini"]["name"] == "Gemini (Google AI Studio)"
    assert after["newlab"]["key_url"] == "https://newlab.example/keys"
    assert after["newlab"]["base_url"] == "https://api.newlab.example/v1"
    assert after["newlab"]["models"] == ["newlab-model-1"]
    assert after["newkeyless"]["keyless"] is True
    assert after["newkeyless"]["key_url"] is None
    # Curated base constants remain untouched after applying.
    assert oc.BASE_BY_ID["openai"]["key_url"] == original_openai_url
    assert oc.BASE_BY_ID["groq"]["tier"] == original_groq_tier
    assert "newlab" not in oc.BASE_BY_ID
    assert oc.validate_catalog(list(after.values())) == []
    remaining = {(item["id"], item["kind"]) for item in applied["pending"]}
    assert ("groq", "free_tier_changed") in remaining
    assert ("badnew", "new_provider") in remaining
    assert ("incomplete", "new_provider") in remaining
    assert ("openai", "key_url_changed") not in remaining


def test_apply_refuses_a_new_provider_missing_base_url_or_models(tmp_path) -> None:
    catalog_path = tmp_path / "free_catalog.json"
    oc.sync_omniroute_catalog(
        catalog_path,
        get=_fake_github(PROVIDER_TS, NOAUTH_TS),
        now="2026-12-15T12:00:00+00:00",
    )
    state = json.loads(oc.sync_state_path(catalog_path).read_text("utf-8"))
    saved_pending = state["pending"]
    state["pending"] = [
        {
            "id": "incomplete",
            "name": "Incomplete New",
            "kind": "new_provider",
            "summary": "New provider in OmniRoute: Incomplete New (paid).",
            "current": None,
            "candidate": {
                "id": "incomplete",
                "name": "Incomplete New",
                "tier": "paid",
                "keyless": False,
                "key_url": "https://incomplete.example/keys",
                "base_url": "",
                "models": [],
            },
            "applyable": True,
        }
    ]
    oc.sync_state_path(catalog_path).write_text(json.dumps(state), "utf-8")

    with pytest.raises(ValueError, match="manual review"):
        oc.apply_omniroute_updates(catalog_path, ["incomplete"])

    after = {item["id"]: item for item in oc.effective_catalog(catalog_path)}
    assert "incomplete" not in after
    still_pending = json.loads(oc.sync_state_path(catalog_path).read_text("utf-8"))
    assert still_pending["pending"][0]["id"] == "incomplete"

    # Applying everything ready must not install the incomplete entry either.
    applied = oc.apply_omniroute_updates(catalog_path)
    after_all = {item["id"]: item for item in oc.effective_catalog(catalog_path)}
    assert "incomplete" not in after_all
    assert any(item["id"] == "incomplete" for item in applied["skipped"])
    assert oc.validate_catalog(oc.effective_catalog(catalog_path)) == []
    state["pending"] = saved_pending


# ------------------------------------------------------------------- HTTP API


def make_client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_catalog_api_connects_lists_keyless_and_removes(tmp_path) -> None:
    pool = make_router(tmp_path, [ok("OK", 2)])
    app.dependency_overrides[get_key_pool] = lambda: pool
    secret_key = "gsk_api_secret_key_123456789"

    async with make_client() as client:
        catalog = await client.get("/api/router/catalog")
        assert catalog.status_code == 200
        body = catalog.json()
        assert [group["title"] for group in body["groups"]] == [
            "Ready with one click (no key)",
            "Free tier — add a key",
            "Paid — add a key",
        ]
        assert body["counts"] == {"keyless": 4, "free": 12, "paid": 7, "total": 23}
        assert "MIT" in body["notice"]
        assert body["source"]["license"] == "MIT"
        assert body["can_manage"] is True
        assert catalog_provider(body, "groq")["state"] == "not_connected"
        assert catalog_provider(body, "groq")["key_url"] == "https://console.groq.com/keys"

        connected = await client.post(
            "/api/router/catalog/providers/groq/connect",
            json={"api_key": secret_key},
        )
        assert connected.status_code == 200
        connected_body = connected.json()
        assert connected_body["worked"] is True
        assert connected_body["provider"]["state"] == "connected"
        assert secret_key not in connected.text

        refreshed = await client.get("/api/router/catalog")
        assert catalog_provider(refreshed.json(), "groq")["state"] == "connected"
        assert secret_key not in refreshed.text

        enabled = await client.post("/api/router/catalog/providers/aihorde/enable")
        assert enabled.status_code == 200
        assert enabled.json()["provider"]["state"] == "connected"
        assert enabled.json()["provider"]["keyless"] is True

        failed = await client.post(
            "/api/router/catalog/providers/aihorde/connect",
            json={"api_key": "not-needed-key-123456"},
        )
        assert failed.status_code == 409

        removed = await client.delete("/api/router/catalog/providers/groq")
        assert removed.status_code == 200
        assert removed.json()["removed_keys"] == 1
        assert removed.json()["provider"]["state"] == "not_connected"

        removed_keyless = await client.delete("/api/router/catalog/providers/aihorde")
        assert removed_keyless.status_code == 200
        assert removed_keyless.json()["disabled_keyless"] is True

        missing = await client.delete("/api/router/catalog/providers/nope")
        assert missing.status_code == 404


@pytest.mark.anyio
async def test_catalog_sync_and_apply_are_owner_only(tmp_path, monkeypatch) -> None:
    pool = make_router(tmp_path)
    app.dependency_overrides[get_key_pool] = lambda: pool
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="bob", display_name="Bob", email="bob@example.com", is_admin=False, local=False
    )

    async with make_client() as client:
        catalog = await client.get("/api/router/catalog")
        assert catalog.status_code == 200
        assert catalog.json()["can_manage"] is False

        sync = await client.post("/api/router/catalog/omniroute/sync")
        assert sync.status_code == 403
        assert "owner" in sync.json()["detail"].lower()
        assert not oc.sync_state_path(tmp_path / "free_catalog.json").exists()

        apply = await client.post("/api/router/catalog/omniroute/apply")
        assert apply.status_code == 403


@pytest.mark.anyio
async def test_catalog_sync_endpoint_reports_diff(tmp_path, monkeypatch) -> None:
    pool = make_router(tmp_path)
    app.dependency_overrides[get_key_pool] = lambda: pool
    import app.services.omniroute_catalog as catalog_module

    original_get = catalog_module.httpx.get
    monkeypatch.setattr(
        catalog_module.httpx,
        "get",
        _fake_github(PROVIDER_TS, NOAUTH_TS),
    )
    try:
        async with make_client() as client:
            response = await client.post("/api/router/catalog/omniroute/sync")
            assert response.status_code == 200
            body = response.json()
            assert body["source_commit"] == "abc123newcommit456"
            assert body["source_tag"] == "v9.9.9"
            assert any(item["id"] == "newlab" for item in body["pending"])
            assert any(path.endswith("ainetcafe.ts") for path in body["files"])
            assert any(path.endswith("unifically.ts") for path in body["files"])

            applied = await client.post(
                "/api/router/catalog/omniroute/apply",
                json={"ids": ["groq"]},
            )
            assert applied.status_code == 200
            assert applied.json()["applied_now"][0]["id"] == "groq"
            after = await client.get("/api/router/catalog")
            assert catalog_provider(after.json(), "groq")["tier"] == "paid"
    finally:
        monkeypatch.setattr(catalog_module.httpx, "get", original_get)


@pytest.mark.anyio
async def test_freellmapi_api_connect_custom_model_and_picker(tmp_path, monkeypatch) -> None:
    from app.services import free_catalog

    monkeypatch.setattr(
        free_catalog,
        "fetch_provider_models",
        lambda provider, api_key, timeout=20.0, base_url=None: (
            ["auto", "auto:coding", "gpt-6.2-astra", "glm-5.3:free"],
            None,
        ),
    )
    pool = make_router(tmp_path, [ok("OK")])
    app.dependency_overrides[get_key_pool] = lambda: pool
    app.dependency_overrides[get_current_user] = lambda: AuthUser(
        id="owner", display_name="Owner", email="owner@example.com", is_admin=True, local=True
    )

    async with make_client() as client:
        connected = await client.post(
            "/api/router/catalog/providers/freellmapi/connect",
            json={
                "api_key": "flm_api_key_123456789",
                "base_url": "https://my-freellmapi.example/v1",
            },
        )
        assert connected.status_code == 200, connected.text
        body = connected.json()
        assert body["worked"] is True
        assert body["model_count"] == 4
        assert body["live_model_count"] == 4
        assert body["provider"]["base_url"] == "https://my-freellmapi.example/v1"
        assert "gpt-6.2-astra" in body["provider"]["models"]

        added = await client.post(
            "/api/router/catalog/providers/freellmapi/models",
            json={"model": "gpt astra 6.2"},
        )
        assert added.status_code == 200, added.text
        assert added.json()["model"] == "gpt astra 6.2"
        assert added.json()["model_count"] == 5

        picker = await client.get("/api/router/picker")
        assert picker.status_code == 200, picker.text
        payload = picker.json()
        freellmapi = next(item for item in payload["providers"] if item["id"] == "freellmapi")
        assert freellmapi["model_count"] == 5
        assert any(row["id"] == "gpt astra 6.2" for row in payload["models"])
        assert payload["total_models"] >= 5


def test_overlay_and_imports_hide_unhosted_or_empty_providers(tmp_path) -> None:
    catalog_file = tmp_path / "free_catalog.json"
    state = oc._empty_sync_state()
    state["overlay"] = {
        "duckduckgo-web": {
            "id": "duckduckgo-web",
            "name": "DuckDuckGo AI Chat",
            "tier": "keyless",
            "keyless": True,
            "base_url": "https://duckduckgo.com",
            "models": ["gpt-4o-mini"],
        },
        "empty-gateway": {
            "id": "empty-gateway",
            "name": "Empty gateway",
            "tier": "free",
            "keyless": False,
            "key_url": "https://example.test/keys",
            "base_url": "https://api.example.test/v1",
            "models": [],
        },
        "real-gateway": {
            "id": "real-gateway",
            "name": "Real gateway",
            "tier": "free",
            "keyless": False,
            "key_url": "https://example.test/keys",
            "base_url": "https://api.example.test/v1",
            "models": ["coder-1"],
        },
    }
    oc._write_sync_state(catalog_file, state)
    ids = {item["id"] for item in oc.effective_catalog(catalog_file)}
    assert "duckduckgo-web" not in ids
    assert "empty-gateway" not in ids
    assert "real-gateway" in ids

    pool = NexusRouter(
        tmp_path / "keys.json", env={}, catalog_file=catalog_file
    )
    pool_state = pool._read()
    pool_state["nexusroute_imports"] = [
        {
            "id": "duckduckgo-web",
            "name": "DuckDuckGo AI Chat",
            "tier": "keyless",
            "keyless": True,
            "base_url": "",
            "models": [],
        },
        {
            "id": "veoaifree-web",
            "name": "Veo AI Free",
            "tier": "keyless",
            "keyless": True,
            "base_url": "https://veoaifree.com",
            "models": ["veo-3.1"],
        },
        {
            "id": "bilibili-index-translate",
            "name": "Bilibili Index-Translate",
            "tier": "keyless",
            "keyless": True,
            "base_url": "https://index-translate.bilibili.com",
            "models": ["bilibili-index-translate"],
        },
        {
            "id": "openai-compatible-chat-empty",
            "name": "Empty",
            "tier": "free",
            "keyless": False,
            "base_url": "https://api.example.test/v1",
            "models": [],
        },
        {
            "id": "imported-gateway",
            "name": "Imported gateway",
            "tier": "free",
            "keyless": False,
            "base_url": "https://api.imported.test/v1",
            "models": ["coder-2"],
        },
    ]
    pool_state["nexusroute_provider_ids"] = [
        "duckduckgo-web",
        "veoaifree-web",
        "bilibili-index-translate",
        "openai-compatible-chat-empty",
        "imported-gateway",
    ]
    pool._write(pool_state)
    catalog = pool.get_provider_catalog()
    ids = {item["id"] for item in catalog["providers"]}
    assert "duckduckgo-web" not in ids
    assert "veoaifree-web" not in ids
    assert "bilibili-index-translate" not in ids
    assert "openai-compatible-chat-empty" not in ids
    assert "imported-gateway" in ids
