import logging
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone

import libsql
import pytest
from httpx import ASGITransport, AsyncClient

from app import db, libsql_adapter
from app.core.config import settings
from app.db import DatabaseUnavailable, initialize
from app.libsql_adapter import RemoteConnection
from app.main import app
from app.services.auth_store import UserStore
from app.services.business_foundation_store import BusinessFoundationStore
from app.services.business_store import BusinessStore
from app.services.builder_store import BuilderStore
from app.services.chat_store import ChatStore
from app.services.email_store import EmailAccountStore, EmailStore
from app.services.finder_store import FinderStore
from app.services.ledger_store import LedgerStore
from app.services.partner_store import PartnerStore
from app.services.personal_store import PersonalStore
from app.services.research_notes_store import ResearchNoteStore
from app.services.website_store import WebsiteStore
from app.services.key_store import DatabaseKeyStore
from app.services.leaderboard_store import LeaderboardStore
from app.services.key_vault import MAGIC, EncryptedKeyCodec
from app.services.memory_store import MemoryStore
from app.services.reminders import ReminderStore
from app.services.thread_store import ThreadStore
from app.services.usage_store import UsageStore

REMOTE_URL = "libsql://nexus-test.turso.io"


@pytest.fixture(autouse=True)
def clear_database_cache():
    db._INITIALIZED.clear()
    yield
    db._INITIALIZED.clear()


@pytest.fixture(autouse=True)
def fast_database_retries(monkeypatch):
    monkeypatch.setattr(libsql_adapter, "RETRY_DELAYS_SECONDS", (0.0, 0.0))
    monkeypatch.setattr(db, "HEALTH_RETRY_DELAYS_SECONDS", (0.0, 0.0))


@pytest.fixture
def remote_database(tmp_path, monkeypatch):
    """Use a local SQLite file behind the real remote adapter.

    The factory is the only remote part replaced. Schema creation, the stores,
    row mapping and error handling all run through the same code as Turso.
    """
    local = tmp_path / "local.db"
    remote = tmp_path / "remote.db"
    opened: list[RemoteConnection] = []

    monkeypatch.setattr(settings, "turso_database_url", REMOTE_URL)
    monkeypatch.setattr(settings, "turso_auth_token", "test-remote-token")
    monkeypatch.setattr(settings, "database_path", str(local))

    def fake_remote(url: str, token: str) -> RemoteConnection:
        assert url == REMOTE_URL
        assert token == "test-remote-token"
        wrapper = RemoteConnection(sqlite3.connect(remote), token)
        opened.append(wrapper)
        return wrapper

    monkeypatch.setattr(db, "connect_remote", fake_remote)
    return local, remote, opened


def _tables(path) -> set[str]:
    with closing(sqlite3.connect(path)) as connection:
        return {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }


def test_turso_settings_store_accounts_chat_memory_reminders_and_calls(
    remote_database,
) -> None:
    local, remote, opened = remote_database
    initialize(local)

    assert remote.exists()
    assert not local.exists()
    assert opened

    users = UserStore(local)
    account = users.sign_up("remote@example.com", "long-enough-password")
    users.set_personality(account.id, "You are Nova. You are terse.")
    assert users.get_user(account.id).personality == "You are Nova. You are terse."
    session = users.create_session(account.id)
    assert users.user_for_token(session) is not None
    # A repeated sign-in from the same device keeps one session row.
    assert users.create_session(account.id, existing_token=session) == session

    chat = ChatStore(local)
    conversation = chat.create_conversation("Remote chat", account.id)
    chat.add_message(
        conversation, "user", "This must survive a host restart.", user_id=account.id
    )

    MemoryStore(local).remember("The database is remote.", account.id)
    ReminderStore(local).add(
        conversation,
        "drink water",
        datetime.now(timezone.utc) + timedelta(hours=1),
        "UTC",
        account.id,
    )

    businesses = BusinessStore(local)
    business = businesses.add_business(name="Remote Co", user_id=account.id)
    businesses.log_call(
        business_id=business["id"],
        caller="Hilal",
        outcome="connected",
        user_id=account.id,
    )

    threads = ThreadStore(local)
    shared = threads.create_thread(
        name="Remote team room",
        kind="shared",
        creator_id=account.id,
    )
    threads.send_message(shared["id"], account.id, "This thread is remote too.")
    board = LeaderboardStore(local).rows("all", 0)
    assert any(row["team_messages"] == 1 for row in board["rows"])

    assert not local.exists()
    with closing(sqlite3.connect(remote)) as connection:
        counts = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "users",
                "sessions",
                "conversations",
                "messages",
                "memories",
                "reminders",
                "businesses",
                "calls",
                "team_threads",
                "team_thread_members",
                "team_messages",
            )
        }
    assert counts["users"] >= 2
    assert counts["sessions"] == 1
    assert counts["conversations"] == 1
    assert counts["messages"] == 1
    assert counts["memories"] == 1
    assert counts["reminders"] == 1
    assert counts["businesses"] == 1
    assert counts["calls"] == 1
    assert counts["team_threads"] == 1
    assert counts["team_thread_members"] == 1
    assert counts["team_messages"] == 1
    with closing(sqlite3.connect(remote)) as connection:
        personality = connection.execute(
            "SELECT personality FROM users WHERE id = ?", (account.id,)
        ).fetchone()
    assert personality == ("You are Nova. You are terse.",)
    users.set_tour(account.id, "in_progress", 5)
    saved = users.get_user(account.id)
    assert saved is not None
    assert saved.tour_status == "in_progress"
    assert saved.tour_step == 5
    with closing(sqlite3.connect(remote)) as connection:
        tour = connection.execute(
            "SELECT tour_status, tour_step FROM users WHERE id = ?", (account.id,)
        ).fetchone()
    assert tour == ("in_progress", 5)


