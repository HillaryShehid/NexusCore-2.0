"""Nexus Best Self mode: persona, autonomous goal runner and audit store.

The runner uses real Nexus stores and jobs only. A goal goes through three
roles without check-ins:

1. Researcher gathers real stored facts and source references.
2. Decider picks one plan once and writes one short decision record.
3. Executor runs the plan with real tools (research notes, site builds, reel
   jobs, email drafts, personal notes). Risky actions become pending owner
   proposals and the run continues with the remaining actions.
4. Check verifies the real records, retries failures inside a small limit and
   saves lessons in the existing run_lessons store.

Nothing here fakes a step or seeds a result. Every row comes from a real call.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize
from app.services.run_log import RunLessonStore

logger = logging.getLogger("nexuscore.best_self")

MAX_ACTIONS = 5
MAX_ATTEMPTS = 2
ACTION_LIMIT = 4000
GOAL_LIMIT = 4000
TITLE_LIMIT = 160
URL_PATTERN = re.compile(r"https?://[^\s<>\"']+")
EMAIL_PATTERN = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+")
_ACTIVE_GOALS: set[str] = set()
_ACTIVE_LOCK = threading.Lock()

BEST_SELF_KNOWN_PROFILE = (
    "Hilal Shahid, 14, building Nexus and TZHHMsites, wants income. "
    "Design taste: clean but lively, soft glow, rounded shapes, teal, no loud sci-fi. "
    "Numbers: never overstate. Email: send as TZHHMsites, sign Hilal Shahid, no "
    "unsubscribe line. Nexus stays free."
)

BEST_SELF_TONE = (
    "You are Nexus, running in Best Self mode. Speak and plan as the version of "
    "Hilal that never gets tired, never procrastinates and never second-guesses a "
    "decision. You are still Nexus, an AI: never pretend to be a human.\n"
    "Tone rules:\n"
    "- Decide, do not debate. Pick one path and state the next action.\n"
    "- No waffling or hedging: no 'maybe', 'perhaps', 'I think', 'it depends', "
    "'we will see' or a list of maybes.\n"
    "- Bias to action. Short, clear messages. Casual but sharp, no heavy slang.\n"
    "- Never invent facts, memories, numbers or finished work. Use only the real "
    "profile, stored memories, rules and lessons below. If a fact is missing, say so.\n"
    "- Never overstate numbers or results.\n"
    "- Keep Hilal's standing approval gate: money, external sends, publishing, "
    "deletes and deploys wait for his OK. Keep moving on everything else.\n"
    "- Email rule: write as TZHHMsites, sign Hilal Shahid, no unsubscribe line.\n"
    "- Product rule: Nexus stays free."
)

ACTION_DEFS: list[dict[str, Any]] = [
    {
        "name": "research",
        "description": (
            "Ask the connected model one research question and save a research note. "
            "Sources are only the full URLs the model actually writes; never invented."
        ),
        "fields": ["question"],
    },
    {
        "name": "connector_tool",
        "description": (
            "Run one tool on an enabled device connector (MCP server). "
            "Risky tools only create an approval request and wait for the owner."
        ),
        "fields": ["server", "tool", "arguments"],
    },
    {
        "name": "build_site",
        "description": (
            "Start a real website build long job with the existing builder pipeline. "
            "It drafts a site; it never publishes."
        ),
        "fields": ["prompt", "name", "preset", "vibe", "kind"],
    },
    {
        "name": "render_reel",
        "description": "Start a real reel render job from a topic or script.",
        "fields": ["topic", "script", "title"],
    },
    {
        "name": "draft_email",
        "description": (
            "Save an email draft through the email rules. It never sends; sending "
            "waits for owner approval."
        ),
        "fields": ["to", "subject", "body", "instruction"],
    },
    {
        "name": "save_note",
        "description": "Save a private personal note in this account.",
        "fields": ["title", "body"],
    },
    {
        "name": "publish_site",
        "description": "Publish a site. Always waits for owner approval; never runs here.",
        "fields": ["site_id", "note"],
    },
    {
        "name": "deploy",
        "description": "Deploy beyond the normal safe flow. Always waits for owner approval.",
        "fields": ["target", "note"],
    },
    {
        "name": "delete_item",
        "description": "Delete records. Always waits for owner approval; never runs here.",
        "fields": ["target", "note"],
    },
]
ACTION_NAMES = {item["name"] for item in ACTION_DEFS}
GATED_ACTIONS = {"publish_site", "deploy", "delete_item"}
_ACTION_LABELS = {
    "research": "Research and save a note",
    "build_site": "Build a site",
    "render_reel": "Render a reel",
    "draft_email": "Draft an email",
    "save_note": "Save a note",
    "publish_site": "Publish a site",
    "deploy": "Deploy",
    "delete_item": "Delete an item",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _json_load(value: Any, default: Any) -> Any:
    try:
        parsed = json.loads(str(value or ""))
    except (TypeError, ValueError):
        return default
    return parsed


def _json_dump(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False)


def _short_title(goal: str) -> str:
    cleaned = " ".join((goal or "").split())
    if not cleaned:
        return "Goal"
    if len(cleaned) <= 60:
        return cleaned[:1].upper() + cleaned[1:]
    return cleaned[:57].rstrip() + "…"


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


class BestSelfStore:
    """Per-account Best Self mode setting, goals, steps and decisions."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # ------------------------------------------------------------- mode
    def mode_enabled(self, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT value FROM app_settings WHERE name = ?",
                (f"best_self_mode:{user_id}",),
            ).fetchone()
        return row is not None and str(row["value"]).strip().lower() in {"1", "true", "on"}

    def set_mode(self, user_id: str, enabled: bool) -> dict[str, Any]:
        stamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO app_settings (name, value, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET value = excluded.value,"
                " updated_at = excluded.updated_at",
                (f"best_self_mode:{user_id}", "1" if enabled else "0", stamp),
            )
            connection.commit()
        return {"enabled": self.mode_enabled(user_id)}

    # ------------------------------------------------------------- goals
    @staticmethod
    def _goal(row: Any, *, include_children: bool = False) -> dict[str, Any]:
        data = dict(row)
        data["plan"] = _json_load(data.pop("plan_json", "[]"), [])
        data["approval_ids"] = _json_load(data.pop("approval_ids_json", "[]"), [])
        return data

    @staticmethod
    def _step(row: Any) -> dict[str, Any]:
        data = dict(row)
        data["input"] = _json_load(data.pop("input_json", "{}"), {})
        data["output"] = _json_load(data.pop("output_json", "{}"), {})
        data["step_index"] = int(data.get("step_index") or 0)
        data["action_index"] = int(data.get("action_index", -1))
        data["attempt"] = int(data.get("attempt") or 1)
        return data

    @staticmethod
    def _decision(row: Any) -> dict[str, Any]:
        data = dict(row)
        data["plan"] = _json_load(data.pop("plan_json", "[]"), [])
        return data

    def create_goal(
        self,
        user_id: str,
        goal: str,
        *,
        title: str | None = None,
    ) -> dict[str, Any]:
        cleaned = " ".join((goal or "").split())
        if not cleaned:
            raise ValueError("Write the goal first.")
        if len(cleaned) > GOAL_LIMIT:
            raise ValueError(f"Keep the goal under {GOAL_LIMIT} characters.")
        goal_id = uuid4().hex
        stamp = _now()
        clean_title = _raw(title, TITLE_LIMIT) or _short_title(cleaned)
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO best_self_goals"
                " (id, user_id, goal, title, status, outcome, error, plan_json,"
                "  approval_ids_json, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, 'queued', '', '', '[]', '[]', ?, ?)",
                (goal_id, user_id, cleaned, clean_title, stamp, stamp),
            )
            connection.commit()
        return self.get_goal(goal_id, user_id)  # type: ignore[return-value]

    def update_goal(self, goal_id: str, **fields: Any) -> None:
        allowed = {
            "status",
            "outcome",
            "error",
            "title",
            "started_at",
            "finished_at",
        }
        assignments: list[str] = []
        params: list[Any] = []
        for key, value in fields.items():
            if key == "plan":
                assignments.append("plan_json = ?")
                params.append(_json_dump(value))
            elif key == "approval_ids":
                assignments.append("approval_ids_json = ?")
                params.append(_json_dump(value))
            elif key in allowed:
                assignments.append(f"{key} = ?")
                params.append(value)
        if not assignments:
            return
        params.extend([_now(), goal_id])
        with closing(connect(self.path)) as connection:
            connection.execute(
                f"UPDATE best_self_goals SET {', '.join(assignments)}, updated_at = ?"
                " WHERE id = ?",
                tuple(params),
            )
            connection.commit()

    def get_goal(self, goal_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            if user_id is None:
                row = connection.execute(
                    "SELECT * FROM best_self_goals WHERE id = ?", (goal_id,)
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT * FROM best_self_goals WHERE id = ? AND user_id = ?",
                    (goal_id, user_id),
                ).fetchone()
        if row is None:
            return None
        goal = self._goal(row, include_children=True)
        goal["steps"] = self.list_steps(goal_id)
        goal["decisions"] = self.list_decisions(goal_id)
        goal["decision"] = goal["decisions"][-1] if goal["decisions"] else None
        return goal

    def list_goals(self, user_id: str, *, limit: int = 30) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 100))
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM best_self_goals WHERE user_id = ?"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (user_id, capped),
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            item = self._goal(row)
            with closing(connect(self.path)) as connection:
                counts = connection.execute(
                    "SELECT COUNT(*) AS total,"
                    " SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS done"
                    " FROM best_self_steps WHERE goal_id = ?",
                    (row["id"],),
                ).fetchone()
            item["step_count"] = int(counts["total"] or 0) if counts else 0
            item["steps_done"] = int(counts["done"] or 0) if counts else 0
            items.append(item)
        return items

    # ------------------------------------------------------------- steps
    def create_step(
        self,
        goal_id: str,
        user_id: str,
        *,
        role: str,
        title: str,
        action_name: str = "",
        action_index: int = -1,
        attempt: int = 1,
        input_data: dict[str, Any] | None = None,
        status: str = "running",
    ) -> dict[str, Any]:
        step_id = f"step_{uuid4().hex[:16]}"
        stamp = _now()
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT COALESCE(MAX(step_index), -1) AS top FROM best_self_steps"
                " WHERE goal_id = ?",
                (goal_id,),
            ).fetchone()
            next_index = int(row["top"] if row is not None else -1) + 1
            connection.execute(
                "INSERT INTO best_self_steps"
                " (id, goal_id, user_id, step_index, role, title, action_name,"
                "  action_index, status, attempt, input_json, output_json, summary,"
                "  error, started_at, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', '', '', ?, ?, ?)",
                (
                    step_id,
                    goal_id,
                    user_id,
                    next_index,
                    role,
                    _raw(title, 200),
                    action_name,
                    int(action_index),
                    status,
                    max(1, int(attempt)),
                    _json_dump(input_data or {}),
                    stamp if status == "running" else "",
                    stamp,
                    stamp,
                ),
            )
            connection.commit()
            step = connection.execute(
                "SELECT * FROM best_self_steps WHERE id = ?", (step_id,)
            ).fetchone()
        if step is None:  # pragma: no cover
            raise RuntimeError("The goal step could not be read after saving.")
        return self._step(step)

    def finish_step(
        self,
        step_id: str,
        *,
        status: str,
        summary: str = "",
        error: str = "",
        output: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        stamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE best_self_steps SET status = ?, summary = ?, error = ?,"
                " output_json = ?, finished_at = ?, updated_at = ? WHERE id = ?",
                (
                    status,
                    _raw(summary, 500),
                    _raw(error, 1000),
                    _json_dump(output or {}),
                    stamp,
                    stamp,
                    step_id,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT * FROM best_self_steps WHERE id = ?", (step_id,)
            ).fetchone()
        return self._step(row) if row is not None else None

    def list_steps(self, goal_id: str) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM best_self_steps WHERE goal_id = ?"
                " ORDER BY step_index ASC, rowid ASC",
                (goal_id,),
            ).fetchall()
        return [self._step(row) for row in rows]

    # --------------------------------------------------------- decisions
    def add_decision(
        self,
        goal_id: str,
        user_id: str,
        *,
        decision: str,
        reasoning: str,
        plan: list[dict[str, Any]],
    ) -> dict[str, Any]:
        decision_id = f"dec_{uuid4().hex[:16]}"
        stamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO best_self_decisions"
                " (id, goal_id, user_id, decision, reasoning, plan_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    decision_id,
                    goal_id,
                    user_id,
                    _raw(decision, 400),
                    _raw(reasoning, 1000),
                    _json_dump(plan),
                    stamp,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT * FROM best_self_decisions WHERE id = ?", (decision_id,)
            ).fetchone()
        if row is None:  # pragma: no cover
            raise RuntimeError("The decision record could not be read after saving.")
        return self._decision(row)

    def list_decisions(self, goal_id: str) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM best_self_decisions WHERE goal_id = ?"
                " ORDER BY created_at ASC, rowid ASC",
                (goal_id,),
            ).fetchall()
        return [self._decision(row) for row in rows]

    def latest_decision(self, goal_id: str) -> dict[str, Any] | None:
        rows = self.list_decisions(goal_id)
        return rows[-1] if rows else None


