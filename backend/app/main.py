import logging
import os
import threading
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.auth import router as auth_router
from app.api.briefing import router as briefing_router
from app.api.calls import router as calls_router
from app.api.chat import router as chat_router
from app.api.health import router as health_router
from app.api.push import router as push_router
from app.api.research import router as research_router
from app.api.router_api import router as router_api_router
from app.api.status import router as status_router
from app.core.config import load_allowed_origins, settings
from app.db import database_backend, initialize
from app.services.key_store import migrate_all_key_files
from app.services.key_vault import EncryptedKeyCodec
from app.services.reminders import run_reminder_scheduler

logger = logging.getLogger("nexuscore.startup")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _sync_free_catalog() -> None:
    """Warm the public model catalog without touching any person's keys."""
    try:
        from app.services import free_catalog
        from app.services.nexus_router import ENV_KEY_NAMES

        keys = {
            provider: os.environ.get(variable, "")
            for provider, variable in ENV_KEY_NAMES.items()
        }
        free_catalog.sync_catalog(
            settings.catalog_path,
            {provider: key for provider, key in keys.items() if key},
        )
    except Exception:  # noqa: BLE001 - catalog discovery is best effort
        return


def _is_local_origin(origin: str) -> bool:
    try:
        return (urlparse(origin).hostname or "") in LOCAL_HOSTS
    except ValueError:
        return False


def _hosted(origins: list[str]) -> bool:
    """A public browser origin means this is no longer a single-person install."""
    if settings.auth_required:
        return True
    return any(not _is_local_origin(origin) for origin in origins)


def _secret() -> str:
    secret = (settings.secret_key or "").strip()
    if not secret:
        raise RuntimeError(
            "NEXUS_SECRET_KEY is required. Set it to a long random value in the "
            "server environment or .env. NexusCore will not store provider keys "
            "unencrypted."
        )
    return secret


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Remote schema creation must happen before the first request. A failure is
    # logged and surfaced by /api/health; it never falls back to local SQLite.
    try:
        initialize(settings.database_path)
        logger.info("Database ready: %s.", database_backend())
    except Exception as exc:  # noqa: BLE001 - health must stay reachable
        logger.error(
            "Database startup failed (backend=%s): %s",
            database_backend(),
            exc,
        )
    else:
        try:
            migrated = migrate_all_key_files(
                settings.database_path,
                settings.keys_dir,
                settings.keys_path,
                EncryptedKeyCodec(settings.secret_key),
            )
            if migrated:
                logger.info(
                    "Imported %s old provider key file(s) into the database.",
                    migrated,
                )
        except Exception as exc:  # noqa: BLE001 - old files stay for a retry
            logger.error("Legacy provider key import failed: %s", exc)

    if os.environ.get("NEXUS_SYNC_FREE_CATALOG", "1") != "0":
        threading.Thread(target=_sync_free_catalog, daemon=True).start()

    stop_reminders = threading.Event()
    if os.environ.get("NEXUS_REMINDER_SCHEDULER", "1") != "0":
        threading.Thread(
            target=run_reminder_scheduler,
            args=(stop_reminders, settings.database_path),
            daemon=True,
            name="nexus-reminders",
        ).start()

    try:
        yield
    finally:
        stop_reminders.set()


def create_app(
    allowed_origins: list[str] | None = None, *, auth_required: bool | None = None
) -> FastAPI:
    """Build the API and allow the browser origins it is given."""
    origins = load_allowed_origins() if allowed_origins is None else allowed_origins
    secret = _secret()
    hosted = _hosted(origins) if auth_required is None else auth_required

    app = FastAPI(title=settings.api_title, lifespan=lifespan)
    app.state.auth_required = bool(hosted)
    app.state.secret_key = secret
    app.state.setup_token = settings.setup_token or ""
    app.state.keys_dir = settings.keys_dir
    app.state.database_path = settings.database_path
    app.state.force_secure_cookie = settings.auth_cookie_secure
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        max_age=600,
    )

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        """Reject cross-site writes on a hosted install.

        SameSite=None is necessary for a split deployment, so CORS alone is not
        enough for no-body POSTs. Browser unsafe requests carry Origin; curl and
        tests without one still work. Local mode is unchanged.
        """
        if app.state.auth_required and request.method not in {
            "GET",
            "HEAD",
            "OPTIONS",
        }:
            origin = request.headers.get("origin")
            if origin and origin.rstrip("/") not in origins:
                return JSONResponse(
                    status_code=403, content={"detail": "Origin not allowed."}
                )
        return await call_next(request)

    app.include_router(health_router, prefix="/api")
    app.include_router(auth_router, prefix="/api")
    app.include_router(push_router, prefix="/api")
    app.include_router(chat_router, prefix="/api")
    app.include_router(research_router, prefix="/api")
    app.include_router(briefing_router, prefix="/api")
    app.include_router(router_api_router, prefix="/api")
    app.include_router(status_router, prefix="/api")
    app.include_router(calls_router, prefix="/api")
    return app


app = create_app()