def test_usage_and_savings_tables_survive_remote_turso_restart(remote_database) -> None:
    local, remote, opened = remote_database
    initialize(local)
    store = UsageStore(local)
    store.record_provider(
        "alice",
        "openrouter",
        day="2026-12-15",
        minute="2026-12-15T10:00",
        requests=3,
        tokens_in=900,
        tokens_out=300,
    )
    store.record_compression(
        "alice", day="2026-12-15", mode="strong", before_tokens=1000, after_tokens=600
    )
    assert not local.exists()

    reopened = UsageStore(local)
    usage = reopened.provider_usage(
        "alice", day="2026-12-15", minute="2026-12-15T10:00"
    )
    assert usage["openrouter"] == {
        "requests": 3,
        "tokens_in": 900,
        "tokens_out": 300,
        "requests_last_minute": 3,
    }
    summary = reopened.compression_week("alice", today="2026-12-15")
    assert summary["saved_tokens"] == 400
    assert summary["saved_percent"] == 40
    assert summary["sentence"] == "Saved 40% of tokens this week"
    assert summary["modes"]["strong"]["requests"] == 1
    assert reopened.reset_provider("alice", "openrouter", day="2026-12-15") is True
    assert "openrouter" not in reopened.provider_usage("alice", day="2026-12-15")
    with closing(sqlite3.connect(remote)) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert {"provider_usage_daily", "provider_usage_minute", "compression_usage_daily"} <= tables
    assert not local.exists()


def test_an_older_remote_database_gets_names_once(remote_database) -> None:
    local, remote, _ = remote_database
    with closing(sqlite3.connect(remote)) as connection:
        connection.executescript(
            "CREATE TABLE users ("
            " id TEXT PRIMARY KEY,"
            " email TEXT UNIQUE,"
            " password_hash TEXT,"
            " created_at TEXT NOT NULL"
            ");"
            "INSERT INTO users (id, email, password_hash, created_at) VALUES"
            " ('local-owner', 'mohammedhilal.shahid@gmail.com', NULL, '2026-01-01'),"
            " ('other', 'jane.doe@example.com', NULL, '2026-01-01');"
        )
        connection.commit()

    initialize(local)

    def names() -> dict[str, str | None]:
        with closing(sqlite3.connect(remote)) as connection:
            return {
                row[0]: row[1]
                for row in connection.execute("SELECT id, name FROM users")
            }

    def flags() -> dict[str, int]:
        with closing(sqlite3.connect(remote)) as connection:
            return {
                row[0]: int(row[1])
                for row in connection.execute("SELECT id, is_admin FROM users")
            }

    def personalities() -> dict[str, str]:
        with closing(sqlite3.connect(remote)) as connection:
            return {
                row[0]: row[1]
                for row in connection.execute("SELECT id, personality FROM users")
            }

    assert names() == {"local-owner": "Hilal", "other": "Jane Doe"}
    assert flags() == {"local-owner": 1, "other": 0}
    assert personalities() == {"local-owner": "", "other": ""}

    def tours() -> dict[str, tuple[str, int]]:
        with closing(sqlite3.connect(remote)) as connection:
            return {
                row[0]: (row[1], int(row[2]))
                for row in connection.execute(
                    "SELECT id, tour_status, tour_step FROM users"
                )
            }

    assert tours() == {
        "local-owner": ("not_started", 0),
        "other": ("not_started", 0),
    }

    # A later edit must survive the next process start, which migrates again.
    store = UserStore(local)
    store.set_name("other", "Janet")
    store.set_personality("other", "You are Nova. You are terse.")
    db._INITIALIZED.clear()
    initialize(local)

    assert names() == {"local-owner": "Hilal", "other": "Janet"}
    assert flags() == {"local-owner": 1, "other": 0}
    assert personalities() == {
        "local-owner": "",
        "other": "You are Nova. You are terse.",
    }


