"""Owner site review, approval state and rejection lessons.

A built site stays unpublished until the owner approves it. Rejecting a site
adds one immutable lesson row: the site, its guide check result, the owner's
words and the day. The builder reads at most the three newest lessons that
match the customer or the site type and adds them to the new build prompt.
"""

from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import connect, initialize
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.design_taste import check_design_taste
from app.services.site_guide import evaluate_guide

LESSON_LIMIT = 3
LESSON_TEXT_LIMIT = 2000
LESSON_PROMPT_LIMIT = 240
LESSONS_LIST_LIMIT = 100
NO_CUSTOMER = "No customer linked"


def _clean(value: Any, limit: int) -> str:
    raw = "" if value is None else str(value)
    return raw.replace("\x00", "").strip()[:limit]


def _one_line(value: Any, limit: int) -> str:
    return " ".join((_clean(value, limit * 2)).split())[:limit]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _day() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def site_type_for(site: dict[str, Any]) -> tuple[str, str]:
    """Return the display site type and a matching key for lessons."""
    kind = str(site.get("kind") or "site").strip().lower()
    if kind == "app":
        return "App", "app"
    preset = _clean(site.get("preset"), 80).lower()
    if preset:
        label = preset.replace("_", " ").replace("-", " ")
        return " ".join(word.capitalize() for word in label.split()), preset
    vibe = _clean(site.get("vibe"), 80).lower() or "site"
    return vibe.capitalize(), vibe


def resolve_customer(
    database_path: str | Path,
    user_id: str,
    site: dict[str, Any],
) -> tuple[str, str]:
    """Find the linked customer name from a quote or Researcher lead."""
    customer = ""
    quote_id = str(site.get("source_quote_id") or "").strip()
    if quote_id:
        try:
            quote = BusinessFoundationStore(database_path).get_quote(user_id, quote_id)
            customer = _one_line(
                quote.get("company_name")
                or quote.get("business_name")
                or quote.get("name")
                or "",
                120,
            )
        except Exception:  # noqa: BLE001 - an old draft may have no quote row
            customer = ""
    if not customer:
        lead_id = str(site.get("source_lead_id") or "").strip()
        if lead_id:
            try:
                from app.services.researcher_store import ResearcherStore

                lead = ResearcherStore(database_path).get_lead(user_id, lead_id)
                customer = _one_line(
                    lead.get("name") or lead.get("contact_person") or "", 120
                )
            except Exception:  # noqa: BLE001 - an old draft may have no lead row
                customer = ""
    key = customer.lower()
    return customer or NO_CUSTOMER, key


def build_site_review(
    database_path: str | Path,
    user_id: str,
    site: dict[str, Any],
) -> dict[str, Any]:
    """Guide result, customer and site type for the owner review step."""
    kind = str(site.get("kind") or "site").strip().lower()
    if kind == "app":
        guide: dict[str, Any] = {
            "passed": True,
            "missing": [],
            "checks": [],
            "total": 0,
            "failed": 0,
        }
        applicable = False
    else:
        guide = evaluate_guide(str(site.get("html") or ""))
        applicable = True
    customer, customer_key = resolve_customer(database_path, user_id, site)
    site_type, site_type_key = site_type_for(site)
    taste = check_design_taste(str(site.get("html") or ""), kind=kind)
    return {
        "site_id": str(site.get("id") or ""),
        "title": str(site.get("title") or "Site"),
        "kind": kind,
        "customer": customer,
        "customer_key": customer_key,
        "site_type": site_type,
        "site_type_key": site_type_key,
        "guide": guide,
        "guide_passed": bool(guide.get("passed")),
        "guide_applicable": applicable,
        "guide_missing": [str(item) for item in (guide.get("missing") or []) if item],
        "design_taste": taste,
        "owner_approved": bool(site.get("owner_approved")),
        "owner_approved_at": site.get("owner_approved_at"),
        "published": bool(site.get("published")),
        "publish_status": str(site.get("publish_status") or ""),
        "updated_at": str(site.get("updated_at") or ""),
    }


def lesson_prompt_block(lessons: list[dict[str, Any]]) -> str:
    """Turn up to six lessons into short instructions for the model."""
    lines: list[str] = []
    for row in (lessons or [])[:8]:
        text = _one_line(row.get("lesson"), LESSON_PROMPT_LIMIT)
        if text:
            lines.append(f"- {text}")
    if not lines:
        return ""
    return "Lessons from rejected sites (do not repeat these mistakes):\n" + "\n".join(
        lines
    )


def _lesson_row(row: Any) -> dict[str, Any]:
    data = dict(row)
    try:
        missing = json.loads(str(data.get("guide_missing_json") or "[]"))
    except ValueError:
        missing = []
    if not isinstance(missing, list):
        missing = []
    data["guide_missing"] = [str(item) for item in missing if item]
    data["guide_passed"] = bool(data.get("guide_passed"))
    data.pop("guide_json", None)
    data.pop("guide_missing_json", None)
    data.pop("customer_key", None)
    data.pop("site_type_key", None)
    return data


