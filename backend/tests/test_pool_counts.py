"""Focused tests for key and model counts in the pool dashboard."""

from __future__ import annotations

import json
from pathlib import Path

from app.services.nexus_router import NexusRouter


def write_catalog(path: Path, providers: dict[str, list[str]]) -> None:
    path.write_text(
        json.dumps(
            {
                "synced_at": "2026-12-22T00:00:00+00:00",
                "providers": {
                    provider: {"models": models, "source": "live"}
                    for provider, models in providers.items()
                },
            }
        ),
        encoding="utf-8",
    )


def make_pool(
    tmp_path: Path, providers: dict[str, list[str]], *, keyless: bool = False
) -> NexusRouter:
    catalog_file = tmp_path / "free_catalog.json"
    write_catalog(catalog_file, providers)
    return NexusRouter(
        tmp_path / "keys.json",
        env={},
        catalog_file=catalog_file,
        keyless=keyless,
    )


def test_pool_counts_models_per_key_and_total_without_counting_models_as_keys(
    tmp_path: Path,
) -> None:
    groq_models = [f"groq/model-{index}" for index in range(22)]
    gemini_models = [f"gemini/model-{index}" for index in range(4)]
    horde_models = [f"horde/model-{index}" for index in range(22)]
    pool = make_pool(
        tmp_path,
        {"groq": groq_models, "gemini": gemini_models, "aihorde": horde_models},
    )
    pool.add_key("Groq key", "groq", "gsk_pool_secret_123456")
    pool.add_key("Gemini key", "gemini", "AIzaPoolSecret123456")
    pool.enable_keyless_provider("aihorde")

    stats = pool.get_dashboard_stats()
    keys = {key["provider"]: key for key in stats["keys"]}
    horde = next(row for row in stats["keyless"] if row["provider"] == "aihorde")

    assert stats["total_keys"] == 2
    assert stats["active_keys"] == 2
    assert keys["groq"]["model_count"] == 22
    assert keys["groq"]["models_known"] is True
    assert keys["gemini"]["model_count"] == 4
    assert horde["model_count"] == 22
    assert horde["models_known"] is True
    assert stats["total_models"] == 48
    assert stats["unknown_model_keys"] == 0
    assert keys["groq"]["masked_key"] == "gsk_…3456"
    assert "gsk_pool_secret_123456" not in json.dumps(stats)
    assert "AIzaPoolSecret123456" not in json.dumps(stats)


def test_one_key_can_give_many_models_and_duplicate_provider_keys_do_not_double_count(
    tmp_path: Path,
) -> None:
    models = [f"groq/model-{index}" for index in range(22)]
    pool = make_pool(tmp_path, {"groq": models})
    pool.add_key("Groq one", "groq", "gsk_first_secret_123456")
    pool.add_key("Groq two", "groq", "gsk_second_secret_123456")

    stats = pool.get_dashboard_stats()

    assert stats["total_keys"] == 2
    assert stats["active_keys"] == 2
    assert all(key["model_count"] == 22 for key in stats["keys"])
    assert stats["total_models"] == 22
    assert stats["unknown_model_keys"] == 0


def test_unknown_model_count_is_reported_without_inventing_a_number(
    tmp_path: Path,
) -> None:
    models = [f"groq/model-{index}" for index in range(5)]
    pool = make_pool(tmp_path, {"groq": models})
    original = pool._entry_models

    def fake_entry_models(entry):
        if entry.get("label") == "Mystery gateway":
            return []
        return original(entry)

    pool._entry_models = fake_entry_models  # type: ignore[method-assign]
    pool.add_key("Groq key", "groq", "gsk_known_secret_123456")
    pool.add_key("Mystery gateway", "mistral", "mistral_secret_123456")

    stats = pool.get_dashboard_stats()
    keys = {key["label"]: key for key in stats["keys"]}

    assert keys["Groq key"]["model_count"] == 5
    assert keys["Groq key"]["models_known"] is True
    assert keys["Mystery gateway"]["model_count"] == 0
    assert keys["Mystery gateway"]["models_known"] is False
    assert stats["total_keys"] == 2
    assert stats["total_models"] == 5
    assert stats["unknown_model_keys"] == 1
