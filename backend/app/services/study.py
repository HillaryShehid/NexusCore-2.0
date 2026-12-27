"""Study Mode: explain, define, diagram, quiz and remember stuck points."""

from __future__ import annotations

import json
import re
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import connect, initialize

LESSON_KEY_LIMIT = 60
NOTE_LIMIT = 1000
MATERIAL_LIMIT = 14000
STUCK_TOPIC_LIMIT = 200


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def clean_lesson_key(value: Any) -> str:
    key = _raw(value, LESSON_KEY_LIMIT).lower().replace(" ", "-")
    key = re.sub(r"[^a-z0-9:_-]", "", key).strip("-")
    return key or "python"


STUDY_SYSTEM_PROMPT = """You are Study Mode in Nexus for Hilal. Explain clearly and step by step.
Use plain, short sentences. Define every technical term. Never invent facts. If the
material is too unclear, say what is missing instead of guessing.
Return ONLY one JSON object (no markdown fences) with this shape:
{
 "title": "short topic title",
 "steps": [{"title": "short step title", "explanation": "2-4 clear sentences"}],
 "terms": [{"term": "term", "definition": "plain definition"}],
 "diagram": {
   "title": "diagram title",
   "nodes": [{"label": "short label", "detail": "optional detail"}],
   "edges": [["label 1", "label 2"]]
 },
 "quiz": [
   {"question": "one clear question", "options": ["A", "B", "C", "D"], "answer_index": 0,
    "why": "one sentence that explains the answer"}
 ]
}
Rules: 3-6 steps, 3-6 terms, 3-5 diagram nodes, 2-4 quiz questions with exactly 4
options and zero-based answer_index. Tie examples to Python when the material is
Python code or a Python lesson."""


def study_prompt(material: str, lesson_key: str, source_kind: str) -> str:
    return (
        f"Study material ({source_kind}) for lesson '{lesson_key}':\n"
        f"<material>\n{material[:MATERIAL_LIMIT]}\n</material>\n\n"
        "Explain it step by step, define the terms, draw a simple flow diagram and "
        "write a short quiz. Return only the JSON object."
    )


def _parse_json_object(text: str) -> dict[str, Any] | None:
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            return None
    return None


def normalize_study_plan(parsed: dict[str, Any]) -> dict[str, Any]:
    """Validate the model JSON. Raise ValueError when it cannot be used."""
    steps: list[dict[str, str]] = []
    for item in parsed.get("steps") or []:
        if not isinstance(item, dict):
            continue
        title = _raw(item.get("title"), 140)
        explanation = str(item.get("explanation") or "").strip()[:2000]
        if title and explanation:
            steps.append({"title": title, "explanation": explanation})
    terms: list[dict[str, str]] = []
    for item in parsed.get("terms") or []:
        if not isinstance(item, dict):
            continue
        term = _raw(item.get("term"), 100)
        definition = str(item.get("definition") or "").strip()[:800]
        if term and definition:
            terms.append({"term": term, "definition": definition})
    quiz: list[dict[str, Any]] = []
    for item in parsed.get("quiz") or []:
        if not isinstance(item, dict):
            continue
        question = _raw(item.get("question"), 400)
        options = [_raw(option, 240) for option in (item.get("options") or []) if _raw(option, 240)]
        if not question or len(options) < 2:
            continue
        try:
            answer = int(item.get("answer_index"))
        except (TypeError, ValueError):
            answer = 0
        answer = max(0, min(answer, len(options) - 1))
        quiz.append(
            {
                "question": question,
                "options": options,
                "answer_index": answer,
                "why": _raw(item.get("why"), 500),
            }
        )
    if not steps:
        raise ValueError("The model returned no study steps.")

    diagram_raw = parsed.get("diagram") if isinstance(parsed.get("diagram"), dict) else {}
    nodes: list[dict[str, str]] = []
    for item in diagram_raw.get("nodes") or []:
        if isinstance(item, dict):
            label = _raw(item.get("label"), 80)
            if label:
                nodes.append({"label": label, "detail": _raw(item.get("detail"), 140)})
        elif isinstance(item, str) and _raw(item, 80):
            nodes.append({"label": _raw(item, 80), "detail": ""})
    if not nodes:
        # Build the simple flow from the real model steps, never from invented text.
        nodes = [{"label": step["title"], "detail": ""} for step in steps[:5]]
    labels = [node["label"] for node in nodes]
    edges: list[list[str]] = []
    for item in diagram_raw.get("edges") or []:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            source, target = _raw(item[0], 80), _raw(item[1], 80)
            if source in labels and target in labels:
                edges.append([source, target])
    if not edges:
        edges = [[labels[index], labels[index + 1]] for index in range(len(labels) - 1)]
    diagram = {
        "title": _raw(diagram_raw.get("title"), 140) or "Simple flow",
        "nodes": nodes[:8],
        "edges": edges[:12],
    }
    return {
        "title": _raw(parsed.get("title"), 140) or "Study session",
        "steps": steps[:8],
        "terms": terms[:12],
        "diagram": diagram,
        "quiz": quiz[:6],
    }


class StudyStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    @staticmethod
    def _session(row: Any) -> dict[str, Any]:
        data = dict(row)
        data["steps"] = json.loads(data.pop("steps_json", "[]") or "[]")
        data["terms"] = json.loads(data.pop("terms_json", "[]") or "[]")
        data["diagram"] = json.loads(data.pop("diagram_json", "{}") or "{}")
        data["quiz"] = json.loads(data.pop("quiz_json", "[]") or "[]")
        return data

    @staticmethod
    def _stuck(row: Any) -> dict[str, Any]:
        data = dict(row)
        data["resolved"] = bool(data.get("resolved"))
        data["step_index"] = int(data.get("step_index") or 0)
        return data

    def create_session(
        self,
        user_id: str,
        *,
        title: str,
        source_kind: str,
        source_name: str,
        material_preview: str,
        lesson_key: str,
        steps: list[dict[str, Any]],
        terms: list[dict[str, Any]],
        diagram: dict[str, Any],
        quiz: list[dict[str, Any]],
    ) -> dict[str, Any]:
        session_id = uuid4().hex
        now = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO study_sessions (id, user_id, title, source_kind, source_name,"
                " material_preview, lesson_key, steps_json, terms_json, diagram_json,"
                " quiz_json, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    user_id,
                    _raw(title, 180),
                    _raw(source_kind, 20) or "text",
                    _raw(source_name, 200),
                    _raw(material_preview, 320),
                    clean_lesson_key(lesson_key),
                    json.dumps(steps, ensure_ascii=False),
                    json.dumps(terms, ensure_ascii=False),
                    json.dumps(diagram, ensure_ascii=False),
                    json.dumps(quiz, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            connection.commit()
        return self.get_session(session_id, user_id) or {"id": session_id}

    def get_session(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM study_sessions WHERE id = ? AND user_id = ?",
                (session_id, user_id),
            ).fetchone()
            if row is None:
                return None
            stuck_rows = connection.execute(
                "SELECT * FROM study_stuck_points WHERE session_id = ? AND user_id = ?"
                " ORDER BY created_at ASC, id ASC",
                (session_id, user_id),
            ).fetchall()
        session = self._session(row)
        session["stuck"] = [self._stuck(item) for item in stuck_rows]
        session["stuck_open"] = sum(1 for item in session["stuck"] if not item["resolved"])
        return session

    def list_sessions(self, user_id: str, limit: int = 30) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, user_id, title, source_kind, source_name, material_preview,"
                " lesson_key, created_at, updated_at,"
                " (SELECT COUNT(*) FROM study_stuck_points s"
                "   WHERE s.session_id = study_sessions.id AND s.user_id = study_sessions.user_id"
                "   AND s.resolved = 0) AS stuck_open"
                " FROM study_sessions WHERE user_id = ?"
                " ORDER BY created_at DESC LIMIT ?",
                (user_id, max(1, min(int(limit), 100))),
            ).fetchall()
        return [dict(row) for row in rows]

    def add_stuck(
        self,
        user_id: str,
        session_id: str,
        *,
        step_index: int = 0,
        topic: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        session = self.get_session(session_id, user_id)
        if session is None:
            raise LookupError("Study session not found.")
        steps = session.get("steps") or []
        index = max(0, min(int(step_index), max(len(steps) - 1, 0)))
        clean_topic = _raw(topic, STUCK_TOPIC_LIMIT)
        if not clean_topic and steps:
            clean_topic = _raw(steps[index].get("title"), STUCK_TOPIC_LIMIT)
        now = _now()
        with closing(connect(self.path)) as connection:
            existing = connection.execute(
                "SELECT id FROM study_stuck_points WHERE user_id = ? AND session_id = ?"
                " AND step_index = ? AND lower(topic) = lower(?) AND resolved = 0",
                (user_id, session_id, index, clean_topic),
            ).fetchone()
            if existing is not None:
                connection.execute(
                    "UPDATE study_stuck_points SET note = CASE WHEN ? <> '' THEN ? ELSE note END,"
                    " updated_at = ? WHERE id = ?",
                    (note[:NOTE_LIMIT], note[:NOTE_LIMIT], now, existing["id"]),
                )
                stuck_id = int(existing["id"])
            else:
                cursor = connection.execute(
                    "INSERT INTO study_stuck_points (user_id, session_id, lesson_key,"
                    " step_index, topic, note, resolved, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)",
                    (
                        user_id,
                        session_id,
                        str(session.get("lesson_key") or "python"),
                        index,
                        clean_topic,
                        note[:NOTE_LIMIT],
                        now,
                        now,
                    ),
                )
                stuck_id = int(cursor.lastrowid)
            connection.execute(
                "UPDATE study_sessions SET updated_at = ? WHERE id = ? AND user_id = ?",
                (now, session_id, user_id),
            )
            connection.commit()
        return self.get_stuck(stuck_id, user_id) or {}

    def get_stuck(self, stuck_id: int, user_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM study_stuck_points WHERE id = ? AND user_id = ?",
                (int(stuck_id), user_id),
            ).fetchone()
        return self._stuck(row) if row is not None else None

    def resolve_stuck(self, stuck_id: int, user_id: str, resolved: bool) -> dict[str, Any] | None:
        now = _now()
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "UPDATE study_stuck_points SET resolved = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (1 if resolved else 0, now, int(stuck_id), user_id),
            )
            connection.commit()
            if cursor.rowcount == 0:
                return None
        return self.get_stuck(stuck_id, user_id)

    def lesson_summary(self, user_id: str) -> list[dict[str, Any]]:
        """Stuck points grouped by Python lesson tag."""
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT lesson_key, COUNT(*) AS total,"
                " SUM(CASE WHEN resolved = 0 THEN 1 ELSE 0 END) AS open,"
                " MAX(updated_at) AS last_at"
                " FROM study_stuck_points WHERE user_id = ?"
                " GROUP BY lesson_key ORDER BY open DESC, last_at DESC",
                (user_id,),
            ).fetchall()
            counts = connection.execute(
                "SELECT lesson_key, COUNT(*) AS total FROM study_sessions"
                " WHERE user_id = ? GROUP BY lesson_key",
                (user_id,),
            ).fetchall()
        sessions = {row["lesson_key"]: int(row["total"]) for row in counts}
        result = []
        for row in rows:
            key = str(row["lesson_key"])
            result.append(
                {
                    "lesson_key": key,
                    "sessions": sessions.get(key, 0),
                    "stuck_total": int(row["total"] or 0),
                    "stuck_open": int(row["open"] or 0),
                    "last_at": str(row["last_at"] or ""),
                }
            )
        for key, total in sessions.items():
            if not any(item["lesson_key"] == key for item in result):
                result.append(
                    {
                        "lesson_key": key,
                        "sessions": total,
                        "stuck_total": 0,
                        "stuck_open": 0,
                        "last_at": "",
                    }
                )
        return result


__all__ = [
    "STUDY_SYSTEM_PROMPT",
    "StudyStore",
    "clean_lesson_key",
    "normalize_study_plan",
    "study_prompt",
]
