"""Money guard: estimate paid jobs before they run and keep a small spend log.

The estimate never calls a model. It uses the provider price table and a
token estimate from the message size, plus fixed service estimates for site
deploys, custom domains, outbound email batches and hosted browser jobs.
Only dollar estimates and reported usage numbers are stored: no secrets, no
card numbers and no provider bills.
"""

from __future__ import annotations

import math
import re
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from app.db import connect, initialize
from app.services import token_compressor

DOLLAR = 100
DEFAULT_MONTHLY_LIMIT_CENTS = 500
DEFAULT_JOB_LIMIT_CENTS = 100
MAX_LIMIT_CENTS = 1_000_000
MONTHLY_SETTING = "money_guard_monthly_limit_cents"
JOB_SETTING = "money_guard_job_limit_cents"
FREE_ONLY_SETTING = "money_guard_free_only"

# Fixed service estimates, in cents. These are planning numbers only.
SITE_DEPLOY_CENTS = 5
CUSTOM_DOMAIN_CENTS = 10
OUTBOUND_EMAIL_CENTS = 1
HOSTED_BROWSER_CENTS = 2
HOSTED_CRAWL_CENTS = 2

# Provider price table in USD per 1 million tokens: (input, output).
# Free and keyless providers are zero. Unknown providers use the default row.
MODEL_PRICE_TABLE: dict[str, tuple[float, float]] = {
    "openai": (2.50, 10.00),
    "anthropic": (3.00, 15.00),
    "gemini": (0.30, 2.50),
    "groq": (0.59, 0.79),
    "cerebras": (0.60, 0.60),
    "mistral": (0.20, 0.60),
    "cohere": (0.15, 0.60),
    "deepseek": (0.27, 1.10),
    "openrouter": (0.50, 1.50),
    "nvidia": (0.20, 0.20),
    "zai": (0.20, 0.80),
    "cloudflare": (0.10, 0.30),
    "siliconflow": (0.20, 0.60),
    "sambanova": (0.20, 0.60),
    "huggingface": (0.20, 0.60),
    "deepinfra": (0.20, 0.60),
    "freellmapi": (0.00, 0.00),
    "pollinations": (0.00, 0.00),
    "default": (1.00, 2.00),
}


def _now(now: datetime | None = None) -> datetime:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _stamp(now: datetime | None = None) -> str:
    return _now(now).isoformat(timespec="seconds")


def day_key(now: datetime | None = None) -> str:
    return _now(now).date().isoformat()


def month_key(now: datetime | None = None) -> str:
    return _now(now).strftime("%Y-%m")


def format_usd(cents: int) -> str:
    value = max(0, int(cents))
    return f"${value / DOLLAR:.2f}"


def _provider_from_base_url(base_url: str) -> str:
    host = (base_url or "").lower()
    if "groq.com" in host:
        return "groq"
    if "openai.com" in host:
        return "openai"
    if "anthropic.com" in host:
        return "anthropic"
    if "generativelanguage.googleapis.com" in host:
        return "gemini"
    if "openrouter.ai" in host:
        return "openrouter"
    if "mistral.ai" in host:
        return "mistral"
    if "deepseek.com" in host:
        return "deepseek"
    if "cerebras.ai" in host:
        return "cerebras"
    if "cohere.ai" in host or "cohere.com" in host:
        return "cohere"
    if "pollinations.ai" in host:
        return "pollinations"
    return "default"


def _rates(provider: str, model: str = "") -> tuple[float, float]:
    lower_model = (model or "").strip().lower()
    provider = (provider or "").strip().lower() or "default"
    if lower_model.endswith(":free") or lower_model == "openai" and provider == "pollinations":
        return 0.0, 0.0
    if provider in {"pollinations", "freellmapi"}:
        return 0.0, 0.0
    return MODEL_PRICE_TABLE.get(provider, MODEL_PRICE_TABLE["default"])


