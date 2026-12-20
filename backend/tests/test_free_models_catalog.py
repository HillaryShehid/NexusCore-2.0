"""The shipped free-model catalog must contain only proven or untested models."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from app.db import connect as db_connect
from app.db import initialize
from app.services import free_catalog
from app.services.nexus_router import NexusRouter

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORT_PATH = REPO_ROOT / "docs" / "nexusroute-free-models.json"
TASK_TAGS = {"coding", "writing", "research", "quick_chat", "vision"}


def _report() -> dict:
    return json.loads(REPORT_PATH.read_text("utf-8"))


def _seed() -> dict:
    data = free_catalog.read_bundled_verified_catalog()
    assert data is not None, "Bundled verified_catalog.json is missing."
    return data


def test_working_models_in_report_carry_real_test_proof() -> None:
    report = _report()
    models = report["models"]
    working = [item for item in models if item["status"] == "working"]
    failed = [item for item in models if item["status"] == "failed"]

    assert report["summary"]["working_models"] == len(working)
    assert report["summary"]["failed_models"] == len(failed)
    assert working, "The report must contain tested working models."
    assert all(item.get("enabled") is True for item in working)
    assert all(item.get("enabled") is False for item in failed)

    for item in working:
        assert item["provider"]
        assert item["model"]
        assert item["http_status"] == 200
        assert isinstance(item["latency_ms"], int) and item["latency_ms"] >= 0
        assert isinstance(item["reply"], str) and item["reply"].strip()
        assert item["error"] is None
        assert item["tested_at"]
        tags = item["tags"]
        assert tags and set(tags) <= TASK_TAGS
        assert any(
            attempt.get("status") == 200 and (attempt.get("text") or "").strip()
            for attempt in item["attempts"]
        )

    for item in failed:
        assert item["error"]
        assert item["provider"] and item["model"]

    by_provider: dict[str, int] = {}
    for item in working:
        by_provider[item["provider"]] = by_provider.get(item["provider"], 0) + 1
    summary_counts = {
        key: value
        for key, value in report["summary"]["working_by_provider"].items()
        if value
    }
    assert summary_counts == by_provider


def test_failed_and_untested_models_are_disabled_and_listed() -> None:
    report = _report()
    seed = _seed()
    disabled = report["disabled_models"]
    disabled_pairs = {(item["provider"], item["model"]) for item in disabled}

    failed_pairs = {
        (item["provider"], item["model"])
        for item in report["models"]
        if item["status"] == "failed"
    }
    assert failed_pairs <= disabled_pairs

    untested_pairs = {
        (item["provider"], item["model"])
        for item in disabled
        if item["status"] == "untested"
    }
    assert untested_pairs, "Untested Kilo candidates must be listed, not hidden."
    assert all(
        item["status"] != "untested" for item in report["models"]
    ), "Untested models are not listed as tested results."

    enabled_pairs = {
        (provider, model)
        for provider, info in seed["providers"].items()
        for model in info["models"]
    }
    assert not (enabled_pairs & failed_pairs)
    assert not (enabled_pairs & untested_pairs)
    assert not (enabled_pairs & disabled_pairs)


def test_bundled_seed_matches_report_working_models() -> None:
    report = _report()
    seed = _seed()
    working = [item for item in report["models"] if item["status"] == "working"]
    seed_providers = seed["providers"]

    for provider in seed_providers:
        expected = [
            item["model"] for item in working if item["provider"] == provider
        ]
        assert seed_providers[provider]["models"] == expected
        assert seed_providers[provider]["untested_models"] == []
        tags = seed_providers[provider]["task_tags"]
        assert set(tags) == set(expected)
        for model, model_tags in tags.items():
            source = next(
                item
                for item in working
                if item["provider"] == provider and item["model"] == model
            )
            assert model_tags == source["tags"]
        vision = [
            item["model"]
            for item in working
            if item["provider"] == provider and "vision" in item["tags"]
        ]
        assert seed_providers[provider]["vision_models"] == vision

    openrouter_ids = [
        item["model"] for item in working if item["provider"] == "openrouter"
    ]
    assert [item["id"] for item in seed["openrouter_free"]] == openrouter_ids


def test_verified_catalog_only_contains_working_or_marked_untested_models() -> None:
    seed = _seed()
    catalog = free_catalog.catalog_from_verified_seed(seed)
    assert free_catalog.catalog_integrity_errors(catalog) == []

    # A model added without a test proof is rejected.
    catalog["providers"]["groq"]["models"].append("made-up/model")
    errors = free_catalog.catalog_integrity_errors(catalog)
    assert any("made-up/model" in error for error in errors)

    # The same model is allowed only when it is explicitly marked untested.
    catalog["providers"]["groq"]["untested_models"].append("made-up/model")
    assert free_catalog.catalog_integrity_errors(catalog) == []


def test_hydrate_verified_catalog_uses_database_row_before_bundled_seed(
    tmp_path,
) -> None:
    path = tmp_path / "free_catalog.json"
    catalog = free_catalog.hydrate_verified_catalog(path)
    assert catalog is not None
    assert free_catalog.catalog_integrity_errors(catalog) == []
    assert json.loads(path.read_text("utf-8"))["verified"] is True

    database_path = tmp_path / "test.db"
    initialize(database_path)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    row_report = {
        "tested_at": now,
        "models": [
            {
                "provider": "groq",
                "model": "proof/working",
                "status": "working",
                "http_status": 200,
                "reply": "ok",
                "latency_ms": 12,
                "error": None,
                "tags": ["quick_chat"],
                "attempts": [{"attempt": 1, "status": 200, "text": "ok"}],
            },
            {
                "provider": "groq",
                "model": "proof/failed",
                "status": "failed",
                "http_status": 404,
                "reply": None,
                "latency_ms": 10,
                "error": "retired",
                "attempts": [],
            },
        ],
        "needs_owner": [],
    }
    connection = db_connect(database_path)
    try:
        connection.execute(
            "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)",
            (free_catalog.VERIFIED_CATALOG_SETTING, json.dumps(row_report), now),
        )
        connection.commit()
    finally:
        connection.close()

    hydrated = free_catalog.hydrate_verified_catalog(path, database_path)
    assert hydrated is not None
    assert hydrated["providers"]["groq"]["models"] == ["proof/working"]
    assert "proof/failed" not in hydrated["providers"]["groq"]["models"]
    assert free_catalog.catalog_integrity_errors(hydrated) == []


def test_verified_catalog_blocks_curated_fallback_and_untested_models(
    tmp_path,
) -> None:
    keys_path = tmp_path / "keys.json"
    keys_path.write_text(
        json.dumps(
            {
                "mode": "task",
                "keys": [],
                "keyless_providers": ["kilo", "ovh", "aihorde", "pollinations"],
                "keyless_disabled": [],
                "combos": {},
            }
        ),
        encoding="utf-8",
    )
    catalog_path = tmp_path / "free_catalog.json"
    catalog = free_catalog.hydrate_verified_catalog(catalog_path)
    assert catalog is not None
    pool = NexusRouter(
        keys_path,
        keyless=True,
        catalog_file=catalog_path,
        env={},
    )
    seed = _seed()
    for provider in ("kilo", "ovh", "aihorde"):
        config = pool._provider_config(provider)
        available = pool._available_chat_models(provider, None, config)
        assert set(available) == set(seed["providers"][provider]["models"])
        assert len(available) == len(seed["providers"][provider]["models"])
        assert "stealth/glyph-cluster" not in available
        assert "scaledown/toolcall" not in available

    # A verified empty list stays empty instead of falling back to curated ids.
    catalog_path.write_text(
        json.dumps(
            {
                "providers": {
                    "ovh": {
                        "models": [],
                        "vision_models": [],
                        "source": "verified",
                        "verified": True,
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    fresh = NexusRouter(
        keys_path, keyless=True, catalog_file=catalog_path, env={}
    )
    assert (
        fresh._available_chat_models("ovh", None, fresh._provider_config("ovh"))
        == []
    )


def test_needs_owner_lists_exact_signup_pages() -> None:
    report = _report()
    by_provider = {item["provider"]: item for item in report["needs_owner"]}
    expected = {
        "cerebras",
        "cohere",
        "nvidia",
        "sambanova",
        "siliconflow",
        "deepinfra",
        "zai",
        "cloudflare",
        "freellmapi",
    }
    assert expected <= set(by_provider)
    for item in report["needs_owner"]:
        assert item["signup_url"].startswith("https://")
        assert item["why"]
    assert by_provider["cerebras"]["signup_url"] == "https://cloud.cerebras.ai/"
    assert (
        by_provider["nvidia"]["signup_url"]
        == "https://build.nvidia.com/settings/api-keys"
    )
