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
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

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


UNSUBSCRIBE_LINE = (
    'If you\'d rather not hear from me again, reply "unsubscribe" and I won\'t email you again.'
)


@dataclass(frozen=True)
class Lead:
    name: str
    website: str | None
    phone: str | None
    address: str | None
    score: int
    problems: tuple[str, ...]
    source: str
    category: str = ""
    email: str | None = None
    socials: dict[str, str] = field(default_factory=dict)
    offerings: tuple[str, ...] = ()
    description: str | None = None
    source_url: str = ""
    website_status: str = "none"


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


def _website_status(business: Business, report: SiteReport | None, problems: list[str]) -> str:
    if business.website is None:
        return "none"
    if report is None or not report.reachable:
        return "needs_work"
    if any("unchanged since" in item for item in problems):
        return "old"
    if problems:
        return "needs_work"
    return "none"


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
        category=business.category,
        email=business.email,
        socials=dict(business.socials),
        offerings=tuple(business.offerings),
        description=business.description,
        source_url=business.source_url,
        website_status=_website_status(business, report, problems),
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

    if len(leads) >= limit:
        # No-website businesses always outrank weak websites, so skip the
        # slower website checks when the requested number is already filled.
        leads.sort(key=lambda lead: (-lead.score, lead.name.casefold()))
        return leads[:limit], len(businesses)

    if to_check:
        websites = [business.website or "" for business in to_check]
        with ThreadPoolExecutor(max_workers=CHECK_WORKERS) as pool:
            reports = list(pool.map(check_site, websites))
        for business, report in zip(to_check, reports, strict=True):
            leads.append(_lead(business, report, year))

    leads.sort(key=lambda lead: (-lead.score, lead.name.casefold()))
    return leads[:limit], len(businesses)


def _source_links(lead: Lead) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    if lead.source_url:
        links.append({"label": "OpenStreetMap listing", "url": lead.source_url})
    if lead.website:
        links.append({"label": "Website", "url": lead.website})
    for platform, url in lead.socials.items():
        if url:
            links.append({"label": platform.capitalize(), "url": url})
    return links


def _fact_sentence(lead: Lead) -> str:
    problems = list(lead.problems)
    if "No website listed" in problems:
        if lead.socials:
            platforms = ", ".join(sorted(lead.socials))
            return f"I couldn't find a website for you online, only your {platforms} page."
        return "I couldn't find a website for you online."
    if "Website does not load" in problems and lead.website:
        return f"I tried your website ({lead.website}) and it didn't load."
    details: list[str] = []
    if "No secure (https) address" in problems and lead.website:
        details.append(f"your website ({lead.website}) doesn't use a secure https address")
    if "Not built for phones" in problems and lead.website:
        details.append(f"your website ({lead.website}) isn't built for phones")
    for problem in problems:
        if problem.startswith("Looks unchanged since"):
            details.append(f"your website ({lead.website}) {problem[0].lower() + problem[1:]}")
    if details:
        return "I noticed " + ", and ".join(details) + "."
    return "I noticed a few things about your online presence that could be easier for customers to find."


def suggested_email(lead: Lead, city: str, niche: str) -> tuple[str, str]:
    """Write a short personal email using only facts from the public profile."""
    place = (city or "").strip()
    subject = f"Quick question about {lead.name}"
    if place:
        subject = f"Quick question about {lead.name} in {place}"
    intro = f"I came across {lead.name}"
    if lead.address:
        intro += f" at {lead.address}"
    elif place:
        intro += f" in {place}"
    if niche:
        intro += f" while looking at {niche} in {place or 'your area'}"
    body = (
        "Hi there,\n\n"
        f"{intro}. {_fact_sentence(lead)}\n\n"
        "I build simple, mobile-friendly websites for local businesses. If you'd "
        "like a hand getting a clear site online, reply to this email and I'll "
        "send a few ideas.\n\n"
        f"{UNSUBSCRIBE_LINE}\n\n"
        "HillaryShehid\n"
        "tzhhmsites"
    )
    return subject[:160], body


def build_profile(lead: Lead, city: str, niche: str) -> dict[str, Any]:
    """Build the public-fact profile and suggested email for one lead."""
    missing = list(lead.problems)
    if not lead.email:
        missing.append("No public email listed")
    if not lead.socials:
        missing.append("No social profile listed")
    subject, body = suggested_email(lead, city, niche)
    profile = {
        "name": lead.name,
        "category": lead.category or "Local business",
        "address": lead.address or "",
        "area": city,
        "phone": lead.phone or "",
        "email": lead.email or "",
        "website": lead.website or "",
        "website_status": lead.website_status,
        "socials": dict(lead.socials),
        "what_they_offer": list(lead.offerings),
        "description": lead.description or "",
        "missing_online": missing,
        "source_links": _source_links(lead),
        "source": lead.source,
        "source_url": lead.source_url,
        "score": lead.score,
        "problems": list(lead.problems),
        "niche": niche,
        "place": city,
        "suggested_email": lead.email or "",
        "suggested_email_subject": subject,
        "suggested_email_body": body,
    }
    return profile
