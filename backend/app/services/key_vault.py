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
        "combos": {},
        "link_all": {"skipped": [], "errors": {}},
        "role_setup": "",
    }


def _normalize_link_all(raw: Any) -> dict[str, Any]:
    """Keep Link all skip choices and last errors in the encrypted pool row."""
    if not isinstance(raw, dict):
        return {"skipped": [], "errors": {}}
    skipped = _normalize_provider_list(raw.get("skipped"))
    errors: dict[str, str] = {}
    raw_errors = raw.get("errors")
    if isinstance(raw_errors, dict):
        for provider, message in raw_errors.items():
            key = str(provider or "").strip().lower()
            text = str(message or "").strip()
            if key and text:
                errors[key] = text[:500]
    return {"skipped": skipped, "errors": errors}


def _normalize_keys(raw: Any) -> list[dict[str, Any]]:
    """Keep old single-key rows usable when the pool grows new fields."""
    if not isinstance(raw, list):
        return []
    keys: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            continue
        item = dict(entry)
        provider = str(item.get("provider") or "").strip().lower()
        if provider:
            item["provider"] = provider
        api_key = str(item.get("api_key") or "")
        if not item.get("id"):
            seed = api_key or f"{provider}:{item.get('label', '')}:{index}"
            item["id"] = f"key_legacy_{hashlib.sha1(seed.encode('utf-8')).hexdigest()[:12]}"
        key_id = str(item["id"])
        if key_id in seen_ids:
            continue
        seen_ids.add(key_id)
        if not item.get("label"):
            item["label"] = f"{provider or 'provider'}-key"
        status = str(item.get("status") or "active")
        item["status"] = (
            status if status in {"active", "cooldown", "invalid", "untested"} else "active"
        )
        for field in ("requests", "tokens", "last_latency_ms"):
            try:
                item[field] = max(0, int(item.get(field, 0) or 0))
            except (TypeError, ValueError):
                item[field] = 0
        try:
            item["cooldown_until"] = max(0.0, float(item.get("cooldown_until", 0) or 0))
        except (TypeError, ValueError):
            item["cooldown_until"] = 0.0
        last_error = item.get("last_error")
        item["last_error"] = str(last_error) if isinstance(last_error, str) and last_error else None
        keys.append(item)
    return keys


def _normalize_combos(raw: Any) -> dict[str, list[dict[str, str]]]:
    """Keep per-task custom model chains in the same encrypted pool row."""
    if not isinstance(raw, dict):
        return {}
    combos: dict[str, list[dict[str, str]]] = {}
    for task, entries in raw.items():
        task_id = str(task or "").strip().lower()
        if not task_id or not isinstance(entries, list):
            continue
        clean: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            provider = str(entry.get("provider") or "").strip().lower()
            model = str(entry.get("model") or "").strip()
            if not provider or not model or (provider, model) in seen:
                continue
            seen.add((provider, model))
            clean.append({"provider": provider, "model": model})
            if len(clean) >= 20:
                break
        if clean:
            combos[task_id] = clean
    return combos


def _shape(raw: Any) -> dict[str, Any]:
    if isinstance(raw, list):
        return {
            "mode": "task",
            "routing_v2": True,
            "last_provider": None,
            "keys": _normalize_keys(raw),
            "keyless_providers": [],
            "keyless_disabled": [],
            "combos": {},
            "link_all": {"skipped": [], "errors": {}},
            "role_setup": "",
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
    imports = raw.get("nexusroute_imports")
    combos = raw.get("nexusroute_combos")
    provider_ids = raw.get("nexusroute_provider_ids")
    return {
        "mode": mode,
        "routing_v2": True,
        "last_provider": raw.get("last_provider"),
        "keys": _normalize_keys(raw["keys"]),
        "keyless_providers": _normalize_provider_list(raw.get("keyless_providers")),
        "keyless_disabled": _normalize_provider_list(raw.get("keyless_disabled")),
        "combos": _normalize_combos(raw.get("combos")),
        "link_all": _normalize_link_all(raw.get("link_all")),
        "role_setup": str(raw.get("role_setup") or "").strip().lower()[:16],
        "nexusroute_imports": [
            dict(item) for item in imports if isinstance(item, dict)
        ]
        if isinstance(imports, list)
        else [],
        "nexusroute_combos": [
            dict(item) for item in combos if isinstance(item, dict)
        ]
        if isinstance(combos, list)
        else [],
        "nexusroute_provider_ids": _normalize_provider_list(provider_ids),
        "nexusroute_pulled_at": raw.get("nexusroute_pulled_at")
        if isinstance(raw.get("nexusroute_pulled_at"), str)
        else None,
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
    if not state.get("combos") and old_state.get("combos"):
        state["combos"] = old_state["combos"]

    _atomic_write(target, codec.encode(state))
    if legacy.resolve() != target.resolve():
        legacy.unlink()
    return True
