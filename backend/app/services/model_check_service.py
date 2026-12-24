"""Honest model checks and the Router model scoreboard.

A model counts as answered only after a real, non-empty reply. The service
reads the real key pool, asks each provider for its own model list when it has
one, saves those ids on the key row, then sends one tiny request per model with
one retry. It stores results in ``model_check_history`` and the latest run
summary in ``model_check_runs``. No provider key or part of one is stored in a
result, summary or log line.
"""

from __future__ import annotations

import copy
import json
import math
import re
import threading
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from app.db import connect, initialize
from app.services import free_catalog
from app.services.nexus_router import _extract_text

PROMPT = "Reply with the word ok."
DEFAULT_TIMEOUT_SECONDS = 4.0
COOLDOWN_SECONDS = 30.0
REQUEST_ATTEMPTS = 2
AUTH_ERROR_LIMIT = 2
HISTORY_LIMIT = 5
STATUSES = ("answered", "failed", "not_tested")
REASON_MAX = 240
SEED_RUN_ID = "seed-report"

_RESOURCE_SEED = Path(__file__).resolve().parent.parent / "resources" / "model_check_seed.json"
_DOCS_SEED = Path(__file__).resolve().parents[3] / "docs" / "model-check.json"

_SEED_LOCK = threading.Lock()
_JOBS_LOCK = threading.RLock()
_JOBS: dict[str, dict[str, Any]] = {}
_LAST_FINISHED: dict[str, float] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_iso(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _safe_reason(reason: Any) -> str | None:
    text = str(reason or "").strip()
    if not text:
        return None
    text = re.sub(r"(?i)(bearer\s+)\S+", r"\1[redacted]", text)
    text = re.sub(r"\s+", " ", text)
    return text[:REASON_MAX]


def _redact_key(text: Any, api_key: str) -> str:
    value = str(text or "")
    secret = str(api_key or "").strip()
    if len(secret) >= 4 and secret in value:
        value = value.replace(secret, "[redacted]")
    return value


def plain_reason(status: int, detail: str | None) -> str:
    """Turn a provider outcome into a short reason with no secret text."""
    if status == 0:
        text = (detail or "The provider did not answer.").strip()
        text = re.sub(r"(?i)(bearer\s+)\S+", r"\1[redacted]", text)
        return text[:180]
    if status in (401, 403):
        return f"The provider rejected the key (HTTP {status})."
    if status == 402:
        return "The free limit was reached (HTTP 402)."
    if status == 404:
        return "The model was not found at this provider (HTTP 404)."
    if status == 429:
        return "Rate limited or quota reached (HTTP 429)."
    if status >= 500:
        return f"The provider had a server error (HTTP {status})."
    if status >= 400:
        return f"The provider rejected the request (HTTP {status})."
    if status >= 200:
        return "The provider returned an empty reply."
    return f"The provider returned HTTP {status}."


def _dedupe(values: Sequence[Any]) -> list[str]:
    seen: set[str] = set()
    rows: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if text and text not in seen:
            seen.add(text)
            rows.append(text)
    return rows


def collect_targets(pool: Any) -> list[dict[str, Any]]:
    """List real saved keys and enabled keyless routes. Never invent models."""
    state, entries = pool._entries()
    rows: list[dict[str, Any]] = []
    seen_providers: set[str] = set()
    now = time.time()

    for entry in entries:
        provider = str(entry.get("provider") or "").strip().lower()
        if not provider:
            continue
        seen_providers.add(provider)
        config = pool._provider_config(provider) or {}
        custom = bool(entry.get("custom"))
        provider_name = (
            str(entry.get("provider_name") or entry.get("label") or provider)
            if custom
            else str(config.get("name") or provider)
        )
        base_url = (
            str(entry.get("base_url") or "")
            if custom
            else str(config.get("base_url") or "")
        )
        raw_status = str(entry.get("status") or "active")
        cooldown_until = float(entry.get("cooldown_until") or 0)
        if raw_status not in ("invalid", "untested") and cooldown_until > now:
            raw_status = "cooldown"
        saved_models = _dedupe(entry.get("models") or [])
        rows.append(
            {
                "provider": provider,
                "provider_name": provider_name,
                "key_kind": "key",
                "key_id": str(entry.get("id") or ""),
                "key_label": str(entry.get("label") or entry.get("id") or provider),
                "api_key": str(entry.get("api_key") or ""),
                "base_url": base_url,
                "model_list": saved_models,
                "models_unknown": not saved_models,
                "models_error": _safe_reason(entry.get("models_error")),
                "entry_status": raw_status,
                "read_only": bool(entry.get("read_only")),
                "custom": custom,
            }
        )

    keyless_ids = list(pool._keyless_providers(state))
    if pool._keyless_enabled("pollinations", state) and "pollinations" not in keyless_ids:
        keyless_ids.append("pollinations")
    for provider_id in keyless_ids:
        provider = str(provider_id or "").strip().lower()
        if not provider or provider in seen_providers:
            continue
        if not pool._keyless_enabled(provider, state):
            continue
        seen_providers.add(provider)
        config = pool._provider_config(provider) or {}
        entry = pool._keyless_entry(provider)
        models = _dedupe(pool._keyless_models(provider))
        rows.append(
            {
                "provider": provider,
                "provider_name": str(config.get("name") or provider),
                "key_kind": "keyless",
                "key_id": str(entry.get("id") or f"keyless_{provider}"),
                "key_label": f"{config.get('name') or provider} (keyless)",
                "api_key": str(
                    entry.get("api_key") or config.get("anonymous_key") or ""
                ),
                "base_url": str(config.get("base_url") or ""),
                "model_list": models,
                "models_unknown": not models,
                "models_error": None,
                "entry_status": "active",
                "read_only": True,
                "custom": False,
            }
        )

    return rows


def provider_has_model_list(provider: str) -> bool:
    provider = str(provider or "").strip().lower()
    if provider == "openrouter":
        return True
    return provider in free_catalog.PROVIDER_MODEL_URLS


def discover_models(
    pool: Any,
    target: Mapping[str, Any],
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[list[str], str | None]:
    """Ask a provider for its own model list. Fakes can patch this function."""
    provider = str(target.get("provider") or "").strip().lower()
    if not provider_has_model_list(provider):
        return [], None
    try:
        if provider == "openrouter":
            items, error = free_catalog.fetch_openrouter_free(timeout=timeout)
            if error:
                return [], str(error)
            models = _dedupe(
                str(item.get("id") or "")
                for item in items
                if isinstance(item, Mapping) and item.get("id")
            )
        else:
            base_url = str(target.get("base_url") or "").strip() or None
            models, error = free_catalog.fetch_provider_models(
                provider,
                str(target.get("api_key") or ""),
                timeout=timeout,
                base_url=base_url if provider == "freellmapi" else None,
            )
            if error:
                return [], str(error)
            models = _dedupe(models)
    except Exception as exc:  # noqa: BLE001 - keep the failure plain and key-free
        return [], f"Model list unreachable ({exc.__class__.__name__})."
    if not models:
        return [], "The provider returned an empty model list."
    return models, None


def _persist_key_models(
    pool: Any,
    target: Mapping[str, Any],
    models: Sequence[str],
    error: str | None,
) -> None:
    """Save discovered ids on the saved key row and the provider's live list."""
    provider = str(target.get("provider") or "").strip().lower()
    key_kind = str(target.get("key_kind") or "key")
    key_id = str(target.get("key_id") or "")
    cleaned = _dedupe(models)
    if key_kind == "key" and key_id and not target.get("read_only"):
        try:
            lock = getattr(pool, "_lock", None)
            read = getattr(pool, "_read", None)
            write = getattr(pool, "_write", None)
            if callable(read) and callable(write):
                def apply() -> None:
                    state = read()
                    changed = False
                    for entry in state.get("keys") or []:
                        if str(entry.get("id") or "") != key_id:
                            continue
                        if cleaned:
                            entry["models"] = list(cleaned)
                            entry["models_source"] = "live"
                            entry["models_error"] = None
                        else:
                            entry["models_error"] = error
                        entry["models_checked_at"] = _now_iso()
                        changed = True
                    if changed:
                        write(state)

                if lock is not None:
                    with lock:
                        apply()
                else:
                    apply()
        except Exception:  # noqa: BLE001 - saving the row must never break a check
            pass
    if cleaned and provider and getattr(pool, "catalog_file", None):
        try:
            free_catalog.save_live_models(pool.catalog_file, provider, cleaned)
        except Exception:  # noqa: BLE001 - catalog write is best effort
            pass


def check_target(
    pool: Any,
    target: Mapping[str, Any],
    *,
    on_result: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Send one tiny request per model for one key or keyless route."""
    models = _dedupe(target.get("model_list") or [])
    provider = str(target.get("provider") or "")
    provider_name = str(target.get("provider_name") or provider)
    key_kind = str(target.get("key_kind") or "key")
    results: list[dict[str, Any]] = []
    auth_errors = 0

    def skipped(model: str, reason: str) -> dict[str, Any]:
        return {
            "model": model,
            "provider": provider,
            "provider_name": provider_name,
            "status": "not_tested",
            "reason": reason,
            "latency_ms": 0,
        }

    def add(result: dict[str, Any]) -> None:
        results.append(result)
        if on_result is not None:
            on_result(result)

    missing_reason: str | None = None
    base_url = str(target.get("base_url") or "").strip()
    api_key = str(target.get("api_key") or "")
    if key_kind == "missing_key":
        missing_reason = "No key saved in this pool."
    elif not base_url:
        missing_reason = "This provider has no API base URL in the catalog."
    elif key_kind == "key" and not api_key:
        missing_reason = "The provider key is missing."
    elif not models:
        missing_reason = "No models are listed for this entry."

    if missing_reason:
        for model in models:
            add(skipped(model, missing_reason))
        return {"key_id": target.get("key_id"), "results": results}

    for model in models:
        if auth_errors >= AUTH_ERROR_LIMIT:
            add(skipped(model, "Stopped after 2 auth errors on this key."))
            continue
        started = time.monotonic()
        status = 0
        detail: str | None = None
        data: dict[str, Any] | None = None
        text = ""
        for attempt in range(REQUEST_ATTEMPTS):
            status, data, detail = pool._send(
                provider,
                base_url,
                api_key,
                model,
                [{"role": "user", "content": PROMPT}],
            )
            if status != 0 and status < 400:
                text = str(_extract_text(data or {}) or "").strip()
                if text:
                    break
                detail = "The provider returned an empty reply."
            data = None
            if attempt + 1 < REQUEST_ATTEMPTS:
                continue
        latency_ms = max(0, int(round((time.monotonic() - started) * 1000)))
        if status == 0 or status >= 400 or not text:
            reason = plain_reason(status, detail)
            if status in (401, 403):
                auth_errors += 1
            add(
                {
                    "model": model,
                    "provider": provider,
                    "provider_name": provider_name,
                    "status": "failed",
                    "reason": _safe_reason(_redact_key(reason, api_key)),
                    "latency_ms": latency_ms,
                }
            )
            continue
        add(
            {
                "model": model,
                "provider": provider,
                "provider_name": provider_name,
                "status": "answered",
                "reason": None,
                "latency_ms": latency_ms,
            }
        )
    return {"key_id": target.get("key_id"), "results": results}


def summarize_rows(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Count rows without double counting; failed and skipped are not answers."""
    keys_total = 0
    keys_answered = 0
    keyless_total = 0
    keyless_answered = 0
    models_total = 0
    models_answered = 0
    models_failed = 0
    models_not_tested = 0
    for row in rows:
        results = row.get("results")
        if not isinstance(results, list):
            raise ValueError("A provider row needs a results list.")
        seen_models: set[str] = set()
        answered = failed = skipped = 0
        for item in results:
            model = str(item.get("model") or "")
            if not model or model in seen_models:
                raise ValueError("Each model must appear once per provider row.")
            seen_models.add(model)
            status = str(item.get("status") or "")
            if status == "answered":
                answered += 1
            elif status == "failed":
                failed += 1
            elif status == "not_tested":
                skipped += 1
            else:
                raise ValueError(f"Unknown model check status: {status!r}")
        row_total = answered + failed + skipped
        if row_total != len(results):
            raise ValueError("Provider row counts do not add up.")
        kind = str(row.get("key_kind") or "key")
        models_total += row_total
        models_answered += answered
        models_failed += failed
        models_not_tested += skipped
        if kind == "key":
            keys_total += 1
            if answered > 0:
                keys_answered += 1
        elif kind == "keyless":
            keyless_total += 1
            if answered > 0:
                keyless_answered += 1
    return {
        "keys_total": keys_total,
        "keys_answered": keys_answered,
        "keyless_routes_total": keyless_total,
        "keyless_routes_answered": keyless_answered,
        "models_total": models_total,
        "models_answered": models_answered,
        "models_failed": models_failed,
        "models_not_tested": models_not_tested,
    }


def sort_models(
    models: Sequence[Mapping[str, Any]], mode: str = "provider"
) -> list[Mapping[str, Any]]:
    """Sort scoreboard rows without mutating the input.

    Default order is by provider so the list stays stable. Fastest puts
    answered models with the lowest latency first. Most reliable puts models
    with the most answered checks first.
    """
    rows = list(models)
    if mode == "fastest":
        return sorted(
            rows,
            key=lambda row: (
                0 if row.get("status") == "answered" else 1,
                int(row.get("latency_ms") or 0)
                if row.get("status") == "answered"
                else 10**9,
                str(row.get("provider") or "").lower(),
                str(row.get("model") or "").lower(),
            ),
        )
    if mode in ("reliable", "most_reliable"):
        def reliability(row: Mapping[str, Any]) -> tuple[Any, ...]:
            checks = int(row.get("checks_count") or 0)
            answered = int(row.get("answered_count") or 0)
            rate = answered / checks if checks > 0 else 0.0
            return (
                -answered,
                -rate,
                0 if row.get("status") == "answered" else 1,
                int(row.get("latency_ms") or 0)
                if row.get("status") == "answered"
                else 10**9,
                str(row.get("provider") or "").lower(),
                str(row.get("model") or "").lower(),
            )

        return sorted(rows, key=reliability)
    return sorted(
        rows,
        key=lambda row: (
            str(row.get("provider_name") or row.get("provider") or "").lower(),
            str(row.get("provider") or "").lower(),
            str(row.get("model") or "").lower(),
        ),
    )


def _sanitize_result(item: Mapping[str, Any]) -> dict[str, Any]:
    provider = str(item.get("provider") or "").strip().lower()[:64]
    model = str(item.get("model") or "").strip()[:200]
    if not provider or not model:
        raise ValueError("A model check result needs a provider and a model.")
    status = str(item.get("status") or "").strip()
    if status not in STATUSES:
        raise ValueError(f"Unknown model check status: {status!r}")
    key_kind = str(item.get("key_kind") or "key").strip()
    if key_kind not in ("key", "keyless", "missing_key"):
        key_kind = "key"
    try:
        latency = max(0, int(item.get("latency_ms") or 0))
    except (TypeError, ValueError):
        latency = 0
    return {
        "provider": provider,
        "provider_name": str(item.get("provider_name") or provider).strip()[:100],
        "model": model,
        "key_kind": key_kind,
        "status": status,
        "reason": _safe_reason(item.get("reason")),
        "latency_ms": latency,
    }


def _sanitize_key_rows(
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for row in rows:
        provider = str(row.get("provider") or "").strip().lower()[:64]
        if not provider:
            continue
        failed: list[dict[str, Any]] = []
        for item in row.get("failed") or []:
            if not isinstance(item, Mapping):
                continue
            model = str(item.get("model") or "").strip()[:200]
            if model:
                failed.append(
                    {"model": model, "reason": _safe_reason(item.get("reason"))}
                )
        skipped: list[dict[str, Any]] = []
        for item in row.get("skipped") or []:
            if not isinstance(item, Mapping):
                continue
            model = str(item.get("model") or "").strip()[:200]
            if model:
                skipped.append(
                    {"model": model, "reason": _safe_reason(item.get("reason"))}
                )
        cleaned.append(
            {
                "key_id": str(row.get("key_id") or ""),
                "key_label": str(row.get("key_label") or row.get("provider_name") or provider)[:120],
                "provider": provider,
                "provider_name": str(row.get("provider_name") or provider)[:100],
                "key_kind": (
                    str(row.get("key_kind") or "key")
                    if str(row.get("key_kind") or "key") in ("key", "keyless")
                    else "key"
                ),
                "status": str(row.get("status") or "active")[:24],
                "models_unknown": bool(row.get("models_unknown")),
                "models_error": _safe_reason(row.get("models_error")),
                "models_listed": _dedupe(row.get("models_listed") or []),
                "answered": _dedupe(row.get("answered") or []),
                "failed": failed,
                "skipped": skipped,
            }
        )
    return cleaned


def save_run(
    user_id: str,
    database_path: str | Path,
    results: Sequence[Mapping[str, Any]],
    *,
    checked_at: str | None = None,
    run_id: str | None = None,
    key_report: Sequence[Mapping[str, Any]] | None = None,
    summary: Mapping[str, Any] | None = None,
) -> int:
    """Store one check run, its key table and the newest 5 rows per model."""
    if not user_id:
        raise ValueError("A model check run needs an account.")
    path = str(database_path)
    initialize(path)
    when = checked_at or _now_iso()
    run = run_id or f"run_{uuid.uuid4().hex}"
    rows = [_sanitize_result(item) for item in results]
    keys = _sanitize_key_rows(key_report) if key_report is not None else None
    with closing(connect(path)) as connection:
        for row in rows:
            connection.execute(
                "INSERT INTO model_check_history"
                " (user_id, run_id, checked_at, provider, provider_name, model,"
                " key_kind, status, reason, latency_ms)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    run,
                    when,
                    row["provider"],
                    row["provider_name"],
                    row["model"],
                    row["key_kind"],
                    row["status"],
                    row["reason"],
                    row["latency_ms"],
                ),
            )
            connection.execute(
                "DELETE FROM model_check_history"
                " WHERE user_id = ? AND provider = ? AND model = ?"
                " AND id NOT IN ("
                "   SELECT id FROM model_check_history"
                "   WHERE user_id = ? AND provider = ? AND model = ?"
                "   ORDER BY id DESC LIMIT ?"
                " )",
                (
                    user_id,
                    row["provider"],
                    row["model"],
                    user_id,
                    row["provider"],
                    row["model"],
                    HISTORY_LIMIT,
                ),
            )
        if keys is not None:
            stored_summary = {
                "models_total": len(rows),
                "models_answered": sum(1 for row in rows if row["status"] == "answered"),
                "models_failed": sum(1 for row in rows if row["status"] == "failed"),
                "models_not_tested": sum(1 for row in rows if row["status"] == "not_tested"),
            }
            if summary is not None:
                stored_summary.update(
                    {
                        key: int(value)
                        for key, value in summary.items()
                        if key
                        in (
                            "keys_saved",
                            "keys_active",
                            "keys_answered",
                            "keyless_routes_total",
                            "keyless_routes_answered",
                            "models_unknown",
                        )
                        and isinstance(value, (int, float))
                    }
                )
            connection.execute(
                "INSERT INTO model_check_runs"
                " (user_id, run_id, checked_at, summary_json, report_json)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    user_id,
                    run,
                    when,
                    json.dumps(stored_summary, sort_keys=True),
                    json.dumps({"keys": keys}, sort_keys=True),
                ),
            )
        connection.commit()
    return len(rows)


def _latest_run_row(user_id: str, database_path: str | Path) -> Any | None:
    try:
        with closing(connect(str(database_path))) as connection:
            return connection.execute(
                "SELECT run_id, checked_at, summary_json, report_json"
                " FROM model_check_runs WHERE user_id = ? AND run_id != ?"
                " ORDER BY id DESC LIMIT 1",
                (user_id, SEED_RUN_ID),
            ).fetchone()
    except Exception:  # noqa: BLE001 - older databases have no run table
        return None


def _read_seed_report() -> dict[str, Any] | None:
    for path in (_RESOURCE_SEED, _DOCS_SEED):
        try:
            if not path.is_file():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("rows"), list):
                return data
        except (OSError, ValueError):
            continue
    return None


def ensure_seed_history(user_id: str, database_path: str | Path) -> bool:
    """Seed an empty account history from the old measured report once.

    This stays for older callers, but the Router API no longer seeds the stale
    report; it only shows real runs recorded after H7.
    """
    path = str(database_path)
    initialize(path)
    with _SEED_LOCK:
        with closing(connect(path)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS count FROM model_check_history WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if int(row["count"] or 0) > 0:
                return False
        report = _read_seed_report()
        if report is None:
            return False
        results: list[dict[str, Any]] = []
        for provider_row in report.get("rows") or []:
            if not isinstance(provider_row, Mapping):
                continue
            key_kind = str(provider_row.get("key_kind") or "key")
            for result in provider_row.get("results") or []:
                if not isinstance(result, Mapping):
                    continue
                results.append(
                    {
                        "provider": result.get("provider") or provider_row.get("provider"),
                        "provider_name": result.get("provider_name")
                        or provider_row.get("provider_name"),
                        "model": result.get("model"),
                        "key_kind": key_kind,
                        "status": result.get("status"),
                        "reason": result.get("reason"),
                        "latency_ms": result.get("latency_ms"),
                    }
                )
        if not results:
            return False
        save_run(
            user_id,
            path,
            results,
            checked_at=str(report.get("generated_at") or _now_iso()),
            run_id=SEED_RUN_ID,
        )
        return True


def _history_rows(
    user_id: str,
    database_path: str | Path,
    *,
    run_id: str | None = None,
    include_seed: bool = True,
) -> list[Any]:
    query = (
        "SELECT provider, provider_name, model, key_kind, status, reason,"
        " latency_ms, checked_at, run_id, id"
        " FROM model_check_history WHERE user_id = ?"
    )
    params: list[Any] = [user_id]
    if run_id is not None:
        query += " AND run_id = ?"
        params.append(run_id)
    elif not include_seed:
        query += " AND run_id != ?"
        params.append(SEED_RUN_ID)
    query += " ORDER BY id DESC"
    with closing(connect(str(database_path))) as connection:
        return connection.execute(query, tuple(params)).fetchall()


def _model_row(
    bucket: Mapping[str, Any], *, single_run: bool
) -> dict[str, Any] | None:
    items = bucket.get("items") or []
    if not items:
        return None
    latest = items[0]
    recent = [item["status"] for item in items]
    answered_count = sum(1 for status in recent if status == "answered")
    checks_count = len(recent)
    if checks_count < 2:
        trend = "steady"
    elif recent[0] == "answered" and recent[1] != "answered":
        trend = "up"
    elif recent[0] != "answered" and recent[1] == "answered":
        trend = "down"
    else:
        trend = "steady"
    return {
        "provider": bucket["provider"],
        "provider_name": bucket["provider_name"],
        "model": bucket["model"],
        "status": latest["status"],
        "reason": latest["reason"],
        "latency_ms": latest["latency_ms"],
        "checked_at": latest["checked_at"],
        "answered_count": answered_count,
        "checks_count": checks_count,
        "recent": recent,
        "trend": trend,
    }


def build_scoreboard(
    user_id: str,
    database_path: str | Path,
    *,
    job: Mapping[str, Any] | None = None,
    seed_if_empty: bool = False,
) -> dict[str, Any]:
    """Build the scoreboard from the latest real run only.

    Old runs and the seed report stay in history but never add stale totals to
    the live screen.
    """
    path = str(database_path)
    initialize(path)
    if seed_if_empty:
        ensure_seed_history(user_id, path)

    run_row = _latest_run_row(user_id, path)
    if run_row is not None:
        run_id = str(run_row["run_id"])
        try:
            key_payload = json.loads(run_row["report_json"] or "{}")
        except ValueError:
            key_payload = {}
        try:
            stored_summary = json.loads(run_row["summary_json"] or "{}")
        except ValueError:
            stored_summary = {}
        keys = _sanitize_key_rows(
            key_payload.get("keys") if isinstance(key_payload, Mapping) else []
        )
        grouped: dict[tuple[str, str], dict[str, Any]] = {}
        for row in _history_rows(user_id, path, run_id=run_id):
            key = (str(row["provider"]), str(row["model"]))
            if key in grouped:
                continue
            grouped[key] = {
                "provider": key[0],
                "provider_name": str(row["provider_name"] or key[0]),
                "model": key[1],
                "items": [
                    {
                        "status": str(row["status"]),
                        "reason": row["reason"],
                        "latency_ms": int(row["latency_ms"] or 0),
                        "checked_at": str(row["checked_at"]),
                    }
                ],
            }
        models = [
            item
            for item in (
                _model_row(bucket, single_run=True) for bucket in grouped.values()
            )
            if item is not None
        ]
        models = sort_models(models, "provider")
        providers_by_id: dict[str, str] = {}
        for key_row in keys:
            providers_by_id.setdefault(key_row["provider"], key_row["provider_name"])
        for model in models:
            providers_by_id.setdefault(model["provider"], model["provider_name"])
        providers = [
            {"id": provider_id, "name": providers_by_id[provider_id]}
            for provider_id in sorted(
                providers_by_id, key=lambda item: (providers_by_id[item].lower(), item)
            )
        ]
        answered = sum(1 for item in models if item["status"] == "answered")
        failed = sum(1 for item in models if item["status"] == "failed")
        skipped = sum(1 for item in models if item["status"] == "not_tested")
        return {
            "generated_at": str(run_row["checked_at"]),
            "run_id": run_id,
            "summary": {
                "models_total": len(models),
                "models_answered": answered,
                "models_failed": failed,
                "models_not_tested": skipped,
            },
            "keys_saved": int(
                stored_summary.get("keys_saved", sum(1 for row in keys if row["key_kind"] == "key"))
            ),
            "keys_active": int(
                stored_summary.get(
                    "keys_active",
                    sum(
                        1
                        for row in keys
                        if row["key_kind"] == "key" and row["status"] == "active"
                    ),
                )
            ),
            "keys_answered": int(
                stored_summary.get(
                    "keys_answered",
                    sum(
                        1
                        for row in keys
                        if row["key_kind"] == "key" and row["answered"]
                    ),
                )
            ),
            "keyless_routes_total": int(
                stored_summary.get(
                    "keyless_routes_total",
                    sum(1 for row in keys if row["key_kind"] == "keyless"),
                )
            ),
            "keyless_routes_answered": int(
                stored_summary.get(
                    "keyless_routes_answered",
                    sum(
                        1
                        for row in keys
                        if row["key_kind"] == "keyless" and row["answered"]
                    ),
                )
            ),
            "models_unknown": int(
                stored_summary.get(
                    "models_unknown", sum(1 for row in keys if row["models_unknown"])
                )
            ),
            "providers": providers,
            "keys": keys,
            "models": models,
            "job": dict(job) if job is not None else None,
        }

    history = _history_rows(user_id, path, include_seed=seed_if_empty)
    grouped = {}
    for row in history:
        key = (str(row["provider"]), str(row["model"]))
        bucket = grouped.get(key)
        if bucket is None:
            bucket = {
                "provider": key[0],
                "provider_name": str(row["provider_name"] or key[0]),
                "model": key[1],
                "items": [],
            }
            grouped[key] = bucket
        if len(bucket["items"]) < HISTORY_LIMIT:
            bucket["items"].append(
                {
                    "status": str(row["status"]),
                    "reason": row["reason"],
                    "latency_ms": int(row["latency_ms"] or 0),
                    "checked_at": str(row["checked_at"]),
                }
            )
    models = [
        item
        for item in (
            _model_row(bucket, single_run=False) for bucket in grouped.values()
        )
        if item is not None
    ]
    models = sort_models(models, "provider")
    providers_by_id = {}
    for model in models:
        providers_by_id.setdefault(model["provider"], model["provider_name"])
    providers = [
        {"id": provider_id, "name": providers_by_id[provider_id]}
        for provider_id in sorted(
            providers_by_id, key=lambda item: (providers_by_id[item].lower(), item)
        )
    ]
    summary = {
        "models_total": len(models),
        "models_answered": sum(1 for model in models if model["status"] == "answered"),
        "models_failed": sum(1 for model in models if model["status"] == "failed"),
        "models_not_tested": sum(1 for model in models if model["status"] == "not_tested"),
    }
    generated_at = max((model["checked_at"] for model in models), default=None)
    return {
        "generated_at": generated_at,
        "run_id": None,
        "summary": summary,
        "keys_saved": 0,
        "keys_active": 0,
        "keys_answered": 0,
        "keyless_routes_total": 0,
        "keyless_routes_answered": 0,
        "models_unknown": 0,
        "providers": providers,
        "keys": [],
        "models": models,
        "job": dict(job) if job is not None else None,
    }


def _select_targets(
    targets: Sequence[Mapping[str, Any]], provider: str | None
) -> list[Mapping[str, Any]]:
    selected = list(targets)
    if provider:
        selected = [target for target in selected if target.get("provider") == provider]
        if not selected:
            raise ValueError("No models are listed for that provider.")

    # Every saved key gets its own row and test. Keyless routes are one per
    # provider because the pool only enables each keyless tier once.
    chosen: list[Mapping[str, Any]] = []
    seen_keyless: set[str] = set()
    for target in selected:
        kind = str(target.get("key_kind") or "key")
        provider_id = str(target.get("provider") or "")
        if kind != "key":
            if provider_id in seen_keyless:
                continue
            seen_keyless.add(provider_id)
        chosen.append(target)
    return chosen


def run_check(
    user_id: str,
    database_path: str | Path,
    pool: Any,
    *,
    provider: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    run_id: str | None = None,
    on_progress: Callable[[Mapping[str, Any]], None] | None = None,
    on_total: Callable[[int], None] | None = None,
) -> dict[str, Any]:
    """Run one real check synchronously and store its results."""
    if not database_path:
        raise ValueError("The database is not ready for model checks.")
    provider_id = str(provider or "").strip().lower() or None
    targets = _select_targets(collect_targets(pool), provider_id)
    short_timeout = max(2.0, min(float(timeout), 8.0))
    probe_pool = copy.copy(pool)
    probe_pool.timeout_seconds = short_timeout
    original_provider_config = getattr(pool, "_provider_config", None)

    if callable(original_provider_config):
        def short_timeout_config(provider_key: str) -> dict[str, Any]:
            config = dict(original_provider_config(provider_key) or {})
            config.pop("timeout_seconds", None)
            return config

        probe_pool._provider_config = short_timeout_config  # type: ignore[method-assign]

    all_results: list[dict[str, Any]] = []
    key_rows: list[dict[str, Any]] = []

    def progress(result: Mapping[str, Any]) -> None:
        if on_progress is not None:
            on_progress(result)

    for target in targets:
        provider_key = str(target.get("provider") or "")
        api_key = str(target.get("api_key") or "")
        models = list(target.get("model_list") or [])
        models_unknown = not models
        models_error = _safe_reason(target.get("models_error"))
        if provider_has_model_list(provider_key):
            fetched, error = discover_models(
                probe_pool, target, timeout=short_timeout
            )
            if fetched:
                models = fetched
                models_unknown = False
                models_error = None
                _persist_key_models(pool, target, fetched, None)
            else:
                error_text = _safe_reason(_redact_key(error or "The provider gave no model list.", api_key))
                models_error = error_text
                if models:
                    models_unknown = False
                else:
                    models_unknown = True
                    models = []
                if str(target.get("key_kind") or "key") == "key":
                    _persist_key_models(pool, target, [], error_text)
        else:
            models_unknown = not models
        tested_models = [] if models_unknown else _dedupe(models)
        if on_total is not None:
            on_total(len(tested_models))
        probe_target = dict(target)
        probe_target["model_list"] = tested_models
        outcome = check_target(probe_pool, probe_target, on_result=progress)
        results: list[dict[str, Any]] = []
        for result in outcome["results"]:
            row = {
                **result,
                "provider": provider_key or result.get("provider"),
                "provider_name": result.get("provider_name")
                or target.get("provider_name")
                or provider_key,
                "key_kind": target.get("key_kind") or "key",
            }
            row["reason"] = _safe_reason(_redact_key(row.get("reason"), api_key))
            results.append(row)
            all_results.append(row)
        key_rows.append(
            {
                "key_id": str(target.get("key_id") or ""),
                "key_label": str(target.get("key_label") or provider_key),
                "provider": provider_key,
                "provider_name": str(target.get("provider_name") or provider_key),
                "key_kind": str(target.get("key_kind") or "key"),
                "status": str(target.get("entry_status") or "active"),
                "models_unknown": models_unknown,
                "models_error": models_error,
                "models_listed": tested_models,
                "answered": [
                    item["model"]
                    for item in results
                    if item.get("status") == "answered"
                ],
                "failed": [
                    {"model": item["model"], "reason": item.get("reason")}
                    for item in results
                    if item.get("status") == "failed"
                ],
                "skipped": [
                    {"model": item["model"], "reason": item.get("reason")}
                    for item in results
                    if item.get("status") == "not_tested"
                ],
            }
        )

    checked_at = _now_iso()
    actual_run_id = run_id or f"run_{uuid.uuid4().hex}"
    keys_saved = sum(1 for row in key_rows if row["key_kind"] == "key")
    keys_active = sum(
        1
        for row in key_rows
        if row["key_kind"] == "key" and row["status"] == "active"
    )
    keys_answered = sum(
        1
        for row in key_rows
        if row["key_kind"] == "key" and row["answered"]
    )
    keyless_total = sum(1 for row in key_rows if row["key_kind"] == "keyless")
    keyless_answered = sum(
        1
        for row in key_rows
        if row["key_kind"] == "keyless" and row["answered"]
    )
    models_unknown = sum(1 for row in key_rows if row["models_unknown"])
    summary = {
        "models_total": len(all_results),
        "models_answered": sum(
            1 for item in all_results if item["status"] == "answered"
        ),
        "models_failed": sum(1 for item in all_results if item["status"] == "failed"),
        "models_not_tested": sum(
            1 for item in all_results if item["status"] == "not_tested"
        ),
        "keys_saved": keys_saved,
        "keys_active": keys_active,
        "keys_answered": keys_answered,
        "keyless_routes_total": keyless_total,
        "keyless_routes_answered": keyless_answered,
        "models_unknown": models_unknown,
    }
    save_run(
        user_id,
        database_path,
        all_results,
        checked_at=checked_at,
        run_id=actual_run_id,
        key_report=key_rows,
        summary=summary,
    )
    with _JOBS_LOCK:
        _LAST_FINISHED[user_id] = time.monotonic()
    return build_scoreboard(user_id, database_path, seed_if_empty=False)


def get_job(user_id: str) -> dict[str, Any] | None:
    with _JOBS_LOCK:
        job = _JOBS.get(user_id)
        return dict(job) if job else None


def _cooldown_remaining(user_id: str, database_path: str | Path | None) -> int:
    remaining = 0.0
    with _JOBS_LOCK:
        last = _LAST_FINISHED.get(user_id)
        if last is not None:
            remaining = max(0.0, COOLDOWN_SECONDS - (time.monotonic() - last))
    if database_path:
        try:
            with closing(connect(str(database_path))) as connection:
                row = connection.execute(
                    "SELECT checked_at FROM model_check_runs"
                    " WHERE user_id = ? AND run_id != ?"
                    " ORDER BY id DESC LIMIT 1",
                    (user_id, SEED_RUN_ID),
                ).fetchone()
        except Exception:  # noqa: BLE001 - older databases have no run table
            row = None
        when = _parse_iso(row["checked_at"] if row is not None else None)
        if when is not None:
            age = (datetime.now(timezone.utc) - when).total_seconds()
            remaining = max(remaining, COOLDOWN_SECONDS - age)
    if remaining <= 0:
        return 0
    return max(1, int(math.ceil(remaining)))


def _run_job(
    user_id: str,
    database_path: str,
    pool: Any,
    targets: Sequence[Mapping[str, Any]],
    timeout: float,
    job: dict[str, Any],
) -> None:
    try:
        def progress(result: Mapping[str, Any]) -> None:
            with _JOBS_LOCK:
                job["done"] = min(int(job["total"]), int(job["done"]) + 1)
                provider_name = str(result.get("provider_name") or result.get("provider") or "")
                job["current"] = f"{provider_name} · {result.get('model') or ''}".strip(" ·")

        def add_total(count: int) -> None:
            with _JOBS_LOCK:
                job["total"] = int(job["total"]) + max(0, int(count))

        report = run_check(
            user_id,
            database_path,
            pool,
            provider=job.get("provider"),
            timeout=timeout,
            run_id=str(job.get("run_id") or ""),
            on_progress=progress,
            on_total=add_total,
        )
        with _JOBS_LOCK:
            job.update(
                running=False,
                blocked=False,
                cooldown_remaining=0,
                done=int(job["total"]),
                current="",
                finished_at=_now_iso(),
                error=None,
                summary=report["summary"],
            )
    except Exception:  # noqa: BLE001 - keep the job quiet and key-free
        with _JOBS_LOCK:
            _LAST_FINISHED[user_id] = time.monotonic()
            job.update(
                running=False,
                current="",
                finished_at=_now_iso(),
                error="The model check could not finish. Try again from the Router page.",
            )


def start_check(
    user_id: str,
    database_path: str | Path | None,
    pool: Any,
    *,
    provider: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Start one check at a time, with a short cooldown between runs."""
    if not database_path:
        raise ValueError("The database is not ready for model checks.")
    provider_id = str(provider or "").strip().lower() or None
    with _JOBS_LOCK:
        existing = _JOBS.get(user_id)
        if existing and existing.get("running"):
            return dict(existing)
        remaining = _cooldown_remaining(user_id, database_path)
        if remaining > 0:
            blocked = dict(existing) if existing else {
                "running": False,
                "provider": provider_id,
                "done": 0,
                "total": 0,
                "current": "",
                "started_at": _now_iso(),
                "finished_at": None,
                "error": None,
                "summary": None,
                "run_id": None,
            }
            blocked.update(
                running=False,
                blocked=True,
                cooldown_remaining=remaining,
                current="",
                error=None,
            )
            return blocked
        targets = _select_targets(collect_targets(pool), provider_id)
        job: dict[str, Any] = {
            "running": True,
            "blocked": False,
            "cooldown_remaining": 0,
            "provider": provider_id,
            "done": 0,
            "total": 0,
            "current": "",
            "started_at": _now_iso(),
            "finished_at": None,
            "error": None,
            "summary": None,
            "run_id": f"run_{uuid.uuid4().hex}",
        }
        _JOBS[user_id] = job
    thread = threading.Thread(
        target=_run_job,
        args=(user_id, str(database_path), pool, targets, max(2.0, float(timeout)), job),
        name=f"model-check-{user_id}",
        daemon=True,
    )
    try:
        thread.start()
    except Exception:  # noqa: BLE001
        with _JOBS_LOCK:
            job.update(
                running=False,
                finished_at=_now_iso(),
                error="The model check could not start. Try again.",
            )
    return dict(job)
