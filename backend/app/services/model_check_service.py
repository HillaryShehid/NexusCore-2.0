"""Honest model checks and the Router model scoreboard.

A model counts as answered only after a real, non-empty reply. The service
stores the latest few runs per model in the existing database and never stores
or logs a provider key or any part of one.
"""

from __future__ import annotations

import copy
import json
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

PROMPT = "say ok"
DEFAULT_TIMEOUT_SECONDS = 4.0
AUTH_ERROR_LIMIT = 2
HISTORY_LIMIT = 5
STATUSES = ("answered", "failed", "not_tested")
REASON_MAX = 240

_RESOURCE_SEED = Path(__file__).resolve().parent.parent / "resources" / "model_check_seed.json"
_DOCS_SEED = Path(__file__).resolve().parents[3] / "docs" / "model-check.json"

_SEED_LOCK = threading.Lock()
_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_reason(reason: Any) -> str | None:
    text = str(reason or "").strip()
    if not text:
        return None
    text = re.sub(r"(?i)(bearer\s+)\S+", r"\1[redacted]", text)
    text = re.sub(r"\s+", " ", text)
    return text[:REASON_MAX]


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
    """List keyed entries, enabled keyless routes, and providers with no key."""
    state, entries = pool._entries()
    rows: list[dict[str, Any]] = []
    seen_providers: set[str] = set()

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
        base_url = str(entry.get("base_url") or "") if custom else str(config.get("base_url") or "")
        rows.append(
            {
                "provider": provider,
                "provider_name": provider_name,
                "key_kind": "key",
                "key_id": str(entry.get("id") or ""),
                "key_label": str(entry.get("label") or entry.get("id") or provider),
                "api_key": str(entry.get("api_key") or ""),
                "base_url": base_url,
                "model_list": _dedupe(pool._entry_models(entry)),
                "entry_status": str(entry.get("status") or "active"),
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
        rows.append(
            {
                "provider": provider,
                "provider_name": str(config.get("name") or provider),
                "key_kind": "keyless",
                "key_id": str(entry.get("id") or f"keyless_{provider}"),
                "key_label": f"{config.get('name') or provider} (keyless)",
                "api_key": str(entry.get("api_key") or config.get("anonymous_key") or ""),
                "base_url": str(config.get("base_url") or ""),
                "model_list": _dedupe(pool._keyless_models(provider)),
                "entry_status": "active",
                "custom": False,
            }
        )

    catalog = free_catalog.read_catalog(pool.catalog_file) or {}
    providers = catalog.get("providers") if isinstance(catalog.get("providers"), dict) else {}
    for provider_id, record in providers.items():
        provider = str(provider_id or "").strip().lower()
        if not provider or provider in seen_providers:
            continue
        config = pool._provider_config(provider) or {}
        models = _dedupe(pool._available_chat_models(provider, None, config))
        if not models:
            continue
        seen_providers.add(provider)
        rows.append(
            {
                "provider": provider,
                "provider_name": str(config.get("name") or provider),
                "key_kind": "missing_key",
                "key_id": None,
                "key_label": "No key saved",
                "api_key": "",
                "base_url": str(config.get("base_url") or ""),
                "model_list": models,
                "entry_status": "missing",
                "custom": False,
            }
        )

    return rows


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
        status, data, detail = pool._send(
            provider,
            base_url,
            api_key,
            model,
            [{"role": "user", "content": PROMPT}],
        )
        latency_ms = max(0, int(round((time.monotonic() - started) * 1000)))
        if status == 0 or status >= 400:
            reason = plain_reason(status, detail)
            if status in (401, 403):
                auth_errors += 1
            add(
                {
                    "model": model,
                    "provider": provider,
                    "provider_name": provider_name,
                    "status": "failed",
                    "reason": reason,
                    "latency_ms": latency_ms,
                }
            )
            continue
        text = str(_extract_text(data or {}) or "").strip()
        if not text:
            add(
                {
                    "model": model,
                    "provider": provider,
                    "provider_name": provider_name,
                    "status": "failed",
                    "reason": "The provider returned an empty reply.",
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


def save_run(
    user_id: str,
    database_path: str | Path,
    results: Sequence[Mapping[str, Any]],
    *,
    checked_at: str | None = None,
    run_id: str | None = None,
) -> int:
    """Store one check run and keep only the newest 5 rows per model."""
    if not user_id:
        raise ValueError("A model check run needs an account.")
    path = str(database_path)
    initialize(path)
    when = checked_at or _now_iso()
    run = run_id or f"run_{uuid.uuid4().hex}"
    rows = [_sanitize_result(item) for item in results]
    if not rows:
        return 0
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
        connection.commit()
    return len(rows)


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
    """Seed an empty account history from the real measured report once."""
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
            run_id="seed-report",
        )
        return True


def _history_rows(user_id: str, database_path: str | Path) -> list[Any]:
    with closing(connect(str(database_path))) as connection:
        return connection.execute(
            "SELECT provider, provider_name, model, key_kind, status, reason,"
            " latency_ms, checked_at, id"
            " FROM model_check_history WHERE user_id = ?"
            " ORDER BY id DESC",
            (user_id,),
        ).fetchall()


def build_scoreboard(
    user_id: str,
    database_path: str | Path,
    *,
    job: Mapping[str, Any] | None = None,
    seed_if_empty: bool = True,
) -> dict[str, Any]:
    """Build the scoreboard from stored real results."""
    path = str(database_path)
    if seed_if_empty:
        ensure_seed_history(user_id, path)
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for row in _history_rows(user_id, path):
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

    models: list[dict[str, Any]] = []
    for bucket in grouped.values():
        items = bucket["items"]
        if not items:
            continue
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
        models.append(
            {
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
        )

    models = sort_models(models, "provider")
    providers_by_id: dict[str, str] = {}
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
        "summary": summary,
        "providers": providers,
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

    def rank(target: Mapping[str, Any]) -> int:
        kind = str(target.get("key_kind") or "key")
        status = str(target.get("entry_status") or "")
        if kind == "key":
            return 0 if status == "active" else 1
        if kind == "keyless":
            return 2
        return 3

    chosen: dict[str, Mapping[str, Any]] = {}
    order: list[str] = []
    for target in selected:
        provider_id = str(target.get("provider") or "")
        if provider_id not in chosen:
            chosen[provider_id] = target
            order.append(provider_id)
        elif rank(target) < rank(chosen[provider_id]):
            chosen[provider_id] = target
    return [chosen[provider_id] for provider_id in order]


def get_job(user_id: str) -> dict[str, Any] | None:
    with _JOBS_LOCK:
        job = _JOBS.get(user_id)
        return dict(job) if job else None


def _run_job(
    user_id: str,
    database_path: str,
    pool: Any,
    targets: Sequence[Mapping[str, Any]],
    timeout: float,
    job: dict[str, Any],
) -> None:
    try:
        probe_pool = copy.copy(pool)
        probe_pool.timeout_seconds = timeout
        original_provider_config = pool._provider_config

        def short_timeout_config(provider_id: str) -> dict[str, Any]:
            config = dict(original_provider_config(provider_id) or {})
            config.pop("timeout_seconds", None)
            return config

        probe_pool._provider_config = short_timeout_config  # type: ignore[method-assign]

        all_results: list[dict[str, Any]] = []

        def progress(result: Mapping[str, Any]) -> None:
            with _JOBS_LOCK:
                job["done"] = min(int(job["total"]), int(job["done"]) + 1)
                provider_name = str(result.get("provider_name") or result.get("provider") or "")
                job["current"] = f"{provider_name} · {result.get('model') or ''}".strip(" ·")

        for target in targets:
            outcome = check_target(probe_pool, target, on_result=progress)
            for result in outcome["results"]:
                all_results.append(
                    {
                        **result,
                        "provider": target.get("provider") or result.get("provider"),
                        "provider_name": target.get("provider_name")
                        or result.get("provider_name")
                        or target.get("provider"),
                        "key_kind": target.get("key_kind") or "key",
                    }
                )
        checked_at = _now_iso()
        save_run(
            user_id,
            database_path,
            all_results,
            checked_at=checked_at,
            run_id=f"run_{uuid.uuid4().hex}",
        )
        summary = {
            "models_total": len(all_results),
            "models_answered": sum(1 for r in all_results if r["status"] == "answered"),
            "models_failed": sum(1 for r in all_results if r["status"] == "failed"),
            "models_not_tested": sum(1 for r in all_results if r["status"] == "not_tested"),
        }
        with _JOBS_LOCK:
            job.update(
                running=False,
                done=int(job["total"]),
                current="",
                finished_at=_now_iso(),
                error=None,
                summary=summary,
            )
    except Exception:  # noqa: BLE001 - keep the job quiet and key-free
        with _JOBS_LOCK:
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
    """Start one cheap check for one provider or all testable providers."""
    if not database_path:
        raise ValueError("The database is not ready for model checks.")
    provider_id = str(provider or "").strip().lower() or None
    with _JOBS_LOCK:
        existing = _JOBS.get(user_id)
        if existing and existing.get("running"):
            return dict(existing)
    targets = _select_targets(collect_targets(pool), provider_id)
    total = sum(len(_dedupe(target.get("model_list") or [])) for target in targets)
    job: dict[str, Any] = {
        "running": True,
        "provider": provider_id,
        "done": 0,
        "total": total,
        "current": "",
        "started_at": _now_iso(),
        "finished_at": None,
        "error": None,
        "summary": None,
    }
    with _JOBS_LOCK:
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
