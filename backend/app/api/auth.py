"""Account and session endpoints.

A browser can present its session two ways: an Authorization: Bearer header or
an HttpOnly cookie. The header wins when both are present, because a cross-site
frontend on a phone may have its cookie blocked. The token is returned only in
the sign-in, sign-up and session-refresh response bodies. The database stores
only a hash of the token, so a copied SQLite file cannot be replayed.
"""

from __future__ import annotations

import hmac
import logging
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from app.core.config import settings
from app.db import LOCAL_OWNER_NAME, LOCAL_USER_ID
from app.services.clock import DEFAULT_TIMEZONE
from app.personality import PERSONALITY_MAX
from app.services.auth_store import (
    SESSION_COOKIE,
    SESSION_DAYS,
    EmailTakenError,
    InvalidCredentialsError,
    UserStore,
    WeakPasswordError,
    validate_email,
    validate_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])
logger = logging.getLogger(__name__)


class AuthRequest(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=200)
    # Only the first hosted account needs this. The operator sets it once.
    setup_token: str | None = Field(default=None, max_length=200)
    # Signup role: builder, caller, or both. Older clients may omit it.
    role: str | None = Field(default=None, max_length=16)


class AccountUpdate(BaseModel):
    # The store trims and checks both fields, so the messages are clear.
    name: str | None = Field(default=None, min_length=1, max_length=120)
    personality: str | None = Field(default=None, max_length=PERSONALITY_MAX)
    timezone: str | None = Field(default=None, max_length=64)
    role: str | None = Field(default=None, max_length=16)
    role_prompted: bool | None = None


class TourUpdate(BaseModel):
    # The app saves the place after every step, including a skip.
    status: Literal["not_started", "in_progress", "done"] = "in_progress"
    step: int = Field(default=0, ge=0, le=100)


class AuthUser(BaseModel):
    id: str
    email: str | None = None
    display_name: str
    personality: str = ""
    local: bool = False
    is_admin: bool = False
    tour_status: str = "not_started"
    tour_step: int = 0
    timezone: str = DEFAULT_TIMEZONE
    role: str = ""
    role_prompted: bool = False


class AuthSession(BaseModel):
    auth_required: bool
    local: bool
    setup_required: bool = False
    user: AuthUser | None = None
    # Only the sign-in, sign-up and session-refresh responses fill this field.
    token: str | None = None


@lru_cache(maxsize=4)
def _store_for(path: str) -> UserStore:
    return UserStore(path)


def get_user_store() -> UserStore:
    return _store_for(settings.database_path)


def _as_user(user, *, local: bool = False) -> AuthUser:
    return AuthUser(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        personality=user.personality,
        local=local,
        is_admin=bool(user.is_admin),
        tour_status=user.tour_status,
        tour_step=user.tour_step,
        timezone=user.timezone or DEFAULT_TIMEZONE,
        role=user.role or "",
        role_prompted=bool(user.role_prompted),
    )


def _local_user(store: UserStore) -> AuthUser:
    """The open local owner. Only the stored name is shown, never an email."""
    stored = store.get_user(LOCAL_USER_ID)
    return AuthUser(
        id=LOCAL_USER_ID,
        email=None,
        display_name=stored.display_name if stored else LOCAL_OWNER_NAME,
        personality=stored.personality if stored else "",
        local=True,
        is_admin=bool(stored.is_admin) if stored else False,
        tour_status=stored.tour_status if stored else "not_started",
        tour_step=stored.tour_step if stored else 0,
        timezone=(stored.timezone if stored else "") or DEFAULT_TIMEZONE,
        role=(stored.role if stored else "") or "",
        role_prompted=bool(stored.role_prompted) if stored else False,
    )


def _cookie_token(request: Request) -> str:
    return request.cookies.get(SESSION_COOKIE, "")


def _bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer":
        return ""
    return value.strip()


def _token(request: Request) -> str:
    """The session the request presents. A header always wins over a cookie."""
    if "authorization" in request.headers:
        return _bearer_token(request)
    return _cookie_token(request)


