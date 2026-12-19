"""Find public contact details for a Researcher lead.

The first pass of Researcher only read map tags, so many leads arrived with a
name and address but no way to reach the business. This module looks at the
public places a business already shows its contact details:

* its own website and contact/about pages (mailto links, forms, footers),
* its Google Maps listing (phone, website, address),
* its public Facebook and Instagram pages, when they answer,
* keyless web search results and the public pages they point to.

Everything here is observed from a public page or passed in by a caller. No
field is guessed. Network access is injectable so tests never touch the internet.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlparse

import httpx

from app.services.site_checks import validate_public_url

USER_AGENT = "NexusCore/0.1 (local lead research)"
BROWSER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
REQUEST_TIMEOUT = 8.0
GOOGLE_MAPS_TIMEOUT = 9.0
MAX_HTML_CHARS = 500_000
MAX_REDIRECTS = 4
REDIRECT_CODES = {301, 302, 303, 307, 308}
MAX_CONTACT_PAGES = 4
MAX_SEARCH_PAGES = 3
MAX_SOCIAL_PAGES = 2

_EMAIL_RE = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}(?![\w.-])"
)
_MAILTO_RE = re.compile(r"mailto:([^\"'<>\s]+)", re.IGNORECASE)
_TEL_RE = re.compile(r"tel:([^\"'<>\s]+)", re.IGNORECASE)
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?1[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\d)"
)
_SOCIAL_RE = re.compile(
    r"https?://(?:www\.|m\.|mbasic\.)?"
    r"(?:facebook\.com|instagram\.com|tiktok\.com|twitter\.com|x\.com|"
    r"youtube\.com|linkedin\.com|linktr\.ee|pinterest\.com)[^\"'<>\s)\]]+",
    re.IGNORECASE,
)
_ANCHOR_RE = re.compile(
    r"<a\b[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>",
    re.IGNORECASE | re.DOTALL,
)
_FORM_RE = re.compile(r"<form\b([^>]*)>(.*?)</form>", re.IGNORECASE | re.DOTALL)
_JSON_LD_RE = re.compile(
    r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)
_SCRIPT_STYLE_RE = re.compile(
    r"<(?:script|style|noscript|svg)\b[^>]*>.*?</(?:script|style|noscript|svg)>",
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")
_CONTACT_WORDS = (
    "contact",
    "contact-us",
    "contactus",
    "contactez",
    "joindre",
    "about",
    "about-us",
    "aboutus",
    "notre",
    "team",
    "staff",
    "our-team",
    "meet",
    "owner",
    "story",
    "info",
    "location",
    "locations",
    "find-us",
    "hours",
)
_SOCIAL_KEYS = {
    "facebook.com": "facebook",
    "instagram.com": "instagram",
    "tiktok.com": "tiktok",
    "twitter.com": "twitter",
    "x.com": "twitter",
    "youtube.com": "youtube",
    "linkedin.com": "linkedin",
    "linktr.ee": "linktree",
    "pinterest.com": "pinterest",
}
_BAD_EMAIL_DOMAINS = {
    "example.com",
    "example.org",
    "email.com",
    "domain.com",
    "yourdomain.com",
    "sentry.io",
    "sentry-next.wixpress.com",
    "wixpress.com",
}
_BAD_EMAIL_PREFIXES = {"noreply", "no-reply", "donotreply", "do-not-reply"}
_OWNER_STOPWORDS = {
    "a",
    "an",
    "and",
    "at",
    "by",
    "for",
    "from",
    "in",
    "is",
    "of",
    "on",
    "our",
    "the",
    "to",
    "we",
    "with",
    "meet",
    "our",
    "team",
    "owner",
    "founder",
    "manager",
    "director",
    "president",
    "chef",
    "baker",
    "bakery",
    "cafe",
    "restaurant",
    "shop",
    "store",
    "company",
    "family",
    "fresh",
    "since",
    "welcome",
    "contact",
    "about",
    "home",
    "menu",
    "order",
    "orders",
    "location",
    "hours",
}
_GENERIC_NAME_WORDS = {
    "the",
    "and",
    "of",
    "inc",
    "ltd",
    "llc",
    "corp",
    "bakery",
    "bakeries",
    "cafe",
    "restaurant",
    "shop",
    "store",
    "company",
    "co",
    "toronto",
    "canada",
    "near",
    "in",
}

Fetch = Callable[..., tuple[str, str]]
Search = Callable[[str], list[dict[str, str]]]
SearchProvider = Callable[[str], tuple[str, list[dict[str, str]]]]


class ContactLookupError(RuntimeError):
    """One public page or lookup could not be read."""


@dataclass
class _Parsed:
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    socials: dict[str, str] = field(default_factory=dict)
    contact_form_url: str = ""
    contact_page_url: str = ""
    owner_name: str = ""
    address: str = ""
    websites: list[str] = field(default_factory=list)
    contact_links: list[str] = field(default_factory=list)
    sources: list[dict[str, str]] = field(default_factory=list)


@dataclass
class ContactDetails:
    emails: tuple[str, ...] = ()
    phones: tuple[str, ...] = ()
    socials: dict[str, str] = field(default_factory=dict)
    contact_form_url: str = ""
    contact_page_url: str = ""
    owner_name: str = ""
    address: str = ""
    websites: tuple[str, ...] = ()
    sources: tuple[dict[str, str], ...] = ()

    @property
    def has_any(self) -> bool:
        return bool(
            self.emails
            or self.phones
            or self.socials
            or self.contact_form_url
            or self.contact_page_url
            or self.websites
        )


def fetch_html(
    url: str,
    *,
    timeout: float = REQUEST_TIMEOUT,
    user_agent: str = USER_AGENT,
) -> tuple[str, str]:
    """Fetch one public page with redirect checks and a byte cap."""
    current = url.strip()
    validate_public_url(current)
    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.7",
        "Accept-Language": "en-CA,en;q=0.9",
    }
    for _ in range(MAX_REDIRECTS + 1):
        try:
            response = httpx.get(
                current,
                timeout=timeout,
                follow_redirects=False,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise ContactLookupError(
                f"Could not reach the page ({exc.__class__.__name__})."
            ) from exc
        location = response.headers.get("location")
        if response.status_code in REDIRECT_CODES and location:
            current = urljoin(current, location)
            validate_public_url(current)
            continue
        if response.status_code >= 400:
            raise ContactLookupError(f"The page returned HTTP {response.status_code}.")
        content_type = str(response.headers.get("content-type") or "")
        mime = content_type.split(";")[0].strip().lower()
        if mime and not (
            mime.startswith("text/")
            or mime in {
                "application/xhtml+xml",
                "application/xml",
                "application/json",
                "application/ld+json",
            }
        ):
            raise ContactLookupError(f"The page is not readable text ({mime}).")
        return current, response.text[:MAX_HTML_CHARS]
    raise ContactLookupError("The page redirected too many times.")


def _clean_text(value: Any, limit: int = 240) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit].strip()


def _visible_text(html: str) -> str:
    raw = _SCRIPT_STYLE_RE.sub(" ", html or "")
    raw = _TAG_RE.sub(" ", raw)
    return _clean_text(html_lib.unescape(raw), MAX_HTML_CHARS)


def _email_allowed(email: str) -> bool:
    cleaned = email.strip().strip(".,;:()[]<>\"'").lower()
    if cleaned.startswith("mailto:"):
        cleaned = cleaned[7:]
    if "?" in cleaned:
        cleaned = cleaned.split("?", 1)[0]
    if not cleaned or len(cleaned) > 254 or cleaned.count("@") != 1:
        return False
    local, domain = cleaned.rsplit("@", 1)
    if not local or not domain or "." not in domain:
        return False
    if domain in _BAD_EMAIL_DOMAINS or local in _BAD_EMAIL_PREFIXES:
        return False
    if re.search(r"\.(?:png|jpe?g|gif|webp|svg|css|js|woff2?)$", domain):
        return False
    if not re.match(r"^[a-z0-9.-]+\.[a-z]{2,24}$", domain):
        return False
    if not re.match(r"^[a-z0-9._%+-]+$", local):
        return False
    return True


def _add_email(bucket: _Parsed, value: str | None) -> None:
    if not value:
        return
    cleaned = unquote(html_lib.unescape(str(value))).strip().strip(".,;:()[]<>\"'").lower()
    if not _email_allowed(cleaned):
        return
    if cleaned not in bucket.emails:
        bucket.emails.append(cleaned)


def _phone_digits(value: str) -> str:
    return re.sub(r"\D", "", value or "")


def _phone_allowed(value: str) -> bool:
    digits = _phone_digits(value)
    if not 10 <= len(digits) <= 15:
        return False
    if digits.startswith("0"):
        return False
    local = digits[-10:]
    if local[0] in {"0", "1"}:
        return False
    return True


def _add_phone(bucket: _Parsed, value: str | None) -> None:
    if not value:
        return
    cleaned = unquote(html_lib.unescape(str(value))).strip().strip(".,;:()[]<>\"'")
    if cleaned.lower().startswith("tel:"):
        cleaned = cleaned[4:].strip()
    cleaned = " ".join(cleaned.split())
    if not _phone_allowed(cleaned):
        return
    digits = _phone_digits(cleaned)
    for existing in bucket.phones:
        if _phone_digits(existing) == digits:
            return
    bucket.phones.append(cleaned[:60])


def _social_key(url: str) -> str | None:
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return None
    if host.startswith("www."):
        host = host[4:]
    if host.startswith("m.") or host.startswith("mbasic."):
        host = host.split(".", 1)[1]
    for known, key in _SOCIAL_KEYS.items():
        if host == known or host.endswith(f".{known}"):
            return key
    return None


def _add_social(bucket: _Parsed, url: str | None, *, label: str | None = None) -> None:
    if not url:
        return
    cleaned = html_lib.unescape(str(url)).strip().strip(".,;:)]}\"'")
    if cleaned.startswith("//"):
        cleaned = f"https:{cleaned}"
    if not cleaned.lower().startswith(("http://", "https://")):
        return
    parsed = urlparse(cleaned)
    path = (parsed.path or "").lower()
    lower_full = cleaned.lower()
    if any(
        bad in lower_full
        for bad in (
            "/sharer",
            "/share",
            "/intent",
            "/login",
            "/help",
            "/policies",
            "/plugins",
            "/dialog",
            "/iframe_api",
            "/embed",
            "facebook.com/tr?",
            "youtube.com/watch",
            "youtube.com/v/",
        )
    ):
        return
    key = _social_key(cleaned)
    if not key:
        return
    if key == "facebook" and path.strip("/") in {"tr", "plugins", "dialog", "sharer", "login"}:
        return
    if key == "youtube" and (not path.strip("/") or path.startswith(("/watch", "/embed"))):
        return
    if key == "linkedin" and not path.strip("/"):
        return
    # Drop tracking query values but keep Facebook/Instagram profile ids.
    clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"
    if key == "facebook" and parsed.query:
        ids = parse_qs(parsed.query).get("id")
        if ids:
            clean_url = f"{clean_url}?id={ids[0]}"
    bucket.socials.setdefault(key, clean_url)
    if label:
        bucket.sources.append({"label": label, "url": clean_url})


def _add_source(bucket: _Parsed, label: str, url: str) -> None:
    cleaned = html_lib.unescape(str(url or "")).strip()
    if not cleaned.lower().startswith(("http://", "https://")):
        return
    if any(item.get("url") == cleaned for item in bucket.sources):
        return
    bucket.sources.append({"label": _clean_text(label, 80) or "Public page", "url": cleaned[:500]})


def _add_website(bucket: _Parsed, url: str | None) -> None:
    if not url:
        return
    cleaned = html_lib.unescape(str(url)).strip().strip(".,;:)]}\"'")
    if cleaned.startswith("//"):
        cleaned = f"https:{cleaned}"
    if not cleaned.lower().startswith(("http://", "https://")):
        return
    host = (urlparse(cleaned).hostname or "").lower()
    if not host or "." not in host or any(
        bad in host
        for bad in (
            "google.",
            "gstatic.",
            "ggpht.",
            "googleusercontent.",
            "googleapis.",
            "schema.org",
            "w3.org",
            "facebook.com",
            "instagram.com",
            "twitter.com",
            "x.com",
            "tiktok.com",
            "youtube.com",
            "linkedin.com",
            "linktr.ee",
        )
    ):
        return
    clean_url = cleaned.split("#", 1)[0]
    normalized_host = host.removeprefix("www.")
    for index, existing in enumerate(bucket.websites):
        existing_host = (urlparse(existing).hostname or "").lower().removeprefix("www.")
        if existing_host == normalized_host:
            if clean_url.startswith("https://") and existing.startswith("http://"):
                bucket.websites[index] = clean_url[:500]
            return
    bucket.websites.append(clean_url[:500])


def _anchor_text(raw_html: str) -> str:
    return _clean_text(html_lib.unescape(_TAG_RE.sub(" ", raw_html or "")), 80)


def _contact_link_score(url: str, label: str) -> int:
    path = (urlparse(url).path or "").lower()
    text = f"{path} {label}".lower()
    if "contact" in text or "joindre" in text or "contactez" in text:
        return 100
    if "about" in text or "notre" in text or "story" in text:
        return 70
    if "team" in text or "staff" in text or "meet" in text or "people" in text:
        return 60
    if "owner" in text or "location" in text or "hours" in text or "find-us" in text:
        return 40
    if "info" in path:
        return 30
    return 0


def _page_links(base_url: str, html: str) -> list[str]:
    try:
        base_host = (urlparse(base_url).hostname or "").lower()
    except ValueError:
        return []
    scored: list[tuple[int, str]] = []
    seen: set[str] = set()
    for match in _ANCHOR_RE.finditer(html or ""):
        href = html_lib.unescape(match.group(1)).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        resolved = urljoin(base_url, href).split("#", 1)[0]
        try:
            parsed = urlparse(resolved)
        except ValueError:
            continue
        if parsed.scheme not in {"http", "https"}:
            continue
        host = (parsed.hostname or "").lower()
        if host != base_host and not host.endswith(f".{base_host}"):
            continue
        if re.search(r"\.(?:pdf|jpg|jpeg|png|webp|gif|zip|mp4|svg|css|js)$", parsed.path, re.I):
            continue
        if resolved == base_url.split("#", 1)[0] or resolved in seen:
            continue
        score = _contact_link_score(resolved, _anchor_text(match.group(2)))
        if score <= 0:
            continue
        seen.add(resolved)
        scored.append((score, resolved))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [url for _, url in scored[:MAX_CONTACT_PAGES]]


def _contact_form_on_page(html: str, page_url: str) -> str:
    for match in _FORM_RE.finditer(html or ""):
        attrs, body = match.group(1), match.group(2)
        combined = f"{attrs} {body}".lower()
        if re.search(
            r"newsletter|subscribe|mc4wp|mailchimp|klaviyo|hubspot|search|login|signin",
            combined,
            re.I,
        ):
            continue
        action_match = re.search(r"action=[\"']([^\"']*)[\"']", attrs, re.I)
        action = html_lib.unescape(action_match.group(1)).strip() if action_match else ""
        has_contact_fields = bool(
            re.search(
                r"name=[\"'][^\"']*(?:email|e-mail|message|comment|contact|subject|your-name|fullname|phone)",
                combined,
                re.I,
            )
        )
        if not action and not has_contact_fields:
            continue
        if action and not action.startswith(("#", "mailto:", "javascript:")):
            return urljoin(page_url, action).split("#", 1)[0]
        return page_url.split("#", 1)[0]
    return ""


def _walk_json(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk_json(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_json(item)


def _person_name(value: Any) -> str:
    if isinstance(value, str):
        return _clean_text(value, 80)
    if isinstance(value, dict):
        return _clean_text(value.get("name") or "", 80)
    if isinstance(value, list):
        for item in value:
            name = _person_name(item)
            if name:
                return name
    return ""


def _owner_allowed(name: str) -> bool:
    cleaned = _clean_text(name, 80).strip(" .,-")
    if not cleaned or len(cleaned) < 3 or len(cleaned.split()) > 4:
        return False
    words = re.findall(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’-]*", cleaned)
    if not words:
        return False
    if any(word.casefold() in _OWNER_STOPWORDS for word in words):
        return False
    return all(word[:1].isupper() for word in words)


def _owner_from_jsonld(
    graphs: list[dict[str, Any]], bucket: _Parsed, page_url: str
) -> None:
    for node in graphs:
        for key in ("founder", "owner", "proprietor"):
            name = _person_name(node.get(key))
            if _owner_allowed(name):
                bucket.owner_name = bucket.owner_name or name
        employees = node.get("employee")
        if isinstance(employees, list):
            for item in employees:
                name = _person_name(item)
                if _owner_allowed(name):
                    bucket.owner_name = bucket.owner_name or name
        same_as = node.get("sameAs")
        if isinstance(same_as, str):
            same_as = [same_as]
        if isinstance(same_as, list):
            for url in same_as:
                _add_social(bucket, str(url))
        email = node.get("email")
        if isinstance(email, str):
            _add_email(bucket, email)
        phone = node.get("telephone")
        if isinstance(phone, str):
            _add_phone(bucket, phone)
        address = node.get("address")
        if isinstance(address, dict) and not bucket.address:
            pieces = [
                _clean_text(address.get(key), 120)
                for key in ("streetAddress", "addressLocality", "addressRegion", "postalCode")
                if _clean_text(address.get(key), 120)
            ]
            if pieces:
                bucket.address = ", ".join(pieces)
        elif isinstance(address, str) and not bucket.address:
            bucket.address = _clean_text(address, 240)
        url = node.get("url")
        if isinstance(url, str) and urlparse(url).hostname not in {
            (urlparse(page_url).hostname or "").lower()
        }:
            _add_website(bucket, url)


def _owner_from_text(text: str, bucket: _Parsed) -> None:
    if bucket.owner_name:
        return
    patterns = (
        r"(?:owner|founder|co-founder|cofounder|proprietor|president|"
        r"head baker|head chef|chef|manager|director)\s*[:–—-]\s*"
        r"([A-ZÀ-Ý][\w'’-]+(?:\s+[A-ZÀ-Ý][\w'’-]+){0,2})",
        r"(?:owned|run|founded|started)\s+by\s+"
        r"([A-ZÀ-Ý][\w'’-]+(?:\s+[A-ZÀ-Ý][\w'’-]+){0,2})",
        r"([A-ZÀ-Ý][\w'’-]+(?:\s+[A-ZÀ-Ý][\w'’-]+){1,2}),?\s+"
        r"(?:owner|founder|co-founder|cofounder|proprietor)\b",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            candidate = _clean_text(match.group(1), 80).strip(" .,-")
            words = candidate.split()
            for end in range(len(words), 0, -1):
                trial = " ".join(words[:end])
                if _owner_allowed(trial):
                    bucket.owner_name = trial
                    return


def _parse_html(html: str, page_url: str, bucket: _Parsed) -> None:
    if not html:
        return
    raw = html_lib.unescape(html)
    # Some public social pages embed JSON with escaped @ and / characters.
    raw = raw.replace("\\u0040", "@").replace("\\u0026", "&").replace("\\/", "/")

    for match in _MAILTO_RE.finditer(raw):
        _add_email(bucket, match.group(1).split("?", 1)[0])
    for match in _EMAIL_RE.finditer(raw):
        _add_email(bucket, match.group(0))

    for match in _TEL_RE.finditer(raw):
        _add_phone(bucket, match.group(1))
    text = _visible_text(html)
    for match in _PHONE_RE.finditer(text):
        _add_phone(bucket, match.group(0))

    for match in _SOCIAL_RE.finditer(raw):
        _add_social(bucket, match.group(0))

    for match in _JSON_LD_RE.finditer(raw):
        block = match.group(1).strip()
        if not block:
            continue
        try:
            data = json.loads(block)
        except (TypeError, ValueError):
            continue
        _owner_from_jsonld(list(_walk_json(data)), bucket, page_url)

    # Public Facebook/Instagram pages sometimes expose contact fields in JSON.
    for pattern in (
        r'"business_email"\s*:\s*"([^"]+)"',
        r'"contact_email"\s*:\s*"([^"]+)"',
        r'"public_email"\s*:\s*"([^"]+)"',
    ):
        for match in re.finditer(pattern, raw, re.I):
            _add_email(bucket, match.group(1))
    for pattern in (
        r'"contact_phone_number"\s*:\s*"([^"]+)"',
        r'"phone_number"\s*:\s*"([^"]+)"',
    ):
        for match in re.finditer(pattern, raw, re.I):
            _add_phone(bucket, match.group(1))
    for match in re.finditer(r'"external_url"\s*:\s*"(https?://[^"]+)"', raw, re.I):
        url = html_lib.unescape(match.group(1)).replace("\\/", "/")
        _add_website(bucket, url)

    form_url = _contact_form_on_page(html, page_url)
    if form_url and not bucket.contact_form_url:
        bucket.contact_form_url = form_url

    links = _page_links(page_url, html)
    for link in links:
        if link not in bucket.contact_links:
            bucket.contact_links.append(link)
        if (
            not bucket.contact_page_url
            and _contact_link_score(link, "") >= 40
        ):
            bucket.contact_page_url = link

    path = (urlparse(page_url).path or "").lower()
    if not bucket.contact_page_url and any(
        word in path for word in ("contact", "joindre", "contactez")
    ):
        bucket.contact_page_url = page_url.split("#", 1)[0]

    if not bucket.address:
        address_match = re.search(
            r"(\d{1,6}\s+[A-Za-zÀ-ÿ0-9.'’ -]{2,60},\s*"
            r"[A-Za-zÀ-ÿ.'’ -]{2,45},\s*"
            r"(?:ON|QC|BC|AB|MB|SK|NS|NB|NL|PE|YT|NT|NU)\s*"
            r"[A-Z]\d[A-Z]\s?\d[A-Z]\d)",
            text,
        )
        if address_match:
            bucket.address = _clean_text(address_match.group(1), 240)

    _owner_from_text(text, bucket)


def _same_host(a: str, b: str) -> bool:
    try:
        left = (urlparse(a).hostname or "").lower()
        right = (urlparse(b).hostname or "").lower()
    except ValueError:
        return False
    if left.startswith("www."):
        left = left[4:]
    if right.startswith("www."):
        right = right[4:]
    return left == right


def _fetch_page(
    url: str,
    *,
    fetch: Fetch,
    timeout: float = REQUEST_TIMEOUT,
    user_agent: str = USER_AGENT,
) -> tuple[str, str]:
    try:
        result = fetch(url, timeout=timeout, user_agent=user_agent)
    except TypeError:
        result = fetch(url, timeout=timeout)
    if not isinstance(result, tuple) or len(result) != 2:
        return url, ""
    final_url, html = result
    return str(final_url or url), str(html or "")


def _looks_like_social(url: str) -> bool:
    return _social_key(url) is not None


def _merge_parsed(target: _Parsed, source: _Parsed) -> None:
    for email in source.emails:
        if email not in target.emails:
            target.emails.append(email)
    for phone in source.phones:
        digits = _phone_digits(phone)
        if not any(_phone_digits(existing) == digits for existing in target.phones):
            target.phones.append(phone)
    for website in source.websites:
        _add_website(target, website)
    for platform, url in source.socials.items():
        target.socials.setdefault(platform, url)
    for link in source.contact_links:
        if link not in target.contact_links:
            target.contact_links.append(link)
    for item in source.sources:
        if item.get("url") and not any(
            existing.get("url") == item["url"] for existing in target.sources
        ):
            target.sources.append(item)
    for attr in ("contact_form_url", "contact_page_url", "owner_name", "address"):
        value = getattr(source, attr)
        if value and not getattr(target, attr):
            setattr(target, attr, value)


def _niche_terms(niche: str) -> list[str]:
    terms: set[str] = set()
    for word in re.findall(r"[a-z]{4,}", (niche or "").casefold()):
        terms.add(word)
        if word.endswith("ies"):
            terms.add(word[:-3] + "y")
        elif word.endswith("s"):
            terms.add(word[:-1])
    return sorted(terms)


def _page_relevant(final_url: str, html: str, name: str, niche: str) -> bool:
    """Reject a discovered website that belongs to an unrelated business."""
    host = (urlparse(final_url).hostname or "").lower()
    title_match = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.I | re.S)
    title = html_lib.unescape(title_match.group(1)) if title_match else ""
    text = html_lib.unescape(re.sub(r"<[^>]+>", " ", (html or "")[:80000]))
    combined = f"{title} {text[:30000]}".casefold()
    name_tokens = _search_tokens(name)
    if any(token in host for token in name_tokens):
        return True
    if any(token in combined for token in name_tokens):
        return True
    niche_terms = _niche_terms(niche)
    if any(term in combined for term in niche_terms):
        return True
    return any(term in host for term in niche_terms)


def _analyze_site(
    website: str,
    *,
    bucket: _Parsed,
    fetch: Fetch,
    homepage_html: str = "",
    name: str = "",
    niche: str = "",
    require_relevance: bool = False,
) -> bool:
    local = _Parsed()
    homepage = website.split("#", 1)[0]
    html = homepage_html
    final = homepage
    if not html:
        try:
            final, html = _fetch_page(homepage, fetch=fetch)
        except Exception:  # noqa: BLE001 - one dead site must not stop the lookup
            html = ""
    if html and require_relevance and not _page_relevant(final, html, name, niche):
        return False
    if html:
        _parse_html(html, final, local)
        _add_source(local, "Website", final)
        _add_website(local, final)

    links = _page_links(final, html)
    if links:
        if not local.contact_page_url:
            local.contact_page_url = links[0]
        for link in links[:MAX_CONTACT_PAGES]:
            try:
                page_final, page_html = _fetch_page(link, fetch=fetch)
            except Exception:  # noqa: BLE001
                continue
            if not page_html:
                continue
            _parse_html(page_html, page_final, local)
            is_contact = "contact" in page_final.lower() or "joindre" in page_final.lower()
            _add_source(local, "Contact page" if is_contact else "About page", page_final)
    _merge_parsed(bucket, local)
    return bool(html or local.contact_links)


def _format_maps_phone(value: str) -> str:
    digits = _phone_digits(value)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"+1 {digits[:3]}-{digits[3:6]}-{digits[6:]}"
    return value.strip()


def _maps_window(raw: str, name: str) -> str:
    needle = json.dumps(name, ensure_ascii=False)
    index = raw.find(needle)
    if index < 0:
        start = raw.find(name)
        if 0 <= start < 300:
            start = raw.find(name, start + len(name))
        index = start
    if index < 0:
        return raw[:80000]
    return raw[max(0, index - 1000) : index + 80000]


def google_maps_lookup(
    name: str,
    *,
    address: str = "",
    city: str = "",
    fetch: Fetch | None = None,
    timeout: float = GOOGLE_MAPS_TIMEOUT,
) -> _Parsed:
    """Read public business details from the Google Maps search response."""
    get = fetch or fetch_html
    bucket = _Parsed()
    parts: list[str] = []
    place_in_address = bool(address and city and city.casefold() in address.casefold())
    for part in (name, address or "", "" if place_in_address else city or ""):
        text = _clean_text(part, 180)
        if text and text.casefold() not in {item.casefold() for item in parts}:
            parts.append(text)
    if not parts:
        return bucket
    query = " ".join(parts)
    maps_url = "https://www.google.com/maps/search/?" + urlencode(
        {"api": "1", "query": query, "hl": "en"}
    )
    try:
        _, page = _fetch_page(
            maps_url,
            fetch=get,
            timeout=timeout,
            user_agent=BROWSER_AGENT,
        )
    except Exception:  # noqa: BLE001
        return bucket
    link = re.search(r"<link\s+href=[\"'](/search\?tbm=map[^\"']+)[\"']", page, re.I)
    if not link:
        return bucket
    data_url = "https://www.google.com" + html_lib.unescape(link.group(1))
    try:
        _, raw = _fetch_page(
            data_url,
            fetch=get,
            timeout=timeout,
            user_agent=BROWSER_AGENT,
        )
    except Exception:  # noqa: BLE001
        return bucket
    if not raw:
        return bucket
    raw = raw.replace("\\/", "/").replace("\\u0026", "&")
    window = _maps_window(raw, name)

    tel_match = re.search(r"tel:(\+?\d[\d\-\s]{7,})", window)
    if tel_match:
        _add_phone(bucket, _format_maps_phone(tel_match.group(1)))

    for match in re.finditer(r"https?://[^\"'\\\s<>]+", window):
        url = html_lib.unescape(match.group(0)).rstrip(".,);")
        host = (urlparse(url).hostname or "").lower()
        if not host or "." not in host:
            continue
        if any(
            bad in host
            for bad in (
                "google.",
                "gstatic.",
                "ggpht.",
                "googleusercontent.",
                "googleapis.",
                "schema.org",
                "w3.org",
                "g.co",
                "goo.gl",
            )
        ):
            continue
        key = _social_key(url)
        if key:
            _add_social(bucket, url)
        else:
            _add_website(bucket, url)

    address_match = re.search(
        rf'"{re.escape(name)},\s*([^"\\]{{5,170}})"',
        window,
    )
    if address_match:
        candidate = _clean_text(address_match.group(1), 240)
        if re.search(r"\d", candidate) and "," in candidate:
            bucket.address = candidate
    if not bucket.address:
        fallback = re.search(
            r'"([^"\n]*(?:\d{1,6}\s+[A-Za-zÀ-ÿ0-9.\' -]{2,60}),'
            r'[^"\n]{2,80},\s*(?:ON|BC|QC|AB|MB|SK|NS|NB|NL|PE|YT|NT|NU)\b[^"\n]{0,24})"',
            window,
        )
        if fallback:
            candidate = _clean_text(fallback.group(1), 240)
            if name.casefold() in candidate.casefold():
                candidate = candidate.split(",", 1)[1].strip() if "," in candidate else candidate
            bucket.address = candidate

    for match in _SOCIAL_RE.finditer(window):
        _add_social(bucket, match.group(0))

    if bucket.phones or bucket.websites or bucket.address or bucket.socials:
        _add_source(bucket, "Google Maps listing", maps_url)
    return bucket


def _default_search(query: str) -> tuple[str, list[dict[str, str]]]:
    from app.services.web_tools import search_web

    return search_web(query)


def _search_tokens(value: str, *, min_length: int = 4) -> list[str]:
    return [
        word.casefold()
        for word in re.findall(r"[A-Za-zÀ-ÿ0-9]{3,}", value or "")
        if len(word) >= min_length and word.casefold() not in _GENERIC_NAME_WORDS
    ]


def _search_result_relevant(
    name: str, city: str, address: str, combined: str
) -> bool:
    """Keep search junk out: a result must match the name and its place."""
    name_tokens = _search_tokens(name)
    place_tokens = _search_tokens(f"{city} {address}")
    if not name_tokens:
        return any(token in combined for token in place_tokens) if place_tokens else True
    name_matches = sum(1 for token in name_tokens if token in combined)
    place_matches = any(token in combined for token in place_tokens) if place_tokens else False
    if len(name_tokens) >= 2:
        return name_matches >= 2 or (name_matches >= 1 and place_matches)
    return name_matches >= 1 and (place_matches or not place_tokens)


def _search_pages(
    name: str,
    city: str,
    niche: str,
    *,
    search: SearchProvider | Search,
    bucket: _Parsed,
    fetch: Fetch,
    address: str = "",
) -> None:
    query = _clean_text(
        " ".join(part for part in (f'"{name}"', city, niche, "contact email phone") if part),
        300,
    )
    if not query:
        return
    try:
        outcome = search(query)
    except Exception:  # noqa: BLE001 - search is best effort
        return
    if isinstance(outcome, tuple) and len(outcome) == 2:
        provider, results = outcome
    else:
        provider, results = "web", outcome
    if not isinstance(results, list):
        return
    visited: set[str] = set()
    candidates: list[str] = []
    for item in results[:6]:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        title = _clean_text(item.get("title"), 180)
        snippet = _clean_text(item.get("snippet"), 400)
        if not url:
            continue
        combined = f"{title} {snippet}".casefold()
        relevant = _search_result_relevant(name, city, address, combined)
        if relevant:
            for match in _EMAIL_RE.finditer(f"{title} {snippet}"):
                _add_email(bucket, match.group(0))
            for match in _PHONE_RE.finditer(f"{title} {snippet}"):
                _add_phone(bucket, match.group(0))
            _add_source(bucket, f"Web search ({provider})", url)
            if _looks_like_social(url):
                _add_social(bucket, url)
        if (
            relevant
            and url.lower().startswith(("http://", "https://"))
            and not _looks_like_social(url)
            and not any(
                bad in (urlparse(url).hostname or "").lower()
                for bad in ("google.", "bing.com", "duckduckgo.com", "yahoo.com")
            )
            and url not in visited
            and url not in candidates
            and not any(
                _same_host(url, existing)
                for existing in [*bucket.websites, *visited]
            )
        ):
            candidates.append(url)
    for url in candidates[:MAX_SEARCH_PAGES]:
        visited.add(url)
        try:
            final, html = _fetch_page(url, fetch=fetch)
        except Exception:  # noqa: BLE001
            continue
        if not html:
            continue
        local = _Parsed()
        _parse_html(html, final, local)
        _add_source(local, f"Web result ({urlparse(final).hostname or 'page'})", final)
        if _page_relevant(final, html, name, niche):
            _merge_parsed(bucket, local)
        if bucket.emails and bucket.contact_form_url:
            break


def _social_pages(bucket: _Parsed, *, fetch: Fetch) -> None:
    items = list(bucket.socials.items())[:MAX_SOCIAL_PAGES]
    for platform, url in items:
        target = url
        if platform == "facebook" and "facebook.com" in url:
            target = url.replace("://www.facebook.com", "://mbasic.facebook.com")
        try:
            final, html = _fetch_page(
                target,
                fetch=fetch,
                timeout=6.0,
                user_agent=BROWSER_AGENT,
            )
        except Exception:  # noqa: BLE001
            final, html = "", ""
        if html and not re.search(r"(?:accounts/)?login|checkpoint", final or target, re.I):
            _parse_html(html, final or target, bucket)
            _add_source(bucket, f"{platform.capitalize()} page", final or target)


def _email_rank(email: str, website_hosts: set[str]) -> tuple[int, str]:
    local, _, domain = email.partition("@")
    rank = 50
    if domain in website_hosts:
        rank = 0
    elif any(domain.endswith(f".{host}") for host in website_hosts):
        rank = 5
    if local in {
        "info",
        "hello",
        "contact",
        "orders",
        "sales",
        "office",
        "admin",
        "catering",
        "events",
        "enquiries",
        "inquiries",
    }:
        rank -= 2
    return rank, email


def _merge(details: ContactDetails, bucket: _Parsed) -> ContactDetails:
    emails = list(details.emails)
    for email in bucket.emails:
        if email not in emails:
            emails.append(email)
    website_hosts = set()
    for website in (*details.websites, *bucket.websites):
        host = (urlparse(website).hostname or "").lower().removeprefix("www.")
        if host:
            website_hosts.add(host)
    for website in details.websites:
        if website not in bucket.websites:
            bucket.websites.insert(0, website)
    emails.sort(key=lambda item: _email_rank(item, website_hosts))
    phones = list(details.phones)
    for phone in bucket.phones:
        digits = _phone_digits(phone)
        if not any(_phone_digits(existing) == digits for existing in phones):
            phones.append(phone)
    socials = dict(bucket.socials)
    socials.update(details.socials)
    sources = list(details.sources)
    for item in bucket.sources:
        if item.get("url") and not any(existing.get("url") == item["url"] for existing in sources):
            sources.append(item)
    return ContactDetails(
        emails=tuple(emails[:10]),
        phones=tuple(phones[:8]),
        socials=socials,
        contact_form_url=bucket.contact_form_url or details.contact_form_url,
        contact_page_url=bucket.contact_page_url or details.contact_page_url,
        owner_name=bucket.owner_name or details.owner_name,
        address=bucket.address or details.address,
        websites=tuple(bucket.websites[:8]),
        sources=tuple(sources[:24]),
    )


def find_contacts(
    name: str,
    *,
    website: str | None = None,
    emails: Iterable[str] = (),
    phones: Iterable[str] = (),
    address: str | None = None,
    city: str = "",
    niche: str = "",
    socials: dict[str, str] | None = None,
    homepage_html: str = "",
    fetch: Fetch | None = None,
    search: SearchProvider | Search | None = None,
    use_maps: bool = True,
    use_search: bool = True,
) -> ContactDetails:
    """Collect every public contact detail available for one business."""
    get = fetch or fetch_html
    bucket = _Parsed()
    for email in emails:
        _add_email(bucket, email)
    for phone in phones:
        _add_phone(bucket, phone)
    for platform, url in (socials or {}).items():
        _add_social(bucket, url)
        if url:
            _add_source(bucket, platform.capitalize(), url)
    _add_website(bucket, website)

    if website:
        _analyze_site(
            website,
            bucket=bucket,
            fetch=get,
            homepage_html=homepage_html,
        )

    if use_maps:
        maps = google_maps_lookup(name, address=address or "", city=city, fetch=get)
        if maps.phones:
            for phone in maps.phones:
                _add_phone(bucket, phone)
        if maps.address and not bucket.address:
            bucket.address = maps.address
        for platform, url in maps.socials.items():
            bucket.socials.setdefault(platform, url)
        for item in maps.sources:
            _add_source(bucket, item.get("label", "Google Maps listing"), item.get("url", ""))
        if website:
            for found in maps.websites:
                _add_website(bucket, found)
        else:
            # A website found on the map listing is useful only if the page
            # actually belongs to this business.
            for found in maps.websites[:2]:
                if _analyze_site(
                    found,
                    bucket=bucket,
                    fetch=get,
                    name=name,
                    niche=niche,
                    require_relevance=True,
                ):
                    break

    _social_pages(bucket, fetch=get)

    need_search = use_search and (
        not bucket.emails or not bucket.contact_form_url or not bucket.phones
    )
    if need_search:
        search_fn = search or _default_search
        _search_pages(
            name,
            city,
            niche,
            search=search_fn,
            bucket=bucket,
            fetch=get,
            address=address or "",
        )

    base = ContactDetails(
        emails=(),
        phones=(),
        socials={},
        websites=(website,) if website else (),
    )
    merged = _merge(base, bucket)
    if website and website not in merged.websites:
        merged.websites = (website, *merged.websites)
    return merged
