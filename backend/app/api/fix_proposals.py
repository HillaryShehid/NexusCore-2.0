"""Owner-only review of risky-change proposals.

Nexus can only create proposals from chat. This API lets the owner list them
and mark one approved or rejected. Approval never executes code, deploys,
schema changes, key changes or deletes; an approved proposal is an instruction
for a developer or Code chat.
"""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from app.api.admin import get_admin_user
from app.api.auth import AuthUser, get_user_store
from app.services.auth_store import UserStore
from app.services.owner_store import (
    OwnerStore,
    ProposalConflict,
    ProposalNotFound,
)


logger = logging.getLogger(__name__)


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/fix-proposals",
    tags=["fix proposals"],
    dependencies=[Depends(_no_store)],
)


class FixProposalOut(BaseModel):
    id: str
    title: str
    reason: str
    exact_change: str
    risk: Literal["low", "medium", "high"]
    status: Literal["pending", "approved", "rejected"]
    decision_note: str = ""
    decided_by: str | None = None
    decided_at: str | None = None
    created_at: str
    updated_at: str
    execution_mode: Literal["manual", "connector_tool_once"] = "manual"


class ProposalDecision(BaseModel):
    note: str = Field(default="", max_length=1000)


def get_owner_store(
    _admin: AuthUser = Depends(get_admin_user),
    users: UserStore = Depends(get_user_store),
) -> OwnerStore:
    return OwnerStore(users.path)


def _payload(proposal: dict) -> FixProposalOut:
    return FixProposalOut(
        **{key: value for key, value in proposal.items()},
        execution_mode="manual",
    )


@router.get("", response_model=list[FixProposalOut])
def list_fix_proposals(
    status_filter: Literal["pending", "approved", "rejected"] | None = Query(
        default=None, alias="status"
    ),
    admin: AuthUser = Depends(get_admin_user),
    store: OwnerStore = Depends(get_owner_store),
) -> list[FixProposalOut]:
    return [
        _payload(item)
        for item in store.list_proposals(admin.id, status=status_filter)
    ]


def _decide(
    proposal_id: str,
    decision: Literal["approved", "rejected"],
    note: str,
    admin: AuthUser,
    store: OwnerStore,
) -> FixProposalOut:
    current = store.get_proposal(proposal_id, admin.id)
    if current is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Proposal not found.",
        )
    if current["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This proposal is already {current['status']}.",
        )
    try:
        updated = store.decide_proposal(
            proposal_id,
            admin.id,
            decision,
            note=note,
            decided_by=admin.id,
        )
    except ProposalNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found."
        ) from exc
    except ProposalConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc

    action = (
        "approve_fix_proposal"
        if decision == "approved"
        else "reject_fix_proposal"
    )
    store.audit(
        admin.id,
        action,
        target=proposal_id,
        summary=f"{decision.title()} fix proposal: {updated['title']}",
        before={"status": current["status"]},
        after={
            "status": updated["status"],
            "decision_note": updated["decision_note"],
            "execution_mode": "manual",
        },
        status="ok",
    )
    # A connector approval runs exactly the one approved MCP tool call. Other
    # proposals stay instructions only.
    execution_mode = "manual"
    try:
        from app.services.connectors import handle_proposal_decision

        outcome = handle_proposal_decision(str(store.path), proposal_id, decision)
        if outcome is not None:
            execution_mode = "connector_tool_once"
    except Exception:  # noqa: BLE001 - keep the decision saved even if the run fails
        logger.exception("Connector approval hook failed for proposal %s", proposal_id)
    result = _payload(updated)
    result.execution_mode = execution_mode
    return result


@router.post("/{proposal_id}/approve", response_model=FixProposalOut)
def approve_fix_proposal(
    proposal_id: str,
    payload: ProposalDecision | None = None,
    admin: AuthUser = Depends(get_admin_user),
    store: OwnerStore = Depends(get_owner_store),
) -> FixProposalOut:
    return _decide(
        proposal_id,
        "approved",
        payload.note if payload else "",
        admin,
        store,
    )


@router.post("/{proposal_id}/reject", response_model=FixProposalOut)
def reject_fix_proposal(
    proposal_id: str,
    payload: ProposalDecision | None = None,
    admin: AuthUser = Depends(get_admin_user),
    store: OwnerStore = Depends(get_owner_store),
) -> FixProposalOut:
    return _decide(
        proposal_id,
        "rejected",
        payload.note if payload else "",
        admin,
        store,
    )
