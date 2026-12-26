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
import secrets
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.core.config import settings
from app.db import LOCAL_OWNER_NAME, LOCAL_USER_ID
from app.services.clock import DEFAULT_TIMEZONE
from app.personality import PERSONALITY_MAX
from app.services.auth_store import (
    SESSION_COOKIE,
    SESSION_COOKIE_MAX_AGE,
    EmailTakenError,
    InvalidCredentialsError,
    UserStore,
    WeakPasswordError,
    validate_email,
    validate_password,
)
from app.services.google_oauth import (
    build_auth_url,
    build_state,
    exchange_code,
    read_state,
    verify_id_token,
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


class RecoveryCodeOut(BaseModel):
    code: str
    message: str


class RecoveryStatusOut(BaseModel):
    has_code: bool


class RecoverIn(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    code: str = Field(min_length=1, max_length=64)
    new_password: str = Field(min_length=1, max_length=200)


class AuthUser(BaseModel):
    id: str
    email: str | None = None
    display_name: str
    picture: str = ""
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
        picture=getattr(user, "picture", "") or "",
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
        picture=(stored.picture if stored else "") or "",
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


def _lookup_token(store: UserStore, token: str) -> tuple[AuthUser | None, bool]:
    lookup = getattr(store, "user_for_token_with_renewal", None)
    if callable(lookup):
        user, renew = lookup(token)
        return (_as_user(user) if user is not None else None), bool(renew)
    user = store.user_for_token(token)
    if user is None:
        return None, False
    # Older test doubles do not expose expiry, so keep their old renewal path.
    return _as_user(user), True


def _viewer(
    request: Request, store: UserStore
) -> tuple[AuthUser | None, str, bool]:
    """The signed-in person, token and whether its expiry needs renewal."""
    token = _token(request)
    if token:
        user, renew = _lookup_token(store, token)
        if user is not None:
            return user, token, renew
    if request.app.state.auth_required:
        return None, "", False
    return _local_user(store), "", False


def _resolve_user_store(request: Request) -> UserStore:
    """Build the store lazily, still honouring FastAPI dependency overrides."""
    override = request.app.dependency_overrides.get(get_user_store)
    if override is not None:
        return override()
    return get_user_store()


def get_current_user(request: Request, response: Response) -> AuthUser:
    """The signed-in person, or the local owner on a local install.

    Hosted requests without a token are refused before any store is created or
    any database query runs.
    """
    token = _token(request)
    if not token and request.app.state.auth_required:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in to use Nexus.",
        )
    store = _resolve_user_store(request)
    user, valid_token, renew = _viewer(request, store)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in to use Nexus.",
        )
    if valid_token:
        _renew_session_cookie(response, request, store, valid_token, renew=renew)
    return user


def current_user_or_none(
    request: Request, response: Response
) -> AuthUser | None:
    """For a route that refuses with 403 instead of asking for sign-in."""
    if not _token(request) and request.app.state.auth_required:
        return None
    store = _resolve_user_store(request)
    user, valid_token, renew = _viewer(request, store)
    if user is not None and valid_token:
        _renew_session_cookie(response, request, store, valid_token, renew=renew)
    return user


def _optional_user(
    request: Request, store: UserStore
) -> tuple[AuthUser | None, bool]:
    token = _token(request)
    if token:
        user, renew = _lookup_token(store, token)
        if user is not None:
            return user, renew
    return None, False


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
        max_age=SESSION_COOKIE_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite=same_site,
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"


def _renew_session_cookie(
    response: Response,
    request: Request,
    store: UserStore,
    token: str,
    *,
    renew: bool = True,
) -> None:
    """Slide the session cookie forward without rotating the session id."""
    if renew:
        try:
            store.renew_session(token)
        except Exception:  # noqa: BLE001 - keep the request alive if the write fails
            logger.exception("Could not extend the stored session expiry.")
    _set_session_cookie(response, request, token)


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
    user, renew = _optional_user(request, store)
    if user is None and not request.app.state.auth_required:
        user = _local_user(store)
    elif user is not None and presented:
        _renew_session_cookie(response, request, store, presented, renew=renew)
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


def _web_origin(request: Request) -> str:
    """The frontend origin that sign-in returns to."""
    configured = (settings.public_web_url or "").strip().rstrip("/")
    if configured:
        parsed = urlsplit(configured)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"
    return str(request.base_url).rstrip("/")


def _allowed_return_origins(request: Request) -> set[str]:
    origins = {
        value.strip().rstrip("/")
        for value in getattr(request.app.state, "allowed_origins", [])
        if value and value.strip()
    }
    origins.add(_web_origin(request))
    return origins


def _return_origin(request: Request, candidate: str | None) -> str:
    """Keep a valid allowed origin; otherwise fall back to the web origin."""
    value = (candidate or "").strip()
    if value:
        parsed = urlsplit(value)
        if (
            parsed.scheme in {"http", "https"}
            and parsed.netloc
            and not parsed.username
            and not parsed.password
        ):
            origin = f"{parsed.scheme}://{parsed.netloc}"
            if origin in _allowed_return_origins(request):
                return origin
    return _web_origin(request)


