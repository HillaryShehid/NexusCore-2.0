"""Researcher: turn a city and a niche into callable leads.

The order of operations is the whole point. Data first (OpenStreetMap), observed
site problems second (direct checks), ranking last. No model is asked what
businesses exist, so nothing here can be invented: every lead is a name, a phone
number and a URL Hilal can verify in one click.

A business with no website listed outranks every other lead, because that is the
one sale you never have to argue about.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone

from app.services.overpass import Business, fetch_businesses
from app.services.site_checks import SiteReport, check_site, is_stale

NO_WEBSITE_SCORE = 90
UNREACHABLE_SCORE = 85
NO_HTTPS_SCORE = 60
NO_MOBILE_SCORE = 50
STALE_SCORE = 30
CURRENT_SITE_SCORE = 5

MAX_CHECKED = 25
CHECK_WORKERS = 6


@dataclass(frozen=True)
class Lead:
    name: str
    website: str | None
    phone: str | None
    address: str | None
    score: int
    problems: tuple[str, ...]
    source: str


def score_lead(
    business: Business, report: SiteReport | None, current_year: int
) -> tuple[int, list[str]]:
    if business.website is None:
        return NO_WEBSITE_SCORE, ["No website listed"]

    if report is None or not report.reachable:
        return UNREACHABLE_SCORE, ["Website does not load"]

    problems: list[str] = []
    score = 0
    if not report.https:
        problems.append("No secure (https) address")
        score += NO_HTTPS_SCORE
    if not report.mobile_viewport:
        problems.append("Not built for phones")
        score += NO_MOBILE_SCORE
    if is_stale(report.last_year, current_year):
        problems.append(f"Looks unchanged since {report.last_year}")
        score += STALE_SCORE

    if not problems:
        return CURRENT_SITE_SCORE, []
    return score, problems


def _lead(business: Business, report: SiteReport | None, current_year: int) -> Lead:
    score, problems = score_lead(business, report, current_year)
    return Lead(
        name=business.name,
        website=business.website,
        phone=business.phone,
        address=business.address,
        score=score,
        problems=tuple(problems),
        source=business.osm,
    )


def _unique(businesses: list[Business]) -> list[Business]:
    seen: set[tuple[str, str]] = set()
    unique: list[Business] = []
    for business in businesses:
        key = (business.name.casefold(), (business.website or "").casefold())
        if key in seen:
            continue
        seen.add(key)
        unique.append(business)
    return unique


def research_leads(
    city: str,
    niche: str,
    *,
    limit: int = 10,
    current_year: int | None = None,
) -> tuple[list[Lead], int]:
    """Return ranked leads plus how many businesses were found in total."""
    year = current_year or datetime.now(timezone.utc).year
    businesses = _unique(fetch_businesses(city, niche))

    leads: list[Lead] = []
    to_check: list[Business] = []
    for business in businesses:
        if business.website is None:
            leads.append(_lead(business, None, year))
        elif len(to_check) < MAX_CHECKED:
            to_check.append(business)

    if to_check:
        websites = [business.website or "" for business in to_check]
        with ThreadPoolExecutor(max_workers=CHECK_WORKERS) as pool:
            reports = list(pool.map(check_site, websites))
        for business, report in zip(to_check, reports, strict=True):
            leads.append(_lead(business, report, year))

    leads.sort(key=lambda lead: (-lead.score, lead.name.casefold()))
    return leads[:limit], len(businesses)
