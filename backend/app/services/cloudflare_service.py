"""Cloudflare Workers hosting for published Nexus built sites.

Each published site gets its own Worker at
``https://<worker-name>.hilalinventions.workers.dev``. The main Nexus Workers
(``nexus`` and ``nexuscore-2-0``) are never touched. The API token comes from
``CLOUDFLARE_API_TOKEN``. For local development only, it may also come from line
1 of ``secrets/cloudflare-workers-token.txt``. The token is never logged,
stored in the database, or returned to the browser.
"""

from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

import httpx

logger = logging.getLogger(__name__)

CLOUDFLARE_API_BASE = "https://api.cloudflare.com/client/v4"
CLOUDFLARE_ACCOUNT_ID_DEFAULT = "f4237d98e1afa793538c64605b9f0d72"
CLOUDFLARE_WORKERS_SUBDOMAIN_DEFAULT = "hilalinventions"
CLOUDFLARE_TOKEN_FILE_ENV = "NEXUS_CLOUDFLARE_TOKEN_FILE"
CLOUDFLARE_TOKEN_FILE_NAME = "secrets/cloudflare-workers-token.txt"
CLOUDFLARE_TIMEOUT_SECONDS = 30.0
CLOUDFLARE_COMPATIBILITY_DATE = "2026-12-17"
RESERVED_WORKER_NAMES = {
    "nexus",
    "nexuscore",
    "nexuscore-2-0",
    "nexuscore-2",
    "nexuscore2-0",
}
WORKER_NAME_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
DOMAIN_LABEL_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

# Keep the same sandbox rules as the Render /s/<slug> fallback so generated
# sites behave the same on both hosts.
WORKER_SITE_CSP = (
    "sandbox allow-scripts; "
    "default-src 'none'; "
    "style-src 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com data:; "
    "img-src data: blob: https: 'self'; "
    "media-src data: blob: https:; "
    "script-src 'unsafe-inline' https://cdn.jsdelivr.net https://unpkg.com "
    "https://cdnjs.cloudflare.com; "
    "connect-src 'self'; object-src 'none'; frame-src 'none'; "
    "base-uri 'none'; form-action 'none'"
)