def _google_redirect_uri(request: Request) -> str:
    configured = (settings.public_backend_url or "").strip().rstrip("/")
    origin = configured or str(request.base_url).rstrip("/")
    return f"{origin}/api/auth/google/callback"


def _google_error_redirect(target: str) -> RedirectResponse:
    response = RedirectResponse(f"{target}/login?error=google", status_code=302)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/google/start")
def google_start(request: Request, return_to: str | None = None) -> RedirectResponse:
    """Send the browser to Google's consent screen with a signed state."""
    client_id = (settings.google_client_id or "").strip()
    client_secret = (settings.google_client_secret or "").strip()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=503,
            detail="Google sign-in is not set up on this server yet.",
        )
    target = _return_origin(request, return_to)
    nonce = secrets.token_urlsafe(16)
    state = build_state(request.app.state.secret_key, target, nonce)
    url = build_auth_url(client_id, _google_redirect_uri(request), state, nonce)
    response = RedirectResponse(url, status_code=302)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/google/callback")
def google_callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    store: UserStore = Depends(get_user_store),
) -> RedirectResponse:
    """Finish Google sign-in, set the session cookie and return to the site."""
    client_id = (settings.google_client_id or "").strip()
    client_secret = (settings.google_client_secret or "").strip()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=503,
            detail="Google sign-in is not set up on this server yet.",
        )
    try:
        payload = read_state(request.app.state.secret_key, state)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="The Google sign-in link has expired or is not valid. Try again.",
        ) from exc
    target = _return_origin(request, str(payload.get("return_to") or ""))
    if error or not code.strip():
        return _google_error_redirect(target)
    try:
        id_token = exchange_code(
            client_id,
            client_secret,
            code.strip(),
            _google_redirect_uri(request),
        )
        claims = verify_id_token(
            id_token, client_id, nonce=payload.get("nonce")
        )
    except ValueError as exc:
        logger.warning("Google sign-in failed: %s", exc)
        return _google_error_redirect(target)
    try:
        user = store.google_user(
            email=str(claims.get("email") or ""),
            name=str(claims.get("name") or ""),
            picture=str(claims.get("picture") or ""),
            claim_local=store.count_registered() == 0,
        )
    except ValueError as exc:
        logger.warning("Google account could not be created: %s", exc)
        return _google_error_redirect(target)
    token = store.create_session(user.id, existing_token=_token(request))
    # The cross-site frontend reads the bearer token from the fragment, which
    # never reaches a server or referrer, and also gets the session cookie.
    response = RedirectResponse(
        f"{target}/#nexus_oauth_token={token}", status_code=302
    )
    _set_session_cookie(response, request, token)
    response.headers["Cache-Control"] = "no-store"
    return response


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


@router.get("/recovery-code", response_model=RecoveryStatusOut)
def recovery_code_status(
    request: Request,
    response: Response,
    store: UserStore = Depends(get_user_store),
    user: AuthUser = Depends(get_current_user),
) -> RecoveryStatusOut:
    """Whether this account already has a saved recovery code."""
    response.headers["Cache-Control"] = "no-store"
    if not request.app.state.auth_required or user.local:
        return RecoveryStatusOut(has_code=False)
    return RecoveryStatusOut(has_code=store.recovery_status(user.id))


@router.post("/recovery-code", response_model=RecoveryCodeOut)
def create_recovery_code(
    request: Request,
    response: Response,
    store: UserStore = Depends(get_user_store),
    user: AuthUser = Depends(get_current_user),
) -> RecoveryCodeOut:
    """Make a new one-time code. Any earlier code stops working."""
    response.headers["Cache-Control"] = "no-store"
    if not request.app.state.auth_required or user.local:
        raise HTTPException(
            status_code=400,
            detail="Recovery codes need a hosted account with an email and password.",
        )
    try:
        code = store.create_recovery_code(user.id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return RecoveryCodeOut(
        code=code,
        message=(
            "Save this code somewhere safe. It is shown once, replaces any "
            "earlier code, and works once to set a new password."
        ),
    )


@router.post("/recover")
def recover_account(
    payload: RecoverIn,
    request: Request,
    response: Response,
    store: UserStore = Depends(get_user_store),
) -> dict[str, bool]:
    """Set a new password with the saved recovery code. No email is sent."""
    response.headers["Cache-Control"] = "no-store"
    if not request.app.state.auth_required:
        raise HTTPException(
            status_code=400,
            detail="Recovery codes need a hosted account.",
        )
    try:
        email = validate_email(payload.email)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        store.recover_account(email, payload.code, payload.new_password)
    except WeakPasswordError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except InvalidCredentialsError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return {"ok": True}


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
