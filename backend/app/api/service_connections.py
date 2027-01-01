"""Service connections API — owner only, status and live tests."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.auth import AuthUser, get_current_user
from app.services import service_connections as service

router = APIRouter(prefix="/connections", tags=["connections"])


def get_owner(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    if not getattr(user, "is_admin", False):
        raise HTTPException(status_code=403, detail="Only the owner can manage service connections.")
    return user


@router.get("")
def list_connections(
    response: Response, user: AuthUser = Depends(get_owner)
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return {"connections": service.list_connections()}


@router.post("/{connection_id}/test")
def test_connection(
    connection_id: str, response: Response, user: AuthUser = Depends(get_owner)
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    try:
        return service.test_connection(connection_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="That connection was not found.") from exc
