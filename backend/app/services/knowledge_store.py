"""Per-account master knowledge documents.

The owner's master vision and master plan status are bundled with the backend and
stored per account in the ``knowledge_entries`` table. Nexus can read the full
document or a matching section through the ``read_my_vision`` tool, and the owner
can read it through the /api/knowledge routes. Nothing is injected into the
regular prompt except the short identity block in ``app.personality``.
"""

from __future__ import annotations

import re
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.db import LOCAL_USER_ID, connect, initialize

VISION_SLUG = "vision"
STATUS_SLUG = "status"
KNOWLEDGE_DIR = Path(__file__).resolve().parent.parent / "knowledge"

_DOCUMENTS = (
    (VISION_SLUG, "Nexus Master Vision", "nexus_master_vision.md"),
    (STATUS_SLUG, "Nexus Master Plan Status", "nexus_master_status.md"),
)
_SLUG_ALIASES = {
    "vision": VISION_SLUG,
    "master_vision": VISION_SLUG,
    "master vision": VISION_SLUG,
    "purpose": VISION_SLUG,
    "why": VISION_SLUG,
    "status": STATUS_SLUG,
    "master_status": STATUS_SLUG,
    "master status": STATUS_SLUG,
    "plan_status": STATUS_SLUG,
    "plan status": STATUS_SLUG,
    "plans": STATUS_SLUG,
    "plan": STATUS_SLUG,
}
_HEADING = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
_NUMBER = re.compile(r"^(\d+)\b")
_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = {
    "a", "about", "an", "and", "are", "do", "does", "explain", "for", "how",
    "in", "is", "me", "my", "of", "on", "or", "section", "tell", "the", "to",
    "what", "who", "why", "with", "work", "works", "your",
}
_BROAD_QUERIES = {
    "all", "everything", "full", "full vision", "identity", "master vision",
    "my purpose", "nexus purpose", "plan", "plans", "purpose", "vision document",
    "what are you", "what is nexus purpose", "what is your purpose", "what is your purpose?",
    "what are you?", "who are you", "who are you?", "whole vision", "why do you exist",
    "why you exist", "your identity", "your plans", "your purpose",
    "who owns nexus", "who owns you", "who is your owner", "owner", "your owner",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@lru_cache(maxsize=4)
def _bundled_documents() -> tuple[tuple[str, str, str], ...]:
    documents: list[tuple[str, str, str]] = []
    for slug, title, filename in _DOCUMENTS:
        text = (KNOWLEDGE_DIR / filename).read_text(encoding="utf-8").strip()
        documents.append((slug, title, text))
    return tuple(documents)


def normalize_slug(value: str | None) -> str:
    raw = " ".join(str(value or "").strip().lower().split())
    slug = _SLUG_ALIASES.get(raw)
    if slug is None:
        supported = ", ".join(slug for slug, _, _ in _DOCUMENTS)
        raise ValueError(f"Unknown document. Use one of: {supported}.")
    return slug


def split_sections(content: str) -> list[tuple[str, str]]:
    """Split markdown into (heading, full section text) pairs."""
    headings = list(_HEADING.finditer(content))
    if not headings:
        return [("Full document", content.strip())] if content.strip() else []
    sections: list[tuple[str, str]] = []
    preamble = content[: headings[0].start()].strip()
    if preamble:
        sections.append(("Overview", preamble))
    for index, match in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(content)
        sections.append((match.group(1).strip(), content[match.start() : end].strip()))
    return sections


def _plain_heading(heading: str) -> str:
    return _NUMBER.sub("", heading).strip(" .:-_").casefold()


def _significant(text: str) -> set[str]:
    return {
        word
        for word in _WORD.findall(text.casefold())
        if len(word) >= 3 and word not in _STOPWORDS
    }


def _overlap(wanted: set[str], candidate: set[str]) -> int:
    """Count matching words, allowing simple stem pairs like calls/calling."""
    matched = 0
    for word in wanted:
        if word in candidate or any(
            len(word) >= 4 and len(other) >= 4 and word[:4] == other[:4]
            for other in candidate
        ):
            matched += 1
    return matched


def select_sections(content: str, query: str) -> list[tuple[str, str]]:
    """Find sections by number, title phrase, broad topic or keyword overlap."""
    cleaned = " ".join(str(query or "").split()).strip()
    sections = split_sections(content)
    if not cleaned:
        return sections
    lowered = cleaned.casefold().strip(" ?!.:")
    if lowered in _BROAD_QUERIES:
        return sections

    number_match = re.match(r"^(?:section\s*|#)?(\d+)\b", lowered)
    if number_match:
        number = int(number_match.group(1))
        return [
            item
            for item in sections
            if (match := _NUMBER.match(item[0])) and int(match.group(1)) == number
        ]

    phrased = re.sub(r"^(?:what|who)\s+(?:is|are)\s+", "", lowered).strip(" ?!.:")
    for candidate in (lowered, phrased):
        if not candidate:
            continue
        direct = [
            item
            for item in sections
            if candidate in _plain_heading(item[0]) or candidate == item[0].casefold()
        ]
        if direct:
            exact = [
                item
                for item in direct
                if candidate == _plain_heading(item[0]) or candidate == item[0].casefold()
            ]
            return exact or direct

    wanted = _significant(phrased) or _significant(lowered)
    if not wanted:
        return []

    heading_scores: list[tuple[int, float, int, tuple[str, str]]] = []
    for position, (heading, body) in enumerate(sections):
        heading_words = _significant(_plain_heading(heading))
        overlap = _overlap(wanted, heading_words)
        if overlap:
            heading_scores.append(
                (overlap, overlap / max(1, len(heading_words)), -position, (heading, body))
            )
    if heading_scores:
        max_overlap = max(item[0] for item in heading_scores)
        best = [item for item in heading_scores if item[0] == max_overlap]
        if max_overlap >= 2:
            best_coverage = max(item[1] for item in best)
            best = [item for item in best if item[1] == best_coverage]
        best.sort(key=lambda item: (-item[0], -item[1], -item[2]))
        return [item[3] for item in best]

    body_scores: list[tuple[int, int, tuple[str, str]]] = []
    for position, (heading, body) in enumerate(sections):
        overlap = _overlap(wanted, _significant(body))
        if overlap:
            body_scores.append((overlap, -position, (heading, body)))
    if not body_scores:
        return []
    max_body = max(item[0] for item in body_scores)
    if len(wanted) > 1 and max_body < 2:
        return []
    top = [item for item in body_scores if item[0] == max_body]
    top.sort(key=lambda item: item[1], reverse=True)
    return [item[2] for item in top[:1]]


class KnowledgeStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def _seed(self, user_id: str) -> None:
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            for slug, title, content in _bundled_documents():
                connection.execute(
                    "INSERT INTO knowledge_entries"
                    " (user_id, slug, title, content, updated_at)"
                    " VALUES (?, ?, ?, ?, ?)"
                    " ON CONFLICT(user_id, slug) DO UPDATE SET"
                    " title = excluded.title, content = excluded.content,"
                    " updated_at = excluded.updated_at"
                    " WHERE knowledge_entries.content <> excluded.content",
                    (user_id, slug, title, content, timestamp),
                )
            connection.commit()

    def list_documents(
        self, user_id: str = LOCAL_USER_ID
    ) -> list[dict[str, Any]]:
        self._seed(user_id)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT slug, title, LENGTH(content) AS characters, updated_at"
                " FROM knowledge_entries WHERE user_id = ?"
                " ORDER BY CASE slug WHEN 'vision' THEN 0 ELSE 1 END, slug",
                (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_document(
        self, user_id: str, slug: str = VISION_SLUG
    ) -> dict[str, Any]:
        normalized = normalize_slug(slug)
        self._seed(user_id)
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT slug, title, content, updated_at FROM knowledge_entries"
                " WHERE user_id = ? AND slug = ?",
                (user_id, normalized),
            ).fetchone()
        if row is None:
            raise KeyError(f"No knowledge document named “{normalized}”.")
        return dict(row)


@lru_cache(maxsize=8)
def knowledge_store_for(path: str | Path) -> KnowledgeStore:
    """One store per database path, shared by API, chat and tests."""
    return KnowledgeStore(str(path))
