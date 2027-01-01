import logging
import os
import threading
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.admin import router as admin_router
from app.api.backend_deploy import router as backend_deploy_router
from app.api.autonomy import router as autonomy_router
from app.api.swarm import router as swarm_router
from app.api.best_self import router as best_self_router
from app.api.memory_brain import router as memory_brain_router
from app.api.design_skill import router as design_skill_router
from app.api.study import router as study_router
from app.api.brand_kits import router as brand_kits_router
from app.api.plugins import plugins_router, phone_router
from app.api.local_runner import router as local_runner_router
from app.api.connectors import router as connectors_router
from app.api.service_connections import router as service_connections_router
from app.api.home import router as home_router, dials_router, music_router
from app.api.tools import router as tools_router
from app.api.ultron import router as ultron_router
from app.api.visits import public_router as visits_public_router
from app.api.visits import router as visits_router
from app.api.control_room import router as control_room_router
from app.api.openai_compat import (
    openai_error_content,
    router as openai_compat_router,
)
from app.api.auth import router as auth_router
from app.api.briefing import router as briefing_router
from app.api.business import router as business_router
from app.api.builder import router as builder_router
from app.api.built_sites import (
    public_router as built_sites_public_router,
    router as built_sites_router,
)
from app.api.calls import router as calls_router
from app.api.client_addons import (
    public_router as client_addons_public_router,
    router as client_addons_router,
)
from app.api.voice_receptionist import (
    public_router as voice_public_router,
    router as voice_router,
)
from app.api.reels import router as reels_router
from app.api.email import router as email_router
from app.api.fix_proposals import router as fix_proposals_router
from app.api.finder import router as finder_router
from app.api.jobs import router as jobs_router
from app.api.ledger import router as ledger_router
from app.api.partners import router as partners_router
from app.api.pastes import router as pastes_router
from app.api.pipeline import router as pipeline_router
from app.api.personal import router as personal_router
from app.api.quotes import router as quotes_router
from app.api.websites import router as websites_router
from app.api.chat import router as chat_router
from app.api.browser_actions import router as browser_actions_router
from app.api.assistant import router as assistant_router
from app.api.backup import router as backup_router
from app.api.local_ai import router as local_ai_router
from app.api.health import router as health_router
from app.api.improvements import router as improvements_router
from app.api.knowledge import router as knowledge_router
from app.api.leaderboard import router as leaderboard_router
from app.api.push import router as push_router
from app.api.research import router as research_router
from app.api.researcher import router as researcher_router
from app.api.runs import router as runs_router
from app.api.router_api import router as router_api_router
from app.api.status import router as status_router
from app.api.threads import router as threads_router
from app.api.undo import router as undo_router
from app.api.version import PROCESS_STARTED_AT, router as version_router
from app.core.config import load_allowed_origins, settings, validate_allowed_origins
from app.core.security import (
    API_CSP,
    HSTS,
    SlidingWindowLimiter,
    match_rate_rule,
    rate_identity,
)
from app.core.secret_key import (
    SOURCE_DATABASE,
    SOURCE_ENVIRONMENT,
    SOURCE_FILE,
    resolve_secret_key,
)
from app.db import database_backend, initialize
from app.services.api_key_store import KeyRateLimiter
from app.services.key_store import migrate_all_key_files
from app.services.key_vault import EncryptedKeyCodec
from app.services.email_inbox import run_email_scheduler
from app.services.agent_swarm import run_swarm_scheduler
from app.services.owner_jobs import run_owner_job_scheduler
from app.services.reminders import run_reminder_scheduler
from app.services.sale_watch import run_sale_watch_scheduler

logger = logging.getLogger("nexuscore.startup")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
# A public host sets one of these. They are hints, never requirements.
HOSTED_MARKERS = (
    "RENDER",
    "RENDER_EXTERNAL_URL",
    "FLY_APP_NAME",
    "RAILWAY_ENVIRONMENT",
    "K_SERVICE",
    "DYNO",
    "WEBSITE_SITE_NAME",
    "SPACE_ID",
    "CONTAINER_APP_NAME",
)


def _ensure_logging() -> None:
    """Make the startup choices visible in the host log without a config file."""
    parent = logging.getLogger("nexuscore")
    if not parent.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(levelname)s:     %(name)s - %(message)s")
        )
        parent.addHandler(handler)
    parent.setLevel(logging.INFO)