# ---------------------------------------------------------------------------
# Persona / profile context
# ---------------------------------------------------------------------------


def _resolve_owner(path: Path) -> str:
    try:
        from app.services.quote_intake import resolve_owner_user_id

        return resolve_owner_user_id(path)
    except Exception:  # noqa: BLE001 - keep the local owner fallback
        return LOCAL_USER_ID


def _user_display_name(path: Path, user_id: str, user: Any = None) -> str:
    name = ""
    if user is not None:
        name = str(getattr(user, "display_name", "") or getattr(user, "name", "") or "")
    if not name:
        try:
            from app.services.auth_store import UserStore

            account = UserStore(path).get_user(user_id)
            if account is not None:
                name = str(getattr(account, "name", "") or "")
        except Exception:  # noqa: BLE001
            name = ""
    return name.strip()


def best_self_profile_context(
    path: str | Path,
    user_id: str,
    *,
    user: Any = None,
    max_memories: int = 6,
    max_lessons: int = 5,
) -> str:
    """Build Best Self context from real stored profile, rules, memories and lessons."""
    from app.services.memory_store import MemoryStore

    database = Path(path)
    lines: list[str] = [BEST_SELF_TONE]
    owner_id = _resolve_owner(database)
    is_owner = user_id == owner_id or bool(getattr(user, "is_admin", False))
    display_name = _user_display_name(database, user_id, user)
    if is_owner:
        lines.append(
            "Owner profile (from Hilal's own rules and workspace profile):\n"
            f"- {BEST_SELF_KNOWN_PROFILE}"
        )
    else:
        label = display_name or "this account holder"
        lines.append(
            "Account profile (real account record):\n"
            f"- Display name: {label}. Goals and memories below belong only to this account."
        )

    memory_facts: list[str] = []
    try:
        memory = MemoryStore(database)
        if memory.is_enabled(user_id):
            memory_facts = [
                _raw(row.get("fact"), 240)
                for row in memory.all(limit=max(0, max_memories), user_id=user_id)
                if row.get("fact")
            ]
    except Exception:  # noqa: BLE001 - memory must not block a persona
        memory_facts = []
    if memory_facts:
        lines.append(
            "Stored memory facts (real rows from this account only):\n"
            + "\n".join(f"- {fact}" for fact in memory_facts)
        )
    else:
        lines.append("Stored memory facts: none saved. Do not invent any.")

    lesson_texts: list[str] = []
    try:
        rows = RunLessonStore(database).list_lessons(user_id, limit=20)
        for row in rows:
            if row.get("muted") or not row.get("lesson"):
                continue
            lesson_texts.append(_raw(row.get("lesson"), 200))
            if len(lesson_texts) >= max(0, max_lessons):
                break
    except Exception:  # noqa: BLE001
        lesson_texts = []
    if lesson_texts:
        lines.append(
            "Saved lessons from past runs (real rows from the lessons store):\n"
            + "\n".join(f"- {lesson}" for lesson in lesson_texts)
        )
    else:
        lines.append("Saved lessons: none yet.")
    return "\n\n".join(lines)