def test_provider_key_pool_blob_round_trips_through_the_remote_adapter(
    remote_database,
) -> None:
    local, remote, _ = remote_database
    initialize(local)
    account = UserStore(local).sign_up("keys@example.com", "long-enough-password")
    key = "gsk_remote_private_key_123456789"
    codec = EncryptedKeyCodec(settings.secret_key)

    DatabaseKeyStore(local, account.id, codec).write(
        {
            "mode": "smart",
            "last_provider": "groq",
            "keys": [
                {
                    "id": "key_remote",
                    "provider": "groq",
                    "api_key": key,
                }
            ],
        }
    )
    reopened = DatabaseKeyStore(
        local, account.id, EncryptedKeyCodec(settings.secret_key)
    )

    assert reopened.read()["keys"][0]["api_key"] == key
    assert not local.exists()
    with closing(sqlite3.connect(remote)) as connection:
        payload = connection.execute(
            "SELECT payload FROM provider_key_pools WHERE user_id = ?",
            (account.id,),
        ).fetchone()[0]
    assert isinstance(payload, bytes)
    assert payload.startswith(MAGIC)
    assert key.encode() not in payload


def test_workspace_sections_persist_and_stay_private_on_the_remote_adapter(
    remote_database,
) -> None:
    local, remote, _ = remote_database
    initialize(local)
    users = UserStore(local)
    alice = users.sign_up("sections-owner@example.com", "long-enough-password")
    bob = users.sign_up("sections-other@example.com", "long-enough-password")

    ledger = LedgerStore(local)
    entry = ledger.create_entry(
        entry_date="2026-12-14",
        label="Alpha retainer",
        amount_cents=125_000,
        kind="revenue",
        user_id=alice.id,
    )
    assert ledger.get_entry(entry["id"], bob.id) is None
    ledger.create_payment(
        entry_date="2026-12-14",
        counterparty="Alpha Ltd",
        direction="in",
        amount_cents=50_000,
        currency="USD",
        status="paid",
        user_id=alice.id,
    )

    spec = BuilderStore(local).create_spec("alpha app for jobs", alice.id)
    assert BuilderStore(local).get_spec(spec["id"], bob.id) is None

    research = ResearchNoteStore(local).add_note(
        alice.id, "alpha question", "alpha answer", []
    )
    assert ResearchNoteStore(local).list_notes(bob.id) == []

    personal = PersonalStore(local)
    personal.create_note(title="Alpha note", body="alpha body", user_id=alice.id)
    personal.create_goal(title="Alpha goal", user_id=alice.id)
    assert personal.list_notes(bob.id) == []
    assert personal.list_goals(bob.id) == []

    partners = PartnerStore(local)
    partner = partners.create_partner(
        name="Alpha Ltd",
        role="referral",
        contact="alpha@example.com",
        user_id=alice.id,
    )
    partners.add_interaction(
        partner["id"],
        occurred_on="2026-12-14",
        summary="alpha intro call",
        user_id=alice.id,
    )
    assert partners.list_partners(bob.id) == []

    website = WebsiteStore(local).create(
        name="Alpha site", url="https://example.com", user_id=alice.id
    )
    assert website["status"] == "not_checked"
    assert WebsiteStore(local).list(bob.id) == []

    chat = ChatStore(local)
    conversation = chat.create_conversation("Alpha chat", alice.id)
    chat.add_message(conversation, "user", "alpha message", user_id=alice.id)

    finder = FinderStore(local)
    alice_found = finder.search("alpha", alice.id)
    assert {group["type"] for group in alice_found["groups"]} == {
        "conversation",
        "note",
        "goal",
        "spec",
        "research",
        "payment",
    }
    assert finder.search("alpha", bob.id)["groups"] == []
    assert research["question"] == "alpha question"

    assert not local.exists()
    with closing(sqlite3.connect(remote)) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {
            "ledger_entries",
            "payment_entries",
            "app_specs",
            "research_notes",
            "personal_notes",
            "goals",
            "partners",
            "partner_interactions",
            "websites",
        } <= tables
        assert connection.execute("SELECT COUNT(*) FROM ledger_entries").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM partner_interactions").fetchone()[0] == 1