class SiteLessonStore:
    """One row per rejection. Rows are only added, listed or deleted."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def add_lesson(
        self,
        user_id: str,
        *,
        site: dict[str, Any],
        customer: str,
        customer_key: str,
        site_type: str,
        site_type_key: str,
        guide: dict[str, Any],
        lesson: str,
        day: str | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        cleaned_lesson = _clean(lesson, LESSON_TEXT_LIMIT)
        if not cleaned_lesson:
            raise ValueError("Write what was wrong before rejecting the site.")
        stamp = now or _now()
        lesson_day = day or stamp[:10] or _day()
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "INSERT INTO site_lessons"
                " (user_id, site_id, site_name, customer, customer_key, site_type,"
                "  site_type_key, guide_passed, guide_json, guide_missing_json,"
                "  lesson, day, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    str(site.get("id") or ""),
                    _one_line(site.get("title"), 160) or "Untitled site",
                    _clean(customer, 160),
                    _clean(customer_key, 160).lower(),
                    _clean(site_type, 80),
                    _clean(site_type_key, 80).lower(),
                    1 if guide.get("passed") else 0,
                    json.dumps(guide, ensure_ascii=False),
                    json.dumps(list(guide.get("missing") or []), ensure_ascii=False),
                    cleaned_lesson,
                    lesson_day,
                    stamp,
                ),
            )
            lesson_id = int(cursor.lastrowid)
            connection.commit()
        row = self.get_lesson(user_id, lesson_id)
        if row is None:  # pragma: no cover - insert just succeeded
            raise RuntimeError("The lesson could not be read after saving.")
        return row

    def get_lesson(self, user_id: str, lesson_id: int) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, user_id, site_id, site_name, customer, customer_key,"
                " site_type, site_type_key, guide_passed, guide_json,"
                " guide_missing_json, lesson, day, created_at"
                " FROM site_lessons WHERE id = ? AND user_id = ?",
                (int(lesson_id), user_id),
            ).fetchone()
        return _lesson_row(row) if row is not None else None

    def list_lessons(
        self, user_id: str, limit: int = LESSONS_LIST_LIMIT
    ) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, user_id, site_id, site_name, customer, customer_key,"
                " site_type, site_type_key, guide_passed, guide_json,"
                " guide_missing_json, lesson, day, created_at"
                " FROM site_lessons WHERE user_id = ?"
                " ORDER BY id DESC LIMIT ?",
                (user_id, max(1, min(int(limit), 500))),
            ).fetchall()
        return [_lesson_row(row) for row in rows]

    def relevant_lessons(
        self,
        user_id: str,
        *,
        customer_key: str = "",
        site_type_key: str = "",
        limit: int = LESSON_LIMIT,
    ) -> list[dict[str, Any]]:
        """Newest site rejection lessons (max 3) plus run-review lessons (max 3)."""
        customer = _clean(customer_key, 160).lower()
        site_type = _clean(site_type_key, 80).lower()
        clauses: list[str] = []
        params: list[Any] = [user_id]
        if customer:
            clauses.append("(customer_key <> '' AND customer_key = ?)")
            params.append(customer)
        if site_type:
            clauses.append("(site_type_key <> '' AND site_type_key = ?)")
            params.append(site_type)
        capped = max(1, min(int(limit), LESSON_LIMIT))
        site_rows: list[dict[str, Any]] = []
        if clauses:
            params.append(capped)
            with closing(connect(self.path)) as connection:
                rows = connection.execute(
                    "SELECT id, user_id, site_id, site_name, customer, customer_key,"
                    " site_type, site_type_key, guide_passed, guide_json,"
                    " guide_missing_json, lesson, day, created_at"
                    " FROM site_lessons WHERE user_id = ? AND ("
                    + " OR ".join(clauses)
                    + ") ORDER BY id DESC LIMIT ?",
                    tuple(params),
                ).fetchall()
            site_rows = [_lesson_row(row) for row in rows]
        # Reuse the same lesson path for run-review lessons from past builds
        # and any active self-improvement prompt hint for this account.
        try:
            from app.services.run_log import RunLessonStore

            run_rows = RunLessonStore(self.path).relevant_lessons(
                user_id, "site_build", limit=capped, mark_used=True
            )
        except Exception:  # noqa: BLE001 - an old database still gets site lessons
            run_rows = []
        try:
            from app.services.improvement_store import ImprovementStore

            hint_rows = ImprovementStore(self.path).prompt_hints(
                user_id, "site_build"
            )
        except Exception:  # noqa: BLE001 - improvement hints are optional
            hint_rows = []
        combined: list[dict[str, Any]] = []
        seen: set[str] = set()
        for row in [*site_rows, *run_rows, *hint_rows]:
            text = " ".join(str(row.get("lesson") or "").split()).lower()
            if not text or text in seen:
                continue
            seen.add(text)
            combined.append(row)
        return combined

    def delete_lesson(self, user_id: str, lesson_id: int) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM site_lessons WHERE id = ? AND user_id = ?",
                (int(lesson_id), user_id),
            )
            connection.commit()
        return cursor.rowcount > 0
