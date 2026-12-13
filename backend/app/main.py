from fastapi import FastAPI

from app.api.briefing import router as briefing_router
from app.api.calls import router as calls_router
from app.api.chat import router as chat_router
from app.api.health import router as health_router
from app.api.research import router as research_router
from app.api.router_api import router as router_api_router
from app.api.status import router as status_router
from app.core.config import settings

app = FastAPI(title=settings.api_title)
app.include_router(health_router, prefix="/api")
app.include_router(chat_router, prefix="/api")
app.include_router(research_router, prefix="/api")
app.include_router(briefing_router, prefix="/api")
app.include_router(router_api_router, prefix="/api")
app.include_router(status_router, prefix="/api")
app.include_router(calls_router, prefix="/api")
