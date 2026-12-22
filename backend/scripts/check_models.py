"""Run one tiny real request per model in the local key pool.

Writes docs/model-check.json, docs/model-check.md and a small frontend report
snapshot. It never prints or stores a provider key or any part of one. Missing
keys and skipped models are recorded as not tested, never as working.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services import free_catalog  # noqa: E402
from app.services.nexus_router import (  # noqa: E402
    _extract_text,
    local_pool_for_cli,
)

PROMPT = "say ok"
DEFAULT_TIMEOUT_SECONDS = 5.0
AUTH_ERROR_LIMIT = 2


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


def check_target(pool: Any, target: Mapping[str, Any]) -> dict[str, Any]:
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
            results.append(skipped(model, missing_reason))
        return {"key_id": target.get("key_id"), "results": results}

    for model in models:
        if auth_errors >= AUTH_ERROR_LIMIT:
            results.append(skipped(model, "Stopped after 2 auth errors on this key."))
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
            results.append(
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
            results.append(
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
        results.append(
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


def build_report(
    checked: Sequence[Mapping[str, Any]],
    *,
    timeout_seconds: float,
    generated_at: str | None = None,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for item in checked:
        results = list(item.get("results") or [])
        answered = sum(1 for r in results if r.get("status") == "answered")
        failed = sum(1 for r in results if r.get("status") == "failed")
        skipped = sum(1 for r in results if r.get("status") == "not_tested")
        rows.append(
            {
                "provider": str(item.get("provider") or ""),
                "provider_name": str(item.get("provider_name") or ""),
                "key_kind": str(item.get("key_kind") or "key"),
                "key_id": item.get("key_id"),
                "key_label": str(item.get("key_label") or ""),
                "models_total": len(results),
                "models_answered": answered,
                "models_failed": failed,
                "models_not_tested": skipped,
                "results": results,
            }
        )
    summary = summarize_rows(rows)
    not_tested = [
        {
            "provider": row["provider"],
            "provider_name": row["provider_name"],
            "reason": "No key saved in this pool."
            if row["key_kind"] == "missing_key"
            else str((row["results"][0].get("reason") if row["results"] else "Not tested.")),
            "models": row["models_total"],
        }
        for row in rows
        if row["models_answered"] == 0
    ]
    return {
        "generated_at": generated_at
        or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "prompt": PROMPT,
        "timeout_seconds": timeout_seconds,
        "summary": summary,
        "rows": rows,
        "not_tested": not_tested,
    }


def render_markdown(report: Mapping[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "# Nexus model check",
        "",
        f"Real check run: `{report['generated_at']}`.",
        f"One tiny request (`{report['prompt']}`) per model, one model at a time, "
        f"with a {report['timeout_seconds']} second timeout.",
        "A model is counted as answered only after a real non-empty reply.",
        "A listed model is never counted as working.",
        "",
        "## Totals",
        "",
        f"- **{summary['keys_answered']} keys answered** "
        f"({summary['keys_total']} saved keys in the pool)",
        f"- **{summary['models_answered']} models answered** "
        f"of {summary['models_total']} listed models",
        f"- **{summary['models_failed']} failed**",
        f"- **{summary['models_not_tested']} not tested**",
        f"- **{summary['keyless_routes_answered']} keyless routes answered** "
        f"of {summary['keyless_routes_total']} enabled",
        "",
        "Keys answered counts saved provider keys only. Keyless routes have no key "
        "and are shown separately.",
        "",
        "## Per-provider results",
        "",
        "| Provider | Key label | Kind | Models on that key | Answered | Failed | Not tested |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for row in report["rows"]:
        label = str(row["key_label"]).replace("|", "\\|")
        lines.append(
            f"| {row['provider_name']} (`{row['provider']}`) | {label} | "
            f"{row['key_kind']} | {row['models_total']} | {row['models_answered']} | "
            f"{row['models_failed']} | {row['models_not_tested']} |"
        )
    lines += [
        "",
        "## Providers with no answers or not tested",
        "",
    ]
    if report["not_tested"]:
        lines += [
            "| Provider | Models | Reason |",
            "| --- | ---: | --- |",
        ]
        for row in report["not_tested"]:
            lines.append(
                f"| {row['provider_name']} (`{row['provider']}`) | {row['models']} | "
                f"{row['reason']} |"
            )
    else:
        lines.append("Every provider answered at least one model.")
    lines += [
        "",
        "## Model results",
        "",
        "| Provider | Key label | Model | Status | Reason | Time |",
        "| --- | --- | --- | --- | --- | ---: |",
    ]
    for row in report["rows"]:
        label = str(row["key_label"]).replace("|", "\\|")
        for result in row["results"]:
            reason = str(result.get("reason") or "").replace("|", "\\|")
            model = str(result.get("model") or "").replace("|", "\\|")
            lines.append(
                f"| {row['provider_name']} | {label} | `{model}` | "
                f"{result.get('status')} | {reason} | {result.get('latency_ms', 0)} ms |"
            )
    lines.append("")
    return "\n".join(lines)


def render_frontend_ts(report: Mapping[str, Any]) -> str:
    summary = report["summary"]
    generated_at = report["generated_at"]
    models = []
    providers: dict[str, str] = {}
    for row in report["rows"]:
        for result in row.get("results") or []:
            provider = str(result.get("provider") or row["provider"])
            provider_name = str(result.get("provider_name") or row["provider_name"])
            status = str(result.get("status") or "not_tested")
            providers.setdefault(provider, provider_name)
            models.append(
                {
                    "provider": provider,
                    "provider_name": provider_name,
                    "model": str(result.get("model") or ""),
                    "status": status,
                    "reason": result.get("reason"),
                    "latency_ms": int(result.get("latency_ms") or 0),
                    "checked_at": generated_at,
                    "answered_count": 1 if status == "answered" else 0,
                    "checks_count": 1,
                    "recent": [status],
                    "trend": "steady",
                }
            )
    models.sort(
        key=lambda item: (
            item["provider_name"].lower(),
            item["provider"].lower(),
            item["model"].lower(),
        )
    )
    payload = {
        "generated_at": generated_at,
        "summary": summary,
        "providers": [
            {"id": provider_id, "name": providers[provider_id]}
            for provider_id in sorted(
                providers, key=lambda item: (providers[item].lower(), item)
            )
        ],
        "models": models,
        "rows": [
            {
                key: row[key]
                for key in (
                    "provider",
                    "provider_name",
                    "key_kind",
                    "key_label",
                    "models_total",
                    "models_answered",
                    "models_failed",
                    "models_not_tested",
                )
            }
            for row in report["rows"]
        ],
    }
    return (
        "// Generated by backend/scripts/check_models.py. Do not edit by hand.\n"
        f"export const MODEL_CHECK_REPORT = {json.dumps(payload, indent=2)} as const\n"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one tiny real request per pool model.")
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="Per-request timeout in seconds. Minimum 2.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    timeout = max(2.0, min(float(args.timeout), 120.0))
    pool = local_pool_for_cli()
    pool.timeout_seconds = timeout
    # Some catalog entries carry long provider timeouts (120s or 180s). This
    # check must stay cheap, so cap every route at the requested short timeout.
    original_provider_config = pool._provider_config

    def short_timeout_config(provider: str) -> dict[str, Any]:
        config = dict(original_provider_config(provider) or {})
        config.pop("timeout_seconds", None)
        return config

    pool._provider_config = short_timeout_config  # type: ignore[method-assign]
    targets = collect_targets(pool)
    checked: list[dict[str, Any]] = []
    for target in targets:
        provider = target["provider"]
        kind = target["key_kind"]
        models = _dedupe(target.get("model_list") or [])
        print(
            f"{provider} ({kind}): {len(models)} model(s)",
            file=sys.stderr,
        )
        outcome = check_target(pool, target)
        checked.append({**target, **outcome})
        for result in outcome["results"]:
            print(
                f"  {provider} {result['model']}: {result['status']}"
                + (f" - {result['reason']}" if result.get("reason") else ""),
                file=sys.stderr,
            )

    report = build_report(checked, timeout_seconds=timeout)
    docs_dir = REPO_ROOT / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "model-check.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    seed_report = BACKEND_ROOT / "app" / "resources" / "model_check_seed.json"
    seed_report.parent.mkdir(parents=True, exist_ok=True)
    seed_report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (docs_dir / "model-check.md").write_text(
        render_markdown(report), encoding="utf-8"
    )
    frontend_report = REPO_ROOT / "apps" / "web" / "src" / "lib" / "modelCheckReport.ts"
    frontend_report.parent.mkdir(parents=True, exist_ok=True)
    frontend_report.write_text(render_frontend_ts(report), encoding="utf-8")

    summary = report["summary"]
    print(
        f"{summary['keys_answered']} keys answered, "
        f"{summary['models_answered']} models answered, "
        f"{summary['models_failed']} failed, "
        f"{summary['models_not_tested']} not tested",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