class CloudflareError(Exception):
    """Cloudflare rejected a request or could not be reached."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        body: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class CloudflareNotConfiguredError(CloudflareError):
    """The server has no Cloudflare API token."""


def _default_token_paths() -> list[Path]:
    service_dir = Path(__file__).resolve().parent
    backend_root = service_dir.parents[1]
    repo_root = backend_root.parent
    return [
        Path.cwd() / CLOUDFLARE_TOKEN_FILE_NAME,
        repo_root / CLOUDFLARE_TOKEN_FILE_NAME,
        backend_root / CLOUDFLARE_TOKEN_FILE_NAME,
    ]


def cloudflare_api_token() -> str:
    """Return the Cloudflare API token from env or the local fallback file."""
    env_token = (os.environ.get("CLOUDFLARE_API_TOKEN") or "").strip()
    if env_token:
        return env_token
    try:
        from app.core.config import settings

        configured = (settings.cloudflare_api_token or "").strip()
        if configured:
            return configured
    except Exception:  # noqa: BLE001 - keep the env and file paths working
        pass
    override = os.environ.get(CLOUDFLARE_TOKEN_FILE_ENV)
    if override is not None:
        paths = [Path(override)] if override.strip() else []
    else:
        paths = _default_token_paths()
    for path in paths:
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in raw.splitlines():
            candidate = line.strip()
            if candidate and not candidate.startswith("#"):
                return candidate
    return ""


def cloudflare_account_id() -> str:
    configured = (os.environ.get("CLOUDFLARE_ACCOUNT_ID") or "").strip()
    if not configured:
        try:
            from app.core.config import settings

            configured = (settings.cloudflare_account_id or "").strip()
        except Exception:  # noqa: BLE001 - keep the env path working
            configured = ""
    return configured or CLOUDFLARE_ACCOUNT_ID_DEFAULT


def cloudflare_workers_subdomain() -> str:
    return (
        (os.environ.get("CLOUDFLARE_WORKERS_SUBDOMAIN") or "").strip().strip(".")
        or CLOUDFLARE_WORKERS_SUBDOMAIN_DEFAULT
    )


def cloudflare_configured() -> bool:
    return bool(cloudflare_api_token())


def verify_token() -> dict[str, Any]:
    """Ask Cloudflare whether the saved token is active. Never returns the token."""
    result = _request("GET", "/user/tokens/verify", action="verify the token")
    status = str(result.get("status") or "") if isinstance(result, dict) else ""
    return {
        "status": status,
        "account_id": cloudflare_account_id(),
        "workers_subdomain": cloudflare_workers_subdomain(),
    }


def _redact(value: Any, token: str) -> str:
    text = str(value)
    if token:
        text = text.replace(token, "[redacted]")
    return text


def _request(
    method: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    files: dict[str, Any] | None = None,
    allow_not_found: bool = False,
    action: str = "request",
) -> Any:
    token = cloudflare_api_token()
    if not token:
        raise CloudflareNotConfiguredError(
            "Cloudflare Workers is not configured. Set CLOUDFLARE_API_TOKEN on the server."
        )
    url = CLOUDFLARE_API_BASE + path
    headers = {"Authorization": f"Bearer {token}"}
    try:
        response = httpx.request(
            method,
            url,
            headers=headers,
            json=json_body,
            params=params,
            files=files,
            timeout=CLOUDFLARE_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as exc:
        raise CloudflareError(
            f"Could not reach Cloudflare: {_redact(exc, token)}"
        ) from exc
    try:
        body = response.json()
    except ValueError:
        body = {"raw": response.text[:2000]}
    if allow_not_found and response.status_code == 404:
        return None
    failed = response.status_code >= 400 or (
        isinstance(body, dict) and body.get("success") is False
    )
    if failed:
        errors = body.get("errors") if isinstance(body, dict) else None
        messages: list[str] = []
        if isinstance(errors, list):
            for item in errors:
                if isinstance(item, dict):
                    code = item.get("code")
                    text = str(item.get("message") or "").strip()
                    if code and text:
                        messages.append(f"{code}: {text}")
                    elif text:
                        messages.append(text)
                    elif code:
                        messages.append(str(code))
                elif item:
                    messages.append(str(item))
        detail = "; ".join(messages) or f"Cloudflare returned HTTP {response.status_code}."
        detail = _redact(detail, token)
        body_text = _redact(
            json.dumps(body, ensure_ascii=True) if isinstance(body, dict) else body,
            token,
        )[:2000]
        logger.warning(
            "Cloudflare %s %s failed (HTTP %s): %s",
            method,
            path,
            response.status_code,
            body_text,
        )
        raise CloudflareError(
            f"Cloudflare rejected the {action}: {detail}",
            status_code=response.status_code,
            body=body_text,
        )
    if not isinstance(body, dict):
        return body
    return body.get("result")


def clean_worker_name(value: str | None) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        raise ValueError("Enter a worker name.")
    if len(raw) < 3 or len(raw) > 63:
        raise ValueError("Use 3 to 63 lowercase letters, numbers and hyphens.")
    if not WORKER_NAME_PATTERN.match(raw):
        raise ValueError(
            "Use lowercase letters, numbers and hyphens only. Start and end with a letter or number."
        )
    if raw in RESERVED_WORKER_NAMES:
        raise ValueError("That worker name is reserved for Nexus.")
    return raw


def slugify_worker_name(title: str | None, fallback_seed: str = "") -> str:
    """Build a lowercase worker name from a site title."""
    ascii_text = (
        unicodedata.normalize("NFKD", str(title or ""))
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:48].strip("-")
    if len(slug) < 3:
        seed = re.sub(r"[^a-z0-9]", "", str(fallback_seed or "").lower())[:8]
        slug = f"site-{seed or 'page'}"
    if slug in RESERVED_WORKER_NAMES:
        slug = f"{slug}-site"
    return slug[:63].strip("-")


def worker_hostname(worker_name: str) -> str:
    return f"{worker_name}.{cloudflare_workers_subdomain()}.workers.dev"


def worker_url(worker_name: str) -> str:
    return f"https://{worker_hostname(worker_name)}"


def clean_domain(value: str | None) -> str:
    raw = str(value or "").strip().lower()
    if raw.endswith("."):
        raw = raw[:-1]
    if not raw:
        raise ValueError("Enter a customer domain, like shopname.ca.")
    if len(raw) > 253:
        raise ValueError("That domain name is too long.")
    if (
        "://" in raw
        or "/" in raw
        or ":" in raw
        or " " in raw
        or "@" in raw
        or "*" in raw
    ):
        raise ValueError(
            "Enter only the domain name, like shopname.ca. Do not include http://, paths or ports."
        )
    labels = raw.split(".")
    if len(labels) < 2:
        raise ValueError("Enter a full domain name, like shopname.ca.")
    for label in labels:
        if not label or len(label) > 63 or not DOMAIN_LABEL_PATTERN.match(label):
            raise ValueError(
                "That domain name is not valid. Use letters, numbers and hyphens, like shopname.ca."
            )
    if all(label.isdigit() for label in labels) or labels[-1].isdigit():
        raise ValueError("That domain name is not valid. Check the ending, like .ca or .com.")
    return raw


def _clean_csp_sources(sources: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    cleaned: list[str] = []
    for source in sources:
        value = str(source or "").strip()
        if not value:
            continue
        if any(char in value for char in " ;,\n\r\t"):
            raise ValueError("A CSP source must be one URL without spaces or semicolons.")
        if not (
            value.startswith("https://")
            or value.startswith("http://localhost")
            or value.startswith("http://127.0.0.1")
        ):
            raise ValueError("A CSP source must be an https URL or a local development URL.")
        cleaned.append(value)
    return tuple(cleaned)


def worker_site_csp(
    *,
    connect_src: tuple[str, ...] | list[str] = (),
    form_action: tuple[str, ...] | list[str] = (),
    allow_forms: bool = False,
    allow_popups: bool = False,
    allow_same_origin: bool = False,
) -> str:
    """Return the sandbox CSP, optionally allowing one API origin for a form."""
    csp = WORKER_SITE_CSP
    sandbox = "sandbox allow-scripts"
    if allow_same_origin:
        sandbox += " allow-same-origin"
    if allow_forms:
        sandbox += " allow-forms"
    if allow_popups:
        sandbox += " allow-popups allow-popups-to-escape-sandbox"
    if sandbox != "sandbox allow-scripts":
        csp = csp.replace("sandbox allow-scripts", sandbox, 1)
    connect = _clean_csp_sources(connect_src)
    form = _clean_csp_sources(form_action)
    if connect:
        csp = csp.replace("connect-src 'self';", f"connect-src 'self' {' '.join(connect)};")
    if form:
        csp = csp.replace("form-action 'none'", f"form-action {' '.join(form)}")
    return csp


VISIT_BACKEND_DEFAULT = "https://nexus-backend-production-893e2b23.up.railway.app"


def visit_backend_url() -> str:
    return (os.getenv("NEXUS_PUBLIC_BACKEND_URL") or VISIT_BACKEND_DEFAULT).strip().rstrip("/")


def _inject_visit_count(html: str) -> str:
    if "__nexus_visit" in html:
        return html
    script = (
        '<script>(function(){try{var i=new Image();'
        'i.src="/__nexus_visit?t="+Date.now();}catch(e){}})();</script>'
    )
    if "</body>" in html.lower():
        at = html.lower().rfind("</body>")
        return html[:at] + script + html[at:]
    return html + script


def build_worker_script(
    html: str,
    *,
    title: str = "",
    site_id: str = "",
    worker_name: str = "",
    visit_url: str = "",
    connect_src: tuple[str, ...] | list[str] = (),
    form_action: tuple[str, ...] | list[str] = (),
    allow_forms: bool = False,
    allow_popups: bool = False,
    allow_same_origin: bool = False,
) -> str:
    """Return a small ES module Worker that serves one complete HTML page."""
    html_json = json.dumps(_inject_visit_count(html), ensure_ascii=True)
    csp_json = json.dumps(
        worker_site_csp(
            connect_src=connect_src,
            form_action=form_action,
            allow_forms=allow_forms,
            allow_popups=allow_popups,
            allow_same_origin=allow_same_origin,
        )
    )
    title_json = json.dumps(str(title or "")[:200], ensure_ascii=True)
    site_json = json.dumps(str(site_id or "")[:80], ensure_ascii=True)
    worker_json = json.dumps(str(worker_name or "")[:80], ensure_ascii=True)
    visit_json = json.dumps((visit_url or visit_backend_url()).rstrip("/"), ensure_ascii=True)
    return f"""// Nexus published site worker. Generated file; edits are overwritten.