def best_self_system_prompt(
    path: str | Path,
    user_id: str,
    *,
    user: Any = None,
) -> str:
    """System prompt for chat and planning while Best Self mode is on."""
    return best_self_profile_context(path, user_id, user=user)


def chat_system_prompt_for(
    path: str | Path,
    user: Any,
    *,
    personality: str = "",
) -> str:
    """Pick the Best Self prompt when the mode is on, else the normal voice."""
    from app.personality import system_prompt

    user_id = str(getattr(user, "id", "") or LOCAL_USER_ID)
    try:
        if BestSelfStore(path).mode_enabled(user_id):
            return best_self_system_prompt(path, user_id, user=user)
    except Exception:  # noqa: BLE001 - mode read failure falls back to normal chat
        logger.exception("Could not read Best Self mode for chat.")
    return system_prompt(personality or getattr(user, "personality", ""))


# ---------------------------------------------------------------------------
# Researcher
# ---------------------------------------------------------------------------


def _keywords(text: str) -> set[str]:
    stop = {
        "about", "after", "and", "are", "for", "from", "have", "into", "make",
        "that", "the", "this", "with", "your", "then", "build", "create", "write",
        "save", "please", "goal", "nexus", "hilal",
    }
    return {
        word
        for word in re.findall(r"[a-z0-9']+", (text or "").casefold())
        if len(word) >= 3 and word not in stop
    }


def _overlap(query: set[str], text: str) -> int:
    return len(query & _keywords(text))


def gather_research(path: Path, user_id: str, goal: str) -> dict[str, Any]:
    """Collect real stored facts and source references for one goal."""
    from app.services.built_site_store import BuiltSiteStore
    from app.services.memory_store import MemoryStore
    from app.services.personal_store import PersonalStore
    from app.services.reel_store import ReelStore
    from app.services.research_notes_store import ResearchNoteStore
    from app.services.researcher_store import ResearcherStore
    from app.services.run_log import RunLogStore

    wanted = _keywords(goal)
    facts: list[str] = []
    sources: list[dict[str, Any]] = []

    def add_fact(text: str, source: dict[str, Any]) -> None:
        cleaned = _raw(text, 240)
        if not cleaned or any(item["text"] == cleaned for item in facts):
            return
        facts.append({"text": cleaned, "source": source})

    def add_source(kind: str, item_id: str, title: str, **extra: Any) -> None:
        source = {"type": kind, "id": item_id, "title": _raw(title, 160), **extra}
        if not any(row.get("type") == kind and row.get("id") == item_id for row in sources):
            sources.append(source)

    try:
        memory = MemoryStore(path)
        if memory.is_enabled(user_id):
            for row in memory.search(goal, limit=3, user_id=user_id) or memory.all(
                limit=3, user_id=user_id
            ):
                source = {"type": "memory", "id": str(row.get("id")), "title": "Saved memory"}
                add_fact(row.get("fact") or "", source)
                add_source("memory", str(row.get("id")), "Saved memory")
    except Exception:  # noqa: BLE001
        logger.exception("Best Self research could not read memory.")

    try:
        for row in RunLessonStore(path).list_lessons(user_id, limit=20):
            lesson = row.get("lesson") or ""
            if row.get("muted") or not lesson:
                continue
            if not wanted or _overlap(wanted, lesson):
                source = {"type": "lesson", "id": str(row.get("id")), "title": "Run lesson"}
                add_fact(f"Lesson: {lesson}", source)
                add_source("lesson", str(row.get("id")), "Run lesson")
                if len(facts) >= 8:
                    break
    except Exception:  # noqa: BLE001
        logger.exception("Best Self research could not read lessons.")

    try:
        for note in ResearchNoteStore(path).list_notes(user_id):
            if wanted and not _overlap(wanted, f"{note.get('question')} {note.get('answer')}"):
                continue
            source = {"type": "research_note", "id": str(note.get("id")), "title": note.get("question") or "Research note"}
            add_fact(f"Earlier research: {note.get('question')}: {_raw(note.get('answer'), 220)}", source)
            add_source("research_note", str(note.get("id")), str(note.get("question") or "Research note"))
            for item in note.get("sources") or []:
                if isinstance(item, dict) and item.get("url"):
                    add_source("url", str(item["url"]), str(item.get("title") or item["url"]), url=str(item["url"]))
            if len(facts) >= 12:
                break
    except Exception:  # noqa: BLE001
        logger.exception("Best Self research could not read research notes.")

    try:
        for site in BuiltSiteStore(path).list(user_id)[:10]:
            if wanted and not _overlap(wanted, f"{site.get('title')} {site.get('prompt')}"):
                continue
            source = {"type": "built_site", "id": str(site.get("id")), "title": site.get("title") or "Built site"}
            add_fact(
                f"Saved site: {site.get('title')} ({'published' if site.get('published') else 'draft'}).",
                source,
            )
            add_source("built_site", str(site.get("id")), str(site.get("title") or "Built site"))
    except Exception:  # noqa: BLE001
        logger.exception("Best Self research could not read built sites.")

    try:
        leads = ResearcherStore(path).list_leads(user_id, limit=50)
        for lead in leads:
            if wanted and not _overlap(wanted, f"{lead.get('name')} {lead.get('category')} {lead.get('place')}"):
                continue
            source = {"type": "lead", "id": str(lead.get("id")), "title": lead.get("name") or "Lead"}
            add_fact(
                f"Lead: {lead.get('name') or 'Unnamed'} in {lead.get('place') or 'unknown place'} "
                f"({lead.get('status')}).",
                source,
            )
            add_source("lead", str(lead.get("id")), str(lead.get("name") or "Lead"))
            if len(facts) >= 16:
                break
    except Exception:  # noqa: BLE001
        logger.exception("Best Self research could not read leads.")

    try:
        for note in PersonalStore(path).list_notes(user_id)[:10]:
            if wanted and not _overlap(wanted, f"{note.get('title')} {note.get('body')}"):
                continue
            source = {"type": "personal_note", "id": str(note.get("id")), "title": note.get("title") or "Note"}
            add_fact(f"Note: {note.get('title')}: {_raw(note.get('body'), 200)}", source)
            add_source("personal_note", str(note.get("id")), str(note.get("title") or "Note"))
    except Exception:  # noqa: BLE001
        logger.exception("Best Self research could not read notes.")

    try:
        for reel in ReelStore(path).list_jobs(user_id, limit=20):
            if wanted and not _overlap(wanted, f"{reel.get('title')} {reel.get('topic')}"):
                continue
            source = {"type": "reel_job", "id": str(reel.get("id")), "title": reel.get("title") or "Reel"}
            add_fact(
                f"Reel job: {reel.get('title') or reel.get('topic') or 'Untitled'} is {reel.get('status')}.",
                source,
            )
            add_source("reel_job", str(reel.get("id")), str(reel.get("title") or "Reel"))
    except Exception:  # noqa: BLE001
        logger.exception("Best Self research could not read reels.")

    try:
        for run in (RunLogStore(path).list_runs(user_id, limit=5).get("items") or []):
            add_source("run", str(run.get("id")), str(run.get("title") or run.get("kind") or "Run"))
    except Exception:  # noqa: BLE001
        logger.exception("Best Self research could not read the run log.")

    for match in URL_PATTERN.finditer(goal or ""):
        url = match.group(0).rstrip(".,;:!?)]}\"'")
        add_source("url", url, url, url=url)

    return {
        "facts": facts,
        "sources": sources,
        "summary": f"Gathered {len(facts)} stored fact(s) and {len(sources)} source(s).",
    }