def test_email_drafts_and_encrypted_sending_account_persist_on_the_remote_adapter(
    remote_database,
) -> None:
    local, remote, _ = remote_database
    initialize(local)
    account_id = "email-owner"
    key = "re_remote_secret_key_123456789"

    store = EmailStore(local)
    draft = store.create_draft(
        instruction="follow up about the invoice",
        recipient="client@example.com",
        subject="Invoice follow-up",
        body="Hello Sam,",
        user_id=account_id,
    )
    edited = store.update_draft(
        draft["id"], account_id, body="Hello Sam, a short note.", expected_revision=1
    )
    assert edited["revision"] == 2
    claim_token = store.claim_for_send(draft["id"], account_id, edited["revision"])
    sent = store.mark_sent(draft["id"], account_id, claim_token, "msg_remote")
    assert sent["status"] == "sent"
    assert sent["provider_message_id"] == "msg_remote"

    accounts = EmailAccountStore(local, settings.secret_key)
    saved = accounts.save(
        account_id,
        api_key=key,
        from_email="owner@example.com",
        from_name="Hilal",
    )
    assert saved["configured"] is True
    assert saved["masked_key"] == "re_r…6789"
    assert key not in str(accounts.public(account_id))
    reopened = EmailAccountStore(local, settings.secret_key)
    assert reopened.read(account_id)["api_key"] == key
    assert store.get_email(draft["id"], account_id)["status"] == "sent"

    assert not local.exists()
    with closing(sqlite3.connect(remote)) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"emails", "email_accounts"} <= tables
        assert connection.execute("SELECT COUNT(*) FROM emails").fetchone()[0] == 1
        payload = connection.execute(
            "SELECT payload FROM email_accounts WHERE user_id = ?", (account_id,)
        ).fetchone()[0]
    assert isinstance(payload, bytes)
    assert payload.startswith(MAGIC)
    assert key.encode() not in payload


def test_smtp_sending_account_persists_encrypted_on_the_remote_adapter(
    remote_database,
) -> None:
    local, remote, _ = remote_database
    initialize(local)
    account_id = "smtp-owner"
    password = "smtp_remote_app_password_16"

    accounts = EmailAccountStore(local, settings.secret_key)
    saved = accounts.save(
        account_id,
        provider="smtp",
        host="smtp.gmail.com",
        port=465,
        username="owner@gmail.com",
        password=password,
        tls=True,
        from_email="owner@gmail.com",
        from_name="Hilal",
    )
    assert saved["configured"] is True
    assert saved["provider"] == "smtp"
    assert saved["host"] == "smtp.gmail.com"
    assert saved["port"] == 465
    assert saved["username"] == "owner@gmail.com"
    assert saved["tls"] is True
    assert saved["password_set"] is True
    assert saved["masked_password"] == "••••••••"
    assert password not in str(saved)

    reopened = EmailAccountStore(local, settings.secret_key)
    stored = reopened.read(account_id)
    assert stored["provider"] == "smtp"
    assert stored["password"] == password
    assert not local.exists()
    with closing(sqlite3.connect(remote)) as connection:
        payload = connection.execute(
            "SELECT payload FROM email_accounts WHERE user_id = ?", (account_id,)
        ).fetchone()[0]
    assert isinstance(payload, bytes)
    assert payload.startswith(MAGIC)
    assert password.encode() not in payload


