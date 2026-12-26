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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize
from app.services.launch_checklist import evaluate_build, html_hash
from app.services.undo_store import (
    built_site_snapshot,
    record_undo as write_undo,
)
from app.services.site_merge import merge_site_html, replace_block_text
from app.services.site_builder import (
    DEFAULT_VIBE,
    TITLE_LIMIT,
    clean_kind,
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
    try:
        checklist = json.loads(str(data.get("checklist_json") or "") or "null")
    except ValueError:
        checklist = None
    data["checklist"] = checklist if isinstance(checklist, dict) else None
    data["checklist_json"] = ""
    data["checklist_html_hash"] = ""
    data["launch_ready"] = bool(data.get("launch_ready"))
    data["launch_ready_at"] = data.get("launch_ready_at")
    data["checklist_checked_at"] = data.get("checklist_checked_at")
    data["checklist_required_failed"] = (
        len(checklist.get("required_failed", [])) if isinstance(checklist, dict) else 0
    )
    data["checklist_recommended_failed"] = (
        len(checklist.get("recommended_failed", [])) if isinstance(checklist, dict) else 0
    )
    data["published"] = bool(data.get("published"))
    data["owner_approved"] = bool(data.get("owner_approved"))
    data["owner_approved_at"] = data.get("owner_approved_at")
    data["owner_approved_by"] = str(data.get("owner_approved_by") or "")
    data["reviewed"] = bool(data.get("reviewed"))
    data["review_changed"] = bool(data.get("review_changed"))
    data["kind"] = clean_kind(str(data.get("kind") or "site"))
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
    data["watch_count"] = int(data.get("watch_count") or 0)
    data["sale_watch_last_checked_at"] = data.get("sale_watch_last_checked_at")
    data["sale_watch_error"] = data.get("sale_watch_error") or None
    data["sale_watch_last_note"] = str(data.get("sale_watch_last_note") or "")
    data["sale_watch_last_changed_at"] = data.get("sale_watch_last_changed_at")
    data["draft"] = bool(data.get("draft"))
    data["source_quote_id"] = data.get("source_quote_id") or None
    data["source_lead_id"] = data.get("source_lead_id") or None
    data["source_thread_id"] = data.get("source_thread_id") or None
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


def _watch(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["on_sale"] = bool(data.get("on_sale"))
    data["price_cents"] = (
        int(data["price_cents"]) if data.get("price_cents") is not None else None
    )
    data["applied_on_sale"] = bool(data.get("applied_on_sale"))
    data["applied_price_cents"] = (
        int(data["applied_price_cents"])
        if data.get("applied_price_cents") is not None
        else None
    )
    data["last_error"] = data.get("last_error") or None
    return data


def _watch_change(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["old_on_sale"] = bool(data.get("old_on_sale"))
    data["new_on_sale"] = bool(data.get("new_on_sale"))
    for key in ("old_price_cents", "new_price_cents"):
        data[key] = int(data[key]) if data.get(key) is not None else None
    data["error"] = data.get("error") or None
    return data


def _new_slug() -> str:
    return "site-" + secrets.token_hex(4)


def _store_checklist(
    connection: Any,
    site_id: str,
    user_id: str,
    html: str,
    kind: str,
    timestamp: str,
    *,
    reset_launch_ready: bool,
) -> dict[str, Any]:
    """Evaluate one build and save the latest result plus a history row."""
    result = evaluate_build(html, kind=kind)
    result["checked_at"] = timestamp
    encoded = json.dumps(result, ensure_ascii=False)
    ready = 1 if result.get("launch_ready") else 0
    connection.execute(
        "UPDATE built_sites SET checklist_json = ?, checklist_html_hash = ?,"
        " checklist_checked_at = ?, launch_ready = ?,"
        " launch_ready_at = CASE WHEN ? = 1 THEN NULL ELSE launch_ready_at END"
        " WHERE id = ? AND user_id = ?",
        (
            encoded,
            html_hash(html),
            timestamp,
            ready,
            1 if reset_launch_ready else 0,
            site_id,
            user_id,
        ),
    )
    connection.execute(
        "INSERT INTO built_site_checklists"
        " (id, site_id, user_id, result_json, html_hash, launch_ready,"
        " required_failed, recommended_failed, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            uuid4().hex,
            site_id,
            user_id,
            encoded,
            html_hash(html),
            ready,
            len(result.get("required_failed", [])),
            len(result.get("recommended_failed", [])),
            timestamp,
        ),
    )
    return result


class BuiltSiteStore:
    """SQLite or Turso storage for generated and published websites."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    def list(self, user_id: str = LOCAL_USER_ID) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, user_id, title, prompt, status, error, model, provider,"
                " kind, vibe, preset, reviewed, review_changed, slug, published, published_at,"
                " publish_provider, worker_name, worker_url, publish_status,"
                " last_published_at, publish_error, custom_domain, domain_status,"
                " domain_zone_id, domain_zone_name, domain_worker_domain_id,"
                " domain_dns_records_json, domain_error, domain_checked_at,"
                " domain_connected_at, sale_watch_last_checked_at, sale_watch_error,"
                " sale_watch_last_note, sale_watch_last_changed_at, draft, source_quote_id,"
                " source_lead_id, source_thread_id, checklist_json, checklist_checked_at,"
                " launch_ready, launch_ready_at, owner_approved, owner_approved_at,"
                " (SELECT COUNT(*) FROM built_site_watches w"
                "  WHERE w.site_id = built_sites.id) AS watch_count,"
                " created_at, updated_at"
                " FROM built_sites WHERE user_id = ?"
                " ORDER BY updated_at DESC, rowid DESC LIMIT 200",
                (user_id,),
            ).fetchall()
        return [_summary(row) for row in rows]

    def get(self, site_id: str, user_id: str = LOCAL_USER_ID) -> dict[str, Any] | None:
        # Settle an expired lock first so an applied pending edit is visible.
        work = self._work_state(site_id, user_id)
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM built_sites WHERE id = ? AND user_id = ?",
                (site_id, user_id),
            ).fetchone()
        if row is None:
            return None
        site = _site(row)
        site.update(work)
        site["watches"] = self.list_watches(site_id, user_id)
        site["watch_count"] = len(site["watches"])
        site["watch_changes"] = self.list_watch_changes(site_id, user_id)
        return site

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
        kind: str | None = "site",
        vibe: str | None = None,
        preset: str | None = None,
        status: str = "ready",
        error: str | None = None,
        draft: bool = False,
        source_quote_id: str | None = None,
        source_lead_id: str | None = None,
        source_thread_id: str | None = None,
        user_id: str = LOCAL_USER_ID,
        record_undo: bool = False,
    ) -> dict[str, Any]:
        cleaned_prompt = clean_prompt(prompt)
        cleaned_kind = clean_kind(kind)
        cleaned_vibe = clean_vibe(vibe)
        cleaned_preset = clean_preset(preset) or ""
        if status not in STATUSES:
            raise ValueError("Choose ready or failed for the site status.")
        cleaned_html = (html or "").strip()
        if status == "ready" and not cleaned_html:
            raise ValueError("A ready site needs a complete HTML document.")
        if status == "failed" and not (error or "").strip():
            raise ValueError("A failed build needs an error message.")
        cleaned_title = _clean_title(
            title, fallback_title(cleaned_prompt, kind=cleaned_kind)
        )
        if draft and status != "failed":
            raise ValueError("A draft site starts as a failed row until it is built.")
        cleaned_quote_id = (source_quote_id or "").strip()[:64] or None
        cleaned_lead_id = (source_lead_id or "").strip()[:64] or None
        cleaned_thread_id = (source_thread_id or "").strip()[:500] or None
        site_id = uuid4().hex
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO built_sites"
                " (id, user_id, title, prompt, html, model, provider, kind, vibe, preset,"
                " status, error, slug, published, published_at, draft, source_quote_id,"
                " source_lead_id, source_thread_id, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, NULL, ?, ?, ?, ?, ?, ?)",
                (
                    site_id,
                    user_id,
                    cleaned_title,
                    cleaned_prompt,
                    cleaned_html if status == "ready" else "",
                    (model or "")[:120],
                    (provider or "")[:80],
                    cleaned_kind,
                    cleaned_vibe,
                    cleaned_preset,
                    status,
                    (error or "").strip()[:2000] if status == "failed" else None,
                    1 if draft else 0,
                    cleaned_quote_id,
                    cleaned_lead_id,
                    cleaned_thread_id,
                    timestamp,
                    timestamp,
                ),
            )
            if status == "ready":
                _store_checklist(
                    connection,
                    site_id,
                    user_id,
                    cleaned_html,
                    cleaned_kind,
                    timestamp,
                    reset_launch_ready=True,
                )
            after_snapshot = built_site_snapshot(connection, user_id, site_id)
            connection.commit()
        if record_undo and after_snapshot is not None:
            write_undo(
                user_id,
                self.path,
                entity_type="built_site",
                entity_id=site_id,
                action="Added a site build",
                old_state=None,
                new_state=after_snapshot,
                where="Websites",
            )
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
        timestamp = _now()
        pending = self._save_pending_if_locked(
            site_id, user_id, cleaned_html, cleaned_title, timestamp
        )
        if pending:
            return self.get(site_id, user_id)  # type: ignore[return-value]
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_sites SET html = ?, title = ?, status = 'ready',"
                " error = NULL, owner_approved = 0, owner_approved_at = NULL,"
                " owner_approved_by = '', updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (cleaned_html, cleaned_title, timestamp, site_id, user_id),
            )
            _store_checklist(
                connection,
                site_id,
                user_id,
                cleaned_html,
                clean_kind(current.get("kind")),
                timestamp,
                reset_launch_ready=True,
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
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            before_snapshot = built_site_snapshot(connection, user_id, site_id)
            connection.execute(
                "UPDATE built_sites SET html = ?, title = ?, provider = ?, model = ?,"
                " status = 'ready', error = NULL, reviewed = 0, review_changed = 0,"
                " owner_approved = 0, owner_approved_at = NULL, owner_approved_by = '',"
                " updated_at = ? WHERE id = ? AND user_id = ?",
                (
                    cleaned_html,
                    title,
                    (provider or current["provider"])[:80],
                    (model or current["model"])[:120],
                    timestamp,
                    site_id,
                    user_id,
                ),
            )
            _store_checklist(
                connection,
                site_id,
                user_id,
                cleaned_html,
                clean_kind(current.get("kind")),
                timestamp,
                reset_launch_ready=True,
            )
            after_snapshot = built_site_snapshot(connection, user_id, site_id)
            connection.commit()
        if (
            before_snapshot is not None
            and after_snapshot is not None
            and before_snapshot != after_snapshot
        ):
            write_undo(
                user_id,
                self.path,
                entity_type="built_site",
                entity_id=site_id,
                action="Replaced the site build",
                old_state=before_snapshot,
                new_state=after_snapshot,
                where="Websites",
            )
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def refresh_checklist(self, site_id: str, user_id: str) -> dict[str, Any]:
        """Re-run the launch checklist for the current HTML and save the result."""
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        if current["status"] != "ready":
            return current
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            _store_checklist(
                connection,
                site_id,
                user_id,
                str(current.get("html") or ""),
                clean_kind(current.get("kind")),
                timestamp,
                reset_launch_ready=False,
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def checklist_history(
        self, site_id: str, user_id: str, *, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Saved checklist runs for one build, newest first."""
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, site_id, result_json, html_hash, launch_ready,"
                " required_failed, recommended_failed, created_at"
                " FROM built_site_checklists"
                " WHERE site_id = ? AND user_id = ?"
                " ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (site_id, user_id, max(1, min(limit, 100))),
            ).fetchall()
        history: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            try:
                item["result"] = json.loads(item.pop("result_json"))
            except ValueError:
                item["result"] = None
            item["launch_ready"] = bool(item.get("launch_ready"))
            history.append(item)
        return history

    def mark_launch_ready(self, site_id: str, user_id: str) -> dict[str, Any]:
        """Mark a build launch-ready after its required checklist points pass."""
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        checklist = current.get("checklist") or {}
        if not checklist.get("launch_ready"):
            raise ValueError("Required launch checklist points have not passed.")
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_sites SET launch_ready = 1, launch_ready_at = ?,"
                " updated_at = ? WHERE id = ? AND user_id = ?",
                (timestamp, timestamp, site_id, user_id),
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
            kind=current.get("kind"),
            vibe=current.get("vibe"),
            preset=current.get("preset"),
            status=current["status"],
            error=current["error"] if current["status"] == "failed" else None,
            draft=bool(current.get("draft")),
            source_quote_id=current.get("source_quote_id"),
            source_lead_id=current.get("source_lead_id"),
            source_thread_id=current.get("source_thread_id"),
            user_id=user_id,
        )

    def delete(self, site_id: str, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "DELETE FROM built_site_watch_changes WHERE site_id = ? AND user_id = ?",
                (site_id, user_id),
            )
            connection.execute(
                "DELETE FROM built_site_watches WHERE site_id = ? AND user_id = ?",
                (site_id, user_id),
            )
            connection.execute(
                "DELETE FROM built_site_checklists WHERE site_id = ? AND user_id = ?",
                (site_id, user_id),
            )
            connection.execute(
                "DELETE FROM built_site_work WHERE site_id = ? AND user_id = ?",
                (site_id, user_id),
            )
            cursor = connection.execute(
                "DELETE FROM built_sites WHERE id = ? AND user_id = ?",
                (site_id, user_id),
            )
            connection.commit()
        return cursor.rowcount > 0

        # --- Site work lock, pending hand edits and merge -------------------

    def _work_row_raw(self, site_id: str, user_id: str) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT * FROM built_site_work WHERE site_id = ? AND user_id = ?",
                (site_id, user_id),
            ).fetchone()
        return dict(row) if row is not None else None

    @staticmethod
    def _is_expired(row: dict[str, Any]) -> bool:
        try:
            expires = datetime.fromisoformat(str(row.get("expires_at") or ""))
        except ValueError:
            return True
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return expires <= datetime.now(timezone.utc)

    def _apply_pending_html(self, site_id: str, user_id: str, html: str) -> None:
        """Write a pending hand edit as the site's current version."""
        cleaned = extract_html(html)
        if cleaned is None:
            return
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT title FROM built_sites WHERE id = ? AND user_id = ?",
                (site_id, user_id),
            ).fetchone()
            if row is None:
                return
            title = extract_title(cleaned, row["title"])
            timestamp = _now()
            connection.execute(
                "UPDATE built_sites SET html = ?, title = ?, owner_approved = 0,"
                " owner_approved_at = NULL, owner_approved_by = '', updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (cleaned, title, timestamp, site_id, user_id),
            )
            checklist_row = connection.execute(
                "SELECT kind FROM built_sites WHERE id = ? AND user_id = ?",
                (site_id, user_id),
            ).fetchone()
            _store_checklist(
                connection,
                site_id,
                user_id,
                cleaned,
                clean_kind(checklist_row["kind"] if checklist_row else "site"),
                timestamp,
                reset_launch_ready=True,
            )
            connection.commit()

    def _settle_row(self, row: dict[str, Any] | None) -> dict[str, Any] | None:
        """Expire a dead lock on its own. A pending hand edit is kept."""
        if row is None or row.get("status") != "locked" or not self._is_expired(row):
            return row
        timestamp = _now()
        site_id = str(row["site_id"])
        user_id = str(row["user_id"])
        pending = row.get("pending_html")
        if pending:
            self._apply_pending_html(site_id, user_id, str(pending))
            with closing(connect(self.path)) as connection:
                connection.execute(
                    "UPDATE built_site_work SET status = 'expired', updated_at = ?"
                    " WHERE site_id = ? AND user_id = ?",
                    (timestamp, site_id, user_id),
                )
                connection.commit()
        else:
            with closing(connect(self.path)) as connection:
                connection.execute(
                    "DELETE FROM built_site_work WHERE site_id = ? AND user_id = ?",
                    (site_id, user_id),
                )
                connection.commit()
            return None
        return self._work_row_raw(site_id, user_id)

    @staticmethod
    def _public_work(row: dict[str, Any] | None) -> dict[str, Any]:
        result: dict[str, Any] = {"lock": None, "pending_edit": None, "merge": None}
        if row is None:
            return result
        if row.get("status") == "locked":
            result["lock"] = {
                "active": True,
                "kind": row.get("kind") or "revise",
                "actor": row.get("actor") or "You",
                "started_at": row.get("started_at"),
                "expires_at": row.get("expires_at"),
            }
            if row.get("pending_html"):
                result["pending_edit"] = {
                    "html": row.get("pending_html"),
                    "saved_at": row.get("pending_at") or row.get("updated_at"),
                    "actor": row.get("actor") or "You",
                }
        merge_json = row.get("merge_json") or ""
        if merge_json:
            try:
                merge = json.loads(merge_json)
            except ValueError:
                merge = None
            if isinstance(merge, dict):
                result["merge"] = merge
        return result

    def _work_state(self, site_id: str, user_id: str) -> dict[str, Any]:
        row = self._settle_row(self._work_row_raw(site_id, user_id))
        return self._public_work(row)

    def _save_pending_if_locked(
        self,
        site_id: str,
        user_id: str,
        html: str,
        _title: str,
        timestamp: str,
    ) -> bool:
        row = self._work_row_raw(site_id, user_id)
        if row is None:
            return False
        if row.get("status") == "locked" and not self._is_expired(row):
            with closing(connect(self.path)) as connection:
                connection.execute(
                    "UPDATE built_site_work SET pending_html = ?, pending_at = ?,"
                    " updated_at = ? WHERE site_id = ? AND user_id = ?",
                    (html, timestamp, timestamp, site_id, user_id),
                )
                connection.commit()
            return True
        if row.get("status") == "locked":
            self._settle_row(row)
        return False

    def acquire_lock(
        self,
        site_id: str,
        user_id: str,
        *,
        kind: str = "revise",
        actor: str = "",
        ttl_seconds: int = 600,
    ) -> dict[str, Any]:
        """Put a lock on a site before a revise or rebuild job starts."""
        self._work_state(site_id, user_id)
        row = self._work_row_raw(site_id, user_id)
        if row is not None and row.get("status") == "locked":
            raise ValueError(
                "A change is already running for this site. Wait until its lock ends."
            )
        with closing(connect(self.path)) as connection:
            site_row = connection.execute(
                "SELECT html FROM built_sites WHERE id = ? AND user_id = ?",
                (site_id, user_id),
            ).fetchone()
        if site_row is None:
            raise LookupError("That site is not in your account.")
        job_id = uuid4().hex
        started = datetime.now(timezone.utc)
        expires = started + timedelta(seconds=max(30, ttl_seconds))
        timestamp = started.isoformat(timespec="seconds")
        # Keep an unresolved merge summary visible while a follow-up review
        # pass runs, so conflicts from the revise step are not lost.
        kept_merge = (row or {}).get("merge_json") or ""
        with closing(connect(self.path)) as connection:
            connection.execute(
                "DELETE FROM built_site_work WHERE site_id = ? AND user_id = ?",
                (site_id, user_id),
            )
            connection.execute(
                "INSERT INTO built_site_work (site_id, user_id, kind, actor, job_id,"
                " status, started_at, expires_at, base_html, merge_json, updated_at)"
                " VALUES (?, ?, ?, ?, ?, 'locked', ?, ?, ?, ?, ?)",
                (
                    site_id,
                    user_id,
                    kind,
                    actor or "You",
                    job_id,
                    timestamp,
                    expires.isoformat(timespec="seconds"),
                    str(site_row["html"] or ""),
                    kept_merge,
                    timestamp,
                ),
            )
            connection.commit()
        return {
            "job_id": job_id,
            "lock": {
                "active": True,
                "kind": kind,
                "actor": actor or "You",
                "started_at": timestamp,
                "expires_at": expires.isoformat(timespec="seconds"),
            },
        }

    def release_lock(self, site_id: str, user_id: str, job_id: str) -> None:
        """A failed job releases its lock. Any pending hand edit is kept."""
        row = self._work_row_raw(site_id, user_id)
        if row is None or row.get("job_id") != job_id:
            return
        pending = row.get("pending_html")
        if pending and row.get("status") in {"locked", "expired"}:
            self._apply_pending_html(site_id, user_id, str(pending))
        if row.get("status") in {"locked", "expired"}:
            with closing(connect(self.path)) as connection:
                connection.execute(
                    "DELETE FROM built_site_work WHERE site_id = ? AND user_id = ?",
                    (site_id, user_id),
                )
                connection.commit()

    def save_generated(
        self,
        site_id: str,
        user_id: str,
        job_id: str,
        *,
        html: str,
        provider: str = "",
        model: str = "",
    ) -> dict[str, Any]:
        """Finish a locked job: three-way merge when a hand edit is pending."""
        cleaned = extract_html(html)
        if cleaned is None:
            raise ValueError("The model did not return a complete HTML page.")
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        row = self._work_row_raw(site_id, user_id)
        if row is None or row.get("job_id") != job_id:
            return self.save_revision(
                site_id, user_id, html=cleaned, provider=provider, model=model
            )
        pending = row.get("pending_html")
        if not pending:
            kept_merge = row.get("merge_json") or ""
            with closing(connect(self.path)) as connection:
                if kept_merge:
                    connection.execute(
                        "UPDATE built_site_work SET status = 'merge', updated_at = ?"
                        " WHERE site_id = ? AND user_id = ? AND job_id = ?",
                        (_now(), site_id, user_id, job_id),
                    )
                else:
                    connection.execute(
                        "DELETE FROM built_site_work WHERE site_id = ? AND user_id = ?"
                        " AND job_id = ?",
                        (site_id, user_id, job_id),
                    )
                connection.commit()
            return self.save_revision(
                site_id, user_id, html=cleaned, provider=provider, model=model
            )

        result = merge_site_html(
            str(row.get("base_html") or ""), str(pending), cleaned
        )
        merged_items = result["merged"]
        conflicts = result["conflicts"]
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_site_work SET status = 'merging', updated_at = ?"
                " WHERE site_id = ? AND user_id = ? AND job_id = ?",
                (timestamp, site_id, user_id, job_id),
            )
            connection.commit()
        updated = self.save_revision(
            site_id,
            user_id,
            html=result["html"],
            provider=provider,
            model=model,
        )
        merge = {
            "kind": row.get("kind") or "revise",
            "actor": row.get("actor") or "You",
            "created_at": timestamp,
            "merged": merged_items,
            "conflicts": conflicts,
            "note": (
                f"Merged {len(merged_items)} block(s); {len(conflicts)} conflict(s) need your pick."
                if conflicts
                else f"Merged {len(merged_items)} block(s); hand edits were kept."
                if merged_items
                else "No hand edits were pending; the generated version was applied."
            ),
        }
        if not merged_items and not conflicts:
            with closing(connect(self.path)) as connection:
                connection.execute(
                    "DELETE FROM built_site_work WHERE site_id = ? AND user_id = ?"
                    " AND job_id = ?",
                    (site_id, user_id, job_id),
                )
                connection.commit()
        else:
            with closing(connect(self.path)) as connection:
                connection.execute(
                    "UPDATE built_site_work SET status = 'merge', merge_json = ?,"
                    " updated_at = ? WHERE site_id = ? AND user_id = ? AND job_id = ?",
                    (
                        json.dumps(merge),
                        timestamp,
                        site_id,
                        user_id,
                        job_id,
                    ),
                )
                connection.commit()
        return self.get(site_id, user_id) or updated

    def choose_conflict(
        self, site_id: str, user_id: str, block_id: str, choice: str
    ) -> dict[str, Any]:
        """Pick the hand or generated version for one conflicting block."""
        if choice not in {"hand", "generated"}:
            raise ValueError("Choose the hand edit or the generated version.")
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        row = self._work_row_raw(site_id, user_id)
        if row is None or not row.get("merge_json"):
            raise ValueError("There is no merge to resolve for this site.")
        merge = json.loads(row["merge_json"])
        target: dict[str, Any] | None = None
        for conflict in merge.get("conflicts") or []:
            if conflict.get("block_id") == block_id:
                target = conflict
                break
        if target is None:
            raise ValueError("That conflict is not in this merge.")
        target["chosen"] = choice
        text = target.get("hand" if choice == "hand" else "generated") or ""
        html = replace_block_text(str(current.get("html") or ""), block_id, str(text))
        for item in merge.get("merged") or []:
            if item.get("block_id") == block_id:
                item["text"] = str(text)
                item["reason"] = (
                    "conflict; hand edit chosen"
                    if choice == "hand"
                    else "conflict; generated version chosen"
                )
        merge["note"] = (
            f"Merged {len(merge.get('merged') or [])} block(s); "
            f"{len(merge.get('conflicts') or [])} conflict(s); your pick was saved."
        )
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_site_work SET merge_json = ?, updated_at = ?"
                " WHERE site_id = ? AND user_id = ?",
                (json.dumps(merge), timestamp, site_id, user_id),
            )
            connection.commit()
        if html != current.get("html"):
            self._apply_pending_html(site_id, user_id, html)
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def dismiss_merge(self, site_id: str, user_id: str) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_site_work SET merge_json = ''"
                " WHERE site_id = ? AND user_id = ?",
                (site_id, user_id),
            )
            connection.execute(
                "DELETE FROM built_site_work WHERE site_id = ? AND user_id = ?"
                " AND status = 'merge'",
                (site_id, user_id),
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def list_watches(
        self,
        site_id: str, user_id: str = LOCAL_USER_ID
    ) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM built_site_watches"
                " WHERE site_id = ? AND user_id = ?"
                " ORDER BY created_at ASC, rowid ASC",
                (site_id, user_id),
            ).fetchall()
        return [_watch(row) for row in rows]

    def list_watch_changes(
        self, site_id: str, user_id: str = LOCAL_USER_ID, *, limit: int = 20
    ) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT * FROM built_site_watch_changes"
                " WHERE site_id = ? AND user_id = ?"
                " ORDER BY id DESC LIMIT ?",
                (site_id, user_id, max(1, min(int(limit), 100))),
            ).fetchall()
        return [_watch_change(row) for row in rows]

    def list_watch_sites(self) -> list[dict[str, str]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT DISTINCT site_id, user_id FROM built_site_watches"
                " ORDER BY site_id ASC"
            ).fetchall()
        return [
            {"site_id": str(row["site_id"]), "user_id": str(row["user_id"])}
            for row in rows
        ]

    def add_watch(
        self,
        site_id: str,
        user_id: str,
        *,
        name: str,
        url: str,
        max_watches: int = 20,
    ) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        if current["status"] != "ready":
            raise ValueError("Only a finished site can watch products.")
        if current.get("kind") == "app":
            raise ValueError("Sale watch is for websites, not apps.")
        if len(current.get("watches") or []) >= max_watches:
            raise ValueError(
                f"A site can watch up to {max_watches} products. Remove one first."
            )
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO built_site_watches"
                " (id, site_id, user_id, name, url, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (uuid4().hex, site_id, user_id, name, url, timestamp, timestamp),
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def update_watch(
        self,
        watch_id: str,
        site_id: str,
        user_id: str,
        *,
        name: str,
        url: str,
    ) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        watch = next(
            (item for item in current.get("watches") or [] if item["id"] == watch_id),
            None,
        )
        if watch is None:
            raise LookupError("That watched product is not on this site.")
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            if url != watch["url"]:
                # A new URL is a new product baseline; do not compare its price
                # with the old page's price.
                connection.execute(
                    "UPDATE built_site_watches SET name = ?, url = ?,"
                    " price_cents = NULL, currency = '', price_text = '',"
                    " on_sale = 0, applied_price_cents = NULL,"
                    " applied_currency = '', applied_price_text = '',"
                    " applied_on_sale = 0, source = '', last_checked_at = NULL,"
                    " last_error = '', updated_at = ?"
                    " WHERE id = ? AND site_id = ? AND user_id = ?",
                    (name, url, timestamp, watch_id, site_id, user_id),
                )
            else:
                connection.execute(
                    "UPDATE built_site_watches SET name = ?, updated_at = ?"
                    " WHERE id = ? AND site_id = ? AND user_id = ?",
                    (name, timestamp, watch_id, site_id, user_id),
                )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

    def delete_watch(
        self, watch_id: str, site_id: str, user_id: str
    ) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM built_site_watches"
                " WHERE id = ? AND site_id = ? AND user_id = ?",
                (watch_id, site_id, user_id),
            )
            connection.commit()
        return cursor.rowcount > 0

    def record_watch_check(
        self,
        watch_id: str,
        site_id: str,
        user_id: str,
        *,
        checked_at: str,
        error: str = "",
        update_price: bool = False,
        update_applied: bool | None = None,
        price_cents: int | None = None,
        currency: str = "",
        price_text: str = "",
        on_sale: bool = False,
        source: str = "",
    ) -> None:
        if update_applied is None:
            update_applied = update_price
        with closing(connect(self.path)) as connection:
            if update_price and update_applied:
                connection.execute(
                    "UPDATE built_site_watches SET price_cents = ?, currency = ?,"
                    " price_text = ?, on_sale = ?, applied_price_cents = ?,"
                    " applied_currency = ?, applied_price_text = ?,"
                    " applied_on_sale = ?, source = ?, last_checked_at = ?,"
                    " last_error = ?, updated_at = ?"
                    " WHERE id = ? AND site_id = ? AND user_id = ?",
                    (
                        price_cents,
                        currency,
                        price_text,
                        1 if on_sale else 0,
                        price_cents,
                        currency,
                        price_text,
                        1 if on_sale else 0,
                        source,
                        checked_at,
                        error or "",
                        checked_at,
                        watch_id,
                        site_id,
                        user_id,
                    ),
                )
            elif update_price:
                connection.execute(
                    "UPDATE built_site_watches SET price_cents = ?, currency = ?,"
                    " price_text = ?, on_sale = ?, source = ?, last_checked_at = ?,"
                    " last_error = ?, updated_at = ?"
                    " WHERE id = ? AND site_id = ? AND user_id = ?",
                    (
                        price_cents,
                        currency,
                        price_text,
                        1 if on_sale else 0,
                        source,
                        checked_at,
                        error or "",
                        checked_at,
                        watch_id,
                        site_id,
                        user_id,
                    ),
                )
            else:
                connection.execute(
                    "UPDATE built_site_watches SET last_checked_at = ?,"
                    " last_error = ?, updated_at = ?"
                    " WHERE id = ? AND site_id = ? AND user_id = ?",
                    (checked_at, error or "", checked_at, watch_id, site_id, user_id),
                )
            connection.commit()

    def record_watch_applied(
        self,
        watch_id: str,
        site_id: str,
        user_id: str,
        *,
        price_cents: int | None,
        currency: str = "",
        price_text: str = "",
        on_sale: bool = False,
        updated_at: str,
    ) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_site_watches SET applied_price_cents = ?,"
                " applied_currency = ?, applied_price_text = ?,"
                " applied_on_sale = ?, updated_at = ?"
                " WHERE id = ? AND site_id = ? AND user_id = ?",
                (
                    price_cents,
                    currency,
                    price_text,
                    1 if on_sale else 0,
                    updated_at,
                    watch_id,
                    site_id,
                    user_id,
                ),
            )
            connection.commit()

    def record_watch_change(
        self,
        site_id: str,
        user_id: str,
        *,
        watch: dict[str, Any],
        change: dict[str, Any],
        status: str,
        error: str = "",
        created_at: str,
    ) -> dict[str, Any]:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "INSERT INTO built_site_watch_changes"
                " (site_id, watch_id, user_id, product_name, url, change_type,"
                " old_price_cents, new_price_cents, old_price_text, new_price_text,"
                " old_on_sale, new_on_sale, note, status, error, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    site_id,
                    str(watch["id"]),
                    user_id,
                    str(watch.get("name") or "Product"),
                    str(watch.get("url") or ""),
                    str(change.get("change_type") or "price_changed"),
                    change.get("old_price_cents"),
                    change.get("new_price_cents"),
                    str(change.get("old_price_text") or ""),
                    str(change.get("new_price_text") or ""),
                    1 if change.get("old_on_sale") else 0,
                    1 if change.get("new_on_sale") else 0,
                    str(change.get("note") or ""),
                    status,
                    error or "",
                    created_at,
                ),
            )
            change_id = int(cursor.lastrowid or 0)
            connection.execute(
                "UPDATE built_sites SET sale_watch_last_note = ?,"
                " sale_watch_last_changed_at = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (
                    str(change.get("note") or ""),
                    created_at,
                    created_at,
                    site_id,
                    user_id,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT * FROM built_site_watch_changes WHERE id = ?",
                (change_id,),
            ).fetchone()
        return _watch_change(row) if row is not None else {}

    def set_site_watch_status(
        self,
        site_id: str,
        user_id: str,
        *,
        checked_at: str,
        error: str = "",
    ) -> None:
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_sites SET sale_watch_last_checked_at = ?,"
                " sale_watch_error = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (checked_at, error or "", checked_at, site_id, user_id),
            )
            connection.commit()

    def set_approval(
        self,
        site_id: str,
        user_id: str = LOCAL_USER_ID,
        *,
        approved: bool,
        approved_by: str = "",
    ) -> dict[str, Any]:
        current = self.get(site_id, user_id)
        if current is None:
            raise LookupError("That site is not in your account.")
        timestamp = _now()
        with closing(connect(self.path)) as connection:
            connection.execute(
                "UPDATE built_sites SET owner_approved = ?,"
                " owner_approved_at = CASE WHEN ? = 1 THEN ? ELSE NULL END,"
                " owner_approved_by = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (
                    1 if approved else 0,
                    1 if approved else 0,
                    timestamp,
                    str(approved_by or "")[:120] if approved else "",
                    timestamp,
                    site_id,
                    user_id,
                ),
            )
            connection.commit()
        return self.get(site_id, user_id)  # type: ignore[return-value]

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
                "That worker name is already used by another site. Choose another name."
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