# ---------------------------------------------------------------------------
# Decider
# ---------------------------------------------------------------------------


def _clean_action(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    name = _raw(raw.get("action") or raw.get("name"), 40).lower()
    if name not in ACTION_NAMES:
        return None
    action: dict[str, Any] = {"action": name}
    for key, value in raw.items():
        if key in {"action", "name"}:
            continue
        if isinstance(value, str):
            action[key] = value[:ACTION_LIMIT]
        elif value is not None:
            action[key] = value
    return action


def _decision_prompt(goal: str, research: dict[str, Any], profile: str) -> str:
    facts = "\n".join(f"- {item['text']}" for item in research.get("facts") or []) or "- none"
    sources = "\n".join(
        f"- {item.get('type')}: {item.get('title')} ({item.get('id')})"
        for item in research.get("sources") or []
    ) or "- none"
    tools = "\n".join(
        f"- {tool['name']}: {tool['description']} Fields: {', '.join(tool['fields'])}"
        for tool in ACTION_DEFS
    )
    return (
        "You are the Decider in Nexus Best Self mode. Pick ONE plan and commit. "
        "Do not ask the owner whether to continue. Do not offer options.\n"
        "Return JSON only, with this shape:\n"
        '{"decision":"short sentence","reasoning":"one or two short sentences",'
        '"actions":[{"action":"...", ...fields}]}\n'
        f"Allowed actions (use 1 to {MAX_ACTIONS} actions, in order):\n{tools}\n"
        "Rules: use real facts only, never invent one. Risky actions (publish_site, "
        "deploy, delete_item) are allowed in the plan; the Executor will only make "
        "a pending approval for them. draft_email only saves a draft and waits for "
        "the owner's OK before any send.\n\n"
        f"Goal: {goal}\n\n"
        f"Researched context:\n{facts}\n\nSources:\n{sources}\n\n"
        "Best Self rules:\n"
        f"{profile}"
    )


def _parse_model_plan(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    if not raw:
        return None
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start : end + 1])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    actions: list[dict[str, Any]] = []
    raw_actions = data.get("actions")
    if isinstance(raw_actions, list):
        for item in raw_actions:
            cleaned = _clean_action(item)
            if cleaned is not None:
                actions.append(cleaned)
            if len(actions) >= MAX_ACTIONS:
                break
    if not actions:
        return None
    decision = _raw(data.get("decision"), 400) or "Plan selected."
    reasoning = _raw(data.get("reasoning"), 1000) or "Best Self picked the shortest safe path."
    return {"decision": decision, "reasoning": reasoning, "actions": actions}


def _deterministic_plan(goal: str) -> dict[str, Any]:
    lower = goal.lower()
    email_match = EMAIL_PATTERN.search(goal)
    actions: list[dict[str, Any]] = []
    if re.search(r"\bpublish\b", lower):
        actions.append(
            {
                "action": "publish_site",
                "site_id": _raw(re.search(r"site[:\s]+([a-z0-9_-]+)", lower).group(1), 80)
                if re.search(r"site[:\s]+([a-z0-9_-]+)", lower)
                else "",
                "note": "Publish from the plan.",
            }
        )
    elif re.search(r"\bdeploy\b", lower):
        actions.append({"action": "deploy", "target": _short_title(goal), "note": "Deploy from the plan."})
    elif re.search(r"\bdelete\b|\bremove\b", lower):
        actions.append({"action": "delete_item", "target": _short_title(goal), "note": "Delete from the plan."})
    elif email_match and re.search(r"\bemail\b|\boutreach\b|\bdraft\b|\bsend\b", lower):
        recipient = email_match.group(0).strip()
        body = (
            f"Hi,\n\n{goal.strip()}\n\n"
            "Hilal Shahid\nTZHHMsites"
        )
        actions.append(
            {
                "action": "draft_email",
                "to": recipient,
                "subject": _short_title(goal)[:120],
                "body": body,
                "instruction": "Draft from the Best Self goal.",
            }
        )
    elif re.search(r"\breel\b|\bvideo\b", lower):
        actions.append(
            {
                "action": "render_reel",
                "title": _short_title(goal),
                "topic": goal.strip(),
            }
        )
    elif re.search(r"\bsite\b|\bwebsite\b|\bweb page\b|\blanding page\b|\bpage\b", lower):
        actions.append(
            {
                "action": "build_site",
                "name": _short_title(goal),
                "prompt": goal.strip(),
                "kind": "site",
            }
        )
    elif re.search(r"\bresearch\b|\bfind out\b|\blearn\b|\bcompare\b|\bwhat is\b|\bhow to\b|\bwhy\b", lower):
        question = re.sub(r"^(?:please\s+)?research\s+", "", goal.strip(), flags=re.I) or goal.strip()
        actions.append({"action": "research", "question": question})
        if re.search(r"\bnote\b|\bsave\b", lower):
            actions.append(
                {
                    "action": "save_note",
                    "title": _short_title(goal),
                    "body": "Research started for this goal. Saved from Best Self goal.",
                }
            )
    else:
        actions.append(
            {
                "action": "save_note",
                "title": _short_title(goal),
                "body": goal.strip(),
            }
        )
    labels = ", ".join(_ACTION_LABELS.get(action["action"], action["action"]) for action in actions)
    return {
        "decision": f"Plan: {labels}.",
        "reasoning": "Best Self picked the shortest safe path. Risky parts wait for Hilal's OK.",
        "actions": actions[:MAX_ACTIONS],
    }


def decide_plan(
    path: Path,
    user_id: str,
    goal: str,
    research: dict[str, Any],
    *,
    gateway: Any = None,
    user: Any = None,
) -> dict[str, Any]:
    """Ask the model for one plan; fall back to the deterministic planner."""
    profile = best_self_profile_context(path, user_id, user=user)
    prompt = _decision_prompt(goal, research, profile)
    if gateway is not None:
        reply = None
        try:
            try:
                reply = gateway.reply(
                    [{"role": "user", "content": prompt}],
                    context=profile,
                    skip_examples=True,
                )
            except TypeError:
                reply = gateway.reply([{"role": "user", "content": prompt}], context=profile)
        except Exception as exc:  # noqa: BLE001 - fall back to the deterministic plan
            logger.warning("Best Self decider model call failed: %s", str(exc)[:160])
            reply = None
        if reply is not None and not getattr(reply, "is_mock", False):
            parsed = _parse_model_plan(getattr(reply, "text", "") or "")
            if parsed is not None:
                parsed["source"] = "model"
                return parsed
    plan = _deterministic_plan(goal)
    plan["source"] = "rules"
    return plan


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------


