"""Local runner API: pair his machine, queue workflows and store organizer runs."""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
from contextlib import closing
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import connect, initialize
from app.services.local_runner import normalize_organizer_config

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/local-runner", tags=["local-runner"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class WorkflowIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    kind: str = Field(default="organize", max_length=40)
    payload: dict[str, Any] = Field(default_factory=dict)


class OrganizerIn(BaseModel):
    source_folder: str = Field(default="", max_length=500)
    fallback_destination: str = Field(default="", max_length=500)
    rules: list[dict[str, Any]] = Field(default_factory=list)


class CompleteIn(BaseModel):
    status: str = Field(default="done", max_length=20)
    result: dict[str, Any] = Field(default_factory=dict)
    error: str = Field(default="", max_length=1000)


class ReportIn(BaseModel):
    source_folder: str = Field(default="", max_length=500)
    result: dict[str, Any] = Field(default_factory=dict)


def _job_row(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["payload"] = json.loads(data.pop("payload_json", "{}") or "{}")
    data["result"] = json.loads(data.pop("result_json", "{}") or "{}")
    return data


def _get_config(path: str, user_id: str) -> dict[str, Any]:
    initialize(path)
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT rules_json, updated_at FROM organizer_rules WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    if row is None:
        return {"source_folder": "", "fallback_destination": "", "rules": [], "updated_at": ""}
    config = normalize_organizer_config(json.loads(row["rules_json"] or "{}"))
    config["updated_at"] = str(row["updated_at"] or "")
    return config


def _runner_user(request: Request) -> str:
    token = (request.headers.get("x-runner-token") or "").strip()
    if not token:
        raise HTTPException(status_code=401, detail="Missing X-Runner-Token header.")
    path = _database_path(request)
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT user_id FROM local_runner_tokens WHERE token_hash = ?",
            (_hash_token(token),),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=401, detail="Runner token is not valid.")
        connection.execute(
            "UPDATE local_runner_tokens SET last_seen_at = ? WHERE user_id = ?",
            (_now(), row["user_id"]),
        )
        connection.commit()
    return str(row["user_id"])


# ---------------------------------------------------------------------------
# Web routes (signed-in account)
# ---------------------------------------------------------------------------


