"""Google sign-in helpers: signed state, code exchange and ID token checks.

The state is stateless: a short-lived signed payload carrying the return origin
and a nonce. No Google secret ever reaches the browser, and only the ID token
claims from Google are trusted after the RS256 signature, issuer, audience,
expiry, nonce and verified email are checked.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
GOOGLE_SCOPE = "openid email profile"
STATE_TTL_SECONDS = 10 * 60
JWKS_TTL_SECONDS = 60 * 60
GOOGLE_CLIENT_FILE_ENV = "GOOGLE_OAUTH_CLIENT_FILE"
GOOGLE_CLIENT_FILE_NAME = "secrets/google-oauth.json"

_JWKS_CACHE: dict[str, Any] = {"fetched_at": 0.0, "keys": {}}


def _default_client_paths() -> list[Path]:
    service_dir = Path(__file__).resolve().parent
    backend_root = service_dir.parents[1]
    repo_root = backend_root.parent
    return [
        Path.cwd() / GOOGLE_CLIENT_FILE_NAME,
        repo_root / GOOGLE_CLIENT_FILE_NAME,
        backend_root / GOOGLE_CLIENT_FILE_NAME,
    ]


def _read_client_file() -> tuple[str, str]:
    """Read a Google OAuth client JSON saved on this machine (gitignored)."""
    override = os.environ.get(GOOGLE_CLIENT_FILE_ENV)
    if override is not None:
        paths = [Path(override)] if override.strip() else []
    else:
        paths = _default_client_paths()
    for path in paths:
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        for key in ("web", "installed"):
            inner = data.get(key)
            if isinstance(inner, dict):
                data = inner
                break
        client_id = str(data.get("client_id") or "").strip()
        client_secret = str(data.get("client_secret") or "").strip()
        if client_id and client_secret:
            return client_id, client_secret
    return "", ""


def google_credentials() -> tuple[str, str]:
    """Client id and secret from the environment, else a local client JSON file.

    Never returns a secret to a caller that sends it to the browser.
    """
    from app.core.config import settings

    env_id = (settings.google_client_id or "").strip()
    env_secret = (settings.google_client_secret or "").strip()
    if env_id and env_secret:
        return env_id, env_secret
    file_id, file_secret = _read_client_file()
    return env_id or file_id, env_secret or file_secret


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padded = text + "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _sign(secret: str, payload: str) -> str:
    digest = hmac.new(
        secret.encode("utf-8"), payload.encode("ascii"), hashlib.sha256
    ).digest()
    return _b64url_encode(digest)


def build_state(
    secret: str,
    return_to: str,
    nonce: str,
    *,
    ttl: int = STATE_TTL_SECONDS,
    now: float | None = None,
) -> str:
    """Sign a short-lived state value for one Google sign-in attempt."""
    issued = int(time.time() if now is None else now)
    payload = {
        "return_to": return_to,
        "nonce": nonce,
        "iat": issued,
        "exp": issued + max(1, ttl),
    }
    body = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    return f"{body}.{_sign(secret, body)}"


def read_state(secret: str, state: str, *, now: float | None = None) -> dict[str, Any]:
    """Return the state payload or raise ValueError when it is forged or old."""
    body, _, signature = (state or "").partition(".")
    if not body or not signature:
        raise ValueError("Sign-in state is missing.")
    if not hmac.compare_digest(signature, _sign(secret, body)):
        raise ValueError("Sign-in state is not valid.")
    try:
        payload = json.loads(_b64url_decode(body))
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValueError("Sign-in state is not valid.") from exc
    current = int(time.time() if now is None else now)
    if not isinstance(payload, dict) or int(payload.get("exp", 0)) <= current:
        raise ValueError("Sign-in state has expired.")
    return payload


def build_auth_url(client_id: str, redirect_uri: str, state: str, nonce: str) -> str:
    """The Google consent URL for one sign-in attempt."""
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": GOOGLE_SCOPE,
            "state": state,
            "nonce": nonce,
            "prompt": "select_account",
        }
    )
    return f"{GOOGLE_AUTH_URL}?{query}"


def exchange_code(
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    *,
    timeout: float = 15.0,
) -> str:
    """Exchange an authorization code for Google's ID token."""
    cleaned_code = (code or "").strip()
    if not cleaned_code:
        raise ValueError("Google did not return an authorization code.")
    try:
        response = httpx.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": cleaned_code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            },
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise ValueError("Google could not be reached to finish sign-in.") from exc
    if response.status_code != 200:
        raise ValueError("Google did not accept the sign-in code.")
    try:
        body = response.json()
    except ValueError as exc:
        raise ValueError("Google returned an unreadable token response.") from exc
    id_token = body.get("id_token") if isinstance(body, dict) else None
    if not isinstance(id_token, str) or not id_token:
        raise ValueError("Google did not return an ID token.")
    return id_token