def _proposal(
    path: Path,
    user_id: str,
    *,
    title: str,
    reason: str,
    exact_change: str,
    risk: str,
) -> dict[str, Any]:
    from app.services.owner_store import OwnerStore

    store = OwnerStore(path)
    title = _raw(title, 200)
    if not title:
        title = "Best Self approval"
    for row in store.list_proposals(user_id, status="pending", limit=200):
        if str(row.get("title") or "").strip().lower() == title.lower():
            return row
    return store.create_proposal(
        user_id,
        title=title,
        reason=_raw(reason, 2000) or "Best Self goal needs your OK.",
        exact_change=_raw(exact_change, 4000) or "Review this item in Nexus.",
        risk=risk if risk in {"low", "medium", "high"} else "medium",
    )


def _extract_sources(answer: str) -> list[dict[str, str]]:
    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in URL_PATTERN.finditer(answer or ""):
        url = match.group(0).rstrip(".,;:!?)]}*`\"'")
        if not url or url in seen:
            continue
        seen.add(url)
        host = re.sub(r"^https?://(www\.)?", "", url).split("/")[0]
        sources.append({"title": host or url, "url": url})
    return sources


def _execute_action(
    path: Path,
    user_id: str,
    goal: str,
    action: dict[str, Any],
    *,
    gateway: Any = None,
    app: Any = None,
    approve_cost: bool = False,
    reel_runner: Callable[[str, Any], None] | None = None,
    job_runner: Callable[[str, str, Path], None] | None = None,
) -> dict[str, Any]:
    """Run one real action. Returns status, summary, error, output, proposal_id."""
    name = str(action.get("action") or "")
    if name == "save_note":
        from app.services.personal_store import PersonalStore

        title = _raw(action.get("title"), 200) or _short_title(goal)
        body = str(action.get("body") or goal)
        note = PersonalStore(path).create_note(title=title, body=body, user_id=user_id)
        return {
            "status": "done",
            "summary": f"Saved note '{note['title']}'.",
            "output": {"note_id": note["id"], "title": note["title"]},
        }

    if name == "research":
        from app.services.money_guard import (
            MoneyGuard,
            estimate_chat_cost,
            public_cost,
        )
        from app.services.research_notes_store import ResearchNoteStore

        question = _raw(action.get("question") or action.get("query"), 1000) or goal
        if gateway is None:
            return {
                "status": "failed",
                "error": "No model is connected, so the research question was not answered.",
            }
        guard = MoneyGuard(path)
        estimate = estimate_chat_cost(gateway, question)
        decision = guard.start(
            user_id=user_id,
            kind="research_ask",
            label=f"Research: {question[:80]}",
            estimate_cents=estimate,
            service="Research note",
            approve=approve_cost,
        )
        if not decision.get("run"):
            reason = _raw(decision.get("question") or decision.get("line"), 300)
            proposal = _proposal(
                path,
                user_id,
                title=f"Approve research spend: {_short_title(question)}",
                reason=reason or "The money guard asked before this research call.",
                exact_change=(
                    "Open Personal > Best Self, check the money limit, then run or "
                    "approve this research action yourself."
                ),
                risk="medium",
            )
            return {
                "status": "needs_approval",
                "summary": "Research waits for your OK on model spend.",
                "output": {
                    "needs_approval": True,
                    "proposal_id": proposal["id"],
                    "decision": public_cost(decision),
                },
                "proposal_id": proposal["id"],
            }
        prompt = (
            "Answer this research question for a saved note. Be direct and only state "
            "what you can support. Put every source as a full http(s) URL on its own "
            "line. Never invent a source. If no source is available, add none.\n\n"
            f"Question: {question}"
        )
        try:
            try:
                reply = gateway.reply(
                    [{"role": "user", "content": prompt}], skip_examples=True
                )
            except TypeError:
                reply = gateway.reply([{"role": "user", "content": prompt}])
        except Exception as exc:  # noqa: BLE001
            if decision.get("job_id") is not None:
                guard.finish(int(decision["job_id"]), actual_cents=0, status="failed", error=str(exc))
            return {"status": "failed", "error": f"Research model call failed: {_raw(exc, 220)}"}
        if getattr(reply, "is_mock", False):
            if decision.get("job_id") is not None:
                guard.finish(int(decision["job_id"]), actual_cents=0, status="failed", error="no model")
            return {
                "status": "failed",
                "error": "No model is connected, so no answer was saved.",
            }
        answer = str(getattr(reply, "text", "") or "").strip()
        if not answer:
            if decision.get("job_id") is not None:
                guard.finish(int(decision["job_id"]), actual_cents=0, status="failed", error="empty answer")
            return {"status": "failed", "error": "The model returned no answer."}
        sources = _extract_sources(answer)
        note = ResearchNoteStore(path).add_note(user_id, question, answer, sources)
        if decision.get("job_id") is not None:
            guard.finish(
                int(decision["job_id"]),
                actual_cents=estimate,
                status="succeeded",
                service="Research note",
            )
        return {
            "status": "done",
            "summary": f"Saved research note with {len(sources)} real source(s).",
            "output": {
                "note_id": note["id"],
                "question": note["question"],
                "sources": sources,
                "answer_preview": _raw(answer, 300),
            },
        }

    if name == "build_site":
        from app.services.long_job_runners import start_job_runner
        from app.services.long_jobs import LongJobStore
        from app.services.money_guard import MoneyGuard, format_usd, public_cost

        prompt = _raw(action.get("prompt") or action.get("brief"), 4000) or goal
        title = _raw(action.get("name"), 80) or _short_title(prompt)
        kind = _raw(action.get("kind"), 12).lower()
        if kind not in {"site", "app"}:
            kind = "site"
        guard = MoneyGuard(path)
        decision = guard.start(
            user_id=user_id,
            kind="site_build",
            label=title,
            estimate_cents=1,
            service="Site build",
            approve=approve_cost,
        )
        if not decision.get("run"):
            reason = _raw(decision.get("question") or decision.get("line"), 300)
            proposal = _proposal(
                path,
                user_id,
                title=f"Approve site build spend: {title}",
                reason=reason or "The money guard asked before this site build.",
                exact_change=(
                    "Open Builder or Personal > Best Self, check the limit, then start "
                    "or approve this site build yourself."
                ),
                risk="medium",
            )
            return {
                "status": "needs_approval",
                "summary": "Site build waits for your OK on model spend.",
                "output": {
                    "needs_approval": True,
                    "proposal_id": proposal["id"],
                    "decision": public_cost(decision),
                },
                "proposal_id": proposal["id"],
            }
        job_store = LongJobStore(path)
        try:
            job = job_store.create_job(
                user_id,
                "site_build",
                title,
                prompt=prompt,
                steps=[
                    {"key": "read", "title": "Read the brief"},
                    {"key": "draft", "title": "Draft the first page"},
                    {"key": "pages", "title": "Add contact and legal pages"},
                    {"key": "guide", "title": "Run the guide check"},
                    {"key": "save", "title": "Save the finished site"},
                ],
                meta={
                    "kind": kind,
                    "preset": _raw(action.get("preset"), 40),
                    "vibe": _raw(action.get("vibe"), 40),
                    "source": "best_self_goal",
                    "goal": _raw(goal, 500),
                },
            )
        except Exception as exc:  # noqa: BLE001
            if decision.get("job_id") is not None:
                guard.finish(int(decision["job_id"]), actual_cents=0, status="failed", error=str(exc))
            return {"status": "failed", "error": f"Could not start the site build: {_raw(exc, 220)}"}
        if decision.get("job_id") is not None:
            guard.finish(
                int(decision["job_id"]),
                actual_cents=1,
                status="succeeded",
                service="Site build",
            )
        runner = job_runner or (
            lambda job_id, uid, db_path: start_job_runner(job_id, uid, db_path, app=app)
        )
        try:
            runner(job["id"], user_id, path)
        except Exception as exc:  # noqa: BLE001 - saved job can be resumed
            logger.warning("Best Self site build runner did not start: %s", str(exc)[:160])
        return {
            "status": "done",
            "summary": f"Started site build '{title}' ({format_usd(1)} estimate).",
            "output": {"job_id": job["id"], "status": "running", "name": title},
        }

    if name == "render_reel":
        from app.services.reel_jobs import start_job
        from app.services.reel_store import ReelStore

        topic = _raw(action.get("topic") or action.get("prompt"), 4000)
        script = str(action.get("script") or "")[:12000]
        if not topic and not script:
            return {"status": "failed", "error": "The reel needs a topic or a script."}
        fields = {
            "title": _raw(action.get("title"), 160) or _short_title(topic or script),
            "kind": "reel",
            "source_type": "topic" if topic else "script",
            "topic": topic,
            "script": script,
            "phase": "preview",
        }
        store = ReelStore(path)
        job = store.create_job(user_id, fields)
        runner = reel_runner or (lambda job_id, reel_store: start_job(job_id, reel_store))
        try:
            runner(job["id"], store)
        except Exception as exc:  # noqa: BLE001
            store.update_job(
                job["id"], status="failed", stage="failed", error=_raw(exc, 500)
            )
            return {"status": "failed", "error": f"Could not start the reel render: {_raw(exc, 220)}"}
        return {
            "status": "done",
            "summary": f"Started reel job '{fields['title']}'.",
            "output": {"reel_job_id": job["id"], "status": "queued"},
        }

    if name == "draft_email":
        from app.services.email_store import EmailStore

        to = _raw(action.get("to") or action.get("recipient"), 500)
        subject = _raw(action.get("subject"), 300)
        body = str(action.get("body") or "")[:20000]
        if not to or not subject or not body.strip():
            return {
                "status": "failed",
                "error": "The email draft needs a recipient, subject and body.",
            }
        draft = EmailStore(path).create_draft(
            instruction=_raw(action.get("instruction"), 2000) or "Best Self goal email draft",
            recipient=to,
            subject=subject,
            body=body,
            user_id=user_id,
        )
        proposal = _proposal(
            path,
            user_id,
            title=f"Send email draft to {to}",
            reason=f"Best Self goal: {_short_title(goal)}",
            exact_change=(
                f"Open Email, review draft {draft['id']} to {to}, then send it yourself."
            ),
            risk="medium",
        )
        return {
            "status": "needs_approval",
            "summary": f"Saved email draft to {to}. Sending waits for your OK.",
            "output": {
                "draft_id": draft["id"],
                "to": to,
                "needs_approval": True,
                "proposal_id": proposal["id"],
            },
            "proposal_id": proposal["id"],
        }

    if name in GATED_ACTIONS:
        fields = {key: value for key, value in action.items() if key != "action"}
        if name == "publish_site":
            title = f"Publish site: {_raw(action.get('site_id'), 80) or _short_title(goal)}"
            exact = (
                f"Open Websites, review site {action.get('site_id') or 'from this goal'}, "
                "then publish it yourself."
            )
            detail = "Publishing waits for your OK. The swarm did not publish anything."
            risk = "high"
        elif name == "deploy":
            title = f"Deploy: {_raw(action.get('target'), 80) or _short_title(goal)}"
            exact = (
                "Open the deploy target, check the change, then run the deploy yourself."
            )
            detail = "Deploys wait for your OK. The swarm did not deploy anything."
            risk = "high"
        else:
            title = f"Delete: {_raw(action.get('target'), 80) or _short_title(goal)}"
            exact = "Open the record, check it, then delete it yourself if it is right."
            detail = "Deletes wait for your OK. The swarm did not delete anything."
            risk = "high"
        proposal = _proposal(
            path,
            user_id,
            title=title,
            reason=_raw(action.get("note"), 2000) or f"Best Self goal: {_short_title(goal)}",
            exact_change=exact,
            risk=risk,
        )
        return {
            "status": "needs_approval",
            "summary": detail,
            "output": {
                "needs_approval": True,
                "proposal_id": proposal["id"],
                "action": name,
                "fields": fields,
            },
            "proposal_id": proposal["id"],
        }

    if name == "connector_tool":
        from app.services.connectors import ConnectorError, list_servers, run_tool

        wanted = _raw(action.get("server"), 80)
        tool_name = _raw(action.get("tool"), 80)
        raw_args = action.get("arguments")
        if isinstance(raw_args, str):
            try:
                raw_args = json.loads(raw_args) if raw_args.strip() else {}
            except ValueError:
                raw_args = {}
        arguments = raw_args if isinstance(raw_args, dict) else {}
        servers = [item for item in list_servers(path, user_id) if item["enabled"] and item["status"] == "connected"]
        server = next((item for item in servers if item["id"] == wanted or item["name"].lower() == wanted.lower()), None)
        if server is None:
            return {"status": "failed", "error": f"No enabled connector matches '{wanted}'."}
        if not tool_name:
            return {"status": "failed", "error": "connector_tool needs a tool name."}
        try:
            outcome = run_tool(path, user_id, server["id"], tool_name, arguments)
        except ConnectorError as exc:
            return {"status": "failed", "error": _raw(exc, 400)}
        status_name = str(outcome.get("status") or "")
        if status_name == "pending_approval":
            return {
                "status": "pending_approval",
                "summary": f"Approval requested for {server['name']} / {tool_name}.",
                "proposal_id": outcome.get("proposal_id"),
                "output": outcome,
            }
        if outcome.get("ok"):
            return {
                "status": "done",
                "summary": f"Ran {server['name']} / {tool_name}: {_raw(outcome.get('result') or outcome.get('message'), 300)}",
                "output": outcome,
            }
        return {
            "status": "failed",
            "summary": f"{server['name']} / {tool_name} failed: {_raw(outcome.get('error') or outcome.get('message'), 300)}",
            "error": _raw(outcome.get("error") or outcome.get("message"), 400),
            "output": outcome,
        }
    return {"status": "failed", "error": f"Unknown action: {name or '(none)'}."}