def _sync_free_catalog() -> None:
    """Warm the public model catalog without touching any person's keys."""
    try:
        from app.services import free_catalog
        from app.services.nexus_router import ENV_KEY_NAMES

        verified = free_catalog.hydrate_verified_catalog(
            settings.catalog_path, settings.database_path
        )
        if verified is not None:
            total = sum(
                len(entry.get("verified_models") or [])
                for entry in (verified.get("providers") or {}).values()
                if isinstance(entry, dict)
            )
            logger.info("Verified free-model catalog loaded: %s working models.", total)
            return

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


def _hosted_environment() -> str | None:
    """Name a host variable that means this process is publicly reachable."""
    for name in HOSTED_MARKERS:
        if (os.environ.get(name) or "").strip():
            return name
    return None


def _auth_choice(
    origins: list[str], auth_required: bool | None
) -> tuple[bool, str]:
    """Choose sign-in mode and say why. A missing setting never stops startup."""
    if auth_required is not None:
        return auth_required, "set by the caller"
    if settings.auth_required:
        return True, "NEXUS_AUTH_REQUIRED is on"
    if any(not _is_local_origin(origin) for origin in origins):
        return True, "a public browser origin is allowed"
    marker = _hosted_environment()
    if marker:
        return True, f"the host variable {marker} is set"
    return False, "no hosted setting; local owner mode"


def _log_startup_choices(app: FastAPI) -> None:
    """One line per default, so a live boot can be checked from the log."""
    secret_where = {
        SOURCE_ENVIRONMENT: "from NEXUS_SECRET_KEY",
        SOURCE_DATABASE: "stored in the database",
        SOURCE_FILE: f"stored at {settings.secret_key_path}",
    }.get(getattr(app.state, "secret_source", ""), "ready")
    logger.info("Encryption key: %s.", secret_where)
    logger.info(
        "Auth: %s (%s).",
        "sign-in required" if app.state.auth_required else "local owner, no sign-in",
        getattr(app.state, "auth_reason", "default"),
    )
    logger.info(
        "Allowed browser origins: %s.",
        ", ".join(getattr(app.state, "allowed_origins", [])) or "none",
    )
    logger.info(
        "Session cookie: %s.",
        "always Secure (NEXUS_AUTH_COOKIE_SECURE is on)"
        if settings.auth_cookie_secure
        else "Secure when the request is HTTPS",
    )
    if (settings.setup_token or "").strip():
        logger.info("Setup code: set. The first account must enter it.")
    else:
        logger.info("Setup code: not set. The first account needs no code.")
    logger.info("Database backend: %s.", database_backend())
    try:
        from app.services.push_service import push_enabled

        values = (
            settings.vapid_public_key,
            settings.vapid_private_key,
            settings.vapid_subject,
        )
        if push_enabled():
            state = "on"
        elif any((value or "").strip() for value in values):
            state = "off (VAPID settings are incomplete)"
        else:
            state = "off (VAPID settings are not set)"
    except Exception:  # noqa: BLE001 - a log line must never stop startup
        state = "off"
    logger.info("Phone ringing (Web Push): %s.", state)