def model_price_cents(
    provider: str, model: str, tokens_in: int, tokens_out: int
) -> int:
    rate_in, rate_out = _rates(provider, model)
    if rate_in <= 0 and rate_out <= 0:
        return 0
    dollars = (
        max(0, int(tokens_in)) * rate_in + max(0, int(tokens_out)) * rate_out
    ) / 1_000_000
    return max(1, int(math.ceil(dollars * DOLLAR)))


def estimate_chat_cost(
    gateway: Any,
    prompt: str,
    history: Sequence[Mapping[str, Any]] | None = None,
    *,
    image: bool = False,
) -> int:
    """Estimate one model call without calling a model. Free route returns 0."""
    if gateway is None:
        return 0
    router = getattr(gateway, "key_router", None)
    configured = bool(getattr(gateway, "configured", False))
    has_pool = bool(
        router is not None
        and callable(getattr(router, "has_keys", None))
        and router.has_keys()
    )
    if not configured and not has_pool:
        return 0
    free_route = getattr(router, "has_free_route", None)
    if callable(free_route):
        try:
            if free_route():
                return 0
        except Exception:  # noqa: BLE001 - a broken pool must not block a free job
            pass

    base_url = str(getattr(gateway, "base_url", "") or "")
    model = str(getattr(gateway, "model", "") or "")
    provider = _provider_from_base_url(base_url)
    if provider in {"pollinations", "freellmapi"} or model.strip().lower().endswith(":free"):
        return 0
    if base_url == "" and has_pool:
        provider = "default"

    tokens_in = max(1, token_compressor.estimate_text_tokens(prompt or ""))
    if history:
        tokens_in += max(0, token_compressor.estimate_messages_tokens(history))
    if image:
        tokens_in += 256
    tokens_out = max(64, min(1024, max(128, tokens_in // 2)))
    return model_price_cents(provider, model, tokens_in, tokens_out)


def chat_service_label(gateway: Any, routing: Mapping[str, Any] | None = None) -> str:
    if routing:
        provider = str(routing.get("provider") or "").strip()
        model = str(routing.get("model") or "").strip()
        if provider and model:
            return f"{provider}/{model}"
        if model or provider:
            return model or provider
    if gateway is None:
        return "Model route"
    provider = _provider_from_base_url(str(getattr(gateway, "base_url", "") or ""))
    model = str(getattr(gateway, "model", "") or "").strip()
    if provider == "default" and not model:
        return "Paid model route"
    return f"{provider}/{model}" if model else provider


def actual_chat_cost_cents(
    usage_events: Sequence[Mapping[str, Any]] | None,
    routing: Mapping[str, Any] | None = None,
) -> int | None:
    """Cost from reported usage tokens. Returns None when nothing was reported."""
    for event in usage_events or []:
        if not isinstance(event, Mapping):
            continue
        try:
            tokens_in = int(event.get("tokens_in") or 0)
            tokens_out = int(event.get("tokens_out") or 0)
        except (TypeError, ValueError):
            continue
        if tokens_in <= 0 and tokens_out <= 0:
            continue
        provider = str(
            event.get("provider")
            or (routing or {}).get("provider")
            or "default"
        )
        model = str(
            event.get("model")
            or (routing or {}).get("model")
            or ""
        )
        return model_price_cents(provider, model, tokens_in, tokens_out)
    return None


def estimate_job(kind: str, count: int = 1) -> int:
    """Fixed price table for jobs that cost money."""
    quantity = max(1, int(count or 1))
    key = (kind or "").strip().lower()
    if key in {"chat", "paid_model_call", "model_call"}:
        return 1
    if key == "site_deploy":
        return SITE_DEPLOY_CENTS
    if key == "custom_domain":
        return CUSTOM_DOMAIN_CENTS
    if key in {"outbound_email", "outbound_email_batch", "email_batch"}:
        return max(0, int(count or 0)) * OUTBOUND_EMAIL_CENTS
    if key in {"hosted_browser", "browser"}:
        return quantity * HOSTED_BROWSER_CENTS
    if key in {"hosted_crawl", "crawl", "crawling"}:
        return quantity * HOSTED_CRAWL_CENTS
    return 0


def cost_guard_detail(decision: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "code": "cost_guard",
        "message": decision.get("question") or decision.get("line") or "This job may cost money.",
        "cost": public_cost(decision),
    }


def public_cost(
    decision: Mapping[str, Any], *, actual_cents: int | None = None
) -> dict[str, Any]:
    estimate = int(decision.get("estimate_cents") or 0)
    if decision.get("outcome") == "free":
        cost = 0
    elif actual_cents is not None:
        cost = int(actual_cents)
    elif decision.get("status") == "failed":
        cost = 0
    else:
        cost = estimate
    return {
        "kind": decision.get("kind") or "",
        "label": decision.get("label") or "",
        "outcome": decision.get("outcome") or "free",
        "free": estimate == 0,
        "estimate_cents": estimate,
        "actual_cents": actual_cents,
        "cost_cents": cost,
        "line": decision.get("line"),
        "question": decision.get("question"),
        "job_id": decision.get("job_id"),
        "monthly_limit_cents": int(decision.get("monthly_limit_cents") or 0),
        "job_limit_cents": int(decision.get("job_limit_cents") or 0),
        "remaining_cents": int(decision.get("remaining_cents") or 0),
        "service": decision.get("service") or "",
    }


class MoneyGuard:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # ------------------------------------------------------------- settings
    def _read_int(self, name: str, default: int) -> int:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value FROM app_settings WHERE name = ?", (name,)
            ).fetchone()
        if row is None:
            return default
        try:
            return max(0, min(MAX_LIMIT_CENTS, int(str(row["value"]).strip())))
        except (TypeError, ValueError):
            return default

    def _write_int(self, name: str, value: int) -> None:
        stamp = _stamp()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO app_settings (name, value, updated_at)"
                " VALUES (?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET"
                " value = excluded.value, updated_at = excluded.updated_at",
                (name, str(max(0, min(MAX_LIMIT_CENTS, int(value)))), stamp),
            )
            connection.commit()

    def limits(self) -> tuple[int, int]:
        return (
            self._read_int(MONTHLY_SETTING, DEFAULT_MONTHLY_LIMIT_CENTS),
            self._read_int(JOB_SETTING, DEFAULT_JOB_LIMIT_CENTS),
        )

    def free_only(self) -> bool:
        """When on, any job estimated above zero is stopped, even with approval."""
        return self._read_int(FREE_ONLY_SETTING, 0) > 0

    def set_free_only(self, enabled: bool) -> dict[str, Any]:
        self._write_int(FREE_ONLY_SETTING, 1 if enabled else 0)
        return self.state()

    def _spent_cents(self, month: str) -> int:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT COALESCE(SUM("
                "CASE WHEN status = 'failed' THEN 0 "
                "ELSE COALESCE(actual_cents, estimate_cents) END"
                "), 0) AS total"
                " FROM money_jobs WHERE day LIKE ?",
                (f"{month}-%",),
            ).fetchone()
        return int(row["total"] or 0) if row is not None else 0

    def set_limits(
        self,
        *,
        monthly_limit_cents: int | None = None,
        job_limit_cents: int | None = None,
        free_only: bool | None = None,
    ) -> dict[str, Any]:
        if monthly_limit_cents is not None:
            self._write_int(MONTHLY_SETTING, int(monthly_limit_cents))
        if job_limit_cents is not None:
            self._write_int(JOB_SETTING, int(job_limit_cents))
        if free_only is not None:
            self._write_int(FREE_ONLY_SETTING, 1 if free_only else 0)
        return self.state()

    def _job_rows(self, limit: int = 10) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, kind, label, estimate_cents, actual_cents, service,"
                " status, error, day, started_at, finished_at, created_at"
                " FROM money_jobs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            failed = item["status"] == "failed"
            if item["actual_cents"] is not None and not failed:
                cost = int(item["actual_cents"])
            elif failed:
                cost = 0
            else:
                cost = int(item["estimate_cents"] or 0)
            item["failed"] = failed
            item["cost_cents"] = cost
            result.append(item)
        return result

    def state(self, now: datetime | None = None) -> dict[str, Any]:
        monthly_limit, job_limit = self.limits()
        month = month_key(now)
        spent = self._spent_cents(month)
        return {
            "month": month,
            "monthly_limit_cents": monthly_limit,
            "job_limit_cents": job_limit,
            "spent_cents": spent,
            "left_cents": max(0, monthly_limit - spent),
            "free_only": self.free_only(),
            "jobs": self._job_rows(10),
        }

    # ------------------------------------------------------------- decisions
    def start(
        self,
        *,
        user_id: str,
        kind: str,
        label: str,
        estimate_cents: int,
        service: str = "",
        approve: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Return a decision. Does not insert a row for a free job or a stop."""
        estimate = max(0, int(estimate_cents))
        monthly_limit, job_limit = self.limits()
        month = month_key(now)
        spent = self._spent_cents(month)
        remaining = max(0, monthly_limit - spent)
        base: dict[str, Any] = {
            "kind": kind,
            "label": label,
            "estimate_cents": estimate,
            "service": service,
            "monthly_limit_cents": monthly_limit,
            "job_limit_cents": job_limit,
            "remaining_cents": remaining,
            "job_id": None,
            "line": None,
            "question": None,
        }
        if estimate == 0:
            return {
                **base,
                "run": True,
                "outcome": "free",
                "requires_approval": False,
                "approved": approve,
            }

        if self.free_only():
            # The guard is a hard stop, not a question. Only the owner can turn
            # it off in Owner view, so an approval flag cannot bypass it.
            line = (
                f"This job may cost about {format_usd(estimate)}. The free-only "
                "guard is on, so Nexus stopped it before it ran. Free jobs still "
                "run. Turn the guard off in Owner view to allow paid jobs."
            )
            try:
                from app.services.run_log import RunLogStore

                RunLogStore(self.path).record_blocked(
                    user_id,
                    kind=kind,
                    label=label,
                    error=line,
                    estimate_cents=estimate,
                    service=service,
                    now=now,
                )
            except Exception:  # noqa: BLE001 - logging must not change the guard
                pass
            try:
                from app.services.autonomy_store import AutonomyStore

                AutonomyStore(self.path).add_notice(
                    user_id,
                    f"money_guard:free_only:{kind}:{label[:60]}",
                    kind="money_guard",
                    priority="normal",
                    title="Money guard stopped a paid job",
                    body=line,
                    action_url="/",
                    action_label="Open Overview",
                )
            except Exception:  # noqa: BLE001 - a notice must not change the guard
                pass
            return {
                **base,
                "run": False,
                "outcome": "free_only",
                "requires_approval": False,
                "approved": False,
                "line": line,
                "question": line,
            }

        try:
            from app.services.account_dials import money_cap_cents

            dial_cap = money_cap_cents(self.path, user_id)
        except Exception:  # noqa: BLE001
            dial_cap = 0
        if dial_cap > 0 and spent + estimate > dial_cap:
            line = (
                f"This job may cost about {format_usd(estimate)}. Your Money dial cap is "
                f"{format_usd(dial_cap)} and {format_usd(spent)} is already used this month. "
                "Nexus stopped and asks before going over the cap. Raise the cap on Overview to allow it."
            )
            question = (
                f"Money cap reached: this job may cost about {format_usd(estimate)}, "
                f"which would go over your {format_usd(dial_cap)} cap. Raise the Money dial or run a free job."
            )
            try:
                from app.services.run_log import RunLogStore

                RunLogStore(self.path).record_blocked(
                    user_id, kind=kind, label=label, error=line,
                    estimate_cents=estimate, service=service, now=now,
                )
            except Exception:  # noqa: BLE001
                pass
            try:
                from app.services.autonomy_store import AutonomyStore

                AutonomyStore(self.path).add_notice(
                    user_id,
                    f"money_guard:dial_cap:{kind}:{month}:{label[:60]}",
                    kind="money_guard",
                    priority="normal",
                    title="Money dial cap stopped a job",
                    body=question or line,
                    action_url="/",
                    action_label="Open Overview",
                )
            except Exception:  # noqa: BLE001 - a notice must not change the guard
                pass
            return {
                **base,
                "run": False,
                "outcome": "over",
                "requires_approval": True,
                "approved": False,
                "line": line,
                "question": question,
                "dial_cap_cents": dial_cap,
            }

        line = f"This job may cost about {format_usd(estimate)}"
        over_job = estimate > job_limit
        over_month = spent + estimate > monthly_limit
        if over_job or over_month:
            if over_job:
                question = (
                    f"This job may cost about {format_usd(estimate)}, "
                    f"and your limit is {format_usd(job_limit)}. Run it anyway?"
                )
            else:
                question = (
                    f"This job may cost about {format_usd(estimate)}, "
                    f"and your monthly limit is {format_usd(monthly_limit)}. "
                    "Run it anyway?"
                )
            if not approve:
                # A money-guard block is still a run attempt worth logging.
                try:
                    from app.services.run_log import RunLogStore

                    RunLogStore(self.path).record_blocked(
                        user_id,
                        kind=kind,
                        label=label,
                        error=question or line,
                        estimate_cents=estimate,
                        service=service,
                        now=now,
                    )
                except Exception:  # noqa: BLE001 - logging must not change the guard
                    pass
                return {
                    **base,
                    "run": False,
                    "outcome": "over",
                    "requires_approval": True,
                    "approved": False,
                    "line": line,
                    "question": question,
                }
            outcome = "approved"
        else:
            outcome = "under"

        stamp = _stamp(now)
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "INSERT INTO money_jobs"
                " (user_id, kind, label, estimate_cents, actual_cents, service,"
                "  status, error, day, started_at, finished_at, created_at)"
                " VALUES (?, ?, ?, ?, NULL, ?, 'running', '', ?, ?, '', ?)",
                (
                    user_id,
                    kind,
                    label,
                    estimate,
                    service,
                    day_key(now),
                    stamp,
                    stamp,
                ),
            )
            job_id = int(cursor.lastrowid)
            connection.commit()
        return {
            **base,
            "run": True,
            "outcome": outcome,
            "requires_approval": False,
            "approved": bool(approve),
            "line": line,
            "job_id": job_id,
        }

    def finish(
        self,
        job_id: int,
        *,
        actual_cents: int | None = None,
        status: str = "succeeded",
        service: str | None = None,
        error: str = "",
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        state = "failed" if status == "failed" else "succeeded"
        actual = 0 if state == "failed" else actual_cents
        with closing(connect(self.path)) as connection:
            if service is not None:
                connection.execute(
                    "UPDATE money_jobs SET status = ?, actual_cents = ?,"
                    " service = ?, error = ?, finished_at = ? WHERE id = ?",
                    (
                        state,
                        actual,
                        service,
                        (error or "")[:300],
                        _stamp(now),
                        int(job_id),
                    ),
                )
            else:
                connection.execute(
                    "UPDATE money_jobs SET status = ?, actual_cents = ?,"
                    " error = ?, finished_at = ? WHERE id = ?",
                    (
                        state,
                        actual,
                        (error or "")[:300],
                        _stamp(now),
                        int(job_id),
                    ),
                )
            connection.commit()
            row = connection.execute(
                "SELECT id, kind, label, estimate_cents, actual_cents, service,"
                " status, error, day, started_at, finished_at, created_at"
                " FROM money_jobs WHERE id = ?",
                (int(job_id),),
            ).fetchone()
        return dict(row) if row else None

    @contextmanager
    def tracking(self, decision: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
        """Mark a started job succeeded on exit, or failed with zero cost."""
        box: dict[str, Any] = {"actual_cents": None, "service": None}
        job_id = decision.get("job_id")
        try:
            yield box
        except Exception as exc:  # noqa: BLE001 - failure must record zero cost
            if job_id is not None:
                self.finish(
                    int(job_id), actual_cents=0, status="failed", error=str(exc)
                )
            raise
        else:
            if job_id is not None:
                self.finish(
                    int(job_id),
                    actual_cents=box.get("actual_cents"),
                    status="succeeded",
                    service=box.get("service"),
                )

    # --------------------------------------------------------------- helpers
    def estimate_outbound_email(self, count: int) -> int:
        return estimate_job("outbound_email", count)