def test_business_foundation_survives_remote_turso_restart(remote_database) -> None:
    local, remote, _ = remote_database
    initialize(local)
    assert not local.exists()
    assert {
        "business_companies",
        "business_team",
        "business_calls",
        "business_payments",
    } <= _tables(remote)

    owner = "biz-remote-owner"
    store = BusinessFoundationStore(local)
    member = store.create_team_member(owner, name="Remote Caller", email="caller@example.com")
    company = store.create_company(
        owner,
        {
            "company_name": "Remote Roofing",
            "location": "Calgary, AB",
            "website_status": "needs_work",
            "assigned_to": member["id"],
            "research_profile": {"stage": "later"},
        },
    )
    store.create_call(
        owner,
        {
            "company_id": company["id"],
            "caller_id": member["id"],
            "called_at": "2026-12-14T09:00",
            "outcome": "follow_up",
            "next_follow_up": "2026-12-15",
            "checklist": {"contacted": True, "follow_up_required": True},
        },
    )
    store.create_payment(
        owner,
        {
            "company_id": company["id"],
            "project_name": "Roofing landing page",
            "amount_cents": 90000,
            "status": "paid",
            "payment_date": "2026-12-10",
            "note": "Paid",
        },
    )
    other = store.create_company("someone-else", {"company_name": "Other Owner Co"})
    assert other["id"] != company["id"]

    # Simulate a host restart: clear the process schema cache and reopen.
    db._INITIALIZED.clear()
    initialize(local)
    restarted = BusinessFoundationStore(local)
    assert not local.exists()
    restored = restarted.get_company(owner, company["id"], today="2026-12-15")
    assert restored["company_name"] == "Remote Roofing"
    assert restored["assigned_to_name"] == "Remote Caller"
    assert restored["research_profile"] == {"stage": "later"}
    assert restored["next_follow_up"] == "2026-12-15"
    follow_ups = restarted.list_follow_ups(owner, "2026-12-15")
    assert follow_ups[0]["company_name"] == "Remote Roofing"
    assert follow_ups[0]["caller_name"] == "Remote Caller"
    assert restarted.list_team(owner, "2026-12-15")[0]["open_follow_up_count"] == 1
    dashboard = restarted.dashboard(owner, "2026-12-15")
    assert dashboard["revenue"]["this_month_cents"] == 90000
    assert dashboard["due_follow_ups"][0]["company_name"] == "Remote Roofing"
    assert restarted.list_companies("someone-else", today="2026-12-15")[0]["company_name"] == "Other Owner Co"
    assert restarted.list_companies("someone-else", today="2026-12-15")[0]["call_count"] == 0
    with pytest.raises(LookupError):
        restarted.get_company("someone-else", company["id"], today="2026-12-15")


def test_absent_turso_settings_keep_the_local_sqlite_file(
    tmp_path, monkeypatch
) -> None:
    local = tmp_path / "local.db"
    monkeypatch.setattr(settings, "turso_database_url", "")
    monkeypatch.setattr(settings, "turso_auth_token", "")
    monkeypatch.setattr(settings, "database_path", str(local))
    monkeypatch.setattr(
        db,
        "connect_remote",
        lambda *_: pytest.fail("remote database must not be used without settings"),
    )

    assert db.database_backend() == "local"
    assert db.database_health().backend == "local"

    chat = ChatStore(local)
    conversation = chat.create_conversation("Local chat")
    chat.add_message(conversation, "user", "This stays on this machine.")

    assert local.exists()
    saved = chat.get_conversation(conversation)
    assert saved is not None
    assert saved["messages"][0]["content"] == "This stays on this machine."


def test_remote_first_start_creates_schema_and_is_safe_to_run_twice(
    remote_database,
) -> None:
    local, remote, _ = remote_database
    initialize(local)

    expected = {
        "users",
        "sessions",
        "conversations",
        "messages",
        "memories",
        "reminders",
        "provider_key_pools",
    }
    assert expected <= _tables(remote)

    chat = ChatStore(local)
    conversation = chat.create_conversation("Kept through a second schema run")

    db._INITIALIZED.clear()
    initialize(local)

    assert expected <= _tables(remote)
    saved = chat.get_conversation(conversation)
    assert saved is not None
    assert saved["title"] == "Kept through a second schema run"


def test_unreachable_remote_is_clear_in_health_and_never_falls_back(
    tmp_path, monkeypatch, caplog
) -> None:
    local = tmp_path / "local.db"
    monkeypatch.setattr(settings, "turso_database_url", REMOTE_URL)
    monkeypatch.setattr(settings, "turso_auth_token", "test-remote-token")
    monkeypatch.setattr(settings, "database_path", str(local))

    def fail(*_args) -> None:
        raise DatabaseUnavailable(
            "Turso database is not reachable. test connection refused"
        )

    monkeypatch.setattr(db, "connect_remote", fail)

    with caplog.at_level(logging.ERROR):
        with pytest.raises(DatabaseUnavailable, match="not reachable"):
            initialize(local)

        async def ask_health():
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                return await client.get("/api/health")

        import asyncio

        response = asyncio.run(ask_health())

    assert not local.exists()
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database"]["backend"] == "turso"
    assert body["database"]["connected"] is False
    assert body["accounts"] is None
    assert "not reachable" in body["database"]["detail"]
    assert "test-remote-token" not in response.text
    assert any("Turso" in record.getMessage() for record in caplog.records)