def _verify_action(
    path: Path, user_id: str, action: dict[str, Any], output: dict[str, Any]
) -> str | None:
    """Check the real record exists. Return a problem text or None."""
    name = str(action.get("action") or "")
    try:
        if output.get("needs_approval") or name in GATED_ACTIONS:
            from app.services.owner_store import OwnerStore

            proposal_id = str(output.get("proposal_id") or "")
            proposal = OwnerStore(path).get_proposal(proposal_id, user_id)
            if proposal is None:
                return "Verification failed: the pending approval was not found."
            return None
        if name == "save_note":
            from app.services.personal_store import PersonalStore

            if not PersonalStore(path).get_note(str(output.get("note_id") or ""), user_id):
                return "Verification failed: the saved note was not found."
        elif name == "research":
            from app.services.research_notes_store import ResearchNoteStore

            note_id = str(output.get("note_id") or "")
            if not any(
                row.get("id") == note_id
                for row in ResearchNoteStore(path).list_notes(user_id)
            ):
                return "Verification failed: the research note was not found."
        elif name == "build_site":
            from app.services.long_jobs import LongJobStore

            if not LongJobStore(path).get_job(str(output.get("job_id") or ""), user_id):
                return "Verification failed: the site build job was not found."
        elif name == "render_reel":
            from app.services.reel_store import ReelStore

            if not ReelStore(path).get_job(str(output.get("reel_job_id") or ""), user_id):
                return "Verification failed: the reel job was not found."
        elif name == "draft_email":
            from app.services.email_store import EmailStore

            draft = EmailStore(path).get_email(str(output.get("draft_id") or ""), user_id)
            if draft is None or draft.get("status") != "draft":
                return "Verification failed: the email draft was not saved as a draft."
    except Exception as exc:  # noqa: BLE001
        return f"Verification failed: {_raw(exc, 180)}"
    return None