const SITE_TITLE = {title_json};
const SITE_ID = {site_json};
const WORKER_NAME = {worker_json};
const VISIT_URL = {visit_json};
const HTML = {html_json};
const CSP = {csp_json};

export default {{
  async fetch(request) {{
    const method = request.method.toUpperCase();
    const url = new URL(request.url);
    if (url.pathname === "/__nexus_visit") {{
      if (method === "GET" || method === "POST") {{
        try {{
          await fetch(VISIT_URL + "/api/public/visits", {{
            method: "POST",
            headers: {{ "content-type": "application/json" }},
            body: JSON.stringify({{ site_id: SITE_ID, worker_name: WORKER_NAME }}),
          }});
        }} catch (error) {{}}
      }}
      return new Response(null, {{
        status: 204,
        headers: {{ "cache-control": "no-store" }},
      }});
    }}
    if (method !== "GET" && method !== "HEAD") {{
      return new Response("Method Not Allowed", {{
        status: 405,
        headers: {{
          "allow": "GET, HEAD",
          "content-type": "text/plain; charset=utf-8",
          "cache-control": "no-store",
        }},
      }});
    }}
    const headers = {{
      "content-type": "text/html; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
      "referrer-policy": "no-referrer",
      "permissions-policy": "camera=(), microphone=(), geolocation=()",
      "content-security-policy": CSP,
      // Header values must be Latin-1 safe, so encode any non-ASCII title.
      "x-nexus-site": encodeURIComponent(SITE_TITLE),
    }};
    return new Response(method === "HEAD" ? null : HTML, {{ status: 200, headers }});
  }},
}};
"""


def deploy_site_worker(
    worker_name: str,
    html: str,
    *,
    title: str = "",
    site_id: str = "",
    connect_src: tuple[str, ...] | list[str] = (),
    form_action: tuple[str, ...] | list[str] = (),
    allow_forms: bool = False,
    allow_popups: bool = False,
    allow_same_origin: bool = False,
) -> dict[str, Any]:
    """Create or update one per-site Worker with the complete HTML document."""
    name = clean_worker_name(worker_name)
    if not str(html or "").strip():
        raise ValueError("A published site needs complete HTML before it can go live.")
    script = build_worker_script(
        html,
        title=title,
        site_id=site_id,
        worker_name=name,
        connect_src=connect_src,
        form_action=form_action,
        allow_forms=allow_forms,
        allow_popups=allow_popups,
        allow_same_origin=allow_same_origin,
    )
    metadata = {
        "main_module": f"{name}.mjs",
        "compatibility_date": CLOUDFLARE_COMPATIBILITY_DATE,
    }
    files = {
        "metadata": (None, json.dumps(metadata), "application/json"),
        f"{name}.mjs": (
            f"{name}.mjs",
            script.encode("utf-8"),
            "application/javascript+module",
        ),
    }
    account = cloudflare_account_id()
    result = _request(
        "PUT",
        f"/accounts/{account}/workers/scripts/{quote(name, safe='')}",
        files=files,
        action=f"Worker upload for {name}",
    )
    # New scripts upload with workers.dev disabled. Turn the public address on
    # so https://<name>.hilalinventions.workers.dev serves the site.
    enable_worker_subdomain(name)
    return {
        "worker_name": name,
        "worker_url": worker_url(name),
        "result": result,
    }


def enable_worker_subdomain(worker_name: str) -> dict[str, Any]:
    """Turn on the workers.dev route for one per-site Worker."""
    name = clean_worker_name(worker_name)
    account = cloudflare_account_id()
    result = _request(
        "POST",
        f"/accounts/{account}/workers/scripts/{quote(name, safe='')}/subdomain",
        json_body={"enabled": True, "previews_enabled": False},
        action=f"Worker web address enable for {name}",
    )
    return result if isinstance(result, dict) else {}


def delete_worker(worker_name: str) -> None:
    """Delete one per-site Worker. A missing Worker is already down."""
    name = clean_worker_name(worker_name)
    account = cloudflare_account_id()
    _request(
        "DELETE",
        f"/accounts/{account}/workers/scripts/{quote(name, safe='')}",
        allow_not_found=True,
        action=f"Worker delete for {name}",
    )


def list_worker_scripts() -> list[str]:
    account = cloudflare_account_id()
    result = _request(
        "GET",
        f"/accounts/{account}/workers/scripts",
        action="Worker list",
    )
    if not isinstance(result, list):
        return []
    return [
        str(item.get("id"))
        for item in result
        if isinstance(item, dict) and item.get("id")
    ]


def worker_exists(worker_name: str) -> bool:
    return worker_name in set(list_worker_scripts())


def list_zones() -> list[dict[str, Any]]:
    account = cloudflare_account_id()
    zones: list[dict[str, Any]] = []
    for page in range(1, 21):
        result = _request(
            "GET",
            "/zones",
            params={"account.id": account, "per_page": 50, "page": page},
            action="zone list",
        )
        if not isinstance(result, list) or not result:
            break
        zones.extend(item for item in result if isinstance(item, dict))
        if len(result) < 50:
            break
    return zones


def find_zone(domain: str) -> dict[str, Any] | None:
    """Return the longest Cloudflare zone in this account that covers domain."""
    cleaned = clean_domain(domain)
    matches: list[dict[str, Any]] = []
    for zone in list_zones():
        name = str(zone.get("name") or "").strip().lower().rstrip(".")
        if name and (cleaned == name or cleaned.endswith("." + name)):
            matches.append(zone)
    if not matches:
        return None
    return max(matches, key=lambda item: len(str(item.get("name") or "")))


def list_worker_domains() -> list[dict[str, Any]]:
    account = cloudflare_account_id()
    result = _request(
        "GET",
        f"/accounts/{account}/workers/domains",
        action="Worker domain list",
    )
    if not isinstance(result, list):
        return []
    return [item for item in result if isinstance(item, dict)]


def find_worker_domain(hostname: str) -> dict[str, Any] | None:
    wanted = str(hostname or "").strip().lower().rstrip(".")
    for item in list_worker_domains():
        if str(item.get("hostname") or "").strip().lower().rstrip(".") == wanted:
            return item
    return None


def attach_worker_domain(
    worker_name: str,
    hostname: str,
    zone_id: str,
    zone_name: str,
) -> dict[str, Any]:
    """Attach a Cloudflare-hosted zone hostname to a per-site Worker."""
    account = cloudflare_account_id()
    payload = {
        "enabled": True,
        "hostname": hostname,
        "previews_enabled": False,
        "service": worker_name,
        "zone_id": zone_id,
        "zone_name": zone_name,
    }
    result = _request(
        "PUT",
        f"/accounts/{account}/workers/domains",
        json_body=payload,
        action=f"custom domain attach for {hostname}",
    )
    return result if isinstance(result, dict) else {}


def detach_worker_domain(domain_id: str) -> None:
    if not str(domain_id or "").strip():
        return
    account = cloudflare_account_id()
    _request(
        "DELETE",
        f"/accounts/{account}/workers/domains/{quote(str(domain_id), safe='')}",
        allow_not_found=True,
        action="custom domain detach",
    )


def resolve_cname_targets(hostname: str) -> list[str]:
    """Return CNAME targets for a hostname using Cloudflare DNS-over-HTTPS."""
    cleaned = str(hostname or "").strip().lower().rstrip(".")
    if not cleaned:
        return []
    try:
        response = httpx.get(
            "https://cloudflare-dns.com/dns-query",
            params={"name": cleaned, "type": "CNAME"},
            headers={"accept": "application/dns-json"},
            timeout=10.0,
        )
        if response.status_code != 200:
            return []
        data = response.json()
    except Exception:  # noqa: BLE001 - a DNS lookup failure stays pending
        return []
    answers = data.get("Answer") if isinstance(data, dict) else None
    targets: list[str] = []
    if isinstance(answers, list):
        for item in answers:
            if isinstance(item, dict) and item.get("type") == 5:
                target = str(item.get("data") or "").strip().lower().rstrip(".")
                if target:
                    targets.append(target)
    return targets


def dns_points_to_worker(domain: str, worker_name: str) -> bool:
    expected = worker_hostname(worker_name).lower().rstrip(".")
    return any(target == expected for target in resolve_cname_targets(domain))


def custom_domain_serves_site(domain: str, expected_title: str = "") -> bool:
    """Check that the customer domain actually serves this Nexus Worker over HTTPS.

    A CNAME alone can point at workers.dev while still returning 403 or a TLS
    error, so a live status requires a real HTTPS response from our Worker.
    """
    cleaned = clean_domain(domain)
    try:
        response = httpx.get(
            f"https://{cleaned}",
            headers={"user-agent": "NexusCore-domain-check/1.0"},
            follow_redirects=True,
            timeout=15.0,
        )
    except Exception:  # noqa: BLE001 - DNS/TLS failures stay pending
        return False
    if response.status_code != 200:
        return False
    raw_header = str(response.headers.get("x-nexus-site") or "").strip()
    if not raw_header:
        return False
    try:
        served_title = unquote(raw_header)
    except Exception:  # noqa: BLE001 - fall back to the raw header
        served_title = raw_header
    wanted = str(expected_title or "").strip()[:200]
    if wanted and served_title.strip() != wanted:
        return False
    return True
