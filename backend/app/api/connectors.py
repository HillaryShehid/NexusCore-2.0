"""Device connectors (MCP servers) API — owner only, per-account isolated."""

from __future__ import annotations

from contextlib import closing
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.db import connect
from app.services import connectors as service

router = APIRouter(prefix="/connectors", tags=["connectors"])


def get_owner(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    if not getattr(user, "is_admin", False):
        raise HTTPException(status_code=403, detail="Only the owner can manage device connectors.")
    return user


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


class ServerIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    transport: str = "http"
    config: dict[str, Any] = Field(default_factory=dict)


class ServerPatch(BaseModel):
    name: str | None = None
    transport: str | None = None
    config: dict[str, Any] | None = None
    enabled: bool | None = None


class ToolPolicyIn(BaseModel):
    risky: bool | None = None
    shell_enabled: bool | None = None


class RunIn(BaseModel):
    tool: str = Field(min_length=1, max_length=80)
    arguments: dict[str, Any] = Field(default_factory=dict)


def _path(request: Request) -> str:
    return _service_path(request)


def _service_path(request: Request) -> str:
    from app.core.config import settings

    return str(getattr(request.app.state, "database_path", None) or settings.database_path)


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.ConnectorError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("")
def list_connectors(request: Request, response: Response, user: AuthUser = Depends(get_owner)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return {"servers": service.list_servers(_path(request), user.id)}


@router.get("/calls")
def tool_calls(
    request: Request,
    response: Response,
    limit: int = Query(default=50, ge=1, le=200),
    user: AuthUser = Depends(get_owner),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return {"calls": service.list_calls(_path(request), user.id, limit=limit)}


@router.get("/approvals")
def approvals(request: Request, response: Response, user: AuthUser = Depends(get_owner)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    path = _path(request)
    with closing(connect(path)) as connection:
        rows = connection.execute(
            "SELECT * FROM mcp_approvals WHERE user_id = ? ORDER BY created_at DESC LIMIT 100",
            (user.id,),
        ).fetchall()
    return {"approvals": [dict(row) for row in rows]}


@router.post("", status_code=status.HTTP_201_CREATED)
def add_connector(payload: ServerIn, request: Request, response: Response, user: AuthUser = Depends(get_owner)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    server = _call(service.create_server, _path(request), user.id, name=payload.name, transport=payload.transport, config=payload.config)
    return {"server": server}


@router.get("/{server_id}")
def get_connector(server_id: str, request: Request, response: Response, user: AuthUser = Depends(get_owner)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return {"server": _call(service._require_server, _path(request), user.id, server_id)}


@router.patch("/{server_id}")
def update_connector(server_id: str, payload: ServerPatch, request: Request, response: Response, user: AuthUser = Depends(get_owner)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    path = _path(request)
    server = _call(service._require_server, path, user.id, server_id)
    if payload.name is not None or payload.transport is not None or payload.config is not None:
        server = _call(
            service.update_server, path, user.id, server_id,
            name=payload.name, transport=payload.transport, config=payload.config,
        )
    if payload.enabled is not None:
        server = _call(service.set_enabled, path, user.id, server_id, payload.enabled)
    return {"server": server}


@router.delete("/{server_id}")
def remove_connector(server_id: str, request: Request, response: Response, user: AuthUser = Depends(get_owner)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    _call(service.delete_server, _path(request), user.id, server_id)
    return {"ok": True}


@router.post("/{server_id}/test")
def test_connector(server_id: str, request: Request, response: Response, user: AuthUser = Depends(get_owner)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return _call(service.test_connection, _path(request), user.id, server_id)


@router.post("/{server_id}/tools/{tool_name:path}/policy")
def set_tool_policy(server_id: str, tool_name: str, payload: ToolPolicyIn, request: Request, response: Response, user: AuthUser = Depends(get_owner)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    tool = _call(
        service.set_tool_policy, _path(request), user.id, server_id, tool_name,
        risky=payload.risky, shell_enabled=payload.shell_enabled,
    )
    return {"tool": tool}


@router.post("/{server_id}/run")
def run_connector_tool(server_id: str, payload: RunIn, request: Request, response: Response, user: AuthUser = Depends(get_owner)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return _call(service.run_tool, _path(request), user.id, server_id, payload.tool, payload.arguments)
