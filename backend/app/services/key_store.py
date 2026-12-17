"""Storage for a person's provider-key pool.

Production accounts use one encrypted database row per person, so keys survive a
restart on a host without a persistent disk. The file store remains available
for tests and for explicit file-backed routers.

The database payload keeps the same ``NEXUSKEY1`` prefix as the old encrypted
files. A plaintext value is never accepted as an encrypted database payload.
"""

from __future__ import annotations

import logging
import os
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from app.db import LOCAL_USER_ID, connect, initialize
from app.services.key_vault import (
    KeyCodec,
    KeyVaultError,
    MAGIC,
    PlainKeyCodec,
    normalize_state,
)

logger = logging.getLogger(__name__)


class KeyStore(Protocol):
    """The small storage surface the router needs."""

    def read(self) -> dict[str, Any]: ...

    def write(self, state: dict[str, Any]) -> None: ...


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


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _same_path(first: Path, second: Path) -> bool:
    try:
        return first.resolve() == second.resolve()
    except OSError:
        return False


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


class FileKeyStore:
    """The original per-person file storage, kept for tests and explicit use."""

    def __init__(self, path: str | Path, codec: KeyCodec) -> None:
        self.path = Path(path)
        self.codec = codec

    def read(self) -> dict[str, Any]:
        try:
            payload = self.path.read_bytes()
        except FileNotFoundError:
            return _empty_state()
        except OSError as exc:
            raise KeyVaultError(
                f"The key pool file {self.path.name} could not be read. {exc}"
            ) from exc

        try:
            return normalize_state(self.codec.decode(payload))
        except KeyVaultError:
            raise
        except (ValueError, OSError) as exc:
            raise KeyVaultError(
                f"The key pool file {self.path.name} could not be read. {exc}"
            ) from exc

    def write(self, state: dict[str, Any]) -> None:
        _atomic_write(self.path, self.codec.encode(normalize_state(state)))


class DatabaseKeyStore:
    """One encrypted pool document per account in the shared database."""

    def __init__(
        self, database_path: str | Path, user_id: str, codec: KeyCodec
    ) -> None:
        if not getattr(codec, "encrypted", False):
            raise KeyVaultError(
                "Provider keys in the database must be encrypted with "
                "NEXUS_SECRET_KEY."
            )
        self.database_path = str(database_path)
        self.user_id = user_id
        self.codec = codec
        initialize(self.database_path)

    def _read_row(self) -> Any:
        with closing(connect(self.database_path)) as connection:
            return connection.execute(
                "SELECT payload FROM provider_key_pools WHERE user_id = ?",
                (self.user_id,),
            ).fetchone()

    def read_optional(self) -> dict[str, Any] | None:
        row = self._read_row()
        if row is None:
            return None
        payload = row["payload"]
        if not isinstance(payload, (bytes, bytearray, memoryview)):
            raise KeyVaultError(
                "The stored provider key pool is not encrypted. It was left "
                "untouched; restore an encrypted pool or remove the key."
            )
        return normalize_state(self.codec.decode(bytes(payload)))

    def read(self) -> dict[str, Any]:
        state = self.read_optional()
        return _empty_state() if state is None else state

    def write(self, state: dict[str, Any]) -> None:
        normalized = normalize_state(state)
        payload = self.codec.encode(normalized)
        now = _now()
        with closing(connect(self.database_path)) as connection:
            connection.execute(
                "INSERT INTO provider_key_pools"
                " (user_id, payload, created_at, updated_at)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(user_id) DO UPDATE SET"
                " payload = excluded.payload, updated_at = excluded.updated_at",
                (self.user_id, payload, now, now),
            )
            connection.commit()


def _read_legacy_file(path: Path, codec: KeyCodec) -> dict[str, Any]:
    raw_bytes = path.read_bytes()
    try:
        if raw_bytes.startswith(MAGIC):
            raw = codec.decode(raw_bytes)
        else:
            raw = PlainKeyCodec().decode(raw_bytes)
    except KeyVaultError:
        raise
    except (ValueError, UnicodeDecodeError) as exc:
        raise KeyVaultError(
            f"The old key pool {path.name} is not valid JSON. Fix or remove it "
            "before starting; it was left untouched."
        ) from exc
    return normalize_state(raw)


