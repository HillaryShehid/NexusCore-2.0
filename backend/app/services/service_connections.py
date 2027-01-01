"""Service connections for non-email, non-AI-key integrations.

Status and live tests for Google sign-in, GitHub, Cloudflare and Turso. Every
secret is read from the backend environment or a local gitignored secret file
on the same machine. Nothing here returns a secret to the browser or stores
one in the database.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from app import db
from app.core.config import settings
from app.services import cloudflare_service
from app.services.google_oauth import google_credentials

GITHUB_API_BASE = "https://api.github.com"
GITHUB_REPO_DEFAULT = "HillaryShehid/NexusCore-2.0"
GITHUB_TOKEN_FILE_ENV = "NEXUS_GITHUB_TOKEN_FILE"
GITHUB_TOKEN_FILE_NAME = "secrets/github-token.txt"
GOOGLE_DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"
HTTP_TIMEOUT_SECONDS = 15.0

GOOGLE_HELP = (
    "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in backend/.env, or save "
    "the Google client JSON as secrets/google-oauth.json, then restart the backend."
)
CLOUDFLARE_HELP = (
    "Set CLOUDFLARE_API_TOKEN in backend/.env, or save the token as "
    "secrets/cloudflare-workers-token.txt, then restart the backend."
)
TURSO_HELP = (
    "Set TURSO_DATABASE_URL and TURSO_AUTH_TOKEN in backend/.env, or save the "
    "Turso file as secrets/turso-nexuscore.txt, then restart the backend."
)
GITHUB_HELP = (
    "For private repositories set GITHUB_TOKEN in backend/.env, or save a token "
    "as secrets/github-token.txt, then restart the backend."
)


def _default_github_paths() -> list[Path]:
    service_dir = Path(__file__).resolve().parent
    backend_root = service_dir.parents[1]
    repo_root = backend_root.parent
    return [
        Path.cwd() / GITHUB_TOKEN_FILE_NAME,
        repo_root / GITHUB_TOKEN_FILE_NAME,
        backend_root / GITHUB_TOKEN_FILE_NAME,
    ]


def _read_first_line(paths: list[Path]) -> str:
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


def github_token() -> str:
    """Optional GitHub token from the environment or a local saved file."""
    env_token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    if env_token:
        return env_token
    configured = (settings.github_token or "").strip()
    if configured:
        return configured
    override = os.environ.get(GITHUB_TOKEN_FILE_ENV)
    if override is not None:
        paths = [Path(override)] if override.strip() else []
    else:
        paths = _default_github_paths()
    return _read_first_line(paths)


def github_repo() -> str:
    env_repo = (os.environ.get("GITHUB_REPO") or "").strip()
    if env_repo:
        return env_repo
    return (settings.github_repo or "").strip() or GITHUB_REPO_DEFAULT


def _github_source(token: str) -> str:
    if (os.environ.get("GITHUB_TOKEN") or settings.github_token or "").strip():
        return "env"
    return "file" if token else "none"


def list_connections() -> list[dict[str, Any]]:
    """Configuration status for every non-email, non-AI-key connection."""
    connections: list[dict[str, Any]] = []

    google_id, google_secret = google_credentials()
    google_ready = bool(google_id and google_secret)
    google_env = bool(
        (settings.google_client_id or "").strip()
        and (settings.google_client_secret or "").strip()
    )
    connections.append(
        {
            "id": "google",
            "name": "Google sign-in",
            "configured": google_ready,
            "status": "ready" if google_ready else "needs_setup",
            "source": "env" if google_env else ("file" if google_ready else "none"),
            "detail": (
                "OAuth client is loaded from this machine. The Continue with Google "
                "button starts sign-in for this client."
                if google_ready
                else "Google sign-in is off until this backend has its OAuth client."
            ),
            "next_step": "" if google_ready else GOOGLE_HELP,
        }
    )

    repo = github_repo()
    token = github_token()
    connections.append(
        {
            "id": "github",
            "name": "GitHub",
            "configured": True,
            "status": "ready",
            "source": _github_source(token),
            "detail": (
                f"Repository {repo} through the GitHub API. "
                + (
                    "A token is loaded from this machine."
                    if token
                    else "No token is set; public repositories work without one."
                )
            ),
            "next_step": "" if token else GITHUB_HELP,
        }
    )

    cf_token = cloudflare_service.cloudflare_api_token()
    cf_ready = bool(cf_token)
    cf_env = bool(
        (os.environ.get("CLOUDFLARE_API_TOKEN") or settings.cloudflare_api_token or "").strip()
    )
    connections.append(
        {
            "id": "cloudflare",
            "name": "Cloudflare",
            "configured": cf_ready,
            "status": "ready" if cf_ready else "needs_setup",
            "source": "env" if cf_env else ("file" if cf_ready else "none"),
            "detail": (
                f"Account {cloudflare_service.cloudflare_account_id()}; Workers subdomain "
                f"{cloudflare_service.cloudflare_workers_subdomain()}."
                if cf_ready
                else "No Cloudflare API token is on this backend."
            ),
            "next_step": "" if cf_ready else CLOUDFLARE_HELP,
        }
    )

    turso_url, turso_token = db.turso_credentials()
    turso_ready = bool(turso_url and turso_token)
    turso_partial = bool(turso_url) != bool(turso_token)
    turso_env = bool(
        (settings.turso_database_url or "").strip()
        and (settings.turso_auth_token or "").strip()
    )
    turso_host = urlsplit(turso_url).hostname or turso_url if turso_url else ""
    if turso_ready:
        turso_detail = f"Database at {turso_host} (Turso libSQL)."
        turso_status = "ready"
        turso_next = ""
    elif turso_partial:
        turso_detail = "Turso is only partly configured. Set both TURSO_DATABASE_URL and TURSO_AUTH_TOKEN."
        turso_status = "error"
        turso_next = TURSO_HELP
    else:
        turso_detail = "Using the local SQLite file. No Turso connection is set."
        turso_status = "needs_setup"
        turso_next = TURSO_HELP
    connections.append(
        {
            "id": "turso",
            "name": "Turso",
            "configured": turso_ready,
            "status": turso_status,
            "source": "env" if turso_env else ("file" if turso_ready else "none"),
            "detail": turso_detail,
            "next_step": turso_next,
        }
    )

    return connections


def _result(ok: bool, message: str) -> dict[str, Any]:
    return {"ok": ok, "message": message}


def _test_google() -> dict[str, Any]:
    client_id, client_secret = google_credentials()
    if not client_id or not client_secret:
        return _result(False, f"Google sign-in is not set up. {GOOGLE_HELP}")
    try:
        response = httpx.get(GOOGLE_DISCOVERY_URL, timeout=HTTP_TIMEOUT_SECONDS)
    except httpx.HTTPError:
        return _result(False, "Could not reach Google to check the sign-in setup.")
    if int(response.status_code) >= 400:
        return _result(False, f"Google returned HTTP {response.status_code}.")
    return _result(True, "Google sign-in is configured and Google answered.")


def _test_github() -> dict[str, Any]:
    repo = github_repo()
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "NexusCore/0.1 (service connections)",
    }
    token = github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = httpx.get(
            f"{GITHUB_API_BASE}/repos/{repo}",
            headers=headers,
            timeout=HTTP_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError:
        return _result(False, "Could not reach GitHub.")
    status_code = int(response.status_code)
    if status_code == 200:
        try:
            body = response.json()
            full_name = str(body.get("full_name") or repo) if isinstance(body, dict) else repo
        except ValueError:
            full_name = repo
        return _result(True, f"GitHub answered for {full_name}.")
    if status_code == 404:
        return _result(False, f"GitHub could not find {repo}. Check GITHUB_REPO.")
    if status_code in {401, 403}:
        if token:
            return _result(False, "GitHub rejected the token. Check GITHUB_TOKEN.")
        return _result(False, f"GitHub returned HTTP {status_code}. {GITHUB_HELP}")
    return _result(False, f"GitHub returned HTTP {status_code}.")


def _test_cloudflare() -> dict[str, Any]:
    if not cloudflare_service.cloudflare_configured():
        return _result(False, f"Cloudflare is not set up. {CLOUDFLARE_HELP}")
    try:
        verified = cloudflare_service.verify_token()
    except cloudflare_service.CloudflareError as exc:
        return _result(False, str(exc))
    status = str(verified.get("status") or "")
    if status == "active":
        return _result(
            True, f"Cloudflare token is active for account {verified.get('account_id', '')}."
        )
    return _result(False, f"Cloudflare answered with token status '{status or 'unknown'}'.")


def _test_turso() -> dict[str, Any]:
    url, token = db.turso_credentials()
    if not url and not token:
        return _result(False, f"Turso is not configured. {TURSO_HELP}")
    if not url or not token:
        return _result(
            False,
            "Turso is only partly configured. Set both TURSO_DATABASE_URL and TURSO_AUTH_TOKEN.",
        )
    health = db.database_health()
    if health.backend == "turso" and health.connected:
        return _result(True, "Turso answered the database check.")
    return _result(False, health.detail or "Turso did not answer the database check.")


TESTERS = {
    "google": _test_google,
    "github": _test_github,
    "cloudflare": _test_cloudflare,
    "turso": _test_turso,
}


def test_connection(connection_id: str) -> dict[str, Any]:
    tester = TESTERS.get(connection_id)
    if tester is None:
        raise KeyError(connection_id)
    return tester()
