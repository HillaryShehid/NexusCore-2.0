"""Storage for complete static sites built from a prompt.

The rows live in the same SQLite/Turso database as the rest of NexusCore. A
site can be ready or failed; failed builds keep their prompt and error so the
page can show an error card instead of a broken preview. Publishing exposes a
stable slug while the row belongs to its account.
"""

from __future__ import annotations

import json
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
    data["publish_provider"] = str(
        data.get("publish_provider") or ("render" if data["published"] else "")
    )
    data["worker_name"] = str(data.get("worker_name") or "")
    data["worker_url"] = str(data.get("worker_url") or "")
    data["publish_status"] = str(
        data.get("publish_status") or ("live" if data["published"] else "")
    )
    data["publish_error"] = data.get("publish_error") or None
    data["last_published_at"] = data.get("last_published_at")
    data["custom_domain"] = str(data.get("custom_domain") or "")
    data["domain_status"] = str(data.get("domain_status") or "")
    data["domain_zone_id"] = str(data.get("domain_zone_id") or "")
    data["domain_zone_name"] = str(data.get("domain_zone_name") or "")
    data["domain_worker_domain_id"] = str(
        data.get("domain_worker_domain_id") or ""
    )
    data["domain_error"] = data.get("domain_error") or None
    data["domain_checked_at"] = data.get("domain_checked_at")
    data["domain_connected_at"] = data.get("domain_connected_at")
    try:
        records = json.loads(str(data.get("domain_dns_records_json") or "[]"))
    except ValueError:
        records = []
    data["domain_dns_records"] = records if isinstance(records, list) else []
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
                " publish_provider, worker_name, worker_url, publish_status,"
                " last_published_at, publish_error, custom_domain, domain_status,"
                " domain_zone_id, domain_zone_name, domain_worker_domain_id,"
                " domain_dns_records_json, domain_error, domain_checked_at,"
                " domain_connected_at, created_at, updated_at"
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
                " publish_status = 'unpublished', publish_error = NULL,"
                " domain_status = CASE WHEN custom_domain <> '' THEN 'unpublished' ELSE '' END,"
                " domain_worker_domain_id = '', domain_connected_at = NULL,"
                " domain_error = '', updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (_now(), site_id, user_id),
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def worker_name_owner(
        self, worker_name: str, *, exclude_site_id: str | None = None
    ) -> dict[str, Any] | None:
        cleaned = (worker_name or "").strip().lower()
        if not cleaned:
            return None
        with closing(connect(self.path)) as connection:
            if exclude_site_id:
                row = connection.execute(
                    "SELECT id, title, user_id FROM built_sites"
                    " WHERE lower(worker_name) = ? AND worker_name <> '' AND id <> ?"
                    " LIMIT 1",
                    (cleaned, exclude_site_id),
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT id, title, user_id FROM built_sites"
                    " WHERE lower(worker_name) = ? AND worker_name <> '' LIMIT 1",
                    (cleaned,),
                ).fetchone()
        return dict(row) if row is not None else None

    def domain_owner(
        self, domain: str, *, exclude_site_id: str | None = None
    ) -> dict[str, Any] | None:
        cleaned = (domain or "").strip().lower().rstrip(".")
        if not cleaned:
            return None
        with closing(connect(self.path)) as connection:
            if exclude_site_id:
                row = connection.execute(
                    "SELECT id, title, user_id, custom_domain, domain_status"
                    " FROM built_sites WHERE lower(custom_domain) = ?"
                    " AND custom_domain <> '' AND id <> ? LIMIT 1",
                    (cleaned, exclude_site_id),
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT id, title, user_id, custom_domain, domain_status"
                    " FROM built_sites WHERE lower(custom_domain) = ?"
                    " AND custom_domain <> '' LIMIT 1",
                    (cleaned,),
                ).fetchone()
        return dict(row) if row is not None else None

    def save_worker_name(
        self,
        site_id: str,
        user_id: str,
        worker_name: str,
        *,
        worker_url: str | None = None,
    ) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        owner = self.worker_name_owner(worker_name, exclude_site_id=site_id)
        if owner is not None:
            raise ValueError(
                f"That worker name is already used by “{owner['title']}”. Choose another name."
            )
        with closing(connect(self.path)) as connection:
            if worker_url is None:
                connection.execute(
                    "UPDATE built_sites SET worker_name = ?, updated_at = ?"
                    " WHERE id = ? AND user_id = ?",
                    (worker_name, _now(), site_id, user_id),
                )
            else:
                connection.execute(
                    "UPDATE built_sites SET worker_name = ?, worker_url = ?, updated_at = ?"
                    " WHERE id = ? AND user_id = ?",
                    (worker_name, worker_url, _now(), site_id, user_id),
                )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def record_publish(
        self,
        site_id: str,
        user_id: str,
        *,
        provider: str,
        worker_name: str,
        worker_url: str,
        status: str,
        error: str | None = None,
        last_published_at: str | None = None,
    ) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_sites SET publish_provider = ?, worker_name = ?,"
                " worker_url = ?, publish_status = ?, publish_error = ?,"
                " last_published_at = COALESCE(?, last_published_at), updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (
                    provider,
                    worker_name,
                    worker_url,
                    status,
                    error,
                    last_published_at,
                    _now(),
                    site_id,
                    user_id,
                ),
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def set_domain(
        self,
        site_id: str,
        user_id: str,
        *,
        custom_domain: str,
        status: str,
        zone_id: str = "",
        zone_name: str = "",
        worker_domain_id: str = "",
        records: list[dict[str, Any]] | None = None,
        error: str | None = None,
        checked_at: str | None = None,
        connected_at: str | None = None,
    ) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_sites SET custom_domain = ?, domain_status = ?,"
                " domain_zone_id = ?, domain_zone_name = ?, domain_worker_domain_id = ?,"
                " domain_dns_records_json = ?, domain_error = ?, domain_checked_at = ?,"
                " domain_connected_at = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (
                    custom_domain,
                    status,
                    zone_id,
                    zone_name,
                    worker_domain_id,
                    json.dumps(records or [], ensure_ascii=True),
                    error or "",
                    checked_at,
                    connected_at,
                    _now(),
                    site_id,
                    user_id,
                ),
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def clear_domain(self, site_id: str, user_id: str) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_sites SET custom_domain = '', domain_status = '',"
                " domain_zone_id = '', domain_zone_name = '', domain_worker_domain_id = '',"
                " domain_dns_records_json = '[]', domain_error = '',"
                " domain_checked_at = NULL, domain_connected_at = NULL, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (_now(), site_id, user_id),
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]
