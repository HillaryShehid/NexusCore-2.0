"""Nexus memory brain: one real-item dot cloud for the memory page."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.db import connect

router = APIRouter(prefix="/memory-brain", tags=["memory-brain"])

# Real rows only. Each dot is one stored item from the account.
LIMITS = {
    "chats": 160,
    "jobs": 100,
    "lessons": 120,
    "files": 140,
    "goals": 80,
}


def _clean(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _rows(connection: Any, sql: str, params: tuple[Any, ...]) -> list[Any]:
    try:
        return connection.execute(sql, params).fetchall()
    except sqlite3.Error:
        return []


def _count(connection: Any, table: str, where: str, params: tuple[Any, ...]) -> int:
    try:
        row = connection.execute(
            f"SELECT COUNT(*) AS total FROM {table} WHERE {where}", params
        ).fetchone()
        return int(row["total"] if row is not None else 0)
    except sqlite3.Error:
        return 0


def build_memory_brain(path: str | Path, user_id: str) -> dict[str, Any]:
    """Read real chats, jobs, lessons, files and goals for one account."""
    with connect(path) as connection:
        chat_rows = _rows(
            connection,
            "SELECT m.id, m.conversation_id, m.role, m.content, m.created_at,"
            " c.title AS conversation_title FROM messages m"
            " JOIN conversations c ON c.id = m.conversation_id"
            " WHERE c.user_id = ? ORDER BY m.id DESC LIMIT ?",
            (user_id, LIMITS["chats"]),
        )
        long_job_rows = _rows(
            connection,
            "SELECT id, kind, name, status, created_at FROM long_jobs"
            " WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, LIMITS["jobs"]),
        )
        reel_job_rows = _rows(
            connection,
            "SELECT id, title, topic, status, created_at FROM reel_jobs"
            " WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, LIMITS["jobs"]),
        )
        lesson_rows = _rows(
            connection,
            "SELECT id, job_kind, lesson, hit_count, created_at FROM run_lessons"
            " WHERE user_id = ? AND muted = 0 ORDER BY updated_at DESC LIMIT ?",
            (user_id, LIMITS["lessons"]),
        )
        paste_rows = _rows(
            connection,
            "SELECT id, title, body, created_at FROM pastes"
            " WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, LIMITS["files"]),
        )
        research_rows = _rows(
            connection,
            "SELECT id, question, answer, created_at FROM research_notes"
            " WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, LIMITS["files"]),
        )
        note_rows = _rows(
            connection,
            "SELECT id, title, body, created_at FROM personal_notes"
            " WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, LIMITS["files"]),
        )
        site_rows = _rows(
            connection,
            "SELECT id, title, prompt, created_at, status FROM built_sites"
            " WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, LIMITS["files"]),
        )
        goal_rows = _rows(
            connection,
            "SELECT id, title, done, created_at, updated_at FROM goals"
            " WHERE user_id = ? ORDER BY updated_at DESC LIMIT ?",
            (user_id, LIMITS["goals"]),
        )
        totals = {
            "chats": _count(
                connection,
                "messages m JOIN conversations c ON c.id = m.conversation_id",
                "c.user_id = ?",
                (user_id,),
            ),
            "jobs": _count(connection, "long_jobs", "user_id = ?", (user_id,))
            + _count(connection, "reel_jobs", "user_id = ?", (user_id,)),
            "lessons": _count(
                connection, "run_lessons", "user_id = ? AND muted = 0", (user_id,)
            ),
            "files": _count(connection, "pastes", "user_id = ?", (user_id,))
            + _count(connection, "research_notes", "user_id = ?", (user_id,))
            + _count(connection, "personal_notes", "user_id = ?", (user_id,))
            + _count(connection, "built_sites", "user_id = ?", (user_id,)),
            "goals": _count(connection, "goals", "user_id = ?", (user_id,)),
        }

    items: list[dict[str, Any]] = []
    for row in chat_rows:
        role = "You" if row["role"] == "user" else "Nexus"
        items.append(
            {
                "dot_id": f"chat-{row['id']}",
                "kind": "chats",
                "id": str(row["id"]),
                "title": _clean(row["conversation_title"], 90) or "Chat",
                "detail": f"{role}: {_clean(row['content'], 180)}",
                "status": str(row["role"] or ""),
                "created_at": str(row["created_at"] or ""),
                "route": f"/conversations/{row['conversation_id']}",
            }
        )
    for row in long_job_rows:
        items.append(
            {
                "dot_id": f"longjob-{row['id']}",
                "kind": "jobs",
                "id": str(row["id"]),
                "title": _clean(row["name"], 90) or _clean(row["kind"], 40),
                "detail": f"{_clean(row['kind'], 40)} job · {_clean(row['status'], 30)}",
                "status": str(row["status"] or ""),
                "created_at": str(row["created_at"] or ""),
                "route": "/builder" if row["kind"] == "site_build" else "/overview",
            }
        )
    for row in reel_job_rows:
        items.append(
            {
                "dot_id": f"reel-{row['id']}",
                "kind": "jobs",
                "id": str(row["id"]),
                "title": _clean(row["title"] or row["topic"], 90) or "Reel job",
                "detail": f"Reel · {_clean(row['status'], 30)}",
                "status": str(row["status"] or ""),
                "created_at": str(row["created_at"] or ""),
                "route": "/personal",
            }
        )
    for row in lesson_rows:
        items.append(
            {
                "dot_id": f"lesson-{row['id']}",
                "kind": "lessons",
                "id": str(row["id"]),
                "title": _clean(row["lesson"], 110),
                "detail": (
                    f"{_clean(row['job_kind'], 40)} lesson · used "
                    f"{int(row['hit_count'] or 1)} time(s)"
                ),
                "status": str(row["job_kind"] or ""),
                "created_at": str(row["created_at"] or ""),
                "route": "/settings",
            }
        )
    for row in paste_rows:
        items.append(
            {
                "dot_id": f"paste-{row['id']}",
                "kind": "files",
                "id": str(row["id"]),
                "title": _clean(row["title"], 90) or "Paste",
                "detail": f"Paste · {_clean(row['body'], 150)}",
                "status": "paste",
                "created_at": str(row["created_at"] or ""),
                "route": "/paste-bin",
            }
        )
    for row in research_rows:
        items.append(
            {
                "dot_id": f"research-{row['id']}",
                "kind": "files",
                "id": str(row["id"]),
                "title": _clean(row["question"], 110),
                "detail": f"Research note · {_clean(row['answer'], 140)}",
                "status": "research",
                "created_at": str(row["created_at"] or ""),
                "route": "/research",
            }
        )
    for row in note_rows:
        items.append(
            {
                "dot_id": f"note-{row['id']}",
                "kind": "files",
                "id": str(row["id"]),
                "title": _clean(row["title"], 90) or "Note",
                "detail": f"Note · {_clean(row['body'], 150)}",
                "status": "note",
                "created_at": str(row["created_at"] or ""),
                "route": "/personal",
            }
        )
    for row in site_rows:
        items.append(
            {
                "dot_id": f"site-{row['id']}",
                "kind": "files",
                "id": str(row["id"]),
                "title": _clean(row["title"], 90) or "Built site",
                "detail": f"Built site · {_clean(row['status'], 30)} · {_clean(row['prompt'], 100)}",
                "status": str(row["status"] or ""),
                "created_at": str(row["created_at"] or ""),
                "route": "/websites",
            }
        )
    for row in goal_rows:
        items.append(
            {
                "dot_id": f"goal-{row['id']}",
                "kind": "goals",
                "id": str(row["id"]),
                "title": _clean(row["title"], 100),
                "detail": "Goal · done" if row["done"] else "Goal · open",
                "status": "done" if row["done"] else "open",
                "created_at": str(row["updated_at"] or row["created_at"] or ""),
                "route": "/personal",
            }
        )

    items.sort(key=lambda item: item["created_at"], reverse=True)
    shown = {kind: sum(1 for item in items if item["kind"] == kind) for kind in totals}
    return {
        "items": items,
        "counts": totals,
        "shown": shown,
        "total_items": sum(totals.values()),
        "shown_items": len(items),
        "truncated": any(totals[kind] > shown[kind] for kind in totals),
    }


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


@router.get("")
def get_memory_brain(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return build_memory_brain(_database_path(request), user.id)
