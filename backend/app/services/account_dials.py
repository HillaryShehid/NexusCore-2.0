"""Per-account control dials: how hard Nexus works, money cap and people cap.

The dials are stored per account and read by the code that spends money,
calls models/tools, retries actions and sends outreach. They are real caps,
not labels.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from typing import Any

from app.db import connect, initialize

WORK_LEVELS: dict[str, dict[str, Any]] = {
    "ultra": {
        "key": "ultra",
        "label": "Ultra lightweight",
        "tool_calls": 1,
        "agents": 1,
        "retries": 0,
        "reasoning": "minimal",
        "model_tier": "fast",
        "note": "Fast free models first, one tool call, no retries, one agent.",
    },
    "light": {
        "key": "light",
        "label": "Light",
        "tool_calls": 2,
        "agents": 1,
        "retries": 0,
        "reasoning": "low",
        "model_tier": "fast",
        "note": "Free models first, two tool calls, no retries, one agent.",
    },
    "normal": {
        "key": "normal",
        "label": "Normal",
        "tool_calls": 4,
        "agents": 2,
        "retries": 1,
        "reasoning": "medium",
        "model_tier": "balanced",
        "note": "Balanced model choice, four tool calls, one retry, up to two agents.",
    },
    "high": {
        "key": "high",
        "label": "High",
        "tool_calls": 6,
        "agents": 3,
        "retries": 2,
        "reasoning": "high",
        "model_tier": "strong",
        "note": "Strong models preferred, six tool calls, two retries, up to three agents.",
    },
    "max": {
        "key": "max",
        "label": "Max",
        "tool_calls": 8,
        "agents": 4,
        "retries": 3,
        "reasoning": "high",
        "model_tier": "strong",
        "note": "Strong models, eight tool calls, three retries, up to four agents.",
    },
}
WORK_ORDER = ["ultra", "light", "normal", "high", "max"]
DEFAULT_MONEY_CAP_CENTS = 500
MAX_MONEY_CAP_CENTS = 100_000
DEFAULT_PEOPLE_CAP = 20
MAX_PEOPLE_CAP = 500

_SCHEMA = """
CREATE TABLE IF NOT EXISTS account_dials (
    user_id TEXT PRIMARY KEY,
    work_level TEXT NOT NULL DEFAULT 'normal',
    money_cap_cents INTEGER NOT NULL DEFAULT 500,
    people_cap INTEGER NOT NULL DEFAULT 20,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS music_connections (
    user_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL DEFAULT 'spotify',
    access_token TEXT NOT NULL DEFAULT '',
    refresh_token TEXT NOT NULL DEFAULT '',
    expires_at INTEGER NOT NULL DEFAULT 0,
    scope TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_tables(path: Any) -> None:
    initialize(path)
    with closing(connect(path)) as connection:
        connection.executescript(_SCHEMA)
        connection.commit()


def _row(path: Any, user_id: str) -> dict[str, Any] | None:
    ensure_tables(path)
    with closing(connect(path)) as connection:
        row = connection.execute("SELECT * FROM account_dials WHERE user_id = ?", (user_id,)).fetchone()
    return dict(row) if row is not None else None


def get_dials(path: Any, user_id: str) -> dict[str, Any]:
    row = _row(path, user_id)
    work = str((row or {}).get("work_level") or "normal")
    if work not in WORK_LEVELS:
        work = "normal"
    money_cap = int((row or {}).get("money_cap_cents") or DEFAULT_MONEY_CAP_CENTS)
    people_cap = int((row or {}).get("people_cap") or DEFAULT_PEOPLE_CAP)
    profile = WORK_LEVELS[work]
    return {
        "work_level": work,
        "work": profile,
        "work_levels": [WORK_LEVELS[key] for key in WORK_ORDER],
        "money_cap_cents": max(0, min(MAX_MONEY_CAP_CENTS, money_cap)),
        "money_cap_usd": round(max(0, min(MAX_MONEY_CAP_CENTS, money_cap)) / 100, 2),
        "people_cap": max(0, min(MAX_PEOPLE_CAP, people_cap)),
        "updated_at": (row or {}).get("updated_at") or "",
    }


def save_dials(path: Any, user_id: str, *, work_level: Any = None, money_cap_usd: Any = None, money_cap_cents: Any = None, people_cap: Any = None) -> dict[str, Any]:
    current = get_dials(path, user_id)
    work = str(work_level if work_level is not None else current["work_level"]).strip().lower()
    if work not in WORK_LEVELS:
        raise ValueError("Work level must be ultra, light, normal, high or max.")
    if money_cap_cents is not None:
        cents = int(money_cap_cents)
    elif money_cap_usd is not None:
        cents = int(round(float(money_cap_usd) * 100))
    else:
        cents = int(current["money_cap_cents"])
    cents = max(0, min(MAX_MONEY_CAP_CENTS, cents))
    people = int(people_cap if people_cap is not None else current["people_cap"])
    people = max(0, min(MAX_PEOPLE_CAP, people))
    ensure_tables(path)
    now = _now()
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO account_dials (user_id, work_level, money_cap_cents, people_cap, updated_at)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(user_id) DO UPDATE SET work_level = excluded.work_level,"
            " money_cap_cents = excluded.money_cap_cents, people_cap = excluded.people_cap,"
            " updated_at = excluded.updated_at",
            (user_id, work, cents, people, now),
        )
        connection.commit()
    return get_dials(path, user_id)


def work_profile(path: Any, user_id: str) -> dict[str, Any]:
    return get_dials(path, user_id)["work"]


def route_preferences(work_level: Any) -> dict[str, Any]:
    """Turn the work dial into a NexusRoute model tier and reasoning effort."""
    key = str(work_level or "normal").strip().lower()
    if key not in WORK_LEVELS:
        key = "normal"
    profile = WORK_LEVELS[key]
    tier = str(profile["model_tier"])
    effort = str(profile["reasoning"])
    tier_word = {"fast": "cheapest and fastest", "balanced": "balanced", "strong": "strongest"}.get(
        tier, tier
    )
    return {
        "work_level": key,
        "label": str(profile["label"]),
        "model_tier": tier,
        "reasoning_effort": effort,
        "reason": (
            f"Work dial is {profile['label']}: {tier_word} model tier with "
            f"{effort} reasoning effort."
        ),
    }


def money_cap_cents(path: Any, user_id: str) -> int:
    return int(get_dials(path, user_id)["money_cap_cents"])


def people_cap(path: Any, user_id: str) -> int:
    return int(get_dials(path, user_id)["people_cap"])


def people_sent_today(path: Any, user_id: str) -> int:
    """Count outreach sends recorded today for this account."""
    ensure_tables(path)
    today = datetime.now(timezone.utc).date().isoformat()
    with closing(connect(path)) as connection:
        try:
            row = connection.execute(
                "SELECT COUNT(*) AS n FROM researcher_outreach_sends WHERE user_id = ? AND substr(COALESCE(sent_at, created_at, ''), 1, 10) = ?",
                (user_id, today),
            ).fetchone()
            return int(row["n"] or 0) if row is not None else 0
        except Exception:  # noqa: BLE001 - older database shape
            return 0
