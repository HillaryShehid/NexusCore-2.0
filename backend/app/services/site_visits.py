"""First-party visitor counts for published Nexus sites.

The published site Worker records one hit per page load through its own origin
(no third-party script, no cookie and no stored IP). Counts live in the Nexus
database per site and UTC day. The dashboard is private to the site owner.
"""

from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.db import connect, initialize


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_table(path: Any) -> None:
    initialize(path)
    with closing(connect(path)) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS site_visits ("
            " site_id TEXT NOT NULL, day TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0,"
            " updated_at TEXT NOT NULL, PRIMARY KEY (site_id, day))"
        )
        connection.commit()


def record_visit(path: Any, site_id: str = "", worker_name: str = "") -> dict[str, Any] | None:
    """Count one real page load for a published site. Unknown sites are ignored."""
    ensure_table(path)
    site: Any = None
    with closing(connect(path)) as connection:
        if site_id:
            site = connection.execute(
                "SELECT id, user_id, title FROM built_sites"
                " WHERE id = ? AND published = 1 AND status = 'ready'",
                (site_id,),
            ).fetchone()
        elif worker_name:
            site = connection.execute(
                "SELECT id, user_id, title FROM built_sites"
                " WHERE worker_name = ? AND published = 1 AND status = 'ready'",
                (worker_name,),
            ).fetchone()
        if site is None:
            return None
        day = datetime.now(timezone.utc).date().isoformat()
        connection.execute(
            "INSERT INTO site_visits (site_id, day, count, updated_at) VALUES (?, ?, 1, ?)"
            " ON CONFLICT(site_id, day) DO UPDATE SET count = count + 1,"
            " updated_at = excluded.updated_at",
            (str(site["id"]), day, _now()),
        )
        connection.commit()
        row = connection.execute(
            "SELECT count FROM site_visits WHERE site_id = ? AND day = ?",
            (str(site["id"]), day),
        ).fetchone()
    return {
        "site_id": str(site["id"]),
        "title": str(site["title"] or ""),
        "day": day,
        "count": int(row["count"] or 0) if row is not None else 1,
    }


def summary(path: Any, user_id: str, days: int = 30) -> dict[str, Any]:
    """Return per-day counts for each site owned by this account."""
    ensure_table(path)
    span = max(1, min(int(days), 90))
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=span - 1)
    day_list = [(start + timedelta(days=offset)).isoformat() for offset in range(span)]
    with closing(connect(path)) as connection:
        sites = connection.execute(
            "SELECT id, title, slug, published, worker_name, worker_url, publish_provider,"
            " publish_status FROM built_sites WHERE user_id = ?"
            " ORDER BY updated_at DESC LIMIT 100",
            (user_id,),
        ).fetchall()
        rows = connection.execute(
            "SELECT site_id, day, count FROM site_visits WHERE day >= ?",
            (start.isoformat(),),
        ).fetchall()
    counts: dict[str, dict[str, int]] = {}
    for row in rows:
        counts.setdefault(str(row["site_id"]), {})[str(row["day"])] = int(row["count"] or 0)
    items: list[dict[str, Any]] = []
    grand_total = 0
    for site in sites:
        site_id = str(site["id"])
        by_day = [{"day": day, "count": counts.get(site_id, {}).get(day, 0)} for day in day_list]
        total = sum(entry["count"] for entry in by_day)
        grand_total += total
        items.append(
            {
                "site_id": site_id,
                "title": str(site["title"] or ""),
                "slug": str(site["slug"] or ""),
                "published": bool(site["published"]),
                "worker_name": str(site["worker_name"] or ""),
                "worker_url": str(site["worker_url"] or ""),
                "publish_provider": str(site["publish_provider"] or ""),
                "publish_status": str(site["publish_status"] or ""),
                "total": total,
                "days": by_day,
            }
        )
    return {
        "days": span,
        "start_day": start.isoformat(),
        "today": today.isoformat(),
        "total": grand_total,
        "sites": items,
        "note": (
            "First-party counts only: each published Worker counts its own page loads. "
            "There is no third-party script, no cookie and no stored IP. Bots and repeated "
            "reloads can still add hits, so treat the count as a signal, not proof."
        ),
    }