def test_partial_turso_configuration_is_an_error_not_a_local_fallback(
    tmp_path, monkeypatch
) -> None:
    local = tmp_path / "local.db"
    monkeypatch.setattr(settings, "turso_database_url", REMOTE_URL)
    monkeypatch.setattr(settings, "turso_auth_token", "")
    monkeypatch.setattr(settings, "database_path", str(local))

    with pytest.raises(DatabaseUnavailable, match="only partly configured"):
        initialize(local)

    assert db.database_health().backend == "turso"
    assert db.database_health().connected is False
    assert not local.exists()


def test_schema_splitter_ignores_semicolons_in_comments_and_strings() -> None:
    script = (
        "-- one; comment\n"
        "CREATE TABLE things (name TEXT DEFAULT 'a;b');\n"
        "-- another; comment\n"
        "CREATE INDEX idx_things ON things (name);\n"
    )
    statements = list(libsql_adapter._statements(script))
    assert len(statements) == 2
    assert statements[0].strip().startswith("CREATE TABLE things")
    assert "'a;b'" in statements[0]
    assert statements[1].strip().startswith("CREATE INDEX idx_things")


def test_real_schema_survives_remote_schema_start() -> None:
    assert (
        "-- result, a plain reason, timing and run metadata; never a provider key."
        in db.SCHEMA
    )
    connection = RemoteConnection(sqlite3.connect(":memory:"), "test-token")
    try:
        connection.executescript(db.SCHEMA)
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'users'"
        ).fetchone()
        assert table is not None
    finally:
        connection.close()


def test_libsql_driver_rows_and_schema_match_the_existing_queries(tmp_path) -> None:
    """Exercise the real driver's tuple rows through the adapter."""
    raw = libsql.connect(str(tmp_path / "driver.db"))
    connection = RemoteConnection(raw, "test-token")
    try:
        connection.executescript(
            """
            CREATE TABLE things (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL
            );
            CREATE TABLE other (id INTEGER PRIMARY KEY);
            """
        )
        inserted = connection.execute("INSERT INTO things (name) VALUES (?)", ("one",))
        assert inserted.lastrowid == 1

        row = connection.execute("SELECT id, name FROM things").fetchone()
        assert row is not None
        assert row["id"] == 1
        assert row[0] == 1
        assert dict(row) == {"id": 1, "name": "one"}

        column = connection.execute("PRAGMA table_info(things)").fetchone()
        assert column is not None
        assert column["name"] == "id"
        # libsql cursors are not iterable; the adapter must materialise them.
        assert [row["name"] for row in connection.execute("SELECT name FROM things")] == [
            "one"
        ]

        updated = connection.execute(
            "UPDATE things SET name = ? WHERE id = ?", ("two", 1)
        )
        assert updated.rowcount == 1
        connection.commit()

        connection.execute("BEGIN IMMEDIATE")
        connection.execute("INSERT INTO things (name) VALUES (?)", ("three",))
        connection.commit()
        assert connection.execute("SELECT COUNT(*) AS total FROM things").fetchone()[
            "total"
        ] == 2

        connection.execute("BEGIN IMMEDIATE")
        connection.execute("INSERT INTO things (name) VALUES (?)", ("rolled back",))
        connection.rollback()
        assert connection.execute("SELECT COUNT(*) AS total FROM things").fetchone()[
            "total"
        ] == 2
    finally:
        connection.close()


IDLE_STREAM_ERROR = (
    "Hrana: stream error: SQLite error: interactive transaction was rolled "
    "back because the stream was idle for too long"
)


def test_adapter_retries_an_idle_stream_error_on_a_fresh_connection() -> None:
    real = sqlite3.connect(":memory:")
    real.execute("CREATE TABLE things (id INTEGER PRIMARY KEY, name TEXT)")
    real.execute("INSERT INTO things (name) VALUES ('kept')")
    real.commit()
    state = {"fail_execute": True, "reconnects": 0}

    class FlakyConnection:
        def execute(self, sql, parameters=()):
            if state["fail_execute"]:
                state["fail_execute"] = False
                raise RuntimeError(IDLE_STREAM_ERROR)
            return real.execute(sql, parameters)

        def commit(self):
            return real.commit()

        def rollback(self):
            return real.rollback()

        def close(self):
            pass

    def reconnect():
        state["reconnects"] += 1
        return FlakyConnection()

    connection = RemoteConnection(FlakyConnection(), "test-token", reconnect=reconnect)
    row = connection.execute("SELECT name FROM things").fetchone()

    assert row is not None
    assert row["name"] == "kept"
    assert state["reconnects"] == 1


