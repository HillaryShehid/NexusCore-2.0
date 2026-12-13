"""Lead research API.

Businesses come from OpenStreetMap (free, keyless) and each website is checked
directly, so every lead can be verified by clicking it. If the data source is
unreachable the caller gets a 502 and a clear message rather than an empty list
that looks like "no leads exist".
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.auth import get_current_user
from app.services.overpass import OverpassError
from app.services.researcher import research_leads

router = APIRouter(dependencies=[Depends(get_current_user)])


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


@router.post("/research", response_model=ResearchResponse, tags=["research"])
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
