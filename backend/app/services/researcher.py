"""Researcher: turn a city and a niche into callable leads.

The order of operations is the whole point. Data first (OpenStreetMap), observed
site problems second (direct checks), contact detail collection third (the
business website, map listing, public social pages and keyless web search),
ranking last. No model is asked what businesses exist, so nothing here can be
invented: every lead is a name, a contact route and a URL Hilal can verify in
one click.

A business with no website listed outranks every other lead, because that is
the one sale you never have to argue about.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

from app.services.contact_finder import ContactDetails, find_contacts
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
ENRICH_WORKERS = 6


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
    emails: tuple[str, ...] = ()
    phones: tuple[str, ...] = ()
    contact_form_url: str = ""
    contact_page_url: str = ""
    owner_name: str = ""
    discovered_websites: tuple[str, ...] = ()
    homepage_html: str = field(default="", repr=False, compare=False)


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


def _lead(
    business: Business,
    report: SiteReport | None,
    current_year: int,
    contacts: ContactDetails | None = None,
) -> Lead:
    score, base_problems = score_lead(business, report, current_year)
    problems = list(base_problems)
    emails = tuple(
        dict.fromkeys(
            item
            for item in (
                *((contacts.emails if contacts else ())),
                business.email,
            )
            if item
        )
    )
    phones = tuple(
        dict.fromkeys(
            item
            for item in (
                *((contacts.phones if contacts else ())),
                business.phone,
            )
            if item
        )
    )
    socials = {**business.socials, **((contacts.socials if contacts else {}))}
    website = business.website
    website_status = _website_status(business, report, problems)
    discovered = tuple(contacts.websites) if contacts else ()
    if not website and discovered:
        website = discovered[0]
        website_status = "found"
        problems = [
            "No website linked in public listing" if item == "No website listed" else item
            for item in problems
        ]
    return Lead(
        name=business.name,
        website=website,
        phone=phones[0] if phones else business.phone,
        address=business.address or (contacts.address if contacts and contacts.address else None),
        score=score,
        problems=tuple(problems),
        source=business.osm,
        category=business.category,
        email=emails[0] if emails else None,
        socials=socials,
        offerings=tuple(business.offerings),
        description=business.description,
        source_url=business.source_url,
        website_status=website_status,
        emails=emails,
        phones=phones,
        contact_form_url=contacts.contact_form_url if contacts else "",
        contact_page_url=contacts.contact_page_url if contacts else "",
        owner_name=(contacts.owner_name if contacts and contacts.owner_name else business.owner_name or ""),
        discovered_websites=discovered,
        homepage_html=report.html if report and report.reachable else "",
    )


def _enrich_lead(lead: Lead, city: str, niche: str) -> Lead:
    """Collect every public contact route for one lead. Never raises."""
    try:
        contacts = find_contacts(
            lead.name,
            website=lead.website,
            emails=lead.emails or ((lead.email,) if lead.email else ()),
            phones=lead.phones or ((lead.phone,) if lead.phone else ()),
            address=lead.address,
            city=city,
            niche=niche,
            socials=lead.socials,
            homepage_html=lead.homepage_html,
        )
    except Exception:  # noqa: BLE001 - a failed lookup must not drop the lead
        return lead
    emails = tuple(
        dict.fromkeys(
            item
            for item in (*contacts.emails, *lead.emails, *((lead.email,) if lead.email else ()))
            if item
        )
    )
    phones = tuple(
        dict.fromkeys(
            item
            for item in (*contacts.phones, *lead.phones, *((lead.phone,) if lead.phone else ()))
            if item
        )
    )
    socials = {**lead.socials, **contacts.socials}
    website = lead.website
    website_status = lead.website_status
    problems = tuple(lead.problems)
    discovered = contacts.websites or lead.discovered_websites
    if not website and discovered:
        website = discovered[0]
        website_status = "found"
        problems = tuple(
            "No website linked in public listing" if item == "No website listed" else item
            for item in problems
        )
    return replace(
        lead,
        website=website,
        website_status=website_status,
        email=emails[0] if emails else lead.email,
        phone=phones[0] if phones else lead.phone,
        address=lead.address or contacts.address or None,
        problems=problems,
        socials=socials,
        emails=emails,
        phones=phones,
        contact_form_url=contacts.contact_form_url or lead.contact_form_url,
        contact_page_url=contacts.contact_page_url or lead.contact_page_url,
        owner_name=contacts.owner_name or lead.owner_name,
        discovered_websites=discovered,
        homepage_html="",
    )


def enrich_lead_contacts(lead: Lead, city: str, niche: str) -> Lead:
    """Public entry point for collecting contact details for one lead."""
    return _enrich_lead(lead, city, niche)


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

    if len(leads) < limit and to_check:
        websites = [business.website or "" for business in to_check]
        with ThreadPoolExecutor(max_workers=CHECK_WORKERS) as pool:
            reports = list(pool.map(check_site, websites))
        for business, report in zip(to_check, reports, strict=True):
            leads.append(_lead(business, report, year))

    leads.sort(key=lambda lead: (-lead.score, lead.name.casefold()))
    top = leads[: max(0, limit)]
    if top:
        with ThreadPoolExecutor(max_workers=min(ENRICH_WORKERS, len(top))) as pool:
            enriched = list(pool.map(lambda lead: _enrich_lead(lead, city, niche), top))
        leads = [*enriched, *leads[len(top) :]]
        leads.sort(key=lambda lead: (-lead.score, lead.name.casefold()))
    return leads[:limit], len(businesses)


def best_contact_method(lead: Lead) -> str:
    """Pick the first route that can carry a real message to this business."""
    if lead.email:
        return "email"
    if lead.contact_form_url or lead.contact_page_url:
        return "contact_form"
    if lead.phone:
        return "phone"
    if lead.socials:
        return "social"
    if lead.website:
        return "website"
    return "none"


def _contact_links(lead: Lead) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(label: str, url: str | None) -> None:
        cleaned = str(url or "").strip()
        if not cleaned or cleaned in seen:
            return
        seen.add(cleaned)
        links.append({"label": label, "url": cleaned})

    if lead.contact_form_url:
        add("Contact form", lead.contact_form_url)
    elif lead.contact_page_url:
        add("Contact page", lead.contact_page_url)
    if lead.website:
        add("Website", lead.website)
    for url in lead.discovered_websites:
        if url != lead.website:
            add("Website found", url)
    for platform, url in lead.socials.items():
        if url:
            add(platform.capitalize(), url)
    return links


def _source_links(lead: Lead) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(label: str, url: str | None) -> None:
        cleaned = str(url or "").strip()
        if not cleaned or cleaned in seen:
            return
        seen.add(cleaned)
        links.append({"label": label, "url": cleaned})

    if lead.source_url:
        add("OpenStreetMap listing", lead.source_url)
    for item in _contact_links(lead):
        add(item["label"], item["url"])
    return links


def _fact_sentence(lead: Lead) -> str:
    problems = list(lead.problems)
    if "No website listed" in problems:
        if lead.socials and not lead.website:
            platforms = ", ".join(sorted(lead.socials))
            return f"I couldn't find a website for you online, only your {platforms} page."
        return "I couldn't find a website for you online."
    if any(item.startswith("No website linked") for item in problems) and lead.website:
        return (
            f"I found your website ({lead.website}), but it wasn't linked from your "
            "public map listing."
        )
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
        "Hilal Shahid\n"
        "TZHHMsites"
    )
    return subject[:160], body


def build_profile(lead: Lead, city: str, niche: str) -> dict[str, Any]:
    """Build the public-fact profile and suggested email for one lead."""
    emails = list(lead.emails or ((lead.email,) if lead.email else ()))
    phones = list(lead.phones or ((lead.phone,) if lead.phone else ()))
    primary_email = lead.email or (emails[0] if emails else "")
    primary_phone = lead.phone or (phones[0] if phones else "")
    missing = list(lead.problems)
    if not primary_email:
        missing.append("No public email listed")
    if not lead.socials:
        missing.append("No social profile listed")
    subject, body = suggested_email(lead, city, niche)
    method = best_contact_method(lead)
    profile = {
        "name": lead.name,
        "category": lead.category or "Local business",
        "address": lead.address or "",
        "area": city,
        "phone": primary_phone or "",
        "contact_person": lead.owner_name or "",
        "fix_note": "; ".join(
            [item for item in missing if str(item).strip()]
        ),
        "phones": phones,
        "email": primary_email or "",
        "emails": emails[:10],
        "website": lead.website or "",
        "discovered_websites": list(lead.discovered_websites),
        "website_status": lead.website_status,
        "socials": dict(lead.socials),
        "contact_form_url": lead.contact_form_url,
        "contact_page_url": lead.contact_page_url,
        "contact_links": _contact_links(lead),
        "owner_name": lead.owner_name,
        "best_contact_method": method,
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
        "suggested_email": primary_email,
        "suggested_email_subject": subject,
        "suggested_email_body": body,
    }
    return profile


def lead_from_record(record: dict[str, Any]) -> Lead:
    """Rebuild a Lead from a stored Researcher row for a fresh contact lookup."""
    profile = record.get("profile") if isinstance(record.get("profile"), dict) else {}
    socials = record.get("socials") if isinstance(record.get("socials"), dict) else {}
    if not socials:
        raw_socials = profile.get("socials")
        socials = raw_socials if isinstance(raw_socials, dict) else {}
    emails = record.get("emails") if isinstance(record.get("emails"), list) else []
    if not emails:
        raw_emails = profile.get("emails")
        if isinstance(raw_emails, list):
            emails = raw_emails
    if not emails and record.get("email"):
        emails = [str(record["email"])]
    phones = record.get("phones") if isinstance(record.get("phones"), list) else []
    if not phones:
        raw_phones = profile.get("phones")
        if isinstance(raw_phones, list):
            phones = raw_phones
    if not phones and record.get("phone"):
        phones = [str(record["phone"])]
    offerings = record.get("offerings") if isinstance(record.get("offerings"), list) else []
    problems = profile.get("problems") if isinstance(profile.get("problems"), list) else []
    return Lead(
        name=str(record.get("name") or ""),
        website=str(record.get("website") or "") or None,
        phone=str(record.get("phone") or "") or (str(phones[0]) if phones else None),
        address=str(record.get("address") or "") or None,
        score=int(record.get("score") or 0),
        problems=tuple(str(item) for item in problems if str(item).strip()),
        source=str(record.get("source") or ""),
        category=str(record.get("category") or ""),
        email=str(record.get("email") or "") or None,
        socials={str(key): str(value) for key, value in socials.items() if value},
        offerings=tuple(str(item) for item in offerings if str(item).strip()),
        description=str(profile.get("description") or "") or None,
        source_url=str(record.get("source_url") or ""),
        website_status=str(record.get("website_status") or "none"),
        emails=tuple(str(item) for item in emails if str(item).strip()),
        phones=tuple(str(item) for item in phones if str(item).strip()),
        contact_form_url=str(record.get("contact_form_url") or profile.get("contact_form_url") or ""),
        contact_page_url=str(record.get("contact_page_url") or profile.get("contact_page_url") or ""),
        owner_name=str(record.get("owner_name") or profile.get("owner_name") or ""),
        discovered_websites=tuple(
            str(item)
            for item in (
                record.get("discovered_websites")
                or profile.get("discovered_websites")
                or ()
            )
            if str(item).strip()
        ),
    )
