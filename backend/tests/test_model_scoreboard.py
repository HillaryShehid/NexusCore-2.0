from __future__ import annotations

from pathlib import Path

import pytest

from app.db import connect, initialize
from app.services import model_check_service as service


def _row(
    model: str,
    status: str,
    *,
    provider: str = "groq",
    provider_name: str = "Groq",
    latency_ms: int = 1000,
    reason: str | None = None,
) -> dict:
    return {
        "provider": provider,
        "provider_name": provider_name,
        "model": model,
        "key_kind": "key",
        "status": status,
        "reason": reason,
        "latency_ms": latency_ms,
    }


def _scoreboard(tmp_path: Path, results: list[dict], user_id: str = "user-1") -> dict:
    database = tmp_path / "scoreboard.db"
    initialize(database)
    service.save_run(user_id, database, results, checked_at="2026-12-22T10:00:00+00:00")
    return service.build_scoreboard(user_id, database, seed_if_empty=False)


def test_failed_model_never_scores_as_answered(tmp_path: Path) -> None:
    report = _scoreboard(
        tmp_path,
        [
            _row("good-model", "answered", latency_ms=120),
            _row("bad-model", "failed", reason="The provider rejected the key (HTTP 401)."),
            _row("skip-model", "not_tested", reason="No key saved in this pool.", latency_ms=0),
        ],
    )
    by_model = {item["model"]: item for item in report["models"]}

    assert by_model["good-model"]["status"] == "answered"
    assert by_model["good-model"]["answered_count"] == 1
    assert by_model["bad-model"]["status"] == "failed"
    assert by_model["bad-model"]["answered_count"] == 0
    assert by_model["skip-model"]["status"] == "not_tested"
    assert by_model["skip-model"]["answered_count"] == 0
    assert report["summary"] == {
        "models_total": 3,
        "models_answered": 1,
        "models_failed": 1,
        "models_not_tested": 1,
    }
    assert report["summary"]["models_answered"] == sum(
        1 for item in report["models"] if item["status"] == "answered"
    )


def test_history_keeps_only_the_last_five_runs(tmp_path: Path) -> None:
    database = tmp_path / "history.db"
    initialize(database)
    for index in range(7):
        status = "answered" if index in (0, 2, 3, 5, 6) else "failed"
        service.save_run(
            "user-1",
            database,
            [_row("one-model", status, latency_ms=100 + index)],
            checked_at=f"2026-12-22T10:0{index}:00+00:00",
        )

    with connect(database) as connection:
        count = connection.execute(
            "SELECT COUNT(*) AS count FROM model_check_history"
        ).fetchone()["count"]
    assert count == service.HISTORY_LIMIT

    report = service.build_scoreboard("user-1", database, seed_if_empty=False)
    model = report["models"][0]
    assert model["checks_count"] == 5
    assert model["recent"] == ["answered", "answered", "failed", "answered", "answered"]
    assert model["answered_count"] == 4
    assert model["status"] == "answered"
    assert model["latency_ms"] == 106
    assert model["checked_at"] == "2026-12-22T10:06:00+00:00"
    assert model["trend"] == "steady"


def test_sorting_puts_fast_and_reliable_first() -> None:
    rows = [
        {
            "provider": "groq",
            "provider_name": "Groq",
            "model": "slow",
            "status": "answered",
            "latency_ms": 900,
            "answered_count": 4,
            "checks_count": 5,
            "trend": "steady",
        },
        {
            "provider": "ovh",
            "provider_name": "OVH",
            "model": "fast",
            "status": "answered",
            "latency_ms": 50,
            "answered_count": 2,
            "checks_count": 2,
            "trend": "steady",
        },
        {
            "provider": "kilo",
            "provider_name": "Kilo",
            "model": "failed",
            "status": "failed",
            "latency_ms": 0,
            "answered_count": 0,
            "checks_count": 2,
            "trend": "down",
        },
    ]

    fastest = [row["model"] for row in service.sort_models(rows, "fastest")]
    reliable = [row["model"] for row in service.sort_models(rows, "reliable")]
    provider = [row["model"] for row in service.sort_models(rows, "provider")]

    assert fastest[:2] == ["fast", "slow"]
    assert fastest[-1] == "failed"
    assert reliable[:2] == ["slow", "fast"]
    assert reliable[-1] == "failed"
    assert provider == ["slow", "failed", "fast"]


def test_totals_match_input_and_duplicates_are_rejected(tmp_path: Path) -> None:
    results = [
        _row("a", "answered", provider="groq", provider_name="Groq", latency_ms=20),
        _row("b", "answered", provider="groq", provider_name="Groq", latency_ms=40),
        _row("c", "failed", provider="ovh", provider_name="OVH"),
        _row("d", "not_tested", provider="gemini", provider_name="Gemini", latency_ms=0),
        _row("e", "failed", provider="gemini", provider_name="Gemini"),
    ]
    report = _scoreboard(tmp_path, results)
    summary = report["summary"]
    assert summary["models_total"] == len(results)
    assert summary["models_answered"] == 2
    assert summary["models_failed"] == 2
    assert summary["models_not_tested"] == 1
    assert (
        summary["models_answered"]
        + summary["models_failed"]
        + summary["models_not_tested"]
        == len(results)
    )

    duplicate_rows = [
        {
            "provider": "groq",
            "key_kind": "key",
            "results": [
                {"model": "m1", "status": "answered"},
                {"model": "m1", "status": "failed"},
            ],
        }
    ]
    with pytest.raises(ValueError):
        service.summarize_rows(duplicate_rows)

    with pytest.raises(ValueError):
        _scoreboard(tmp_path / "bad", [_row("bad", "maybe")])
