"""Checks against a business's own website.

These are the facts that make a lead worth calling: the site does not load, it
is not secure, it is not built for phones, or it has not been touched in years.
Everything here is observed directly from the page, never guessed. Network
access is injectable so the rules can be tested without the internet.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urljoin, urlparse

import httpx

REQUEST_TIMEOUT = 10.0
MAX_HTML_CHARS = 200_000
MAX_REDIRECTS = 5
REDIRECT_CODES = {301, 302, 303, 307, 308}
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
    html: str = ""


def latest_copyright_year(html: str) -> int | None:
    years = [int(match.group(1)) for match in COPYRIGHT_YEAR.finditer(html)]
    return max(years) if years else None


def is_stale(last_year: int | None, current_year: int) -> bool:
    return last_year is not None and last_year < current_year - 1


def validate_public_url(url: str, *, resolve: bool = True) -> None:
    """Refuse URLs that point at this machine or a private network.

    A hostname is resolved before the request, and every resolved address must be
    public. Callers with an injected transport can skip DNS with ``resolve=False``;
    literal private hosts are still refused.
    """
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only http and https URLs can be checked.")
    if parsed.username or parsed.password:
        raise ValueError("URLs with a username or password cannot be checked.")

    host = parsed.hostname.strip("[]").rstrip(".").casefold()
    if (
        host in {"localhost", "0.0.0.0"}
        or host.endswith(".local")
        or host.endswith(".localhost")
    ):
        raise ValueError("The check cannot reach a local or private address.")

    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        if not resolve:
            return
        try:
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (socket.gaierror, ValueError) as exc:
            raise ValueError("The host name could not be resolved.") from exc
        addresses = {ipaddress.ip_address(item[4][0].split("%", 1)[0]) for item in answers}
        if not addresses or any(not item.is_global for item in addresses):
            raise ValueError("The check cannot reach a local or private address.")
        return

    if not address.is_global:
        raise ValueError("The check cannot reach a local or private address.")


def _http_get(url: str, timeout: float) -> tuple[int, str]:
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        validate_public_url(current)
        response = httpx.get(
            current,
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT},
        )
        location = response.headers.get("location")
        if response.status_code in REDIRECT_CODES and location:
            current = urljoin(current, location)
            continue
        return response.status_code, response.text[:MAX_HTML_CHARS]
    raise ValueError("Too many redirects.")


def check_site(
    url: str,
    *,
    fetch: Fetch | None = None,
    timeout: float = REQUEST_TIMEOUT,
) -> SiteReport:
    secure = url.lower().startswith("https://")
    get = fetch or _http_get

    try:
        if fetch is None:
            status_code, html = get(url, timeout)
        else:
            validate_public_url(url, resolve=False)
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
        html=html if 200 <= status_code < 400 else "",
    )
