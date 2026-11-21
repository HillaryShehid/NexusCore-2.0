"""Checks against a business's own website.

These are the facts that make a lead worth calling: the site does not load, it
is not secure, it is not built for phones, or it has not been touched in years.
Everything here is observed directly from the page, never guessed. Network
access is injectable so the rules can be tested without the internet.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

import httpx

REQUEST_TIMEOUT = 10.0
MAX_HTML_CHARS = 200_000
USER_AGENT = "NexusCore/0.1 (local lead research)"

VIEWPORT = re.compile(r"<meta[^>]+name\s*=\s*[\"']viewport[\"']", re.IGNORECASE)
COPYRIGHT_YEAR = re.compile(
    r"(?:©|&copy;|copyright)[^0-9]{0,40}((?:19|20)\d{2})", re.IGNORECASE
)

# (url, timeout) -> (status_code, html)
Fetch = Callable[[str, float], "tuple[int, str]"]


@dataclass(frozen=True)
class SiteReport:
    url: str
    reachable: bool
    status_code: int | None = None
    https: bool = False
    mobile_viewport: bool = False
    last_year: int | None = None
    error: str | None = None


def latest_copyright_year(html: str) -> int | None:
    years = [int(match.group(1)) for match in COPYRIGHT_YEAR.finditer(html)]
    return max(years) if years else None


def is_stale(last_year: int | None, current_year: int) -> bool:
    return last_year is not None and last_year < current_year - 1


def _http_get(url: str, timeout: float) -> tuple[int, str]:
    response = httpx.get(
        url,
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    )
    return response.status_code, response.text[:MAX_HTML_CHARS]


def check_site(
    url: str,
    *,
    fetch: Fetch | None = None,
    timeout: float = REQUEST_TIMEOUT,
) -> SiteReport:
    secure = url.lower().startswith("https://")
    get = fetch or _http_get

    try:
        status_code, html = get(url, timeout)
    except Exception as exc:  # noqa: BLE001 - any transport failure means "does not load"
        return SiteReport(
            url=url,
            reachable=False,
            https=secure,
            error=str(exc) or exc.__class__.__name__,
        )

    return SiteReport(
        url=url,
        reachable=200 <= status_code < 400,
        status_code=status_code,
        https=secure,
        mobile_viewport=bool(VIEWPORT.search(html)),
        last_year=latest_copyright_year(html),
    )