def _viewer(request: Request, store: UserStore) -> AuthUser | None:
    """The signed-in person, the local owner, or None on a hosted install."""
    token = _token(request)
    if token:
        user = store.user_for_token(token)
        if user is not None:
            return _as_user(user)
    if request.app.state.auth_required:
        return None
    return _local_user(store)


def get_current_user(
    request: Request, store: UserStore = Depends(get_user_store)
) -> AuthUser:
    """The signed-in person, or the local owner on a local install.

    Hosted installs set auth_required. A request without a valid token is then
    refused before any conversation, reminder, memory or key code runs.
    """
    user = _viewer(request, store)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in to use Nexus.",
        )
    return user


def current_user_or_none(
    request: Request, store: UserStore = Depends(get_user_store)
) -> AuthUser | None:
    """For a route that refuses with 403 instead of asking for sign-in."""
    return _viewer(request, store)


def _optional_user(request: Request, store: UserStore) -> AuthUser | None:
    token = _token(request)
    if token:
        user = store.user_for_token(token)
        if user is not None:
            return _as_user(user)
    return None


def _is_secure(request: Request) -> bool:
    if request.app.state.force_secure_cookie:
        return True
    if request.url.scheme == "https":
        return True
    forwarded = request.headers.get("x-forwarded-proto", "")
    return forwarded.split(",")[0].strip().lower() == "https"


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    secure = _is_secure(request)
    # A cross-site hosted frontend needs SameSite=None, which browsers accept
    # only on Secure cookies. Plain-HTTP local tests still get a working Lax
    # cookie; hosted production is HTTPS.
    same_site = "none" if request.app.state.auth_required and secure else "lax"
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_DAYS * 24 * 60 * 60,
        httponly=True,
        secure=secure,
        samesite=same_site,
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"


def _session_response(
    app,
    user: AuthUser | None,
    *,
    setup_required: bool = False,
    token: str | None = None,
) -> AuthSession:
    return AuthSession(
        auth_required=bool(app.state.auth_required),
        local=not bool(app.state.auth_required),
        setup_required=setup_required,
        user=user,
        token=token,
    )


def _needs_setup(app, store: UserStore) -> bool:
    """A setup code is asked for only when the operator configured one."""
    return (
        bool(app.state.auth_required)
        and bool((app.state.setup_token or "").strip())
        and store.count_registered() == 0
    )


@router.get("/session", response_model=AuthSession)
def session_info(
    request: Request,
    response: Response,
    store: UserStore = Depends(get_user_store),
) -> AuthSession:
    """Refresh the browser session and echo the token the request presented.

    A cookie-only desktop browser gets a token in the body, which the web app
    stores. A phone with a Bearer token gets the same token back.
    """
    presented = _token(request)
    user = _optional_user(request, store)
    if user is None and not request.app.state.auth_required:
        user = _local_user(store)
    # Do not let a shared cache serve one person's session to another.
    response.headers["Cache-Control"] = "no-store"
    return _session_response(
        request.app,
        user,
        setup_required=_needs_setup(request.app, store),
        token=presented if presented and user is not None and not user.local else None,
    )


@router.post("/signup", response_model=AuthSession, status_code=201)
def sign_up(
    payload: AuthRequest,
    request: Request,
    response: Response,
    store: UserStore = Depends(get_user_store),
) -> AuthSession:
    first = store.count_registered() == 0
    claim_local = first and not request.app.state.auth_required

    if first and request.app.state.auth_required:
        # No configured code means the first visitor may create the owner
        # account. A bare deploy has no secrets, so this must not refuse.
        expected = (request.app.state.setup_token or "").strip()
        if expected and not hmac.compare_digest(
            (payload.setup_token or "").strip(), expected
        ):
            raise HTTPException(
                status_code=403,
                detail="The setup code is incorrect.",
            )
        claim_local = True

    try:
        email = validate_email(payload.email)
        validate_password(payload.password)
        user = store.sign_up(
            email,
            payload.password,
            claim_local=claim_local,
            role=payload.role,
        )
    except EmailTakenError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except WeakPasswordError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if user.role:
        try:
            from app.services.nexus_router import pool_for_user_id

            pool_for_user_id(request.app, user.id).apply_role_setup(user.role)
        except Exception as exc:  # noqa: BLE001 - signup must still finish
            logger.warning("Role starting setup failed: %s", exc)

    token = store.create_session(user.id, existing_token=_token(request))
    _set_session_cookie(response, request, token)
    return _session_response(request.app, _as_user(user), token=token)


