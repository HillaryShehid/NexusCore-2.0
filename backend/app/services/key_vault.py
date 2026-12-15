"""Encrypted provider-key payloads.

The pool's JSON is encrypted with Fernet. The Fernet key is derived from
NEXUS_SECRET_KEY with SHA-256, so no extra key file is needed and the server
secret never appears in a stored pool.

A plaintext pool is never accepted as an encrypted pool. The old single-person
``keys.json`` and old per-person files are encrypted into the database and
removed on the first start that can migrate them.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Protocol

from cryptography.fernet import Fernet, InvalidToken

MAGIC = b"NEXUSKEY1\n"
MIN_SECRET_LENGTH = 16


class KeyVaultError(ValueError):
    """The secret is missing, or a key file cannot be encrypted or read."""


class KeyCodec(Protocol):
    encrypted: bool

    def encode(self, state: dict[str, Any]) -> bytes: ...

    def decode(self, payload: bytes) -> Any: ...


class PlainKeyCodec:
    """The old keys.json format. Used only by explicit tests and legacy pools."""

    encrypted = False

    def encode(self, state: dict[str, Any]) -> bytes:
        return json.dumps(state, indent=2).encode("utf-8")

    def decode(self, payload: bytes) -> Any:
        return json.loads(payload.decode("utf-8"))


class EncryptedKeyCodec:
    encrypted = True

    def __init__(self, secret: str) -> None:
        cleaned = (secret or "").strip()
        if not cleaned:
            raise KeyVaultError(
                "NEXUS_SECRET_KEY is missing. Set it to a long random value before "
                "starting NexusCore; key storage will not run unencrypted."
            )
        if len(cleaned) < MIN_SECRET_LENGTH:
            raise KeyVaultError(
                f"NEXUS_SECRET_KEY must be at least {MIN_SECRET_LENGTH} characters. "
                "Use a long random value and keep it out of git."
            )
        digest = hashlib.sha256(cleaned.encode("utf-8")).digest()
        self._fernet = Fernet(base64.urlsafe_b64encode(digest))

    def encode(self, state: dict[str, Any]) -> bytes:
        document = json.dumps(state, separators=(",", ":")).encode("utf-8")
        return MAGIC + self._fernet.encrypt(document)

    def decode(self, payload: bytes) -> Any:
        if not payload.startswith(MAGIC):
            raise KeyVaultError(
                "This provider key file is not encrypted. NexusCore will not read "
                "a plaintext key pool after accounts are enabled."
            )
        try:
            document = self._fernet.decrypt(payload[len(MAGIC) :])
            return json.loads(document.decode("utf-8"))
        except InvalidToken as exc:
            raise KeyVaultError(
                "The provider key file could not be decrypted. NEXUS_SECRET_KEY "
                "may have changed. Restore the original secret before starting."
            ) from exc
        except ValueError as exc:
            raise KeyVaultError("The provider key file is damaged.") from exc


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_bytes(payload)
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def _normalize_provider_list(raw: Any) -> list[str]:
    values: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            value = str(item).strip().lower()
            if value and value not in values:
                values.append(value)
    return values


def _empty_state() -> dict[str, Any]:
    return {
        "mode": "task",
        "routing_v2": True,
        "last_provider": None,
        "keys": [],
        "keyless_providers": [],
        "keyless_disabled": [],
    }


def _shape(raw: Any) -> dict[str, Any]:
    if isinstance(raw, list):
        return {
            "mode": "task",
            "routing_v2": True,
            "last_provider": None,
            "keys": raw,
            "keyless_providers": [],
            "keyless_disabled": [],
        }
    if not isinstance(raw, dict) or not isinstance(raw.get("keys", []), list):
        raise KeyVaultError("The old key pool has an unexpected shape.")
    raw_mode = raw.get("mode")
    if raw_mode in {"task", "priority", "cheapest", "round_robin"}:
        mode = raw_mode
    elif raw_mode in {"fast", "smart"} and raw.get("routing_v2"):
        # An explicit legacy choice made after phase 2 keeps working.
        mode = raw_mode
    else:
        # Phase 1 pools stored "fast"/"smart" by default; move them to the
        # new task-aware default on first read.
        mode = "task"
    return {
        "mode": mode,
        "routing_v2": True,
        "last_provider": raw.get("last_provider"),
        "keys": raw["keys"],
        "keyless_providers": _normalize_provider_list(raw.get("keyless_providers")),
        "keyless_disabled": _normalize_provider_list(raw.get("keyless_disabled")),
    }


def normalize_state(raw: Any) -> dict[str, Any]:
    """Return the pool shape used by the router, or reject an unknown shape."""
    return _shape(raw)


def migrate_legacy_keys(
    legacy_path: str | Path, target_path: str | Path, codec: EncryptedKeyCodec
) -> bool:
    """Encrypt an old plaintext keys.json into target and remove the plaintext.

    Returns True when a migration happened. The plaintext file is removed only
    after the encrypted replacement is durable. If both files exist, key entries
    are merged so a half-finished earlier move cannot lose a key.
    """
    legacy = Path(legacy_path)
    target = Path(target_path)
    if not legacy.exists():
        return False

    raw_bytes = legacy.read_bytes()
    if legacy.resolve() == target.resolve() and not raw_bytes.startswith(MAGIC):
        # A custom NEXUSCORE_KEYS_PATH can point at the target itself. Encrypt
        # in place rather than refusing to read the same file twice.
        try:
            state = _shape(json.loads(raw_bytes.decode("utf-8")))
        except (ValueError, UnicodeDecodeError) as exc:
            raise KeyVaultError(
                f"The old key pool {legacy.name} is not valid JSON. Fix or remove it "
                "before starting; it was left untouched."
            ) from exc
        _atomic_write(target, codec.encode(state))
        return True

    if raw_bytes.startswith(MAGIC):
        # Already encrypted. Copy it only when the target is missing, then
        # remove the duplicate so there is one owner for the person's pool.
        if legacy.resolve() == target.resolve():
            return False
        if target.exists():
            return False
        _atomic_write(target, raw_bytes)
        legacy.unlink()
        return True

    try:
        old_state = _shape(json.loads(raw_bytes.decode("utf-8")))
    except (ValueError, UnicodeDecodeError) as exc:
        raise KeyVaultError(
            f"The old key pool {legacy.name} is not valid JSON. Fix or remove it "
            "before starting; it was left untouched."
        ) from exc

    state = _empty_state()
    if target.exists():
        state = _shape(codec.decode(target.read_bytes()))
    known = {entry.get("api_key") for entry in state["keys"]}
    for entry in old_state["keys"]:
        if isinstance(entry, dict) and entry.get("api_key") not in known:
            state["keys"].append(entry)
            known.add(entry.get("api_key"))
    if old_state.get("mode") in {"task", "priority", "cheapest", "round_robin", "fast", "smart"}:
        state["mode"] = old_state["mode"]
    if old_state.get("last_provider"):
        state["last_provider"] = old_state["last_provider"]

    _atomic_write(target, codec.encode(state))
    if legacy.resolve() != target.resolve():
        legacy.unlink()
    return True