@asynccontextmanager
async def lifespan(app: FastAPI):
    _log_startup_choices(app)
    # Remote schema creation must happen before the first request. A failure is
    # logged and surfaced by /api/health; it never falls back to local SQLite.
    database_ready = False
    try:
        initialize(settings.database_path)
        database_ready = True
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
                EncryptedKeyCodec(app.state.secret_key),
            )
            if migrated:
                logger.info(
                    "Imported %s old provider key file(s) into the database.",
                    migrated,
                )
        except Exception as exc:  # noqa: BLE001 - old files stay for a retry
            logger.error("Legacy provider key import failed: %s", exc)

    # Load the test-verified catalog (Turso row, else bundled seed) before the
    # first request so routing never depends on an ephemeral file or an
    # unverified live model list. Network sync is only the fallback.
    verified_catalog = None
    try:
        from app.services import free_catalog

        verified_catalog = free_catalog.hydrate_verified_catalog(
            settings.catalog_path, settings.database_path
        )
    except Exception as exc:  # noqa: BLE001 - fallback sync below
        logger.warning("Verified catalog load failed: %s", exc)
    if verified_catalog is not None:
        logger.info(
            "Verified free-model catalog ready: %s providers.",
            len(verified_catalog.get("providers") or {}),
        )
    elif os.environ.get("NEXUS_SYNC_FREE_CATALOG", "1") != "0":
        threading.Thread(target=_sync_free_catalog, daemon=True).start()

    stop_reminders = threading.Event()
    if os.environ.get("NEXUS_REMINDER_SCHEDULER", "1") != "0":
        threading.Thread(
            target=run_reminder_scheduler,
            args=(stop_reminders, settings.database_path),
            daemon=True,
            name="nexus-reminders",
        ).start()

    stop_owner_jobs = threading.Event()
    if os.environ.get("NEXUS_OWNER_JOB_SCHEDULER", "1") != "0":
        threading.Thread(
            target=run_owner_job_scheduler,
            args=(stop_owner_jobs, settings.database_path),
            daemon=True,
            name="nexus-owner-jobs",
        ).start()

    # The swarm reviews recent failed or weak jobs overnight, fixes only safe
    # items and writes the morning report. It never sends, spends or deploys.
    stop_swarm = threading.Event()
    if os.environ.get("NEXUS_SWARM_SCHEDULER", "1") != "0":
        threading.Thread(
            target=run_swarm_scheduler,
            args=(stop_swarm, settings.database_path),
            kwargs={"app": app},
            daemon=True,
            name="nexus-swarm",
        ).start()

    stop_email = threading.Event()
    if os.environ.get("NEXUS_EMAIL_SCHEDULER", "1") != "0":
        threading.Thread(
            target=run_email_scheduler,
            args=(stop_email, settings.database_path, app),
            daemon=True,
            name="nexus-email-inbox",
        ).start()

    stop_sale_watch = threading.Event()
    if os.environ.get("NEXUS_SALE_WATCH_SCHEDULER", "1") != "0":
        threading.Thread(
            target=run_sale_watch_scheduler,
            args=(stop_sale_watch, settings.database_path, app),
            daemon=True,
            name="nexus-sale-watch",
        ).start()

    # Long jobs resume without a browser. A job that was running when the
    # service stopped comes back as Paused with its saved steps first.
    stop_long_jobs = threading.Event()
    if database_ready and os.environ.get("NEXUS_LONG_JOB_WORKER", "1") != "0":
        try:
            from app.services.clone_workers import CloneWorkerStore
            from app.services.long_job_worker import run_long_job_worker
            from app.services.long_jobs import LongJobStore

            job_store = LongJobStore(settings.database_path)
            recovered = job_store.recover_on_startup()
            if recovered:
                logger.info(
                    "Recovered %s long job(s) as paused after startup.", recovered
                )
            cleaned_clones = CloneWorkerStore(
                settings.database_path
            ).recover_on_startup(job_store=job_store)
            if cleaned_clones:
                logger.info(
                    "Cleaned %s clone worker(s) left by the previous run.",
                    cleaned_clones,
                )
            threading.Thread(
                target=run_long_job_worker,
                args=(stop_long_jobs, settings.database_path),
                kwargs={"app": app},
                daemon=True,
                name="nexus-long-jobs",
            ).start()
            logger.info("Background job worker: on.")
        except Exception as exc:  # noqa: BLE001 - a worker fault must not stop startup
            logger.error("Background job worker could not start: %s", exc)

    # Resume the master autonomy switch for accounts that left it on.
    if database_ready and os.environ.get("NEXUS_AUTONOMY_SCHEDULER", "1") != "0":
        try:
            from app.services import autonomy_runner

            resumed = autonomy_runner.resume_enabled(app, settings.database_path)
            if resumed:
                logger.info("Resumed Nexus autonomy for %s account(s).", resumed)
        except Exception as exc:  # noqa: BLE001 - resume must not stop startup
            logger.error("Nexus autonomy resume could not run: %s", exc)

    # Resume Best Self goals left queued or running by a restart.
    if database_ready and os.environ.get("NEXUS_BEST_SELF_GOALS", "1") != "0":
        try:
            from app.services.best_self import resume_pending_goals

            resumed_goals = resume_pending_goals(settings.database_path, app=app)
            if resumed_goals:
                logger.info("Resumed %s Best Self goal(s).", resumed_goals)
        except Exception as exc:  # noqa: BLE001 - resume must not stop startup
            logger.error("Best Self goal resume could not run: %s", exc)

    try:
        yield
    finally:
        stop_reminders.set()
        stop_owner_jobs.set()
        stop_swarm.set()
        stop_email.set()
        stop_sale_watch.set()
        stop_long_jobs.set()


