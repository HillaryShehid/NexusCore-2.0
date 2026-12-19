"""Overpass / OpenStreetMap lookups.

Lead research starts with real, checkable business records. Both services here
are free and need no key, which is the point: every lead must be something Hilal
can click and verify, not a model's guess at what businesses exist.

Two details learned the hard way against the live service:

* Overpass queries by *area name* are slow enough to time out on public servers.
  Geocoding the city first (Nominatim) and querying by bounding box is fast.
* Public Overpass instances differ. The main one rate-limits and sometimes
  refuses requests outright, so several mirrors are tried in order.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Sequence
from urllib.parse import urlparse

import httpx

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)
GEOCODE_TIMEOUT = 20.0
# A city-sized query can legitimately take this long on a busy public mirror.
MIRROR_TIMEOUT = 40.0
MAX_CANDIDATES = 200
USER_AGENT = "NexusCore/0.1 (local lead research)"


class OverpassError(RuntimeError):
    """The free map data could not be reached, understood or found."""


@dataclass(frozen=True)
class Area:
    """A resolved place. bbox is (south, west, north, east), as Overpass wants."""

    name: str
    bbox: tuple[float, float, float, float]


@dataclass(frozen=True)
class Business:
    name: str
    website: str | None
    phone: str | None
    address: str | None
    osm: str
    category: str = ""
    email: str | None = None
    socials: dict[str, str] = field(default_factory=dict)
    offerings: tuple[str, ...] = ()
    description: str | None = None
    source_url: str = ""
    emails: tuple[str, ...] = ()
    phones: tuple[str, ...] = ()
    owner_name: str | None = None


def _clean(value: str) -> str:
    """Strip characters that would break out of an Overpass regex literal."""
    return re.sub(r'["\\\n]', "", value).strip()


def geocode_city(city: str, *, timeout: float = GEOCODE_TIMEOUT) -> Area:
    place = city.strip()
    if not place:
        raise OverpassError("Give a city to search in.")

    params = {"q": place, "format": "json", "limit": 1}
    try:
        response = httpx.get(
            NOMINATIM_URL,
            params=params,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
        )
        response.raise_for_status()
        results = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise OverpassError(
            "Could not reach the free OpenStreetMap place lookup. "
            "Check the internet connection and try again in a minute."
        ) from exc

    if not isinstance(results, list) or not results:
        raise OverpassError(
            f'Could not find a place called "{place}". Try adding the province or country.'
        )

    first = results[0] if isinstance(results[0], dict) else {}
    box = first.get("boundingbox") or []
    try:
        south, north, west, east = (float(value) for value in box[:4])
    except (TypeError, ValueError) as exc:
        raise OverpassError(f'"{place}" did not come back with an area to search.') from exc

    return Area(
        name=str(first.get("display_name") or place),
        bbox=(south, west, north, east),
    )


def _search_pattern(niche: str) -> str:
    """Match the niche as written and its common singular form."""
    term = _clean(niche)
    lowered = term.lower()
    singular = ""
    if lowered.endswith("ies") and len(lowered) > 3:
        singular = term[:-3] + "y"
    elif lowered.endswith("s") and not lowered.endswith("ss") and len(lowered) > 2:
        singular = term[:-1]
    if singular and singular.lower() != lowered:
        return f"{term}|{singular}"
    return term


def build_query(bbox: tuple[float, float, float, float], niche: str) -> str:
    south, west, north, east = bbox
    term = _search_pattern(niche)
    box = f"({south:.4f},{west:.4f},{north:.4f},{east:.4f})"
    return (
        "[out:json][timeout:25];\n"
        "(\n"
        f'  nwr["name"~"{term}",i]{box};\n'
        f'  nwr["shop"~"{term}",i]{box};\n'
        f'  nwr["amenity"~"{term}",i]{box};\n'
        f'  nwr["cuisine"~"{term}",i]{box};\n'
        f'  nwr["craft"~"{term}",i]{box};\n'
        ");\n"
        f"out tags center {MAX_CANDIDATES};"
    )


def _website(value: str | None) -> str | None:
    if not value:
        return None
    url = value.strip()
    if not url or url.lower().startswith("mailto:"):
        return None
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = f"https://{url.lstrip('/')}"
    return url


def _address(tags: dict[str, Any]) -> str | None:
    street = " ".join(
        part for part in (tags.get("addr:housenumber"), tags.get("addr:street")) if part
    )
    pieces = [part for part in (street, tags.get("addr:city")) if part]
    return ", ".join(pieces) or None


def _phones(tags: dict[str, Any]) -> tuple[str, ...]:
    phones: list[str] = []
    for key in ("phone", "contact:phone", "contact:mobile", "mobile"):
        raw = tags.get(key)
        if not raw:
            continue
        for part in re.split(r"[;,]", str(raw)):
            cleaned = part.strip()
            if cleaned and cleaned not in phones:
                phones.append(cleaned)
    return tuple(phones[:5])


def _phone(tags: dict[str, Any]) -> str | None:
    phones = _phones(tags)
    return phones[0] if phones else None


_EMAIL_PATTERN = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
_SOCIAL_HOSTS = {
    "facebook.com": "facebook",
    "www.facebook.com": "facebook",
    "m.facebook.com": "facebook",
    "instagram.com": "instagram",
    "www.instagram.com": "instagram",
    "linktr.ee": "linktree",
    "www.linktr.ee": "linktree",
    "tiktok.com": "tiktok",
    "www.tiktok.com": "tiktok",
    "twitter.com": "twitter",
    "x.com": "twitter",
    "www.twitter.com": "twitter",
}


def _emails(tags: dict[str, Any]) -> tuple[str, ...]:
    emails: list[str] = []
    for key in ("email", "contact:email"):
        raw = tags.get(key)
        if not raw:
            continue
        for part in re.split(r"[;,]", str(raw)):
            cleaned = part.strip().lower()
            if cleaned.startswith("mailto:"):
                cleaned = cleaned[7:].strip()
            if _EMAIL_PATTERN.match(cleaned) and cleaned not in emails:
                emails.append(cleaned)
    return tuple(emails[:5])


def _email(tags: dict[str, Any]) -> str | None:
    emails = _emails(tags)
    return emails[0] if emails else None


def _social_url(value: Any) -> str | None:
    if not value:
        return None
    url = str(value).strip()
    if not url:
        return None
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = f"https://{url.lstrip('/')}"
    return url


def _socials(tags: dict[str, Any]) -> dict[str, str]:
    socials: dict[str, str] = {}
    for key, tag_names in (
        ("instagram", ("contact:instagram", "instagram")),
        ("facebook", ("contact:facebook", "facebook")),
        ("google", ("contact:google", "google")),
        ("twitter", ("contact:twitter", "twitter")),
        ("tiktok", ("contact:tiktok", "tiktok")),
    ):
        for tag in tag_names:
            url = _social_url(tags.get(tag))
            if url:
                socials[key] = url
                break
    for key, tag_names in (
        ("youtube", ("contact:youtube", "youtube")),
        ("linkedin", ("contact:linkedin", "linkedin")),
        ("whatsapp", ("contact:whatsapp", "whatsapp")),
    ):
        for tag in tag_names:
            url = _social_url(tags.get(tag))
            if url:
                socials[key] = url
                break
    return socials


def _owner_name(tags: dict[str, Any]) -> str | None:
    for key in ("owner", "contact:person", "operator"):
        value = tags.get(key)
        if value and str(value).strip():
            return " ".join(str(value).split())[:120]
    return None


def _humanize(value: Any) -> str:
    cleaned = " ".join(str(value or "").replace("_", " ").replace(";", ", ").split())
    return cleaned[:1].upper() + cleaned[1:] if cleaned else ""


def _category(tags: dict[str, Any]) -> str:
    for key in ("shop", "amenity", "office", "tourism", "leisure", "healthcare", "craft"):
        value = tags.get(key)
        if value and str(value).strip():
            return _humanize(value)
    cuisine = tags.get("cuisine")
    if cuisine and str(cuisine).strip():
        return _humanize(str(cuisine).split(";")[0])
    return ""


def _offerings(tags: dict[str, Any]) -> tuple[str, ...]:
    """Collect only facts that are written in the public map tags."""
    items: list[str] = []
    seen: set[str] = set()

    def add(label: str, value: Any) -> None:
        cleaned = " ".join(str(value or "").replace("_", " ").split())
        if not cleaned:
            return
        text = f"{label}: {cleaned}" if label else cleaned
        key = text.casefold()
        if key in seen:
            return
        seen.add(key)
        items.append(text[:240])

    description = tags.get("description")
    if description:
        add("", description)
    for tag, label in (
        ("cuisine", "Cuisine"),
        ("products", "Products"),
        ("services", "Services"),
        ("craft", "Craft"),
        ("specialty", "Specialty"),
        ("opening_hours", "Hours"),
    ):
        if tags.get(tag):
            add(label, tags.get(tag))
    for tag, label in (
        ("takeaway", "Takeaway"),
        ("delivery", "Delivery"),
        ("outdoor_seating", "Outdoor seating"),
        ("wheelchair", "Wheelchair access"),
    ):
        value = str(tags.get(tag) or "").strip().lower()
        if value in {"yes", "true", "1"}:
            add("", label)
    return tuple(items)


def _source_url(osm: str) -> str:
    kind, _, ident = osm.partition("/")
    if kind in {"node", "way", "relation"} and ident:
        return f"https://www.openstreetmap.org/{kind}/{ident}"
    return "https://www.openstreetmap.org/"


def parse_businesses(payload: Any) -> list[Business]:
    elements = payload.get("elements") if isinstance(payload, dict) else None
    if not isinstance(elements, list):
        return []

    businesses: list[Business] = []
    for element in elements:
        if not isinstance(element, dict):
            continue
        tags = element.get("tags")
        if not isinstance(tags, dict):
            continue
        name = " ".join(str(tags.get("name", "")).split())
        if not name:
            continue
        osm = f"{element.get('type', 'node')}/{element.get('id', '')}"
        website = _website(tags.get("website") or tags.get("contact:website"))
        socials = _socials(tags)
        emails = _emails(tags)
        phones = _phones(tags)
        # A Facebook or Instagram page is a social profile, not a real website.
        if website:
            host = (urlparse(website).hostname or "").lower()
            platform = _SOCIAL_HOSTS.get(host)
            if platform:
                socials.setdefault(platform, website)
                website = None
        businesses.append(
            Business(
                name=name,
                website=website,
                phone=phones[0] if phones else None,
                address=_address(tags),
                osm=osm,
                category=_category(tags),
                email=emails[0] if emails else None,
                socials=socials,
                offerings=_offerings(tags),
                description=str(tags.get("description") or "").strip() or None,
                source_url=_source_url(osm),
                emails=emails,
                phones=phones,
                owner_name=_owner_name(tags),
            )
        )
    return businesses


def _ask_mirror(url: str, query: str, timeout: float) -> list[Business] | None:
    """One attempt. None means "this mirror did not give usable data"."""
    try:
        response = httpx.post(
            url,
            data={"data": query},
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
        )
        if response.status_code != 200:
            return None
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        return None

    # Overpass reports "query timed out" or "out of memory" in a remark while
    # still answering 200. That is incomplete data, so try another mirror.
    if not isinstance(payload, dict) or payload.get("remark"):
        return None
    return parse_businesses(payload)


def _nominatim_businesses(city: str, niche: str, *, timeout: float = GEOCODE_TIMEOUT) -> list[Business]:
    """Fallback public search through Nominatim when Overpass is busy."""
    params = {
        "q": f"{niche.strip()} in {city.strip()}",
        "format": "jsonv2",
        "addressdetails": 1,
        "extratags": 1,
        "namedetails": 1,
        "limit": 50,
    }
    try:
        response = httpx.get(
            NOMINATIM_URL,
            params=params,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
        )
        response.raise_for_status()
        results = response.json()
    except (httpx.HTTPError, ValueError):
        return []
    if not isinstance(results, list):
        return []
    elements: list[dict[str, Any]] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        category = str(item.get("category") or "").strip().lower()
        kind = str(item.get("type") or "").strip().lower()
        if category in {"boundary", "place", "highway", "railway", "waterway", "natural"}:
            continue
        if category not in {
            "shop",
            "amenity",
            "office",
            "tourism",
            "leisure",
            "healthcare",
            "craft",
            "cuisine",
            "catering",
        }:
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            namedetails = item.get("namedetails")
            if isinstance(namedetails, dict):
                name = str(namedetails.get("name") or "").strip()
        if not name:
            continue
        extratags = item.get("extratags") if isinstance(item.get("extratags"), dict) else {}
        address = item.get("address") if isinstance(item.get("address"), dict) else {}
        tags: dict[str, Any] = {"name": name}
        if category in {"shop", "amenity", "office", "tourism", "leisure", "healthcare", "craft"}:
            tags[category] = kind
        elif category == "cuisine":
            tags["cuisine"] = kind
        elif category == "catering":
            tags["amenity"] = "cafe"
        for key, value in extratags.items():
            if value is not None and str(value).strip():
                tags[str(key)] = value
        for tag, source_key in (
            ("addr:housenumber", "house_number"),
            ("addr:street", "road"),
            ("addr:city", "city"),
        ):
            if address.get(source_key):
                tags[tag] = address[source_key]
        if not tags.get("addr:street") and item.get("display_name"):
            tags["addr:street"] = str(item["display_name"]).split(",")[0].strip()
        osm_type = str(item.get("osm_type") or "node")
        osm_id = str(item.get("osm_id") or "")
        if not osm_id:
            continue
        elements.append(
            {
                "type": osm_type,
                "id": osm_id,
                "tags": tags,
            }
        )
    return parse_businesses({"elements": elements})


def fetch_businesses(
    city: str,
    niche: str,
    *,
    urls: Sequence[str] = OVERPASS_URLS,
    timeout: float = MIRROR_TIMEOUT,
) -> list[Business]:
    query = build_query(geocode_city(city).bbox, niche)
    overpass_answered = False
    for url in urls:
        businesses = _ask_mirror(url, query, timeout)
        if businesses is not None:
            overpass_answered = True
            if businesses:
                return businesses
            break

    fallback = _nominatim_businesses(city, niche)
    if fallback:
        return fallback
    if overpass_answered:
        return []
    raise OverpassError(
        "None of the free OpenStreetMap (Overpass) servers answered just now. "
        "They rate-limit heavily; wait a minute and try again."
    )