def test_adapter_retries_an_idle_stream_error_while_fetching_a_row() -> None:
    real = sqlite3.connect(":memory:")
    real.execute("CREATE TABLE things (value TEXT)")
    real.execute("INSERT INTO things (value) VALUES ('ok')")
    real.commit()
    state = {"fail_fetch": True, "reconnects": 0}

    class FlakyCursor:
        def __init__(self, inner):
            self._inner = inner
            self.description = inner.description

        def fetchone(self):
            if state["fail_fetch"]:
                state["fail_fetch"] = False
                raise RuntimeError(IDLE_STREAM_ERROR)
            return self._inner.fetchone()

        def fetchall(self):
            return self._inner.fetchall()

    class FlakyConnection:
        def execute(self, sql, parameters=()):
            return FlakyCursor(real.execute(sql, parameters))

        def commit(self):
            return real.commit()

        def rollback(self):
            return real.rollback()

        def close(self):
            pass

    def reconnect():
        state["reconnects"] += 1
        return FlakyConnection()

    connection = RemoteConnection(FlakyConnection(), "test-token", reconnect=reconnect)
    row = connection.execute("SELECT value FROM things").fetchone()

    assert row is not None
    assert row["value"] == "ok"
    assert state["reconnects"] == 1


def test_adapter_does_not_retry_a_real_sql_error() -> None:
    state = {"reconnects": 0}

    class BrokenConnection:
        def execute(self, sql, parameters=()):
            raise RuntimeError("SQL logic error: no such table: missing")

        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            pass

    def reconnect():
        state["reconnects"] += 1
        return BrokenConnection()

    connection = RemoteConnection(
        BrokenConnection(), "test-token", reconnect=reconnect
    )
    with pytest.raises(DatabaseUnavailable, match="SQL logic error"):
        connection.execute("SELECT * FROM missing")
    assert state["reconnects"] == 0


def test_health_retries_a_transient_turso_failure_then_reports_ok(
    tmp_path, monkeypatch
) -> None:
    local = tmp_path / "local.db"
    monkeypatch.setattr(settings, "turso_database_url", REMOTE_URL)
    monkeypatch.setattr(settings, "turso_auth_token", "test-remote-token")
    monkeypatch.setattr(settings, "database_path", str(local))
    attempts = {"n": 0}

    def flaky_connect(url, token):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise DatabaseUnavailable(
                "Turso database is not reachable. " + IDLE_STREAM_ERROR
            )
        return RemoteConnection(sqlite3.connect(":memory:"), token)

    monkeypatch.setattr(db, "connect_remote", flaky_connect)

    status = db.database_health()

    assert status.backend == "turso"
    assert status.connected is True
    assert attempts["n"] == 3


def test_health_reports_down_only_after_retrying_a_transient_failure(
    tmp_path, monkeypatch
) -> None:
    local = tmp_path / "local.db"
    monkeypatch.setattr(settings, "turso_database_url", REMOTE_URL)
    monkeypatch.setattr(settings, "turso_auth_token", "test-remote-token")
    monkeypatch.setattr(settings, "database_path", str(local))
    attempts = {"n": 0}

    def always_flaky(url, token):
        attempts["n"] += 1
        raise DatabaseUnavailable("Turso database is not reachable. " + IDLE_STREAM_ERROR)

    monkeypatch.setattr(db, "connect_remote", always_flaky)

    status = db.database_health()

    assert status.backend == "turso"
    assert status.connected is False
    assert attempts["n"] == 3
    assert "not reachable" in (status.detail or "")


SQLITE_BUSY_ERROR = (
    "Hrana: stream error: Error { message: \"SQLite error: database is "
    "locked\", code: \"SQLITE_BUSY\" }"
)


def test_adapter_retries_sqlite_busy_and_recovers_on_a_fresh_connection() -> None:
    real = sqlite3.connect(":memory:")
    real.execute("CREATE TABLE things (id INTEGER PRIMARY KEY, name TEXT)")
    real.execute("INSERT INTO things (name) VALUES ('kept')")
    real.commit()
    state = {"failures": 2, "reconnects": 0}

    class BusyConnection:
        def execute(self, sql, parameters=()):
            if state["failures"] > 0:
                state["failures"] -= 1
                raise RuntimeError(SQLITE_BUSY_ERROR)
            return real.execute(sql, parameters)

        def commit(self):
            return real.commit()

        def rollback(self):
            return real.rollback()

        def close(self):
            pass

    def reconnect():
        state["reconnects"] += 1
        return BusyConnection()

    connection = RemoteConnection(BusyConnection(), "test-token", reconnect=reconnect)
    row = connection.execute("SELECT name FROM things").fetchone()

    assert row is not None
    assert row["name"] == "kept"
    assert state["failures"] == 0
    assert state["reconnects"] == 2


