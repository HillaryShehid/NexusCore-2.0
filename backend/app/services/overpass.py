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
from dataclasses import dataclass
from typing import Any, Sequence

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


def build_query(bbox: tuple[float, float, float, float], niche: str) -> str:
    south, west, north, east = bbox
    term = _clean(niche)
    return (
        "[out:json][timeout:25];\n"
        f'nwr["name"~"{term}",i]({south:.4f},{west:.4f},{north:.4f},{east:.4f});\n'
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


def _phone(tags: dict[str, Any]) -> str | None:
    phone = tags.get("phone") or tags.get("contact:phone")
    if not phone:
        return None
    return str(phone).strip() or None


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
        businesses.append(
            Business(
                name=name,
                website=_website(tags.get("website") or tags.get("contact:website")),
                phone=_phone(tags),
                address=_address(tags),
                osm=f"{element.get('type', 'node')}/{element.get('id', '')}",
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


def fetch_businesses(
    city: str,
    niche: str,
    *,
    urls: Sequence[str] = OVERPASS_URLS,
    timeout: float = MIRROR_TIMEOUT,
) -> list[Business]:
    query = build_query(geocode_city(city).bbox, niche)
    for url in urls:
        businesses = _ask_mirror(url, query, timeout)
        if businesses is not None:
            return businesses

    raise OverpassError(
        "None of the free OpenStreetMap (Overpass) servers answered just now. "
        "They rate-limit heavily; wait a minute and try again."
    )