@router.post("/signin", response_model=AuthSession)
def sign_in(
    payload: AuthRequest,
    request: Request,
    response: Response,
    store: UserStore = Depends(get_user_store),
) -> AuthSession:
    try:
        user = store.sign_in(payload.email, payload.password)
    except (InvalidCredentialsError, ValueError) as exc:
        raise HTTPException(
            status_code=401, detail="The email or password is incorrect."
        ) from exc

    token = store.create_session(user.id, existing_token=_token(request))
    _set_session_cookie(response, request, token)
    return _session_response(
        request.app,
        _as_user(user),
        setup_required=_needs_setup(request.app, store),
        token=token,
    )


@router.get("/me", response_model=AuthUser)
def read_account(
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> AuthUser:
    """Read the signed-in account, including its custom personality."""
    response.headers["Cache-Control"] = "no-store"
    return user


@router.patch("/me", response_model=AuthUser)
def update_account(
    payload: AccountUpdate,
    request: Request,
    response: Response,
    store: UserStore = Depends(get_user_store),
    user: AuthUser = Depends(get_current_user),
) -> AuthUser:
    """Change the name, personality, timezone or role of the account."""
    if (
        payload.name is None
        and payload.personality is None
        and payload.timezone is None
        and payload.role is None
        and payload.role_prompted is None
    ):
        raise HTTPException(
            status_code=422,
            detail="Send a display name, a personality prompt, a timezone or a role.",
        )
    try:
        updated = None
        if payload.name is not None:
            updated = store.set_name(user.id, payload.name)
        if payload.personality is not None:
            updated = store.set_personality(user.id, payload.personality)
        if payload.timezone is not None:
            updated = store.set_timezone(user.id, payload.timezone)
        if payload.role is not None:
            updated = store.set_role(user.id, payload.role)
        elif payload.role_prompted:
            updated = store.dismiss_role_prompt(user.id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if updated is None:  # pragma: no cover - the payload check guarantees a branch
        raise HTTPException(status_code=500, detail="The account was not updated.")
    if payload.role is not None and updated.role:
        try:
            from app.services.nexus_router import pool_for_user_id

            pool_for_user_id(request.app, user.id).apply_role_setup(updated.role)
        except Exception as exc:  # noqa: BLE001 - the role change must still save
            logger.warning("Role starting setup failed: %s", exc)
    response.headers["Cache-Control"] = "no-store"
    return _as_user(updated, local=user.local)


@router.post("/tour", response_model=AuthUser)
def save_tour(
    payload: TourUpdate,
    response: Response,
    store: UserStore = Depends(get_user_store),
    user: AuthUser = Depends(get_current_user),
) -> AuthUser:
    """Save the guided-tour place for the signed-in account only."""
    try:
        updated = store.set_tour(user.id, payload.status, payload.step)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    response.headers["Cache-Control"] = "no-store"
    return _as_user(updated, local=user.local)


@router.post("/signout")
def sign_out(
    request: Request,
    response: Response,
    store: UserStore = Depends(get_user_store),
) -> dict[str, bool]:
    # Clear both places, even when only one of them carried a session.
    tokens = {_bearer_token(request), _cookie_token(request)} - {""}
    for token in tokens:
        store.delete_session(token)
    # Match the attributes the sign-in cookie used, so a cross-site browser
    # also accepts this deletion.
    secure = _is_secure(request)
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        secure=secure,
        httponly=True,
        samesite="none" if request.app.state.auth_required and secure else "lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"ok": True}