@router.get("/status")
def get_status(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    with closing(connect(path)) as connection:
        token_row = connection.execute(
            "SELECT created_at, last_seen_at FROM local_runner_tokens WHERE user_id = ?",
            (user.id,),
        ).fetchone()
        jobs = connection.execute(
            "SELECT status, COUNT(*) AS total FROM local_runner_jobs"
            " WHERE user_id = ? GROUP BY status",
            (user.id,),
        ).fetchall()
        runs = connection.execute(
            "SELECT COUNT(*) AS total FROM organizer_runs WHERE user_id = ?", (user.id,)
        ).fetchone()
    counts = {str(row["status"]): int(row["total"]) for row in jobs}
    last_seen = str(token_row["last_seen_at"] or "") if token_row is not None else ""
    online = False
    if last_seen:
        try:
            seen = datetime.fromisoformat(last_seen.replace("Z", "+00:00"))
            if seen.tzinfo is None:
                seen = seen.replace(tzinfo=timezone.utc)
            online = (datetime.now(timezone.utc) - seen).total_seconds() <= 120
        except ValueError:
            online = False
    return {
        "paired": token_row is not None,
        "online": online,
        "state": "online" if online else ("offline" if token_row is not None else "not_paired"),
        "token_created_at": (token_row["created_at"] if token_row is not None else ""),
        "last_seen_at": last_seen,
        "job_counts": counts,
        "organizer_runs": int(runs["total"] if runs is not None else 0),
        "organizer": _get_config(path, user.id),
        "limits": (
            "The local runner runs on your machine, not on this server. It needs Python 3.11+ "
            "and network access to this backend. Reel workflows also need FFmpeg, ffprobe, "
            "Node 22+, edge-tts and faster-whisper on that machine. An agent workflow needs "
            "a GGUF model file and llama-cpp-python on that machine; without them the agent "
            "workflow fails honestly and Nexus never pretends a local model exists."
        ),
    }


@router.post("/token")
def create_runner_token(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Create or replace this account's runner token. The token shows once."""
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    initialize(path)
    token = "nxr_" + secrets.token_urlsafe(32)
    now = _now()
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO local_runner_tokens (user_id, token_hash, created_at, last_seen_at)"
            " VALUES (?, ?, ?, NULL)"
            " ON CONFLICT(user_id) DO UPDATE SET token_hash = excluded.token_hash,"
            " created_at = excluded.created_at, last_seen_at = NULL",
            (user.id, _hash_token(token), now),
        )
        connection.commit()
    return {"token": token, "created_at": now, "shown_once": True}


@router.put("/organizer")
def save_organizer(
    payload: OrganizerIn,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    initialize(path)
    config = normalize_organizer_config(payload.model_dump())
    now = _now()
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO organizer_rules (user_id, rules_json, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT(user_id) DO UPDATE SET rules_json = excluded.rules_json,"
            " updated_at = excluded.updated_at",
            (user.id, json.dumps(config, ensure_ascii=False), now),
        )
        connection.commit()
    return {**config, "updated_at": now}


@router.post("/workflows", status_code=status.HTTP_201_CREATED)
def create_workflow(
    payload: WorkflowIn,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    kind = _raw(payload.kind, 40).lower() or "organize"
    if kind not in {"organize", "reel", "agent"}:
        raise HTTPException(
            status_code=422,
            detail="Workflow kind must be 'organize', 'reel' or 'agent' (a local model run on your machine).",
        )
    clean_payload = payload.payload if isinstance(payload.payload, dict) else {}
    if kind == "reel":
        if not _raw(clean_payload.get("spec_path"), 500) or not _raw(clean_payload.get("out_folder"), 500):
            raise HTTPException(
                status_code=422,
                detail="A reel workflow needs spec_path and out_folder on your machine.",
            )
    if kind == "agent" and not _raw(clean_payload.get("prompt"), 1200):
        raise HTTPException(
            status_code=422,
            detail="An agent workflow needs a prompt for your local model.",
        )
    path = _database_path(request)
    initialize(path)
    job_id = uuid4().hex
    now = _now()
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO local_runner_jobs (id, user_id, title, kind, status, payload_json,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, 'queued', ?, ?, ?)",
            (
                job_id,
                user.id,
                _raw(payload.title, 160),
                kind,
                json.dumps(clean_payload, ensure_ascii=False)[:20000],
                now,
                now,
            ),
        )
        connection.commit()
        row = connection.execute(
            "SELECT * FROM local_runner_jobs WHERE id = ?", (job_id,)
        ).fetchone()
    return _job_row(row)


@router.get("/workflows")
def list_workflows(
    request: Request,
    response: Response,
    limit: int = 30,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    with closing(connect(path)) as connection:
        rows = connection.execute(
            "SELECT * FROM local_runner_jobs WHERE user_id = ?"
            " ORDER BY created_at DESC LIMIT ?",
            (user.id, max(1, min(int(limit), 100))),
        ).fetchall()
    items = [_job_row(row) for row in rows]
    return {"items": items, "count": len(items)}


@router.get("/organizer/runs")
def list_organizer_runs(
    request: Request,
    response: Response,
    limit: int = 20,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    with closing(connect(path)) as connection:
        rows = connection.execute(
            "SELECT * FROM organizer_runs WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user.id, max(1, min(int(limit), 100))),
        ).fetchall()
    items = []
    for row in rows:
        data = dict(row)
        data["result"] = json.loads(data.pop("result_json", "{}") or "{}")
        items.append(data)
    return {"items": items, "count": len(items)}


# ---------------------------------------------------------------------------
# Runner routes (X-Runner-Token)
# ---------------------------------------------------------------------------


@router.post("/runner/claim")
def claim_workflow(
    request: Request,
    response: Response,
    user_id: str = Depends(_runner_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    now = _now()
    with closing(connect(path)) as connection:
        row = connection.execute(
            "SELECT * FROM local_runner_jobs WHERE user_id = ? AND status = 'queued'"
            " ORDER BY created_at ASC LIMIT 1",
            (user_id,),
        ).fetchone()
        if row is None:
            return {"job": None, "organizer": _get_config(path, user_id)}
        connection.execute(
            "UPDATE local_runner_jobs SET status = 'running', started_at = ?, updated_at = ?,"
            " runner_id = ? WHERE id = ? AND status = 'queued'",
            (now, now, _raw(request.headers.get("x-runner-id") or "local", 80), row["id"]),
        )
        connection.commit()
        claimed = connection.execute(
            "SELECT * FROM local_runner_jobs WHERE id = ?", (row["id"],)
        ).fetchone()
    return {"job": _job_row(claimed), "organizer": _get_config(path, user_id)}


@router.post("/runner/jobs/{job_id}/complete")
def complete_workflow(
    job_id: str,
    payload: CompleteIn,
    request: Request,
    response: Response,
    user_id: str = Depends(_runner_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    job_status = "done" if payload.status == "done" else "failed"
    now = _now()
    with closing(connect(path)) as connection:
        cursor = connection.execute(
            "UPDATE local_runner_jobs SET status = ?, result_json = ?, error = ?,"
            " updated_at = ?, finished_at = ? WHERE id = ? AND user_id = ?",
            (
                job_status,
                json.dumps(payload.result, ensure_ascii=False)[:20000],
                _raw(payload.error, 1000),
                now,
                now,
                job_id,
                user_id,
            ),
        )
        connection.commit()
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Workflow job not found.")
        row = connection.execute(
            "SELECT * FROM local_runner_jobs WHERE id = ?", (job_id,)
        ).fetchone()
    if row is not None and row["kind"] in {"mcp_test", "mcp_call"}:
        try:
            from app.services.connectors import on_runner_job_complete

            on_runner_job_complete(
                path,
                user_id,
                job_id,
                row["kind"],
                json.loads(row["payload_json"] or "{}"),
                payload.result if isinstance(payload.result, dict) else {},
                job_status,
                _raw(payload.error, 1000),
            )
        except Exception:  # noqa: BLE001 - never fail the runner's job completion
            logger.exception("Connector runner hook failed for job %s", job_id)
    return _job_row(row)


@router.post("/runner/organizer/report", status_code=201)
def report_organizer_run(
    payload: ReportIn,
    request: Request,
    response: Response,
    user_id: str = Depends(_runner_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    initialize(path)
    now = _now()
    with closing(connect(path)) as connection:
        cursor = connection.execute(
            "INSERT INTO organizer_runs (user_id, source_folder, result_json, created_at)"
            " VALUES (?, ?, ?, ?)",
            (
                user_id,
                _raw(payload.source_folder, 500),
                json.dumps(payload.result, ensure_ascii=False)[:20000],
                now,
            ),
        )
        connection.commit()
        run_id = int(cursor.lastrowid)
    return {"id": run_id, "created_at": now}
