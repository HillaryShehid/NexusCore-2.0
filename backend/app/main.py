import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.briefing import router as briefing_router
from app.api.calls import router as calls_router
from app.api.chat import router as chat_router
from app.api.health import router as health_router
from app.api.research import router as research_router
from app.api.router_api import router as router_api_router
from app.api.status import router as status_router
from app.core.config import load_allowed_origins, settings
from app.services.reminders import run_reminder_scheduler


def _sync_free_catalog() -> None:
    """Warm the free model catalog without blocking startup."""
    try:
        from app.services.nexus_router import get_key_pool

        get_key_pool().sync_free_catalog()
    except Exception:  # noqa: BLE001 - catalog discovery is best effort
        return


@asynccontextmanager
async def lifespan(_: FastAPI):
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


def create_app(allowed_origins: list[str] | None = None) -> FastAPI:
    """Build the API and allow the browser origins it is given."""
    origins = load_allowed_origins() if allowed_origins is None else allowed_origins
    app = FastAPI(title=settings.api_title, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        max_age=600,
    )
    app.include_router(health_router, prefix="/api")
    app.include_router(chat_router, prefix="/api")
    app.include_router(research_router, prefix="/api")
    app.include_router(briefing_router, prefix="/api")
    app.include_router(router_api_router, prefix="/api")
    app.include_router(status_router, prefix="/api")
    app.include_router(calls_router, prefix="/api")
    return app


app = create_app()
