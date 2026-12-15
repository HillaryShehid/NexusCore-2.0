"""Small request log and all-time NexusRoute analytics.

Every routed chat request writes one compact row: time, task, provider, model,
tokens, latency, compression, status, fallback step and a short error. Each
account keeps at most the newest 1000 rows, and the Requests view reads at most
the newest 100. Provider rate and latency totals come from the same table, and
token savings come from the compression totals table.
"""

from __future__ import annotations

import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import connect, initialize

MAX_ROWS_PER_ACCOUNT = 1000
MAX_LIST_LIMIT = 100
MAX_ERROR_CHARS = 240
STATUSES = ("success", "error")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _rate(successes: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round(max(0, successes) / total * 100.0, 1)


def _short_text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _row_payload(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "request_id": str(row["request_id"]),
        "created_at": row["created_at"],
        "source": str(row["source"] or "router"),
        "task": str(row["task"] or ""),
        "provider": str(row["provider"] or ""),
        "provider_name": str(row["provider_name"] or ""),
        "model": str(row["model"] or ""),
        "tokens_in": _safe_int(row["tokens_in"]),
        "tokens_out": _safe_int(row["tokens_out"]),
        "latency_ms": _safe_int(row["latency_ms"]),
        "compressed_percent": round(
            max(0.0, min(100.0, float(row["compressed_percent"] or 0.0))), 1
        ),
        "status": str(row["status"] or "error"),
        "fallback_step": _safe_int(row["fallback_step"]),
        "error": row["error"],
        "stream": bool(row["stream"]),
    }


class RequestLogStore:
    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        initialize(self.database_path)

    def record(
        self,
        user_id: str,
        *,
        request_id: str | None = None,
        source: str = "router",
        task: str = "",
        provider: str = "",
        provider_name: str = "",
        model: str = "",
        tokens_in: int = 0,
        tokens_out: int = 0,
        latency_ms: int = 0,
        compressed_percent: float = 0.0,
        status: str = "success",
        fallback_step: int = 1,
        error: str | None = None,
        api_key_id: str | None = None,
        stream: bool = False,
        created_at: str | None = None,
    ) -> dict[str, Any]:
        if not user_id:
            raise ValueError("A request log row needs an account.")
        clean_status = "success" if status == "success" else "error"
        clean_error = _short_text(error, MAX_ERROR_CHARS) or None
        try:
            percent = float(compressed_percent or 0.0)
        except (TypeError, ValueError):
            percent = 0.0
        percent = round(max(0.0, min(100.0, percent)), 1)
        payload = (
            user_id,
            (request_id or "").strip() or f"req_{uuid.uuid4().hex[:20]}",
            created_at or _now_iso(),
            _short_text(source, 24) or "router",
            _short_text(task, 40),
            _short_text(provider, 64).lower(),
            _short_text(provider_name, 80),
            _short_text(model, 160),
            _safe_int(tokens_in),
            _safe_int(tokens_out),
            _safe_int(latency_ms),
            percent,
            clean_status,
            _safe_int(fallback_step),
            clean_error,
            _short_text(api_key_id, 64) or None,
            1 if stream else 0,
        )
        with closing(connect(self.database_path)) as connection:
            cursor = connection.execute(
                "INSERT INTO router_request_logs"
                " (user_id, request_id, created_at, source, task, provider,"
                " provider_name, model, tokens_in, tokens_out, latency_ms,"
                " compressed_percent, status, fallback_step, error, api_key_id,"
                " stream)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                payload,
            )
            row_id = cursor.lastrowid
            # Keep the table small and fast, per account.
            connection.execute(
                "DELETE FROM router_request_logs"
                " WHERE user_id = ? AND id NOT IN ("
                "   SELECT id FROM router_request_logs"
                "   WHERE user_id = ? ORDER BY id DESC LIMIT ?"
                " )",
                (user_id, user_id, MAX_ROWS_PER_ACCOUNT),
            )
            connection.commit()
        row = {
            "id": row_id,
            "request_id": payload[1],
            "created_at": payload[2],
            "source": payload[3],
            "task": payload[4],
            "provider": payload[5],
            "provider_name": payload[6],
            "model": payload[7],
            "tokens_in": payload[8],
            "tokens_out": payload[9],
            "latency_ms": payload[10],
            "compressed_percent": payload[11],
            "status": payload[12],
            "fallback_step": payload[13],
            "error": payload[14],
            "stream": bool(payload[16]),
        }
        return row

    def list(
        self,
        user_id: str,
        *,
        provider: str | None = None,
        status: str | None = None,
        limit: int = MAX_LIST_LIMIT,
    ) -> dict[str, Any]:
        try:
            capped = max(1, min(int(limit), MAX_LIST_LIMIT))
        except (TypeError, ValueError):
            capped = MAX_LIST_LIMIT
        provider_filter = (provider or "").strip().lower()
        status_filter = (status or "").strip().lower()
        clauses = ["user_id = ?"]
        params: list[Any] = [user_id]
        if provider_filter and provider_filter != "all":
            clauses.append("provider = ?")
            params.append(provider_filter)
        if status_filter and status_filter != "all":
            clauses.append("status = ?")
            params.append(status_filter if status_filter in STATUSES else "error")
        where = " AND ".join(clauses)
        with closing(connect(self.database_path)) as connection:
            rows = connection.execute(
                "SELECT id, request_id, created_at, source, task, provider,"
                " provider_name, model, tokens_in, tokens_out, latency_ms,"
                " compressed_percent, status, fallback_step, error, stream"
                f" FROM router_request_logs WHERE {where}"
                " ORDER BY id DESC LIMIT ?",
                (*params, capped),
            ).fetchall()
            total_row = connection.execute(
                f"SELECT COUNT(*) AS count FROM router_request_logs WHERE {where}",
                tuple(params),
            ).fetchone()
            provider_rows = connection.execute(
                "SELECT DISTINCT provider, provider_name FROM router_request_logs"
                " WHERE user_id = ? AND provider != ''"
                " ORDER BY provider",
                (user_id,),
            ).fetchall()
        return {
            "items": [_row_payload(row) for row in rows],
            "total": int(total_row["count"] or 0) if total_row is not None else 0,
            "limit": capped,
            "filters": {
                "providers": [
                    {
                        "id": str(row["provider"]),
                        "name": str(row["provider_name"] or row["provider"]),
                    }
                    for row in provider_rows
                ],
                "statuses": list(STATUSES),
            },
            "stats": self.stats(user_id),
        }

    def stats(self, user_id: str) -> dict[str, Any]:
        """All-time success rate, latency, tokens and compression savings."""
        with closing(connect(self.database_path)) as connection:
            overall = connection.execute(
                "SELECT COUNT(*) AS requests,"
                " COALESCE(SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END), 0) AS successes,"
                " COALESCE(SUM(latency_ms), 0) AS latency_total,"
                " COALESCE(SUM(tokens_in), 0) AS tokens_in,"
                " COALESCE(SUM(tokens_out), 0) AS tokens_out,"
                " COALESCE(SUM(CASE WHEN compressed_percent > 0 THEN 1 ELSE 0 END), 0) AS compressed"
                " FROM router_request_logs WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            provider_rows = connection.execute(
                "SELECT provider, MAX(provider_name) AS provider_name,"
                " COUNT(*) AS requests,"
                " COALESCE(SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END), 0) AS successes,"
                " COALESCE(SUM(latency_ms), 0) AS latency_total,"
                " COALESCE(SUM(tokens_in), 0) AS tokens_in,"
                " COALESCE(SUM(tokens_out), 0) AS tokens_out"
                " FROM router_request_logs WHERE user_id = ? AND provider != ''"
                " GROUP BY provider ORDER BY requests DESC, provider",
                (user_id,),
            ).fetchall()
            compression = connection.execute(
                "SELECT COALESCE(SUM(requests), 0) AS requests,"
                " COALESCE(SUM(tokens_before), 0) AS tokens_before,"
                " COALESCE(SUM(tokens_after), 0) AS tokens_after"
                " FROM compression_usage_daily WHERE user_id = ?",
                (user_id,),
            ).fetchone()

        total = _safe_int(overall["requests"]) if overall is not None else 0
        successes = _safe_int(overall["successes"]) if overall is not None else 0
        latency_total = _safe_int(overall["latency_total"]) if overall is not None else 0
        providers: list[dict[str, Any]] = []
        for row in provider_rows:
            count = _safe_int(row["requests"])
            provider_successes = _safe_int(row["successes"])
            providers.append(
                {
                    "provider": str(row["provider"]),
                    "provider_name": str(row["provider_name"] or row["provider"]),
                    "requests": count,
                    "success_rate": _rate(provider_successes, count),
                    "avg_latency_ms": int(round(_safe_int(row["latency_total"]) / count))
                    if count
                    else 0,
                    "tokens_in": _safe_int(row["tokens_in"]),
                    "tokens_out": _safe_int(row["tokens_out"]),
                }
            )
        comp_requests = _safe_int(compression["requests"]) if compression is not None else 0
        tokens_before = _safe_int(compression["tokens_before"]) if compression is not None else 0
        tokens_after = _safe_int(compression["tokens_after"]) if compression is not None else 0
        saved = max(0, tokens_before - tokens_after)
        return {
            "requests": total,
            "successes": successes,
            "errors": max(0, total - successes),
            "success_rate": _rate(successes, total),
            "avg_latency_ms": int(round(latency_total / total)) if total else 0,
            "tokens_in": _safe_int(overall["tokens_in"]) if overall is not None else 0,
            "tokens_out": _safe_int(overall["tokens_out"]) if overall is not None else 0,
            "compression_requests": comp_requests,
            "tokens_before": tokens_before,
            "tokens_saved": saved,
            "compression_percent": _rate(saved, tokens_before),
            "providers": providers,
        }
