"""Morning control room: today's real numbers, health and rollback requests."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from app import db
from app.api.auth import AuthUser, get_current_user
from app.api.version import _route_count, running_build_id
from app.core.config import settings
from app.db import connect, initialize
from app.services.agent_swarm import AgentSwarmStore
from app.services.ledger_store import LedgerStore
from app.services.owner_store import OwnerStore
from app.services.website_store import WebsiteStore

router = APIRouter(prefix="/control-room", tags=["control-room"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


def _is_owner(user: AuthUser) -> bool:
    return bool(user.is_admin or user.local)


class RollbackRequestIn(BaseModel):
    target: Literal["worker", "railway"]
    version: str = Field(default="", max_length=200)
    reason: str = Field(default="", max_length=1000)


def _rollback_plan(target: str, version: str) -> tuple[str, str]:
    """Return (title, exact_change) for a rollback proposal. Nothing runs by itself."""
    if target == "worker":
        steps = (
            "Worker rollback is manual and waits for your approval.\n"
            f"1. In a terminal on the repo: cd workers/nexus-web\n"
            f"2. Run: npx wrangler rollback {version or '<last-good-version-id>'}\n"
            "3. Check the live bundle: node workers/nexus-web/deploy.mjs or curl the live site.\n"
            "No Cloudflare token is stored on this backend, so the server cannot do this for you."
        )
        return f"Roll back Worker to {version or 'previous version'}", steps
    steps = (
        "Railway rollback is manual and waits for your approval.\n"
        "1. Open the Railway dashboard for the nexus-backend service.\n"
        "2. Open Deployments and pick the last good deployment (note any id below).\n"
        f"3. Use Redeploy/Rollback on that deployment. Reference: {version or 'last good deployment'}.\n"
        "4. Check /api/version build and /api/health after it starts.\n"
        "No Railway token is stored on this backend, so the server cannot do this for you."
    )
    return f"Roll back Railway deploy to {version or 'last good deployment'}", steps


@router.get("")
def get_control_room(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    if not _is_owner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can open the morning control room.",
        )
    path = _database_path(request)
    initialize(path)
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()

    # Revenue: real ledger entries and payments dated today (UTC date).
    revenue: dict[str, Any] = {
        "date": today,
        "ledger_revenue_cents": 0,
        "ledger_entries": 0,
        "payments_in": [],
        "error": "",
    }
    try:
        ledger = LedgerStore(path)
        entries = [e for e in ledger.list_entries(user.id, limit=500) if e.get("entry_date") == today and e.get("kind") == "revenue"]
        revenue["ledger_entries"] = len(entries)
        revenue["ledger_revenue_cents"] = sum(int(e.get("amount_cents") or 0) for e in entries)
        totals: dict[str, int] = {}
        for payment in ledger.list_payments(user.id, limit=500):
            if payment.get("entry_date") == today and payment.get("direction") == "in":
                currency = str(payment.get("currency") or "USD")
                totals[currency] = totals.get(currency, 0) + int(payment.get("amount_cents") or 0)
        revenue["payments_in"] = [
            {"currency": currency, "amount_cents": amount}
            for currency, amount in sorted(totals.items())
        ]
    except Exception as exc:  # noqa: BLE001 - keep the room usable
        revenue["error"] = f"Could not read the ledger: {exc}"

    # Site health: real rows from the website store.
    sites: dict[str, Any] = {"total": 0, "up": 0, "down": 0, "not_checked": 0, "items": [], "error": ""}
    try:
        rows = WebsiteStore(path).list(user.id)
        sites["total"] = len(rows)
        for row in rows:
            state = str(row.get("status") or "not_checked")
            if state in sites:
                sites[state] += 1
            sites["items"].append(
                {
                    "id": row.get("id"),
                    "name": row.get("name"),
                    "url": row.get("url"),
                    "status": state,
                    "status_code": row.get("status_code"),
                    "last_checked_at": row.get("last_checked_at"),
                }
            )
    except Exception as exc:  # noqa: BLE001
        sites["error"] = f"Could not read site health: {exc}"

    # Backend health: live database snapshot from this process.
    backend: dict[str, Any] = {"status": "degraded", "database": {}, "build": None, "route_count": 0, "error": ""}
    try:
        db_status, accounts = db.database_health_snapshot(path)
        healthy = bool(db_status.connected and accounts is not None)
        route_count = getattr(request.app.state, "route_count", None)
        if not isinstance(route_count, int) or route_count <= 0:
            route_count = _route_count(request.app)
        backend = {
            "status": "ok" if healthy else "degraded",
            "database": {"backend": db_status.backend, "connected": bool(db_status.connected)},
            "build": running_build_id(),
            "route_count": int(route_count),
            "error": "",
        }
    except Exception as exc:  # noqa: BLE001
        backend["error"] = f"The backend health check failed: {exc}"

    # Swarm morning report: latest real report, or null when none has run.
    swarm: dict[str, Any] = {"report": None, "error": ""}
    try:
        swarm["report"] = AgentSwarmStore(path).get_report(user.id)
    except Exception as exc:  # noqa: BLE001
        swarm["error"] = f"Could not read the swarm report: {exc}"

    proposals: list[dict[str, Any]] = []
    try:
        proposals = [
            item
            for item in OwnerStore(path).list_proposals(user.id, limit=30)
            if str(item.get("title") or "").startswith("Roll back ")
        ]
    except Exception as exc:  # noqa: BLE001
        proposals = []

    return {
        "generated_at": _now(),
        "date": today,
        "owner": {"id": user.id, "name": user.display_name},
        "revenue": revenue,
        "visitors": {
            "connected": False,
            "page_opens_today": None,
            "note": (
                "No visitor counter is connected. Nexus does not track page visits yet, so "
                "no real number exists. Connect Cloudflare Web Analytics or a Worker page "
                "counter to show real visitors."
            ),
        },
        "sites": sites,
        "backend": backend,
        "swarm": swarm,
        "rollback_proposals": proposals,
        "rollback_note": (
            "Rollback never runs by itself. Send a request, then approve it here to record "
            "your OK. The steps stay manual because no Cloudflare or Railway deploy token is "
            "stored on this server."
        ),
    }


@router.post("/rollback-request", status_code=status.HTTP_201_CREATED)
def create_rollback_request(
    payload: RollbackRequestIn,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    """Create a pending rollback proposal. It waits for the owner's approval."""
    response.headers["Cache-Control"] = "no-store"
    if not _is_owner(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can request a rollback.",
        )
    path = _database_path(request)
    initialize(path)
    version = _raw(payload.version, 200)
    title, exact_change = _rollback_plan(payload.target, version)
    reason = _raw(payload.reason, 1000) or f"A {payload.target} deploy failed and the owner asked for a rollback."
    try:
        proposal = OwnerStore(path).create_proposal(
            user.id, title=title, reason=reason, exact_change=exact_change, risk="high"
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Could not create the rollback request: {exc}",
        ) from exc
    return {"proposal": proposal, "waits_for_approval": True}