def test_idle_rollback_replays_pending_transaction_without_duplicates(tmp_path) -> None:
    path = tmp_path / "transaction.db"
    setup = sqlite3.connect(path)
    setup.execute("CREATE TABLE things (id INTEGER PRIMARY KEY, name TEXT)")
    setup.commit()
    setup.close()
    state = {"fail_inserts": 2, "reconnects": 0}

    class FlakyTxConnection:
        def __init__(self) -> None:
            self._conn = sqlite3.connect(path)

        def execute(self, sql, parameters=()):
            if (
                sql.strip().lower().startswith("insert")
                and state["fail_inserts"] > 0
            ):
                state["fail_inserts"] -= 1
                raise RuntimeError(IDLE_STREAM_ERROR)
            return self._conn.execute(sql, parameters)

        def commit(self):
            return self._conn.commit()

        def rollback(self):
            return self._conn.rollback()

        def close(self):
            self._conn.close()

    def reconnect():
        state["reconnects"] += 1
        return FlakyTxConnection()

    connection = RemoteConnection(
        FlakyTxConnection(), "test-token", reconnect=reconnect
    )
    connection.execute("BEGIN IMMEDIATE")
    connection.execute("INSERT INTO things (name) VALUES ('a')")
    connection.execute("INSERT INTO things (name) VALUES ('b')")
    connection.commit()

    check = sqlite3.connect(path)
    try:
        rows = [
            row[0]
            for row in check.execute("SELECT name FROM things ORDER BY id")
        ]
    finally:
        check.close()

    assert rows == ["a", "b"]
    assert state["reconnects"] == 2


def test_connection_recovers_on_the_next_call_after_retries_run_out() -> None:
    real = sqlite3.connect(":memory:")
    real.execute("CREATE TABLE things (name TEXT)")
    real.execute("INSERT INTO things (name) VALUES ('still here')")
    real.commit()
    state = {"failing": True, "reconnects": 0}

    class BrokenThenGood:
        def execute(self, sql, parameters=()):
            if state["failing"]:
                raise RuntimeError(SQLITE_BUSY_ERROR)
            return real.execute(sql, parameters)

        def commit(self):
            return real.commit()

        def rollback(self):
            return real.rollback()

        def close(self):
            pass

    def reconnect():
        state["reconnects"] += 1
        return BrokenThenGood()

    connection = RemoteConnection(
        BrokenThenGood(), "test-token", reconnect=reconnect
    )
    with pytest.raises(DatabaseUnavailable, match="database is locked"):
        connection.execute("SELECT name FROM things")

    state["failing"] = False
    row = connection.execute("SELECT name FROM things").fetchone()

    assert row is not None
    assert row["name"] == "still here"
    assert state["reconnects"] >= 1


def test_hung_database_call_is_bounded_and_recovers(monkeypatch) -> None:
    release = threading.Event()
    real = sqlite3.connect(":memory:")
    real.execute("CREATE TABLE things (name TEXT)")
    real.execute("INSERT INTO things (name) VALUES ('ok')")
    real.commit()
    state = {"reconnects": 0}

    class HangingConnection:
        def execute(self, sql, parameters=()):
            release.wait(5.0)
            return real.execute(sql, parameters)

        def commit(self):
            return real.commit()

        def rollback(self):
            return real.rollback()

        def close(self):
            pass

    class GoodConnection:
        def execute(self, sql, parameters=()):
            return real.execute(sql, parameters)

        def commit(self):
            return real.commit()

        def rollback(self):
            return real.rollback()

        def close(self):
            pass

    def reconnect():
        state["reconnects"] += 1
        return GoodConnection()

    monkeypatch.setattr(libsql_adapter, "DB_CALL_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(libsql_adapter, "DB_CLOSE_TIMEOUT_SECONDS", 0.01)
    connection = RemoteConnection(
        HangingConnection(), "test-token", reconnect=reconnect, bounded=True
    )
    started = time.monotonic()
    try:
        row = connection.execute("SELECT name FROM things").fetchone()
    finally:
        release.set()
    elapsed = time.monotonic() - started

    assert row is not None
    assert row["name"] == "ok"
    assert state["reconnects"] >= 1
    assert elapsed < 1.5
