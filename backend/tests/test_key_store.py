from __future__ import annotations

import json

import pytest

from app.db import LOCAL_USER_ID, connect
from app.services.auth_store import UserStore
from app.services.key_store import DatabaseKeyStore, migrate_all_key_files
from app.services.key_vault import MAGIC, EncryptedKeyCodec, KeyVaultError
from app.services.nexus_router import NexusRouter

SECRET = "test-key-store-secret-long-enough"
KEY = "gsk_test_private_key_123456789"
OTHER_KEY = "gsk_other_private_key_987654321"


def _database_with_local_owner(tmp_path):
    database = tmp_path / "keys.db"
    UserStore(database)
    return database, EncryptedKeyCodec(SECRET)


def test_save_list_and_masked_output_never_reveal_the_full_key(tmp_path) -> None:
    database, codec = _database_with_local_owner(tmp_path)
    store = DatabaseKeyStore(database, LOCAL_USER_ID, codec)
    pool = NexusRouter(
        None, store=store, env={}, catalog_file=tmp_path / "catalog.json"
    )

    saved = pool.add_key("Work", "groq", KEY)
    listed = pool.list_keys()
    stats = pool.get_dashboard_stats()

    assert saved["masked_key"] == f"{KEY[:4]}…{KEY[-4:]}"
    assert listed[0]["masked_key"] == saved["masked_key"]
    assert stats["total_keys"] == 1
    assert stats["keys"][0]["masked_key"] == saved["masked_key"]
    assert KEY not in json.dumps(saved)
    assert KEY not in json.dumps(listed)
    assert KEY not in json.dumps(stats)
    assert store.read_optional()["keys"][0]["api_key"] == KEY

    with connect(database) as connection:
        row = connection.execute(
            "SELECT payload FROM provider_key_pools WHERE user_id = ?",
            (LOCAL_USER_ID,),
        ).fetchone()
    assert row is not None
    payload = bytes(row["payload"])
    assert payload.startswith(MAGIC)
    assert KEY.encode() not in payload


def test_a_stored_key_decrypts_after_the_database_is_reopened(tmp_path) -> None:
    database, codec = _database_with_local_owner(tmp_path)
    DatabaseKeyStore(database, LOCAL_USER_ID, codec).write(
        {
            "mode": "fast",
            "last_provider": None,
            "keys": [{"id": "key_saved", "provider": "groq", "api_key": KEY}],
        }
    )

    reopened = DatabaseKeyStore(
        database, LOCAL_USER_ID, EncryptedKeyCodec(SECRET)
    )

    state = reopened.read()
    assert state["keys"][0]["api_key"] == KEY
    assert state["keys"][0]["id"] == "key_saved"


def test_old_key_files_are_imported_once_then_deleted(tmp_path) -> None:
    database, codec = _database_with_local_owner(tmp_path)
    keys_dir = tmp_path / "keys"
    keys_dir.mkdir()
    per_person = keys_dir / f"{LOCAL_USER_ID}.json"
    per_person.write_bytes(
        codec.encode(
            {
                "mode": "smart",
                "last_provider": "groq",
                "keys": [
                    {"id": "key_person", "provider": "groq", "api_key": KEY}
                ],
            }
        )
    )
    legacy = tmp_path / "keys.json"
    legacy.write_text(
        json.dumps(
            {
                "mode": "fast",
                "last_provider": None,
                "keys": [
                    {
                        "id": "key_legacy",
                        "provider": "groq",
                        "api_key": OTHER_KEY,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    migrated = migrate_all_key_files(database, keys_dir, legacy, codec)

    assert migrated == 2
    assert not per_person.exists()
    assert not legacy.exists()
    state = DatabaseKeyStore(database, LOCAL_USER_ID, codec).read()
    assert state["mode"] == "smart"
    assert {entry["id"] for entry in state["keys"]} == {
        "key_person",
        "key_legacy",
    }
    assert migrate_all_key_files(database, keys_dir, legacy, codec) == 0
    assert len(DatabaseKeyStore(database, LOCAL_USER_ID, codec).read()["keys"]) == 2


def test_a_custom_provider_key_is_encrypted_in_the_database(tmp_path) -> None:
    database, codec = _database_with_local_owner(tmp_path)
    store = DatabaseKeyStore(database, LOCAL_USER_ID, codec)
    pool = NexusRouter(
        None, store=store, env={}, catalog_file=tmp_path / "catalog.json"
    )

    created = pool.add_custom_provider(
        "My gateway",
        "http://localhost:3001/v1",
        KEY,
        ["model-a", "model-b"],
    )

    with connect(database) as connection:
        row = connection.execute(
            "SELECT payload FROM provider_key_pools WHERE user_id = ?",
            (LOCAL_USER_ID,),
        ).fetchone()
    assert row is not None
    payload = bytes(row["payload"])
    assert payload.startswith(MAGIC)
    assert KEY.encode() not in payload
    assert b"My gateway" not in payload

    reopened = DatabaseKeyStore(
        database, LOCAL_USER_ID, EncryptedKeyCodec(SECRET)
    ).read()
    saved = reopened["keys"][0]
    assert saved["id"] == created["id"]
    assert saved["custom"] is True
    assert saved["base_url"] == "http://localhost:3001/v1"
    assert saved["models"] == ["model-a", "model-b"]
    assert saved["api_key"] == KEY


def test_a_plaintext_database_value_is_not_read_as_encrypted(tmp_path) -> None:
    database, codec = _database_with_local_owner(tmp_path)
    store = DatabaseKeyStore(database, LOCAL_USER_ID, codec)
    with connect(database) as connection:
        connection.execute(
            "INSERT INTO provider_key_pools"
            " (user_id, payload, created_at, updated_at)"
            " VALUES (?, ?, ?, ?)",
            (
                LOCAL_USER_ID,
                json.dumps({"keys": []}).encode("utf-8"),
                "2026-01-01T00:00:00+00:00",
                "2026-01-01T00:00:00+00:00",
            ),
        )

    with pytest.raises(KeyVaultError, match="not encrypted"):
        store.read()
