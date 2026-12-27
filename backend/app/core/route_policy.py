"""Explicit public-route registry used by the security route test.

Every route in the backend must either:
- require a signed-in session/owner dependency, or
- match one of the explicit public entries below, or
- use one of the explicit alternative auth mechanisms below (API key / runner token).
A new route that has none of these makes tests/test_security_audit.py fail.
"""

from __future__ import annotations

import re

from fastapi.routing import APIRoute

# (method, path regex, reason)
PUBLIC_ROUTES: tuple[tuple[str, str, str], ...] = (
    ("GET", r"^/health$", "Host health check."),
    ("GET", r"^/api/health$", "Host health check."),
    ("GET", r"^/api/version$", "Build and route count."),
    ("GET", r"^/api/auth/session$", "Session refresh; returns no account without a valid token."),
    ("POST", r"^/api/auth/signup$", "Create an account; rate limited."),
    ("POST", r"^/api/auth/signin$", "Sign in; rate limited."),
    ("POST", r"^/api/auth/signout$", "Sign out; clears the session."),
    ("POST", r"^/api/auth/recover$", "Recover with a one-time code; rate limited."),
    ("GET", r"^/api/auth/google/start$", "OAuth start with signed state."),
    ("GET", r"^/api/auth/google/callback$", "OAuth callback; state is signed."),
    ("GET", r"^/api/music/callback$", "Spotify OAuth callback; signed state identifies the account."),
    ("POST", r"^/api/quotes$", "Public quote form; honeypot and rate limited."),
    ("GET", r"^/api/router/link-all/oauth/[^/]+/callback$", "OAuth callback; state is signed."),
    ("GET", r"^/api/assistant/models$", "Public model slot label; no account data."),
    ("GET", r"^/addons/widget\.js$", "Public chat widget script."),
    ("GET", r"^/addons/widget/[^/]+/config$", "Public widget config keyed by widget key."),
    ("POST", r"^/addons/widget/[^/]+/chat$", "Public widget chat keyed by widget key; rate limited."),
    ("POST", r"^/addons/widget/[^/]+/bookings$", "Public appointment booking keyed by widget key; rate limited."),
    ("POST", r"^/addons/webhooks/missed-call/[^/]+$", "Twilio signed webhook; keyed by widget key."),
    ("POST", r"^/addons/voice/[^/]+/incoming$", "Telephony signed webhook; keyed by widget key."),
    ("POST", r"^/addons/voice/[^/]+/speech$", "Telephony signed webhook; keyed by widget key."),
    ("POST", r"^/addons/voice/[^/]+/status$", "Telephony signed webhook; keyed by widget key."),
    ("POST", r"^/api/public/visits$", "First-party visit beacon from a published site; same-origin check in handler."),
    ("GET", r"^/s/assets/[^/]+$", "Published site asset at a public URL."),
    ("GET", r"^/s/[^/]+$", "Published public site."),
    ("GET", r"^/docs$", "OpenAPI docs page."),
    ("GET", r"^/docs/oauth2-redirect$", "OpenAPI docs redirect."),
    ("GET", r"^/openapi\.json$", "OpenAPI schema."),
    ("GET", r"^/redoc$", "OpenAPI redoc page."),
)

# Routes guarded by a credential that is not a browser session cookie.
ALT_AUTH_ROUTES: tuple[tuple[str, str, str], ...] = (
    ("POST", r"^/api/assistant/message$", "Assistant API key or signed-in session checked in the handler."),
    ("POST", r"^/api/phone-bot/sms$", "Twilio signature checked in the handler; session not required."),
    ("POST", r"^/api/local-runner/runner/claim$", "X-Runner-Token dependency."),
    ("POST", r"^/api/local-runner/runner/jobs/[^/]+/complete$", "X-Runner-Token dependency."),
    ("POST", r"^/api/local-runner/runner/organizer/report$", "X-Runner-Token dependency."),
    ("POST", r"^/v1/chat/completions$", "OpenAI-compatible API key checked in the handler."),
    ("GET", r"^/v1/models$", "OpenAI-compatible API key checked in the handler."),
    ("POST", r"^/api/autonomy/pass$", "Owner session or scheduler secret checked in the handler."),
    ("POST", r"^/api/swarm/sweep$", "Owner session or scheduler secret checked in the handler."),
    ("POST", r"^/api/pipeline/discover$", "Owner session or scheduler secret checked in the handler."),
    ("POST", r"^/api/pipeline/run$", "Owner session or scheduler secret checked in the handler."),
)

AUTH_DEPENDENCIES = frozenset(
    {
        "get_current_user",
        "get_admin_user",
        "get_runner_user",
        "_runner_user",
        "_authenticate",
    }
)


def route_is_public(method: str, path: str) -> bool:
    return any(method == m and re.match(pattern, path) for m, pattern, _ in PUBLIC_ROUTES)


def route_is_alt_auth(method: str, path: str) -> bool:
    return any(method == m and re.match(pattern, path) for m, pattern, _ in ALT_AUTH_ROUTES)


def dependency_names(route: APIRoute) -> set[str]:
    names: set[str] = set()

    def walk(dependant) -> None:
        for dep in dependant.dependencies:
            call = dep.call
            names.add(getattr(call, "__name__", repr(call)))
            walk(dep)

    dependant = getattr(route, "dependant", None)
    if dependant is not None:
        walk(dependant)
    return names


def iter_api_routes(app) -> list[tuple[str, str, APIRoute]]:
    """Return (method, full path, route) for every HTTP route under the app."""

    def walk(routes, prefix: str = "") -> list[tuple[str, str, APIRoute]]:
        found: list[tuple[str, str, APIRoute]] = []
        for route in routes:
            if hasattr(route, "original_router"):
                context = getattr(route, "include_context", None)
                part = getattr(context, "prefix", "") or ""
                found.extend(walk(route.original_router.routes, prefix + part))
            elif isinstance(route, APIRoute):
                full = prefix + route.path
                for method in sorted(route.methods or []):
                    if method in {"HEAD", "OPTIONS"}:
                        continue
                    found.append((method, full, route))
        return found

    return walk(app.routes)