def create_app(
    allowed_origins: list[str] | None = None, *, auth_required: bool | None = None
) -> FastAPI:
    """Build the API and allow the browser origins it is given."""
    _ensure_logging()
    origins = validate_allowed_origins(
        load_allowed_origins() if allowed_origins is None else list(allowed_origins)
    )
    secret, secret_source = resolve_secret_key()
    hosted, auth_reason = _auth_choice(origins, auth_required)

    app = FastAPI(title=settings.api_title, lifespan=lifespan)
    app.state.auth_required = bool(hosted)
    app.state.auth_reason = auth_reason
    app.state.allowed_origins = origins
    app.state.secret_key = secret
    app.state.secret_source = secret_source
    app.state.setup_token = settings.setup_token or ""
    app.state.keys_dir = settings.keys_dir
    app.state.database_path = settings.database_path
    app.state.started_at = PROCESS_STARTED_AT
    app.state.force_secure_cookie = settings.auth_cookie_secure
    app.state.v1_rate_limiter = KeyRateLimiter()
    app.state.rate_limiter = SlidingWindowLimiter()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "X-NexusRoute-Request-Id",
            "X-NexusRoute-Provider",
            "X-NexusRoute-Model",
            "X-NexusRoute-Fallback",
            "X-NexusRoute-Compression",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Reset",
            "Retry-After",
        ],
        max_age=600,
    )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith("/v1"):
            detail = exc.detail if isinstance(exc.detail, str) else ""
            if exc.status_code == 404:
                message, error_type, code = (
                    detail or "The requested endpoint was not found.",
                    "invalid_request_error",
                    "not_found",
                )
            elif exc.status_code == 405:
                message, error_type, code = (
                    detail or "That method is not allowed for this endpoint.",
                    "invalid_request_error",
                    "method_not_allowed",
                )
            else:
                message, error_type, code = (
                    detail or "The request could not be completed.",
                    "invalid_request_error",
                    "http_error",
                )
            return JSONResponse(
                status_code=exc.status_code,
                content=openai_error_content(
                    message, error_type=error_type, code=code
                ),
                headers=getattr(exc, "headers", None),
            )
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers=getattr(exc, "headers", None),
        )

    @app.middleware("http")
    async def widget_cors(request: Request, call_next):
        """Public client widgets and webhooks may be called from a client site."""
        if request.url.path.startswith("/addons/"):
            headers = {
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type",
                "Access-Control-Max-Age": "600",
            }
            if request.method == "OPTIONS":
                return Response(status_code=204, headers=headers)
            response = await call_next(request)
            for name, value in headers.items():
                response.headers.setdefault(name, value)
            return response
        return await call_next(request)

    @app.middleware("http")
    async def origin_guard(request: Request, call_next):
        """Reject cross-site writes on a hosted install.

        SameSite=None is necessary for a split deployment, so CORS alone is not
        enough for no-body POSTs. Browser unsafe requests carry Origin; curl and
        tests without one still work. Local mode is unchanged.
        """
        if (
            app.state.auth_required
            and request.method not in {"GET", "HEAD", "OPTIONS"}
            and not request.url.path.startswith("/addons/")
        ):
            origin = request.headers.get("origin")
            if origin and origin.rstrip("/") not in origins:
                if request.url.path.startswith("/v1"):
                    return JSONResponse(
                        status_code=403,
                        content=openai_error_content(
                            "Origin not allowed.",
                            error_type="invalid_request_error",
                            code="origin_not_allowed",
                        ),
                    )
                return JSONResponse(
                    status_code=403, content={"detail": "Origin not allowed."}
                )
        return await call_next(request)

    @app.middleware("http")
    async def rate_guard(request: Request, call_next):
        """Limit login, signup, chat and AI spend endpoints."""
        rule = match_rate_rule(request.method, request.url.path)
        if rule is not None:
            label, limit, window, by_path = rule
            bucket = f"{label}:{rate_identity(request)}"
            if by_path:
                bucket += ":" + request.url.path
            allowed, retry_after = app.state.rate_limiter.allow(bucket, limit, window)
            if not allowed:
                headers = {"Retry-After": str(retry_after), "Cache-Control": "no-store"}
                origin = request.headers.get("origin")
                if request.url.path.startswith("/addons/"):
                    headers["Access-Control-Allow-Origin"] = "*"
                elif origin and origin.rstrip("/") in origins:
                    headers["Access-Control-Allow-Origin"] = origin
                    headers["Vary"] = "Origin"
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Too many requests. Please wait a moment and try again."},
                    headers=headers,
                )
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        """Send browser security headers on every response."""
        response = await call_next(request)
        path = request.url.path
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        docs = path in {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}
        if not docs and not path.startswith("/s/"):
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Content-Security-Policy", API_CSP)
        forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        secure = request.url.scheme == "https" or forwarded == "https" or bool(app.state.force_secure_cookie)
        if secure:
            response.headers.setdefault("Strict-Transport-Security", HSTS)
        return response

    app.include_router(health_router, prefix="/api")
    app.include_router(version_router, prefix="/api")
    app.include_router(auth_router, prefix="/api")
    app.include_router(admin_router, prefix="/api")
    app.include_router(backup_router, prefix="/api")
    app.include_router(backend_deploy_router, prefix="/api")
    app.include_router(fix_proposals_router, prefix="/api")
    app.include_router(push_router, prefix="/api")
    app.include_router(chat_router, prefix="/api")
    app.include_router(knowledge_router, prefix="/api")
    app.include_router(threads_router, prefix="/api")
    app.include_router(email_router, prefix="/api")
    app.include_router(leaderboard_router, prefix="/api")
    app.include_router(research_router, prefix="/api")
    app.include_router(briefing_router, prefix="/api")
    app.include_router(router_api_router, prefix="/api")
    app.include_router(openai_compat_router)
    app.include_router(status_router, prefix="/api")
    app.include_router(calls_router, prefix="/api")
    app.include_router(client_addons_router, prefix="/api")
    app.include_router(voice_router, prefix="/api")
    app.include_router(reels_router, prefix="/api")
    app.include_router(ledger_router, prefix="/api")
    app.include_router(business_router, prefix="/api")
    app.include_router(autonomy_router, prefix="/api")
    app.include_router(swarm_router, prefix="/api")
    app.include_router(best_self_router, prefix="/api")
    app.include_router(memory_brain_router, prefix="/api")
    app.include_router(design_skill_router, prefix="/api")
    app.include_router(study_router, prefix="/api")
    app.include_router(brand_kits_router, prefix="/api")
    app.include_router(plugins_router, prefix="/api")
    app.include_router(phone_router, prefix="/api")
    app.include_router(local_runner_router, prefix="/api")
    app.include_router(connectors_router, prefix="/api")
    app.include_router(service_connections_router, prefix="/api")
    app.include_router(home_router, prefix="/api")
    app.include_router(dials_router, prefix="/api")
    app.include_router(music_router, prefix="/api")
    app.include_router(tools_router, prefix="/api")
    app.include_router(ultron_router, prefix="/api")
    app.include_router(visits_router, prefix="/api")
    app.include_router(visits_public_router, prefix="/api")
    app.include_router(control_room_router, prefix="/api")
    app.include_router(undo_router, prefix="/api")
    app.include_router(researcher_router, prefix="/api")
    app.include_router(quotes_router, prefix="/api")
    app.include_router(builder_router, prefix="/api")
    app.include_router(built_sites_router, prefix="/api")
    app.include_router(personal_router, prefix="/api")
    app.include_router(partners_router, prefix="/api")
    app.include_router(pastes_router, prefix="/api")
    app.include_router(pipeline_router, prefix="/api")
    app.include_router(jobs_router, prefix="/api")
    app.include_router(runs_router, prefix="/api")
    app.include_router(improvements_router, prefix="/api")
    app.include_router(browser_actions_router, prefix="/api")
    app.include_router(assistant_router, prefix="/api")
    app.include_router(local_ai_router, prefix="/api")
    app.include_router(websites_router, prefix="/api")
    app.include_router(finder_router, prefix="/api")
    app.include_router(built_sites_public_router)
    app.include_router(client_addons_public_router)
    app.include_router(voice_public_router)
    # Record the same unique path count the version route reports.
    app.state.route_count = len(app.openapi().get("paths", {}))
    return app


app = create_app()