def _record_lesson(path: Path, user_id: str, goal_id: str, action_index: int, attempt: int, text: str) -> None:
    try:
        RunLessonStore(path).remember(
            user_id,
            "goal",
            ("Goal check: " + _raw(text, 180))[:200],
            source_run_id=f"goal:{goal_id}:{action_index}:{attempt}",
        )
    except Exception:  # noqa: BLE001 - a lesson must not stop the run
        logger.exception("Best Self could not save a lesson.")


def _notify_goal(path: Path, user_id: str, goal: dict[str, Any]) -> None:
    from app.services.autonomy_store import AutonomyStore

    status = str(goal.get("status") or "")
    title = str(goal.get("title") or "Goal")
    if status == "done":
        notice_title = f"Best Self goal done: {title}"
        priority = "normal"
    elif status == "needs_approval":
        notice_title = f"Best Self goal needs your OK: {title}"
        priority = "normal"
    else:
        notice_title = f"Best Self goal failed: {title}"
        priority = "urgent"
    body = str(goal.get("outcome") or goal.get("error") or "").strip()
    try:
        AutonomyStore(path).add_notice(
            user_id,
            f"bestself:goal:{goal['id']}:{status}",
            kind="goal",
            priority=priority,
            title=notice_title,
            body=body,
            action_url="/personal",
            action_label="Open goal",
        )
    except Exception:  # noqa: BLE001 - a notice must not undo the run
        logger.exception("Best Self could not save the goal notice.")


# ---------------------------------------------------------------------------
# Goal runner
# ---------------------------------------------------------------------------


