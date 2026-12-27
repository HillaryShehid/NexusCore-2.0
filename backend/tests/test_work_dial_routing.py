"""B1 work dial selects the NexusRoute model tier and reasoning effort."""

from __future__ import annotations

import pytest

from app.services.account_dials import WORK_ORDER, route_preferences, save_dials, work_profile
from app.services.nexus_router import NexusRouter
from app.db import initialize

MESSAGES = [{"role": "user", "content": "Hello"}]


class RecordingRouter(NexusRouter):
    def __init__(self, keys_file, **kwargs):
        super().__init__(keys_file, env={}, **kwargs)
        self.calls: list[dict] = []

    def _send(self, provider, base_url, api_key, model, messages, **kwargs):
        self.calls.append({"model": model, "kwargs": dict(kwargs), "base_url": base_url})
        return (
            200,
            {"choices": [{"message": {"content": "OK"}}], "usage": {"total_tokens": 10}},
            None,
        )


def _pool(tmp_path) -> RecordingRouter:
    pool = RecordingRouter(tmp_path / "keys.json")
    # Added strong first so the balanced/normal dial keeps this order, while
    # the fast dial has to move the small reasoning model in front.
    pool.add_key(
        "Strong",
        "custom",
        "strong-key-123456",
        base_url="https://strong.example/v1",
        model="gpt-5.1",
    )
    pool.add_key(
        "Fast",
        "custom",
        "fast-key-123456",
        base_url="https://fast.example/v1",
        model="o4-mini",
    )
    return pool


@pytest.mark.parametrize(
    "level,tier,effort",
    [
        ("ultra", "fast", "minimal"),
        ("light", "fast", "low"),
        ("normal", "balanced", "medium"),
        ("high", "strong", "high"),
        ("max", "strong", "high"),
    ],
)
def test_route_preferences_for_each_dial_level(level, tier, effort) -> None:
    prefs = route_preferences(level)
    assert prefs["work_level"] == level
    assert prefs["model_tier"] == tier
    assert prefs["reasoning_effort"] == effort
    assert prefs["label"].lower() in prefs["reason"].lower()


def test_dials_save_and_feed_route_preferences(tmp_path) -> None:
    db = tmp_path / "nexus.db"
    initialize(db)
    for level in WORK_ORDER:
        save_dials(db, "dial-user", work_level=level)
        assert work_profile(db, "dial-user")["key"] == level
        assert route_preferences(level)["work_level"] == level


@pytest.mark.parametrize(
    "level,expected_model,expected_effort,expected_tier",
    [
        ("ultra", "o4-mini", "minimal", "fast"),
        ("light", "o4-mini", "low", "fast"),
        ("normal", "gpt-5.1", "medium", "balanced"),
        ("high", "gpt-5.1", "high", "strong"),
        ("max", "gpt-5.1", "high", "strong"),
    ],
)
def test_each_dial_level_changes_the_routing_request(
    tmp_path, level, expected_model, expected_effort, expected_tier
) -> None:
    pool = _pool(tmp_path)
    result = pool.chat(MESSAGES, mode="fast", compress=False, work_level=level)
    assert result["model"] == expected_model
    assert result["model_tier"] == expected_tier
    assert result["reasoning_effort"] == expected_effort
    assert result["routing"]["model_tier"] == expected_tier
    assert result["routing"]["reasoning_effort"] == expected_effort
    assert result["routing"]["work_level"] == level
    assert "Work dial is" in result["routing"]["work_reason"]

    call = pool.calls[-1]
    assert call["model"] == expected_model
    assert call["kwargs"].get("reasoning_effort") == expected_effort


def test_light_and_high_pick_different_models(tmp_path) -> None:
    light = _pool(tmp_path / "light")
    high = _pool(tmp_path / "high")
    light_result = light.chat(MESSAGES, mode="fast", compress=False, work_level="light")
    high_result = high.chat(MESSAGES, mode="fast", compress=False, work_level="high")
    assert light_result["model"] != high_result["model"]
    assert light.calls[-1]["kwargs"]["reasoning_effort"] == "low"
    assert high.calls[-1]["kwargs"]["reasoning_effort"] == "high"
    assert light_result["routing"]["work_reason"] != high_result["routing"]["work_reason"]