def _fetch_jwks(*, timeout: float = 15.0) -> dict[str, Any]:
    response = httpx.get(GOOGLE_JWKS_URL, timeout=timeout)
    response.raise_for_status()
    body = response.json()
    keys = body.get("keys", []) if isinstance(body, dict) else []
    return {
        key["kid"]: key
        for key in keys
        if isinstance(key, dict) and isinstance(key.get("kid"), str)
    }


def _google_keys() -> dict[str, Any]:
    now = time.time()
    if (
        not _JWKS_CACHE["keys"]
        or now - float(_JWKS_CACHE["fetched_at"]) > JWKS_TTL_SECONDS
    ):
        _JWKS_CACHE["keys"] = _fetch_jwks()
        _JWKS_CACHE["fetched_at"] = now
    return _JWKS_CACHE["keys"]


def _public_key_from_jwk(jwk: dict[str, Any]):
    certs = jwk.get("x5c") or []
    if not certs:
        raise ValueError("Google signing key has no certificate.")
    certificate = x509.load_der_x509_certificate(base64.b64decode(certs[0]))
    return certificate.public_key()


def _public_key_for(kid: str):
    keys = _google_keys()
    jwk = keys.get(kid)
    if jwk is None:
        # Google rotates its keys. Try one fresh fetch for an unknown key id.
        _JWKS_CACHE["fetched_at"] = 0.0
        jwk = _google_keys().get(kid)
    if jwk is None:
        raise ValueError("Google signing key not found.")
    return _public_key_from_jwk(jwk)


def verify_id_token(
    id_token: str,
    client_id: str,
    *,
    nonce: str | None = None,
    now: float | None = None,
    keys: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check Google's ID token and return its claims.

    Checks the RS256 signature, issuer, audience, expiry, optional nonce and
    that Google marked the email address as verified.
    """
    parts = (id_token or "").split(".")
    if len(parts) != 3:
        raise ValueError("The Google ID token is not valid.")
    header_b64, payload_b64, signature_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64))
        claims = json.loads(_b64url_decode(payload_b64))
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValueError("The Google ID token is not readable.") from exc
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise ValueError("The Google ID token is not valid.")
    if header.get("alg") != "RS256":
        raise ValueError("The Google ID token uses an unsupported algorithm.")
    kid = str(header.get("kid") or "")
    if keys is not None:
        jwk = keys.get(kid)
        if jwk is None:
            raise ValueError("Google signing key not found.")
        public_key = _public_key_from_jwk(jwk)
    else:
        public_key = _public_key_for(kid)
    try:
        public_key.verify(
            _b64url_decode(signature_b64),
            f"{header_b64}.{payload_b64}".encode("ascii"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except (InvalidSignature, ValueError, TypeError) as exc:
        raise ValueError("The Google ID token signature is not valid.") from exc

    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise ValueError("The Google ID token issuer is not valid.")
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    if client_id not in audiences:
        raise ValueError("The Google ID token was issued for another app.")
    azp = claims.get("azp")
    if azp is not None and azp != client_id:
        raise ValueError("The Google ID token was issued for another app.")
    current = int(time.time() if now is None else now)
    try:
        expires = int(claims.get("exp", 0))
    except (TypeError, ValueError):
        expires = 0
    if expires <= current:
        raise ValueError("The Google ID token has expired.")
    if nonce is not None and claims.get("nonce") != nonce:
        raise ValueError("The Google sign-in nonce does not match.")
    email = claims.get("email")
    verified = claims.get("email_verified")
    if (
        not isinstance(email, str)
        or not email.strip()
        or verified not in (True, "true", "True", 1, "1")
    ):
        raise ValueError("Google did not confirm a verified email address.")
    if not claims.get("sub"):
        raise ValueError("The Google ID token has no subject.")
    return claims
