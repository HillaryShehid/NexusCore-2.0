"""Research API.

The lead finder below comes from OpenStreetMap (free, keyless) and checks each
website directly. The notes routes ask the connected model one question and
save only the source URLs that appear in its answer, so a source is never made
up by the app.
"""

from __future__ import annotations

import re
from functools import lru_cache
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.api.chat import get_gateway
from app.core.config import settings
from app.services.model_gateway import ModelGateway, ProviderError
from app.services.overpass import OverpassError
from app.services.research_notes_store import ResearchNoteStore
from app.services.researcher import research_leads

URL_PATTERN = re.compile(r"https?://[^\s<>\"']+")


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    tags=["research"],
    dependencies=[Depends(get_current_user), Depends(_no_store)],
)


class ResearchRequest(BaseModel):
    city: str = Field(min_length=2, max_length=80)
    niche: str = Field(min_length=2, max_length=60)
    limit: int = Field(default=10, ge=1, le=25)


class LeadOut(BaseModel):
    name: str
    website: str | None = None
    phone: str | None = None
    address: str | None = None
    score: int
    problems: list[str]
    source: str


class ResearchResponse(BaseModel):
    city: str
    niche: str
    found: int
    leads: list[LeadOut]


@router.post("/research", response_model=ResearchResponse)
def find_leads(payload: ResearchRequest) -> ResearchResponse:
    city = payload.city.strip()
    niche = payload.niche.strip()
    try:
        leads, found = research_leads(city, niche, limit=payload.limit)
    except OverpassError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return ResearchResponse(
        city=city,
        niche=niche,
        found=found,
        leads=[
            LeadOut(
                name=lead.name,
                website=lead.website,
                phone=lead.phone,
                address=lead.address,
                score=lead.score,
                problems=list(lead.problems),
                source=lead.source,
            )
            for lead in leads
        ],
    )


@lru_cache(maxsize=4)
def _notes_for(path: str) -> ResearchNoteStore:
    return ResearchNoteStore(path)


def get_research_note_store() -> ResearchNoteStore:
    return _notes_for(settings.database_path)


class ResearchSourceOut(BaseModel):
    title: str
    url: str


class ResearchNoteOut(BaseModel):
    id: str
    question: str
    answer: str
    sources: list[ResearchSourceOut]
    created_at: str
    updated_at: str


class ResearchNoteCreate(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


def extract_sources(answer: str) -> list[dict[str, str]]:
    """Return only full http(s) URLs that the model actually wrote."""
    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in URL_PATTERN.finditer(answer):
        url = match.group(0).rstrip(".,;:!?)]}*`")
        if url in seen:
            continue
        seen.add(url)
        hostname = urlparse(url).hostname or url
        sources.append({"title": hostname, "url": url})
    return sources


def _question_prompt(question: str) -> str:
    return (
        "Answer this question for a saved research note. Be direct and only state "
        "what you can support. If you include a source, write its full http(s) URL "
        "on its own line. Never invent a source. If you have no source, do not add "
        f"one.\n\nQuestion: {question}"
    )


@router.get("/research/notes", response_model=list[ResearchNoteOut])
def list_research_notes(
    q: str = Query(default="", max_length=200),
    store: ResearchNoteStore = Depends(get_research_note_store),
    user: AuthUser = Depends(get_current_user),
) -> list[ResearchNoteOut]:
    return [
        ResearchNoteOut(**note) for note in store.list_notes(user.id, query=q)
    ]


@router.post("/research/notes", response_model=ResearchNoteOut, status_code=201)
def ask_research_note(
    payload: ResearchNoteCreate,
    store: ResearchNoteStore = Depends(get_research_note_store),
    gateway: ModelGateway = Depends(get_gateway),
    user: AuthUser = Depends(get_current_user),
) -> ResearchNoteOut:
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Write a question first.")
    try:
        reply = gateway.reply(
            [{"role": "user", "content": _question_prompt(question)}]
        )
    except ProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if reply.is_mock:
        raise HTTPException(
            status_code=503,
            detail=(
                "No model is connected, so no answer was saved. Add a provider key "
                "in NexusRoute and ask again."
            ),
        )
    answer = reply.text.strip()
    if not answer:
        raise HTTPException(
            status_code=503,
            detail="The model returned no answer, so nothing was saved.",
        )

    try:
        note = store.add_note(
            user.id,
            question,
            answer,
            extract_sources(answer),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ResearchNoteOut(**note)


@router.delete("/research/notes/{note_id}", status_code=204)
def delete_research_note(
    note_id: str,
    store: ResearchNoteStore = Depends(get_research_note_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    try:
        store.delete_note(note_id, user.id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