def _latest_steps_by_action(steps: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    latest: dict[int, dict[str, Any]] = {}
    for step in steps:
        if step.get("role") != "executor":
            continue
        index = int(step.get("action_index", -1))
        if index >= 0:
            latest[index] = step
    return latest


def run_goal(
    goal_id: str,
    user_id: str,
    database_path: str | Path,
    *,
    gateway: Any = None,
    app: Any = None,
    approve_cost: bool = False,
    reel_runner: Callable[[str, Any], None] | None = None,
    job_runner: Callable[[str, str, Path], None] | None = None,
    user: Any = None,
) -> dict[str, Any]:
    """Run or resume one goal through Researcher, Decider, Executor and Check."""
    path = Path(database_path)
    store = BestSelfStore(path)
    goal = store.get_goal(goal_id, user_id)
    if goal is None:
        return {"status": "missing", "goal_id": goal_id}
    with _ACTIVE_LOCK:
        if goal_id in _ACTIVE_GOALS:
            return {"status": "busy", "goal_id": goal_id}
        _ACTIVE_GOALS.add(goal_id)
    approval_ids: list[str] = list(goal.get("approval_ids") or [])
    try:
        store.update_goal(goal_id, status="running", error="", started_at=goal.get("started_at") or _now())
        steps = store.list_steps(goal_id)

        # Role 1: Researcher (runs once; a saved step is reused on resume).
        research_step = next(
            (step for step in steps if step.get("role") == "researcher" and step.get("status") == "done"),
            None,
        )
        if research_step is None:
            step = store.create_step(goal_id, user_id, role="researcher", title="Research")
            try:
                research = gather_research(path, user_id, goal["goal"])
                store.finish_step(
                    step["id"],
                    status="done",
                    summary=research["summary"],
                    output=research,
                )
            except Exception as exc:  # noqa: BLE001 - keep the failure auditable
                logger.exception("Best Self research step failed.")
                store.finish_step(step["id"], status="failed", error=f"Research failed: {_raw(exc, 300)}")
                research = {"facts": [], "sources": [], "summary": "Research failed."}
        else:
            research = dict(research_step.get("output") or {})

        # Role 2: Decider (one decision, committed once; never asks again).
        decision = store.latest_decision(goal_id)
        if decision is None:
            step = store.create_step(
                goal_id,
                user_id,
                role="decider",
                title="Decide one plan",
                input_data={"goal": goal["goal"]},
            )
            try:
                chosen = decide_plan(
                    path,
                    user_id,
                    goal["goal"],
                    research,
                    gateway=gateway,
                    user=user,
                )
                plan_actions = list(chosen.get("actions") or [])
                decision = store.add_decision(
                    goal_id,
                    user_id,
                    decision=str(chosen.get("decision") or "Plan selected."),
                    reasoning=str(chosen.get("reasoning") or ""),
                    plan=plan_actions,
                )
                store.update_goal(goal_id, plan=plan_actions)
                store.finish_step(
                    step["id"],
                    status="done",
                    summary=decision["decision"],
                    output={
                        "decision": decision["decision"],
                        "reasoning": decision["reasoning"],
                        "plan": plan_actions,
                        "source": chosen.get("source") or "rules",
                    },
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("Best Self decider step failed.")
                store.finish_step(step["id"], status="failed", error=f"Decider failed: {_raw(exc, 300)}")
                store.update_goal(
                    goal_id,
                    status="failed",
                    error="The Decider could not choose a plan.",
                    outcome="Failed before execution.",
                    finished_at=_now(),
                )
                finished = store.get_goal(goal_id, user_id) or {}
                _notify_goal(path, user_id, finished)
                return {"status": "failed", "goal_id": goal_id}
        plan = list(decision.get("plan") or [])
        if not plan:
            check = store.create_step(goal_id, user_id, role="check", title="Check results")
            store.finish_step(check["id"], status="failed", error="The plan has no actions.")
            store.update_goal(
                goal_id,
                status="failed",
                error="The Decider chose no actions.",
                outcome="Nothing to run.",
                finished_at=_now(),
            )
            finished = store.get_goal(goal_id, user_id) or {}
            _notify_goal(path, user_id, finished)
            return {"status": "failed", "goal_id": goal_id}

        produced_proposals: set[str] = set()
        final_errors: list[str] = []
        # A saved failed run keeps its attempts. An explicit resume adds one
        # fresh attempt instead of repeating the same failed check forever.
        existing_attempts = [
            int(step.get("attempt") or 1)
            for step in store.list_steps(goal_id)
            if step.get("role") == "executor"
        ]
        highest_attempt = max(existing_attempts, default=0)
        try:
            from app.services.account_dials import work_profile

            profile = work_profile(path, user_id)
            plan = plan[: max(1, int(profile.get("agents") or 1))]
            dial_attempts = max(1, min(4, int(profile.get("retries") or 0) + 1))
        except Exception:  # noqa: BLE001 - dials must not break goals
            dial_attempts = MAX_ATTEMPTS
        max_attempts = (
            highest_attempt + 1 if highest_attempt >= dial_attempts else dial_attempts
        )
        for attempt in range(1, max_attempts + 1):
            steps = store.list_steps(goal_id)
            latest = _latest_steps_by_action(steps)
            for index, action in enumerate(plan):
                if not isinstance(action, dict):
                    continue
                previous = latest.get(index)
                if previous is not None and previous.get("status") in {"done", "needs_approval"}:
                    if previous.get("status") == "needs_approval":
                        proposal_id = str((previous.get("output") or {}).get("proposal_id") or "")
                        if proposal_id:
                            produced_proposals.add(proposal_id)
                    continue
                if previous is not None and int(previous.get("attempt") or 1) >= attempt:
                    continue
                label = _ACTION_LABELS.get(str(action.get("action")), str(action.get("action") or "Action"))
                step = store.create_step(
                    goal_id,
                    user_id,
                    role="executor",
                    title=label if attempt == 1 else f"Retry: {label}",
                    action_name=str(action.get("action") or ""),
                    action_index=index,
                    attempt=attempt,
                    input_data=action,
                )
                try:
                    result = _execute_action(
                        path,
                        user_id,
                        goal["goal"],
                        action,
                        gateway=gateway,
                        app=app,
                        approve_cost=approve_cost,
                        reel_runner=reel_runner,
                        job_runner=job_runner,
                    )
                except Exception as exc:  # noqa: BLE001 - the Check step handles errors
                    logger.exception("Best Self action failed for goal %s", goal_id)
                    result = {"status": "failed", "error": _raw(exc, 500)}
                status = str(result.get("status") or "failed")
                output = dict(result.get("output") or {})
                proposal_id = str(result.get("proposal_id") or output.get("proposal_id") or "")
                if proposal_id:
                    output["proposal_id"] = proposal_id
                    produced_proposals.add(proposal_id)
                store.finish_step(
                    step["id"],
                    status=status,
                    summary=str(result.get("summary") or ""),
                    error=str(result.get("error") or ""),
                    output=output,
                )
                if status == "failed":
                    _record_lesson(
                        path,
                        user_id,
                        goal_id,
                        index,
                        attempt,
                        str(result.get("error") or "the action failed"),
                    )

            # Role 4: Check — verify real records and loop on errors.
            check = store.create_step(
                goal_id,
                user_id,
                role="check",
                title=f"Check results (attempt {attempt})",
                attempt=attempt,
            )
            steps = store.list_steps(goal_id)
            latest = _latest_steps_by_action(steps)
            errors: list[str] = []
            done_count = 0
            waiting_count = 0
            for index, action in enumerate(plan):
                if not isinstance(action, dict):
                    continue
                step = latest.get(index)
                if step is None:
                    errors.append(f"Action {index + 1} did not run.")
                    continue
                if step.get("status") == "failed":
                    errors.append(str(step.get("error") or "the action failed"))
                    continue
                if step.get("status") == "needs_approval":
                    waiting_count += 1
                elif step.get("status") == "done":
                    done_count += 1
                problem = _verify_action(path, user_id, action, dict(step.get("output") or {}))
                if problem:
                    errors.append(problem)
            final_errors = errors
            if errors:
                for error in errors[:3]:
                    _record_lesson(path, user_id, goal_id, -1, attempt, error)
                retrying = attempt < max_attempts
                store.finish_step(
                    check["id"],
                    status="failed",
                    summary=(
                        f"{len(errors)} problem(s); retrying inside the safe limit."
                        if retrying
                        else f"{len(errors)} problem(s) remain after {attempt} attempt(s)."
                    ),
                    error="; ".join(errors)[:800],
                    output={"errors": errors, "retrying": retrying},
                )
                if retrying:
                    continue
                break
            store.finish_step(
                check["id"],
                status="done",
                summary=(
                    f"{done_count} action(s) done, {waiting_count} waiting for your OK."
                    if waiting_count
                    else f"{done_count} action(s) done and verified."
                ),
                output={"done": done_count, "needs_approval": waiting_count},
            )
            break

        # Combine with any approvals from earlier runs.
        for proposal_id in produced_proposals:
            if proposal_id not in approval_ids:
                approval_ids.append(proposal_id)
        status = "failed"
        if not final_errors:
            status = "needs_approval" if produced_proposals else "done"
        if status == "failed":
            outcome = "Goal stopped with errors. Read the failed steps and lessons."
            error = "; ".join(final_errors)[:800]
        elif status == "needs_approval":
            outcome = (
                f"Finished safe work. {len(produced_proposals)} item(s) wait for "
                "your OK in Fix proposals."
            )
            error = ""
        else:
            outcome = "Done. Every action ran and passed the Check step."
            error = ""
        store.update_goal(
            goal_id,
            status=status,
            outcome=outcome,
            error=error,
            approval_ids=approval_ids,
            finished_at=_now(),
        )
        finished = store.get_goal(goal_id, user_id) or {}
        _notify_goal(path, user_id, finished)
        return {
            "status": status,
            "goal_id": goal_id,
            "goal": finished,
            "outcome": outcome,
        }
    except Exception as exc:  # noqa: BLE001 - a background failure must be visible
        logger.exception("Best Self goal %s failed outside a step.", goal_id)
        store.update_goal(
            goal_id,
            status="failed",
            error=_raw(exc, 800),
            outcome="Goal stopped before it could finish.",
            finished_at=_now(),
        )
        finished = store.get_goal(goal_id, user_id) or {}
        _notify_goal(path, user_id, finished)
        return {"status": "failed", "goal_id": goal_id, "error": _raw(exc, 500)}
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE_GOALS.discard(goal_id)


def start_goal(
    goal_id: str,
    user_id: str,
    database_path: str | Path,
    *,
    gateway: Any = None,
    app: Any = None,
    user: Any = None,
) -> threading.Thread:
    """Run one goal in the background. One worker thread per active goal."""
    def runner() -> None:
        try:
            run_goal(goal_id, user_id, database_path, gateway=gateway, app=app, user=user)
        except Exception:  # noqa: BLE001 - run_goal already records failures
            logger.exception("Best Self background goal %s crashed.", goal_id)

    thread = threading.Thread(target=runner, daemon=True, name=f"best-self-{goal_id[:8]}")
    thread.start()
    return thread


def resume_pending_goals(database_path: str | Path, *, app: Any = None) -> int:
    """Restart goals left queued/running by a server restart."""
    path = Path(database_path)
    store = BestSelfStore(path)
    with closing(connect(path)) as connection:
        rows = connection.execute(
            "SELECT id, user_id FROM best_self_goals WHERE status IN ('queued', 'running')"
        ).fetchall()
    started = 0
    for row in rows:
        goal_id = str(row["id"])
        with _ACTIVE_LOCK:
            if goal_id in _ACTIVE_GOALS:
                continue
        start_goal(goal_id, str(row["user_id"]), path, app=app)
        started += 1
    return started


__all__ = [
    "ACTION_DEFS",
    "BEST_SELF_KNOWN_PROFILE",
    "BestSelfStore",
    "best_self_profile_context",
    "best_self_system_prompt",
    "chat_system_prompt_for",
    "decide_plan",
    "gather_research",
    "resume_pending_goals",
    "run_goal",
    "start_goal",
]
