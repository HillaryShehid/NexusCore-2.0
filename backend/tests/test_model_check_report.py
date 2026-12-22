import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_models.py"
SPEC = importlib.util.spec_from_file_location("check_models", SCRIPT)
assert SPEC and SPEC.loader
check_models = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_models)


def test_report_counts_keep_failures_and_skips_apart() -> None:
    checked = [
        {
            "provider": "groq",
            "provider_name": "Groq",
            "key_kind": "key",
            "key_id": "key_1",
            "key_label": "Groq one",
            "results": [
                {"model": "m1", "status": "answered", "reason": None, "latency_ms": 10},
                {"model": "m2", "status": "failed", "reason": "HTTP 401", "latency_ms": 5},
            ],
        },
        {
            "provider": "kilo",
            "provider_name": "Kilo",
            "key_kind": "keyless",
            "key_id": "keyless_kilo",
            "key_label": "Kilo (keyless)",
            "results": [
                {"model": "m3", "status": "answered", "reason": None, "latency_ms": 12},
                {"model": "m4", "status": "not_tested", "reason": "Skipped", "latency_ms": 0},
            ],
        },
        {
            "provider": "gemini",
            "provider_name": "Gemini",
            "key_kind": "missing_key",
            "key_id": None,
            "key_label": "No key saved",
            "results": [
                {"model": "m5", "status": "not_tested", "reason": "No key saved in this pool."},
            ],
        },
    ]

    report = check_models.build_report(
        checked, timeout_seconds=4, generated_at="2026-12-22T00:00:00+00:00"
    )
    summary = report["summary"]

    assert summary["keys_total"] == 1
    assert summary["keys_answered"] == 1
    assert summary["keyless_routes_total"] == 1
    assert summary["keyless_routes_answered"] == 1
    assert summary["models_total"] == 5
    assert summary["models_answered"] == 2
    assert summary["models_failed"] == 1
    assert summary["models_not_tested"] == 2
    assert (
        summary["models_answered"]
        + summary["models_failed"]
        + summary["models_not_tested"]
        == summary["models_total"]
    )

    key_row = report["rows"][0]
    assert key_row["models_answered"] == 1
    assert key_row["models_failed"] == 1
    assert key_row["models_not_tested"] == 0
    missing_row = report["rows"][2]
    assert missing_row["models_answered"] == 0
    assert missing_row["models_not_tested"] == 1


def test_duplicate_model_or_unknown_status_is_rejected() -> None:
    duplicate = [
        {
            "provider": "groq",
            "provider_name": "Groq",
            "key_kind": "key",
            "key_label": "Groq one",
            "results": [
                {"model": "m1", "status": "answered"},
                {"model": "m1", "status": "failed"},
            ],
        }
    ]
    with pytest.raises(ValueError):
        check_models.summarize_rows(duplicate)

    unknown = [
        {
            "provider": "groq",
            "provider_name": "Groq",
            "key_kind": "key",
            "key_label": "Groq one",
            "results": [{"model": "m1", "status": "maybe"}],
        }
    ]
    with pytest.raises(ValueError):
        check_models.summarize_rows(unknown)
