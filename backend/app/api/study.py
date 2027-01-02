"""Study Mode API: explain material, quiz and save stuck points."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.services.chat_documents import MAX_DOCUMENT_CHARS, prepare_document
from app.services.model_gateway import ModelGateway
from app.services.plugins import ensure_plugin_enabled
from app.services.study import (
    STUDY_SYSTEM_PROMPT,
    StudyStore,
    clean_lesson_key,
    normalize_study_plan,
    study_prompt,
)

router = APIRouter(prefix="/study", tags=["study"])
MAX_IMAGE_CHARS = 12_000_000


def _database_path(request: Request) -> str:
    return str(
        getattr(request.app.state, "database_path", None) or settings.database_path
    )


class SessionIn(BaseModel):
    material: str = Field(default="", max_length=40_000)
    image: str | None = Field(default=None, max_length=MAX_IMAGE_CHARS)
    document: str | None = Field(default=None, max_length=MAX_DOCUMENT_CHARS)
    document_name: str | None = Field(default=None, max_length=200)
    image_name: str | None = Field(default=None, max_length=200)
    lesson_key: str = Field(default="python", max_length=60)


class StuckIn(BaseModel):
    step_index: int = Field(default=0, ge=0, le=50)
    topic: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=1000)


class ResolveIn(BaseModel):
    resolved: bool = True


@router.get("/sessions")
def list_study_sessions(
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    store = StudyStore(_database_path(request))
    items = store.list_sessions(user.id)
    return {"items": items, "count": len(items), "lessons": store.lesson_summary(user.id)}


@router.get("/sessions/{session_id}")
def get_study_session(
    session_id: str,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    session = StudyStore(_database_path(request)).get_session(session_id, user.id)
    if session is None:
        raise HTTPException(status_code=404, detail="Study session not found.")
    return session


@router.post("/sessions", status_code=201)
async def create_study_session(
    payload: SessionIn,
    request: Request,
    response: Response,
    gateway: ModelGateway = Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    path = _database_path(request)
    await run_in_threadpool(ensure_plugin_enabled, path, user.id, "study")
    material = (payload.material or "").strip()
    image = (payload.image or "").strip() or None
    document = (payload.document or "").strip() or None
    source_kind = "text"
    source_name = ""
    if document:
        prepared = await run_in_threadpool(
            prepare_document, document, payload.document_name or "document"
        )
        if prepared.get("status") != "ready" or not str(prepared.get("text") or "").strip():
            raise HTTPException(
                status_code=422,
                detail=str(prepared.get("error") or "That file could not be read."),
            )
        material = str(prepared.get("text") or "")
        source_kind = "file"
        source_name = str(prepared.get("name") or payload.document_name or "document")
    elif image:
        source_kind = "image"
        source_name = (payload.image_name or "image").strip()[:200] or "image"
        if not material:
            material = "Read the attached image and explain what it teaches."
    if not material:
        raise HTTPException(
            status_code=422,
            detail="Paste some text or attach an image or file to study.",
        )
    lesson_key = clean_lesson_key(payload.lesson_key)
    prompt = study_prompt(material, lesson_key, source_kind)
    try:
        reply = await run_in_threadpool(
            gateway.reply,
            [{"role": "user", "content": prompt}],
            context=STUDY_SYSTEM_PROMPT,
            image=image,
            skip_examples=True,
        )
    except Exception as exc:  # noqa: BLE001 - keep provider errors plain
        raise HTTPException(
            status_code=503,
            detail=f"Study Mode could not reach the model: {str(exc)[:200]}",
        ) from exc
    parsed = None
    try:
        from app.services.study import _parse_json_object

        parsed = _parse_json_object(str(getattr(reply, "text", "") or ""))
    except Exception:
        parsed = None
    if parsed is None:
        raise HTTPException(
            status_code=502,
            detail="The model did not return a valid study plan. Try again.",
        )
    try:
        plan = normalize_study_plan(parsed)
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    preview_source = material if source_kind != "image" else source_name
    session = await run_in_threadpool(
        StudyStore(path).create_session,
        user.id,
        title=plan["title"],
        source_kind=source_kind,
        source_name=source_name or ("Pasted text" if source_kind == "text" else ""),
        material_preview=preview_source,
        lesson_key=lesson_key,
        steps=plan["steps"],
        terms=plan["terms"],
        diagram=plan["diagram"],
        quiz=plan["quiz"],
    )
    session["model_source"] = str(getattr(reply, "source", "") or "")
    return session


@router.post("/sessions/{session_id}/stuck")
def add_study_stuck(
    session_id: str,
    payload: StuckIn,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    store = StudyStore(_database_path(request))
    try:
        stuck = store.add_stuck(
            user.id,
            session_id,
            step_index=payload.step_index,
            topic=payload.topic,
            note=payload.note,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "stuck": stuck,
        "stuck_open": len([item for item in (store.get_session(session_id, user.id) or {}).get("stuck", []) if not item["resolved"]]),
    }


@router.patch("/stuck/{stuck_id}")
def resolve_study_stuck(
    stuck_id: int,
    payload: ResolveIn,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    updated = StudyStore(_database_path(request)).resolve_stuck(
        stuck_id, user.id, bool(payload.resolved)
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Stuck point not found.")
    return {"stuck": updated}
