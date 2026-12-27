"""Shared security helpers: rate limits, Twilio signatures and header values."""

from __future__ import annotations

import base64
import hashlib
import hmac
import math
import os
import re
import threading
import time
from collections import deque
from typing import Any
from urllib.parse import parse_qs

from fastapi import HTTPException, Request

# --------------------------------------------------------------------------
# Rate limiting (in-process sliding window; one bucket per identity)
# --------------------------------------------------------------------------


class SlidingWindowLimiter:
    """Small in-memory limiter. Each process has its own buckets."""

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window: float, *, now: float | None = None) -> tuple[bool, int]:
        moment = time.monotonic() if now is None else now
        cutoff = moment - max(1.0, window)
        ceiling = max(1, int(limit))
        with self._lock:
            bucket = self._events.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= ceiling:
                retry = max(1, int(math.ceil(bucket[0] + window - moment)))
                return False, retry
            bucket.append(moment)
        return True, 0

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._events.clear()
            else:
                self._events.pop(key, None)


# (label, regex, methods, limit, window_seconds, bucket_path)
RATE_RULES: tuple[tuple[str, str, frozenset[str], int, int, bool], ...] = (
    ("auth", r"^/api/auth/(signin|signup|recover)$", frozenset({"POST"}), 10, 300, False),
    ("auth-recovery", r"^/api/auth/recovery-code$", frozenset({"POST"}), 20, 300, False),
    ("chat", r"^/api/chat$", frozenset({"POST"}), 30, 60, False),
    ("study", r"^/api/study/sessions$", frozenset({"POST"}), 20, 60, False),
    ("brand", r"^/api/brand-kits$", frozenset({"POST"}), 10, 300, False),
    ("design", r"^/api/design-skill/check$", frozenset({"POST"}), 20, 300, False),
    ("assistant", r"^/api/assistant/message$", frozenset({"POST"}), 30, 60, False),
    ("built-sites", r"^/api/built-sites(?:/.*)?$", frozenset({"POST", "PATCH", "PUT"}), 30, 60, False),
    ("reels", r"^/api/reels(?:/.*)?$", frozenset({"POST"}), 40, 60, False),
    ("client-addons", r"^/api/client-addons(?:/.*)?$", frozenset({"POST", "PUT", "PATCH"}), 40, 60, False),
    ("email", r"^/api/email(?:/.*)?$", frozenset({"POST", "PUT", "PATCH", "DELETE"}), 40, 60, False),
    ("research", r"^/api/research$", frozenset({"POST"}), 15, 300, False),
    ("pipeline", r"^/api/pipeline/(run|discover)$", frozenset({"POST"}), 10, 300, False),
    ("router", r"^/api/router(?:/.*)?$", frozenset({"POST", "PUT", "PATCH", "DELETE"}), 80, 60, False),
    ("business-researcher", r"^/api/business/researcher(?:/.*)?$", frozenset({"POST", "PATCH"}), 20, 300, False),
    ("browser-actions", r"^/api/browser-actions(?:/.*)?$", frozenset({"POST", "PUT"}), 30, 60, False),
    ("local-ai", r"^/api/local-ai(?:/.*)?$", frozenset({"POST", "PUT"}), 20, 300, False),
    ("v1-chat", r"^/v1/chat/completions$", frozenset({"POST"}), 120, 60, False),
    ("widget-chat", r"^/addons/widget/[^/]+/chat$", frozenset({"POST"}), 30, 60, True),
    ("widget-bookings", r"^/addons/widget/[^/]+/bookings$", frozenset({"POST"}), 20, 300, True),
    ("voice-speech", r"^/addons/voice/[^/]+/speech$", frozenset({"POST"}), 60, 60, True),
    ("voice-call", r"^/addons/voice/[^/]+/(incoming|status)$", frozenset({"POST"}), 120, 60, True),
    ("missed-call", r"^/addons/webhooks/missed-call/[^/]+$", frozenset({"POST"}), 60, 60, True),
)
_COMPILED_RULES = tuple(
    (label, re.compile(pattern), methods, limit, window, by_path)
    for label, pattern, methods, limit, window, by_path in RATE_RULES
)


def client_ip(request: Request) -> str:
    """Use the direct peer address. Do not trust spoofable forwarding headers."""
    return request.client.host if request.client else "unknown"


def rate_identity(request: Request) -> str:
    """Bucket by the session token when there is one, else by IP."""
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        digest = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()[:24]
        return f"token:{digest}"
    cookie = request.cookies.get("nexus_session", "")
    if cookie:
        return f"session:{hashlib.sha256(cookie.encode('utf-8')).hexdigest()[:24]}"
    return f"ip:{client_ip(request)}"


def match_rate_rule(method: str, path: str) -> tuple[str, int, int, bool] | None:
    for label, pattern, methods, limit, window, by_path in _COMPILED_RULES:
        if method.upper() in methods and pattern.match(path):
            return label, limit, window, by_path
    return None


# --------------------------------------------------------------------------
# Twilio webhook signatures
# --------------------------------------------------------------------------


def twilio_signature(url: str, form: dict[str, Any], token: str) -> str:
    payload = url + "".join(f"{key}{form[key]}" for key in sorted(form))
    digest = hmac.new(token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


def candidate_webhook_urls(request: Request) -> list[str]:
    urls = [str(request.url)]
    public = os.environ.get("NEXUS_PUBLIC_BACKEND_URL", "").strip().rstrip("/")
    if public:
        query = request.url.query
        urls.append(f"{public}{request.url.path}" + (f"?{query}" if query else ""))
    return list(dict.fromkeys(urls))


def verify_twilio_request(request: Request, form: dict[str, Any], token: str) -> bool:
    supplied = (request.headers.get("x-twilio-signature") or "").strip()
    if not token or not supplied:
        return False
    for url in candidate_webhook_urls(request):
        if hmac.compare_digest(supplied, twilio_signature(url, form, token)):
            return True
    return False


def parse_form_body(raw: bytes) -> dict[str, str]:
    parsed = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
    return {key: values[0] for key, values in parsed.items() if values}


def require_twilio_signature(request: Request, form: dict[str, Any]) -> None:
    """Reject an unsigned or wrongly signed Twilio webhook. Fail closed."""
    token = (os.environ.get("TWILIO_AUTH_TOKEN") or "").strip()
    if not token:
        raise HTTPException(
            status_code=503,
            detail="Twilio webhook signing is not configured on this server. Set TWILIO_AUTH_TOKEN to enable this webhook.",
        )
    if not verify_twilio_request(request, form, token):
        raise HTTPException(status_code=403, detail="Invalid Twilio signature.")


# --------------------------------------------------------------------------
# Response header values
# --------------------------------------------------------------------------

API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
HSTS = "max-age=31536000; includeSubDomains"
