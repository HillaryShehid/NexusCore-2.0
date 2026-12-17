"""Storage for complete static sites built from a prompt.

The rows live in the same SQLite/Turso database as the rest of NexusCore. A
site can be ready or failed; failed builds keep their prompt and error so the
page can show an error card instead of a broken preview. Publishing exposes a
stable slug while the row belongs to its account.
"""

from __future__ import annotations

import secrets
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize
from app.services.site_builder import (
    DEFAULT_VIBE,
    TITLE_LIMIT,
    clean_preset,
    clean_prompt,
    clean_vibe,
    extract_html,
    extract_title,
    fallback_title,
)

STATUSES = ("ready", "failed")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_title(value: str | None, fallback: str) -> str:
    cleaned = " ".join((value or "").split())
    return (cleaned or fallback)[:TITLE_LIMIT]


def _summary(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["published"] = bool(data.get("published"))
    data["reviewed"] = bool(data.get("reviewed"))
    data["review_changed"] = bool(data.get("review_changed"))
    data["vibe"] = clean_vibe(str(data.get("vibe") or DEFAULT_VIBE))
    preset = clean_preset(str(data.get("preset") or ""))
    data["preset"] = preset
    return data


def _site(row: Any) -> dict[str, Any]:
    data = _summary(row)
    data["html"] = str(data.get("html") or "")
    return data


def _new_slug() -> str:
    return "site-" + secrets.token_hex(4)


class BuiltSiteStore:
    """SQLite or Turso storage for generated and published websites."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def list(self, user_id: str = LOCAL_USER_ID) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, user_id, title, prompt, status, error, model, provider,"
                " vibe, preset, reviewed, review_changed, slug, published, published_at,"
                " created_at, updated_at"
                " FROM built_sites WHERE user_id = ?"
                " ORDER BY updated_at DESC, rowid DESC LIMIT 200",
                (user_id,),
            ).fetchall()
        return [_summary(row) for row in rows]

    def get(self, site_id: str, user_id: str = LOCAL_USER_ID) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM built_sites WHERE id = ? AND user_id = ?",
                (site_id, user_id),
            ).fetchone()
        return _site(row) if row is not None else None

    def get_public(self, slug: str) -> dict[str, Any] | None:
        cleaned = (slug or "").strip().lower()
        if not cleaned:
            return None
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM built_sites"
                " WHERE slug = ? AND published = 1 AND status = 'ready'",
                (cleaned,),
            ).fetchone()
        return _site(row) if row is not None else None

    def create(
        self,
        *,
        prompt: str,
        title: str | None = None,
        html: str = "",
        model: str = "",
        provider: str = "",
        vibe: str | None = None,
        preset: str | None = None,
        status: str = "ready",
        error: str | None = None,
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        cleaned_prompt = clean_prompt(prompt)
        cleaned_vibe = clean_vibe(vibe)
        cleaned_preset = clean_preset(preset) or ""
        if status not in STATUSES:
            raise ValueError("Choose ready or failed for the site status.")
        cleaned_html = (html or "").strip()
        if status == "ready" and not cleaned_html:
            raise ValueError("A ready site needs a complete HTML document.")
        if status == "failed" and not (error or "").strip():
            raise ValueError("A failed build needs an error message.")
        cleaned_title = _clean_title(title, fallback_title(cleaned_prompt))
        site_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO built_sites"
                " (id, user_id, title, prompt, html, model, provider, vibe, preset,"
                " status, error, slug, published, published_at, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, NULL, ?, ?)",
                (
                    site_id,
                    user_id,
                    cleaned_title,
                    cleaned_prompt,
                    cleaned_html if status == "ready" else "",
                    (model or "")[:120],
                    (provider or "")[:80],
                    cleaned_vibe,
                    cleaned_preset,
                    status,
                    (error or "").strip()[:500] if status == "failed" else None,
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        site = self.get(site_id, user_id)
        if site is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The built site could not be read after saving.")
        return site

    def save_html(
        self,
        site_id: str,
        user_id: str,
        html: str,
        *,
        title: str | None = None,
    ) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        if current["status"] != "ready":
            raise ValueError("This build failed. Build it again before editing.")
        cleaned_html = extract_html(html)
        if cleaned_html is None:
            raise ValueError("The site must be a complete HTML document.")
        cleaned_title = _clean_title(
            title, extract_title(cleaned_html, current["title"])
        )
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_sites SET html = ?, title = ?, status = 'ready',"
                " error = NULL, updated_at = ? WHERE id = ? AND user_id = ?",
                (cleaned_html, cleaned_title, _now(), site_id, user_id),
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def save_revision(
        self,
        site_id: str,
        user_id: str,
        *,
        html: str,
        provider: str = "",
        model: str = "",
    ) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        cleaned_html = extract_html(html)
        if cleaned_html is None:
            raise ValueError("The model did not return a complete HTML page.")
        title = extract_title(cleaned_html, current["title"])
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_sites SET html = ?, title = ?, provider = ?, model = ?,"
                " status = 'ready', error = NULL, reviewed = 0, review_changed = 0,"
                " updated_at = ? WHERE id = ? AND user_id = ?",
                (
                    cleaned_html,
                    title,
                    (provider or current["provider"])[:80],
                    (model or current["model"])[:120],
                    _now(),
                    site_id,
                    user_id,
                ),
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def mark_reviewed(
        self, site_id: str, user_id: str, *, changed: bool
    ) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_sites SET reviewed = 1, review_changed = ?"
                " WHERE id = ? AND user_id = ?",
                (1 if changed else 0, site_id, user_id),
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def duplicate(self, site_id: str, user_id: str = LOCAL_USER_ID) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        title = _clean_title(f"{current['title']} copy", "Untitled site copy")
        return self.create(
            prompt=current["prompt"],
            title=title,
            html=current["html"],
            model=current["model"],
            provider=current["provider"],
            vibe=current.get("vibe"),
            preset=current.get("preset"),
            status=current["status"],
            error=current["error"] if current["status"] == "failed" else None,
            user_id=user_id,
        )

    def delete(self, site_id: str, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM built_sites WHERE id = ? AND user_id = ?",
                (site_id, user_id),
            )
            connection.commit()
        return cursor.rowcount > 0

    def publish(self, site_id: str, user_id: str = LOCAL_USER_ID) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        if current["status"] != "ready" or not current["html"].strip():
            raise ValueError("Only a finished site can be published.")

        slug = current["slug"] or ""
        with closing(connect(self.path)) as connection:
            if not slug:
                for _ in range(10):
                    candidate = _new_slug()
                    taken = connection.execute(
                        "SELECT 1 FROM built_sites WHERE slug = ?", (candidate,)
                    ).fetchone()
                    if taken is None:
                        slug = candidate
                        break
                if not slug:
                    raise RuntimeError("Could not reserve a public address.")
            timestamp = _now()
            connection.execute(
                "UPDATE built_sites SET slug = ?, published = 1,"
                " published_at = COALESCE(published_at, ?), updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (slug, timestamp, timestamp, site_id, user_id),
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def unpublish(self, site_id: str, user_id: str = LOCAL_USER_ID) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_sites SET published = 0, published_at = NULL,"
                " updated_at = ? WHERE id = ? AND user_id = ?",
                (_now(), site_id, user_id),
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]