def _merge_states(
    existing: dict[str, Any] | None, incoming: dict[str, Any]
) -> dict[str, Any]:
    """Merge by key so a repeated import cannot create duplicates."""
    incoming = normalize_state(incoming)
    if existing is None:
        return incoming

    current = normalize_state(existing)
    had_keys = bool(current["keys"])
    keys = list(current["keys"])
    known_ids = {
        entry.get("id") for entry in keys if isinstance(entry, dict)
    }
    known_values = {
        entry.get("api_key") for entry in keys if isinstance(entry, dict)
    }
    for entry in incoming["keys"]:
        if not isinstance(entry, dict):
            continue
        if entry.get("id") in known_ids or entry.get("api_key") in known_values:
            continue
        keys.append(entry)
        known_ids.add(entry.get("id"))
        known_values.add(entry.get("api_key"))

    current["keys"] = keys
    # An empty database row can adopt the old file's mode and provider. Once
    # the row has keys, the database is the newer source of truth.
    if not had_keys and incoming.get("mode") in {"task", "priority", "cheapest", "round_robin", "fast", "smart"}:
        current["mode"] = incoming["mode"]
    if not had_keys and incoming.get("last_provider"):
        current["last_provider"] = incoming["last_provider"]
    if not current.get("combos") and incoming.get("combos"):
        current["combos"] = incoming["combos"]
    return current


def _migrate_file(store: DatabaseKeyStore, path: Path) -> bool:
    if not path.is_file():
        return False

    incoming = _read_legacy_file(path, store.codec)
    existing = store.read_optional()
    merged = _merge_states(existing, incoming)
    if existing is None or merged != existing:
        store.write(merged)

    try:
        path.unlink()
    except OSError as exc:
        # The keys are safe in the database. A later start merges again by key
        # and retries the delete, so this cannot create duplicate keys.
        logger.error(
            "Imported %s but could not delete the old key file: %s",
            path.name,
            exc,
        )
    return True


def migrate_user_key_files(
    database_path: str | Path,
    user_id: str,
    keys_dir: str | Path,
    legacy_path: str | Path,
    codec: KeyCodec,
) -> int:
    """Import this person's old file, then the single-person file, and delete them."""
    store = DatabaseKeyStore(database_path, user_id, codec)
    target = Path(keys_dir) / f"{user_id}.json"
    legacy = Path(legacy_path)
    migrated = 0
    if _migrate_file(store, target):
        migrated += 1
    if user_id == LOCAL_USER_ID and not _same_path(target, legacy):
        if _migrate_file(store, legacy):
            migrated += 1
    return migrated


def migrate_all_key_files(
    database_path: str | Path,
    keys_dir: str | Path,
    legacy_path: str | Path,
    codec: KeyCodec,
) -> int:
    """Import every old key file that belongs to an existing account.

    The per-person file is imported before the old single-person file, so the
    newer mode and counters win. Files for unknown accounts are left in place.
    """
    database = str(database_path)
    initialize(database)
    with closing(connect(database)) as connection:
        user_ids = {row["id"] for row in connection.execute("SELECT id FROM users")}
    if not user_ids:
        return 0

    keys_dir_path = Path(keys_dir)
    legacy = Path(legacy_path)
    migrated = 0
    legacy_handled = False

    if keys_dir_path.is_dir():
        for path in sorted(keys_dir_path.glob("*.json")):
            user_id = path.stem
            if user_id not in user_ids:
                if not _same_path(path, legacy):
                    logger.warning(
                        "Skipping old key file for an unknown account: %s", path.name
                    )
                continue
            if user_id == LOCAL_USER_ID and _same_path(path, legacy):
                legacy_handled = True
            store = DatabaseKeyStore(database, user_id, codec)
            if _migrate_file(store, path):
                migrated += 1

    if LOCAL_USER_ID in user_ids and legacy.is_file() and not legacy_handled:
        store = DatabaseKeyStore(database, LOCAL_USER_ID, codec)
        if _migrate_file(store, legacy):
            migrated += 1

    return migrated
