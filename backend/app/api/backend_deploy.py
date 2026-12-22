"""Owner-only redeploy hook settings and trigger.

The hook URL is stored encrypted in ``app_settings``. No response, error or
log line returns the full value; only a masked hint is exposed.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from app.api.admin import get_admin_user
from app.api.auth import AuthUser
from app.core.config import settings
from app.services import backend_deploy_store as deploy_store

router = APIRouter(tags=["admin"])


class DeployHookIn(BaseModel):
    # No max_length here: validation errors would echo the secret. The store
    # validates and returns a plain message without the value.
    hook_url: str


class DeployStateOut(BaseModel):
    saved: bool
    hint: str | None = None
    saved_at: str | None = None
    last_asked_at: str | None = None
    cooldown_remaining_seconds: int = 0


class RedeployOut(BaseModel):
    ok: bool
    message: str


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


def _secret(request: Request) -> str:
    return str(
        getattr(request.app.state, "secret_key", None) or settings.secret_key or ""
    )


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _error(
    code: int,
    detail: str,
    *,
    retry_after: int | None = None,
) -> HTTPException:
    headers = {"Cache-Control": "no-store"}
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return HTTPException(status_code=code, detail=detail, headers=headers)


@router.get("/admin/backend-deploy", response_model=DeployStateOut)
def get_backend_deploy_state(
    request: Request,
    response: Response,
    _admin: AuthUser = Depends(get_admin_user),
) -> DeployStateOut:
    _no_store(response)
    data = deploy_store.get_deploy_state(_database_path(request), _secret(request))
    return DeployStateOut(**data)


@router.put("/admin/backend-deploy/hook", response_model=DeployStateOut)
def save_backend_deploy_hook(
    payload: DeployHookIn,
    request: Request,
    response: Response,
    _admin: AuthUser = Depends(get_admin_user),
) -> DeployStateOut:
    _no_store(response)
    try:
        data = deploy_store.save_deploy_hook(
            _database_path(request), payload.hook_url, _secret(request)
        )
    except deploy_store.DeployHookError as exc:
        raise _error(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    except Exception:  # noqa: BLE001 - never echo the value in an error
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The deploy hook could not be saved. Try again.",
        ) from None
    return DeployStateOut(**data)


@router.delete("/admin/backend-deploy/hook", response_model=DeployStateOut)
def clear_backend_deploy_hook(
    request: Request,
    response: Response,
    _admin: AuthUser = Depends(get_admin_user),
) -> DeployStateOut:
    _no_store(response)
    try:
        data = deploy_store.clear_deploy_hook(
            _database_path(request), _secret(request)
        )
    except Exception:  # noqa: BLE001 - plain failure, no secret in the body
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The deploy hook could not be cleared. Try again.",
        ) from None
    return DeployStateOut(**data)


@router.post("/admin/backend-deploy/trigger", response_model=RedeployOut)
def trigger_backend_redeploy(
    request: Request,
    response: Response,
    _admin: AuthUser = Depends(get_admin_user),
) -> RedeployOut:
    _no_store(response)
    result = deploy_store.trigger_redeploy(
        _database_path(request), _secret(request)
    )
    outcome = result.get("status")
    message = str(result.get("message") or deploy_store.FAILED_MESSAGE)
    if outcome == "no_hook":
        raise _error(status.HTTP_409_CONFLICT, message)
    if outcome == "cooldown":
        retry_after = result.get("retry_after_seconds")
        raise _error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            message,
            retry_after=int(retry_after) if isinstance(retry_after, (int, float)) else None,
        )
    if outcome == "failed":
        # A failed hook call is a plain result, not a server crash.
        return RedeployOut(ok=False, message=message)
    return RedeployOut(ok=True, message=message)
