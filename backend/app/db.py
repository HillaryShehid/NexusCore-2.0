"""Database storage foundation.

A local SQLite file is the default. When both TURSO_DATABASE_URL and
TURSO_AUTH_TOKEN are set, the same schema and queries run against Turso's remote
libSQL database instead. There is no silent fallback: a broken Turso setting
raises a clear error.

Older single-person databases are upgraded in place. Their rows belong to the
local owner, and the first account claims that owner.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.libsql_adapter import (
    DatabaseUnavailable,
    connect_remote,
    is_transient_error,
)

LOCAL_USER_ID = "local-owner"
LOCAL_OWNER_NAME = "Hilal"
USER_NAME_MAX = 60
_INIT_LOCK = threading.RLock()
_INIT_WAIT_SECONDS = 15.0
_INITIALIZED: set[str] = set()

# A health probe retries a short remote hiccup before it says the database is
# down. The first request after a free-host sleep can fail once.
HEALTH_RETRY_DELAYS_SECONDS = (0.2, 0.5)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE,
    password_hash TEXT,
    name TEXT,
    picture TEXT NOT NULL DEFAULT '',
    personality TEXT NOT NULL DEFAULT '',
    is_admin INTEGER NOT NULL DEFAULT 0,
    tour_status TEXT NOT NULL DEFAULT 'not_started',
    tour_step INTEGER NOT NULL DEFAULT 0,
    timezone TEXT NOT NULL DEFAULT 'America/Toronto',
    role TEXT NOT NULL DEFAULT '',
    role_prompted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

-- Short-lived OAuth PKCE state for Link all. The raw state is never stored.
CREATE TABLE IF NOT EXISTS oauth_states (
    state_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    code_verifier TEXT NOT NULL,
    return_url TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_user
    ON sessions (user_id);

-- One recovery code per hosted account. The code is shown once and only its
-- SHA-256 hash is stored. Using it resets the password and clears sessions.
CREATE TABLE IF NOT EXISTS account_recovery (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    source TEXT,
    unread INTEGER NOT NULL DEFAULT 0,
    paste_id TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation
    ON messages (conversation_id, id);

-- Paste bin: long text kept per account, with a short title and note.
CREATE TABLE IF NOT EXISTS pastes (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    title TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pastes_user_created
    ON pastes (user_id, created_at DESC);

-- "Keep the file itself" for chat documents: raw bytes plus extracted text.
CREATE TABLE IF NOT EXISTS chat_documents (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    conversation_id TEXT NOT NULL DEFAULT '',
    message_id INTEGER,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    mime TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL DEFAULT '',
    payload BLOB NOT NULL DEFAULT X'',
    extracted_text TEXT NOT NULL DEFAULT '',
    count INTEGER,
    count_unit TEXT NOT NULL DEFAULT '',
    pages INTEGER,
    rows INTEGER,
    status TEXT NOT NULL DEFAULT 'ready',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chat_documents_message
    ON chat_documents (message_id);

CREATE INDEX IF NOT EXISTS idx_chat_documents_user
    ON chat_documents (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    fact TEXT NOT NULL,
    normalized TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (user_id, normalized)
);

CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    timezone TEXT NOT NULL,
    due_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    fired_at TEXT,
    message_id INTEGER,
    cancelled_at TEXT
);

CREATE TABLE IF NOT EXISTS tool_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    conversation_id TEXT,
    tool TEXT NOT NULL,
    query TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ok',
    detail TEXT NOT NULL DEFAULT '',
    result_count INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tool_runs_user_created
    ON tool_runs (user_id, id DESC);

CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_push_subscriptions_user
    ON push_subscriptions (user_id);

CREATE TABLE IF NOT EXISTS provider_key_pools (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    payload BLOB NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- NexusRoute per-account provider quotas and compression totals.
CREATE TABLE IF NOT EXISTS provider_usage_daily (
    user_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    day TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, provider, day)
);

CREATE INDEX IF NOT EXISTS idx_provider_usage_daily_user_day
    ON provider_usage_daily (user_id, day);

CREATE TABLE IF NOT EXISTS provider_usage_minute (
    user_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    minute TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, provider, minute)
);

CREATE INDEX IF NOT EXISTS idx_provider_usage_minute_user_minute
    ON provider_usage_minute (user_id, minute);

CREATE TABLE IF NOT EXISTS compression_usage_daily (
    user_id TEXT NOT NULL,
    day TEXT NOT NULL,
    mode TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    tokens_before INTEGER NOT NULL DEFAULT 0,
    tokens_after INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, day, mode)
);

CREATE INDEX IF NOT EXISTS idx_compression_usage_daily_user_day
    ON compression_usage_daily (user_id, day);

-- NexusRoute OpenAI-compatible endpoint keys. Only a hash and a masked label
-- are stored, and the raw key is shown once when it is created.
CREATE TABLE IF NOT EXISTS router_api_keys (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    masked_key TEXT NOT NULL,
    rate_limit_per_minute INTEGER NOT NULL DEFAULT 60,
    requests INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_used_at TEXT,
    revoked_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_router_api_keys_user
    ON router_api_keys (user_id, created_at DESC);

-- Small read-only request history for NexusRoute analytics. Kept bounded per
-- account so the table stays fast on SQLite and Turso.
CREATE TABLE IF NOT EXISTS router_request_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'router',
    task TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    provider_name TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    compressed_percent REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'success'
        CHECK (status IN ('success', 'error')),
    fallback_step INTEGER NOT NULL DEFAULT 1,
    error TEXT,
    api_key_id TEXT,
    stream INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_router_request_logs_user
    ON router_request_logs (user_id, id DESC);

-- Real model check history for the Router scoreboard. Each row keeps only a
-- result, a plain reason, timing and run metadata; never a provider key.
CREATE TABLE IF NOT EXISTS model_check_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    provider TEXT NOT NULL,
    provider_name TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL,
    key_kind TEXT NOT NULL DEFAULT 'key',
    status TEXT NOT NULL CHECK (status IN ('answered', 'failed', 'not_tested')),
    reason TEXT,
    latency_ms INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_model_check_history_user_model
    ON model_check_history (user_id, provider, model, id DESC);

-- One row per real check run: the key table and honest totals. Never a key.
CREATE TABLE IF NOT EXISTS model_check_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}',
    report_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_model_check_runs_user
    ON model_check_runs (user_id, id DESC);

-- The nine workspace sections keep user-entered data, not placeholders.
CREATE TABLE IF NOT EXISTS ledger_entries (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    entry_date TEXT NOT NULL,
    label TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    kind TEXT NOT NULL CHECK (kind IN ('revenue', 'cost')),
    note TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ledger_entries_user_date
    ON ledger_entries (user_id, entry_date DESC);

CREATE TABLE IF NOT EXISTS payment_entries (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    entry_date TEXT NOT NULL,
    counterparty TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    currency TEXT NOT NULL DEFAULT 'USD',
    status TEXT NOT NULL CHECK (status IN ('pending', 'paid', 'failed')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_payment_entries_user_date
    ON payment_entries (user_id, entry_date DESC);

CREATE TABLE IF NOT EXISTS app_specs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    title TEXT NOT NULL,
    prompt TEXT NOT NULL,
    plan_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'ready', 'archived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_app_specs_user_created
    ON app_specs (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS research_notes (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    sources_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_research_notes_user_created
    ON research_notes (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS personal_notes (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_personal_notes_user_updated
    ON personal_notes (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS goals (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    title TEXT NOT NULL,
    target_date TEXT,
    done INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_goals_user_updated
    ON goals (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS partners (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    contact TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'paused', 'ended')),
    stage TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    company_id TEXT,
    lead_id TEXT,
    last_contact_at TEXT,
    sent_summary TEXT NOT NULL DEFAULT '',
    built_site_id TEXT,
    built_site_url TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_partners_user_updated
    ON partners (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS partner_interactions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    partner_id TEXT NOT NULL REFERENCES partners(id) ON DELETE CASCADE,
    occurred_on TEXT NOT NULL,
    summary TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_partner_interactions_partner
    ON partner_interactions (partner_id, occurred_on DESC);

CREATE TABLE IF NOT EXISTS pipeline_jobs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    job_type TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ok',
    summary TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    lead_id TEXT,
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    finished_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pipeline_jobs_user_created
    ON pipeline_jobs (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS outreach_suppressions (
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    email TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    lead_id TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, email)
);

CREATE TABLE IF NOT EXISTS websites (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'not_checked'
        CHECK (status IN ('not_checked', 'up', 'down')),
    status_code INTEGER,
    last_checked_at TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_websites_user_updated
    ON websites (user_id, updated_at DESC);

-- Complete static sites built and optionally published from the Websites page.
CREATE TABLE IF NOT EXISTS built_sites (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    title TEXT NOT NULL,
    prompt TEXT NOT NULL,
    html TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'site',
    vibe TEXT NOT NULL DEFAULT 'editorial',
    preset TEXT NOT NULL DEFAULT '',
    reviewed INTEGER NOT NULL DEFAULT 0,
    review_changed INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ready'
        CHECK (status IN ('ready', 'failed')),
    error TEXT,
    slug TEXT UNIQUE,
    published INTEGER NOT NULL DEFAULT 0,
    published_at TEXT,
    publish_provider TEXT NOT NULL DEFAULT '',
    worker_name TEXT NOT NULL DEFAULT '',
    worker_url TEXT NOT NULL DEFAULT '',
    publish_status TEXT NOT NULL DEFAULT '',
    last_published_at TEXT,
    publish_error TEXT,
    custom_domain TEXT NOT NULL DEFAULT '',
    domain_status TEXT NOT NULL DEFAULT '',
    domain_zone_id TEXT NOT NULL DEFAULT '',
    domain_zone_name TEXT NOT NULL DEFAULT '',
    domain_worker_domain_id TEXT NOT NULL DEFAULT '',
    domain_dns_records_json TEXT NOT NULL DEFAULT '[]',
    domain_error TEXT NOT NULL DEFAULT '',
    domain_checked_at TEXT,
    domain_connected_at TEXT,
    sale_watch_last_checked_at TEXT,
    sale_watch_error TEXT NOT NULL DEFAULT '',
    sale_watch_last_note TEXT NOT NULL DEFAULT '',
    sale_watch_last_changed_at TEXT,
    checklist_json TEXT NOT NULL DEFAULT '',
    checklist_html_hash TEXT NOT NULL DEFAULT '',
    checklist_checked_at TEXT,
    launch_ready INTEGER NOT NULL DEFAULT 0,
    launch_ready_at TEXT,
    owner_approved INTEGER NOT NULL DEFAULT 0,
    owner_approved_at TEXT,
    owner_approved_by TEXT NOT NULL DEFAULT '',
    draft INTEGER NOT NULL DEFAULT 0,
    source_quote_id TEXT,
    source_lead_id TEXT,
    source_thread_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_built_sites_user_updated
    ON built_sites (user_id, updated_at DESC);

-- Every legal launch-checklist run is kept so old builds show what they passed.
CREATE TABLE IF NOT EXISTS built_site_checklists (
    id TEXT PRIMARY KEY,
    site_id TEXT NOT NULL REFERENCES built_sites(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    result_json TEXT NOT NULL,
    html_hash TEXT NOT NULL DEFAULT '',
    launch_ready INTEGER NOT NULL DEFAULT 0,
    required_failed INTEGER NOT NULL DEFAULT 0,
    recommended_failed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_built_site_checklists_site
    ON built_site_checklists (site_id, created_at DESC);

-- One row per owner rejection. Rows are never overwritten; deleting a lesson
-- is the only removal. The builder reads the newest three matching rows.
CREATE TABLE IF NOT EXISTS site_lessons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    site_id TEXT NOT NULL,
    site_name TEXT NOT NULL,
    customer TEXT NOT NULL DEFAULT '',
    customer_key TEXT NOT NULL DEFAULT '',
    site_type TEXT NOT NULL DEFAULT '',
    site_type_key TEXT NOT NULL DEFAULT '',
    guide_passed INTEGER NOT NULL DEFAULT 0,
    guide_json TEXT NOT NULL DEFAULT '{}',
    guide_missing_json TEXT NOT NULL DEFAULT '[]',
    lesson TEXT NOT NULL,
    day TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_site_lessons_user
    ON site_lessons (user_id, id DESC);

CREATE INDEX IF NOT EXISTS idx_site_lessons_match
    ON site_lessons (user_id, site_type_key, customer_key, id DESC);

-- One short row per job run, including blocked money-guard attempts. Text is
-- bounded and never includes secrets, keys or full page contents.
CREATE TABLE IF NOT EXISTS run_log (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    job_ref TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL DEFAULT 'running',
    summary TEXT NOT NULL DEFAULT '',
    steps_json TEXT NOT NULL DEFAULT '[]',
    error TEXT NOT NULL DEFAULT '',
    review TEXT NOT NULL DEFAULT '',
    lesson TEXT NOT NULL DEFAULT '',
    lesson_kind TEXT NOT NULL DEFAULT '',
    cost_estimate_cents INTEGER,
    cost_actual_cents INTEGER,
    is_clone INTEGER NOT NULL DEFAULT 0,
    clone_id TEXT NOT NULL DEFAULT '',
    review_model TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_run_log_user_started
    ON run_log (user_id, started_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_run_log_started
    ON run_log (started_at DESC);

-- Review lessons per account and job kind. A lesson repeats as one row with a
-- hit counter; a small cap keeps the store short.
CREATE TABLE IF NOT EXISTS run_lessons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    job_kind TEXT NOT NULL,
    lesson_key TEXT NOT NULL,
    lesson TEXT NOT NULL,
    source_run_id TEXT NOT NULL DEFAULT '',
    hit_count INTEGER NOT NULL DEFAULT 1,
    muted INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_used_at TEXT,
    UNIQUE (user_id, job_kind, lesson_key)
);

CREATE INDEX IF NOT EXISTS idx_run_lessons_user_kind
    ON run_lessons (user_id, job_kind, muted, updated_at DESC, id DESC);

-- Self-improvement proposals. A small change is trialled on next runs and
-- kept only when real recorded results prove the target. Core changes wait for
-- the owner and are never auto-applied.
CREATE TABLE IF NOT EXISTS improvements (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    job_kind TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    what_changes TEXT NOT NULL,
    why TEXT NOT NULL DEFAULT '',
    evidence_json TEXT NOT NULL DEFAULT '{}',
    change_type TEXT NOT NULL DEFAULT 'prompt_hint',
    change_key TEXT NOT NULL DEFAULT '',
    before_json TEXT NOT NULL DEFAULT '{}',
    after_json TEXT NOT NULL DEFAULT '{}',
    target_metric TEXT NOT NULL DEFAULT 'success_rate',
    target_value REAL NOT NULL DEFAULT 0.6666666666666666,
    target_description TEXT NOT NULL DEFAULT '',
    minimum_sample INTEGER NOT NULL DEFAULT 3,
    baseline_json TEXT NOT NULL DEFAULT '{}',
    risk_level TEXT NOT NULL DEFAULT 'low'
        CHECK (risk_level IN ('low', 'medium', 'high')),
    core_change INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'proposed'
        CHECK (status IN ('proposed', 'trialling', 'kept', 'reverted',
                          'awaiting_owner', 'rejected')),
    dedupe_key TEXT NOT NULL DEFAULT '',
    active_trial_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    decided_at TEXT,
    decided_by TEXT,
    kept_at TEXT,
    reverted_at TEXT,
    UNIQUE (user_id, dedupe_key)
);

CREATE INDEX IF NOT EXISTS idx_improvements_user_status
    ON improvements (user_id, status, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_improvements_status_updated
    ON improvements (status, updated_at DESC);

-- One trial row for each approved or auto-started proposal. It stores the
-- baseline, exact before/after values and the recorded run results.
CREATE TABLE IF NOT EXISTS improvement_trials (
    id TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL REFERENCES improvements(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    job_kind TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'kept', 'reverted', 'rejected')),
    minimum_sample INTEGER NOT NULL DEFAULT 3,
    target_metric TEXT NOT NULL DEFAULT 'success_rate',
    target_value REAL NOT NULL DEFAULT 0.6666666666666666,
    target_description TEXT NOT NULL DEFAULT '',
    baseline_json TEXT NOT NULL DEFAULT '{}',
    before_json TEXT NOT NULL DEFAULT '{}',
    after_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL,
    ended_at TEXT,
    observed_sample INTEGER NOT NULL DEFAULT 0,
    observed_successes INTEGER NOT NULL DEFAULT 0,
    observed_failures INTEGER NOT NULL DEFAULT 0,
    observed_metric REAL,
    outcome TEXT NOT NULL DEFAULT '',
    result_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_improvement_trials_proposal
    ON improvement_trials (proposal_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_improvement_trials_status
    ON improvement_trials (status, updated_at ASC);

-- Site work lock, pending hand edit, and merge result for one site.
-- One row per site; a stale lock expires on its own and settles pending text.
CREATE TABLE IF NOT EXISTS built_site_work (
    site_id TEXT PRIMARY KEY REFERENCES built_sites(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    kind TEXT NOT NULL DEFAULT 'revise',
    actor TEXT NOT NULL DEFAULT '',
    job_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'locked',
    started_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    base_html TEXT NOT NULL DEFAULT '',
    pending_html TEXT,
    pending_at TEXT,
    merge_json TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

-- Products a built site watches for price drops and sales. The checker stores
-- the last applied price and keeps a short change history per site.
CREATE TABLE IF NOT EXISTS built_site_watches (
    id TEXT PRIMARY KEY,
    site_id TEXT NOT NULL REFERENCES built_sites(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    price_cents INTEGER,
    currency TEXT NOT NULL DEFAULT '',
    price_text TEXT NOT NULL DEFAULT '',
    on_sale INTEGER NOT NULL DEFAULT 0,
    applied_price_cents INTEGER,
    applied_currency TEXT NOT NULL DEFAULT '',
    applied_price_text TEXT NOT NULL DEFAULT '',
    applied_on_sale INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT '',
    last_checked_at TEXT,
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_built_site_watches_site
    ON built_site_watches (site_id, created_at ASC);

CREATE TABLE IF NOT EXISTS built_site_watch_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id TEXT NOT NULL REFERENCES built_sites(id) ON DELETE CASCADE,
    watch_id TEXT NOT NULL,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    product_name TEXT NOT NULL,
    url TEXT NOT NULL,
    change_type TEXT NOT NULL,
    old_price_cents INTEGER,
    new_price_cents INTEGER,
    old_price_text TEXT NOT NULL DEFAULT '',
    new_price_text TEXT NOT NULL DEFAULT '',
    old_on_sale INTEGER NOT NULL DEFAULT 0,
    new_on_sale INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'applied',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_built_site_watch_changes_site
    ON built_site_watch_changes (site_id, id DESC);

-- Generated image assets for Builder sites and Nexus chat. HTML references the
-- stable URL /s/assets/<id> and image bytes never go into the page source.
CREATE TABLE IF NOT EXISTS generated_images (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    site_id TEXT,
    section TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL DEFAULT '',
    alt_text TEXT NOT NULL DEFAULT '',
    mime_type TEXT NOT NULL DEFAULT 'image/jpeg',
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    provider TEXT NOT NULL DEFAULT '',
    data_base64 TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_generated_images_site
    ON generated_images (site_id, created_at ASC);

CREATE TABLE IF NOT EXISTS emails (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    instruction TEXT NOT NULL,
    recipient TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'sent', 'failed')),
    revision INTEGER NOT NULL DEFAULT 1,
    error TEXT,
    provider_message_id TEXT,
    thread_id TEXT,
    provider TEXT NOT NULL DEFAULT '',
    auto_sent INTEGER NOT NULL DEFAULT 0,
    in_reply_to TEXT,
    company_id TEXT,
    company_name TEXT,
    send_token TEXT,
    send_started_at REAL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    sent_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_emails_user_updated
    ON emails (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS email_accounts (
    user_id TEXT PRIMARY KEY,
    payload BLOB NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Shared AgentMail inbox. Every Nexus account reads and sends through the same
-- mailbox, so threads and messages are shared while drafts and send history
-- above stay scoped to the account that owns them.
CREATE TABLE IF NOT EXISTS email_threads (
    thread_id TEXT PRIMARY KEY,
    subject TEXT NOT NULL DEFAULT '',
    counterparty_email TEXT NOT NULL DEFAULT '',
    counterparty_name TEXT NOT NULL DEFAULT '',
    matched_company_id TEXT,
    matched_company_name TEXT,
    matched_user_id TEXT,
    last_message_at TEXT NOT NULL,
    last_direction TEXT NOT NULL DEFAULT '',
    unread_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_email_threads_last
    ON email_threads (last_message_at DESC);

CREATE TABLE IF NOT EXISTS email_messages (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL UNIQUE,
    thread_id TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('inbound', 'outbound')),
    from_email TEXT NOT NULL DEFAULT '',
    from_name TEXT NOT NULL DEFAULT '',
    to_emails TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    preview TEXT NOT NULL DEFAULT '',
    timestamp TEXT NOT NULL,
    in_reply_to TEXT,
    auto_reply INTEGER NOT NULL DEFAULT 0,
    auto_reply_status TEXT NOT NULL DEFAULT 'not_applicable',
    auto_reply_error TEXT,
    reply_email_id TEXT,
    reply_message_id TEXT,
    matched_company_id TEXT,
    matched_company_name TEXT,
    matched_user_id TEXT,
    labels TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_email_messages_thread
    ON email_messages (thread_id, timestamp ASC);

CREATE INDEX IF NOT EXISTS idx_email_messages_message
    ON email_messages (message_id);

-- Nexus Business foundation. Company records, team, calls, and payments are
-- scoped to one owner account. Existing tables are not changed.
CREATE TABLE IF NOT EXISTS business_companies (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    company_name TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    services TEXT NOT NULL DEFAULT '',
    website_status TEXT NOT NULL DEFAULT 'none'
        CHECK (website_status IN ('none', 'old', 'needs_work')),
    social_google TEXT NOT NULL DEFAULT '',
    social_instagram TEXT NOT NULL DEFAULT '',
    social_facebook TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'interested', 'call_booked', 'sold', 'lost')),
    assigned_to TEXT,
    notes TEXT NOT NULL DEFAULT '',
    research_profile TEXT NOT NULL DEFAULT '{}',
    accepted_price_cents INTEGER,
    accepted_price_note TEXT NOT NULL DEFAULT '',
    accepted_price_currency TEXT NOT NULL DEFAULT 'CAD',
    accepted_price_at TEXT,
    call_sheet_outcome TEXT NOT NULL DEFAULT '',
    call_sheet_note TEXT NOT NULL DEFAULT '',
    call_sheet_day TEXT NOT NULL DEFAULT '',
    next_call_date TEXT,
    do_not_call INTEGER NOT NULL DEFAULT 0,
    do_not_call_at TEXT,
    do_not_call_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    last_touched_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_companies_user
    ON business_companies (user_id, last_touched_at DESC);

CREATE TABLE IF NOT EXISTS business_team (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    name TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_team_user
    ON business_team (user_id, name);

CREATE TABLE IF NOT EXISTS business_calls (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    company_id TEXT NOT NULL REFERENCES business_companies(id) ON DELETE CASCADE,
    caller_id TEXT REFERENCES business_team(id) ON DELETE SET NULL,
    caller_name TEXT NOT NULL,
    called_at TEXT NOT NULL,
    outcome TEXT NOT NULL
        CHECK (outcome IN ('no_answer', 'decision_maker_reached', 'interested',
                           'not_interested', 'follow_up', 'sold')),
    notes TEXT NOT NULL DEFAULT '',
    next_follow_up TEXT,
    check_contacted INTEGER NOT NULL DEFAULT 0,
    check_decision_maker INTEGER NOT NULL DEFAULT 0,
    check_interested INTEGER NOT NULL DEFAULT 0,
    check_price_discussed INTEGER NOT NULL DEFAULT 0,
    check_follow_up_required INTEGER NOT NULL DEFAULT 0,
    check_sold INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_calls_user_company
    ON business_calls (user_id, company_id, called_at DESC);

CREATE INDEX IF NOT EXISTS idx_business_calls_user_follow_up
    ON business_calls (user_id, next_follow_up);

CREATE TABLE IF NOT EXISTS business_payments (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    company_id TEXT NOT NULL REFERENCES business_companies(id) ON DELETE CASCADE,
    project_name TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    status TEXT NOT NULL DEFAULT 'expected'
        CHECK (status IN ('expected', 'invoiced', 'paid')),
    payment_date TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_payments_user_date
    ON business_payments (user_id, payment_date DESC);

-- Quote requests from the public tzhhmsites site. Each row links to a
-- Business company and tracks what Nexus did on its own: notification, reply,
-- and the built-site draft started from the quote.
CREATE TABLE IF NOT EXISTS business_quotes (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    company_id TEXT REFERENCES business_companies(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    business_name TEXT NOT NULL DEFAULT '',
    need TEXT NOT NULL,
    budget TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'replied', 'draft_started')),
    notification_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (notification_status IN ('pending', 'sent', 'failed')),
    notification_error TEXT NOT NULL DEFAULT '',
    notification_message_id TEXT NOT NULL DEFAULT '',
    reply_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (reply_status IN ('pending', 'sent', 'failed')),
    reply_error TEXT NOT NULL DEFAULT '',
    reply_body TEXT NOT NULL DEFAULT '',
    reply_message_id TEXT NOT NULL DEFAULT '',
    draft_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (draft_status IN ('pending', 'started', 'failed')),
    draft_error TEXT NOT NULL DEFAULT '',
    built_site_id TEXT,
    source TEXT NOT NULL DEFAULT 'tzhhmsites quote form',
    source_ref TEXT NOT NULL DEFAULT '',
    price_status TEXT NOT NULL DEFAULT 'pending',
    price_recommended_cents INTEGER,
    price_low_cents INTEGER,
    price_high_cents INTEGER,
    price_currency TEXT NOT NULL DEFAULT 'CAD',
    price_reasons_json TEXT NOT NULL DEFAULT '[]',
    price_confidence TEXT NOT NULL DEFAULT '',
    price_confidence_note TEXT NOT NULL DEFAULT '',
    price_scope_json TEXT NOT NULL DEFAULT '{}',
    price_error TEXT NOT NULL DEFAULT '',
    price_source TEXT NOT NULL DEFAULT '',
    price_suggested_at TEXT,
    accepted_price_cents INTEGER,
    accepted_price_note TEXT NOT NULL DEFAULT '',
    accepted_price_at TEXT,
    activity_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_quotes_user_created
    ON business_quotes (user_id, created_at DESC);

-- Researcher leads: public-fact business profiles, review status, outreach
-- history and the link to the email thread and Builder draft.
CREATE TABLE IF NOT EXISTS researcher_leads (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    company_id TEXT,
    query TEXT NOT NULL DEFAULT '',
    niche TEXT NOT NULL DEFAULT '',
    place TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    website TEXT NOT NULL DEFAULT '',
    website_status TEXT NOT NULL DEFAULT 'none',
    socials_json TEXT NOT NULL DEFAULT '{}',
    offerings_json TEXT NOT NULL DEFAULT '[]',
    missing_online_json TEXT NOT NULL DEFAULT '[]',
    sources_json TEXT NOT NULL DEFAULT '[]',
    profile_json TEXT NOT NULL DEFAULT '{}',
    source TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    score INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'review',
    suggested_email_subject TEXT NOT NULL DEFAULT '',
    suggested_email_body TEXT NOT NULL DEFAULT '',
    email_thread_id TEXT,
    sent_message_id TEXT,
    sent_at TEXT,
    outreach_error TEXT NOT NULL DEFAULT '',
    replied_at TEXT,
    reply_body TEXT NOT NULL DEFAULT '',
    reply_classification TEXT NOT NULL DEFAULT '',
    reply_alert TEXT NOT NULL DEFAULT '',
    built_site_id TEXT,
    draft_status TEXT NOT NULL DEFAULT 'none',
    draft_error TEXT NOT NULL DEFAULT '',
    do_not_contact INTEGER NOT NULL DEFAULT 0,
    do_not_contact_at TEXT,
    do_not_contact_reason TEXT NOT NULL DEFAULT '',
    send_failure_count INTEGER NOT NULL DEFAULT 0,
    reply_draft TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_researcher_leads_user_created
    ON researcher_leads (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_researcher_leads_user_status
    ON researcher_leads (user_id, status);

CREATE TABLE IF NOT EXISTS researcher_outreach_sends (
    id TEXT PRIMARY KEY,
    lead_id TEXT NOT NULL,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    recipient TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    message_id TEXT NOT NULL DEFAULT '',
    thread_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_researcher_sends_lead
    ON researcher_outreach_sends (lead_id);

CREATE INDEX IF NOT EXISTS idx_researcher_sends_user_sent
    ON researcher_outreach_sends (user_id, sent_at);

CREATE TABLE IF NOT EXISTS knowledge_entries (
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, slug)
);

CREATE TABLE IF NOT EXISTS owner_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    before_json TEXT NOT NULL DEFAULT 'null',
    after_json TEXT NOT NULL DEFAULT 'null',
    status TEXT NOT NULL DEFAULT 'ok'
        CHECK (status IN ('ok', 'error', 'blocked')),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_owner_audit_user
    ON owner_audit_log (user_id, id DESC);

CREATE TABLE IF NOT EXISTS fix_proposals (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    title TEXT NOT NULL,
    reason TEXT NOT NULL,
    exact_change TEXT NOT NULL,
    risk TEXT NOT NULL CHECK (risk IN ('low', 'medium', 'high')),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    decision_note TEXT NOT NULL DEFAULT '',
    decided_by TEXT,
    decided_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_fix_proposals_user_status
    ON fix_proposals (user_id, status, created_at DESC);

CREATE TABLE IF NOT EXISTS owner_jobs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    kind TEXT NOT NULL CHECK (kind IN ('health_check', 'refresh_knowledge')),
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'done', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    result_json TEXT NOT NULL DEFAULT 'null',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_owner_jobs_user_created
    ON owner_jobs (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_owner_jobs_status
    ON owner_jobs (status, created_at ASC);

-- Long-running work that survives a closed tab, a sleeping phone or a restart.
-- Steps keep only a small plain result and summary, never page HTML twice.
CREATE TABLE IF NOT EXISTS long_jobs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'researcher',
    name TEXT NOT NULL,
    prompt TEXT NOT NULL DEFAULT '',
    customer TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'paused', 'finished', 'failed')),
    stop_requested INTEGER NOT NULL DEFAULT 0,
    awaiting_kind TEXT NOT NULL DEFAULT '',
    total_steps INTEGER NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT '',
    worker_id TEXT NOT NULL DEFAULT '',
    lease_token TEXT NOT NULL DEFAULT '',
    lease_expires_at TEXT,
    last_step_at TEXT,
    next_attempt_at TEXT,
    meta_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_long_jobs_user_updated
    ON long_jobs (user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_long_jobs_scope_updated
    ON long_jobs (scope, updated_at DESC);

CREATE TABLE IF NOT EXISTS long_job_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES long_jobs(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    step_index INTEGER NOT NULL,
    step_key TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    dedupe_key TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'done', 'failed')),
    result TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    started_at TEXT,
    finished_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (job_id, step_index)
);

CREATE INDEX IF NOT EXISTS idx_long_job_steps_job
    ON long_job_steps (job_id, step_index ASC);
CREATE INDEX IF NOT EXISTS idx_long_job_steps_dedupe
    ON long_job_steps (job_id, dedupe_key);

CREATE TABLE IF NOT EXISTS long_job_artifacts (
    job_id TEXT NOT NULL REFERENCES long_jobs(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    artifact_key TEXT NOT NULL,
    value TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (job_id, artifact_key)
);

-- Short-lived clone workers. Each clone claims one Builder job with a budget
-- and a finish line, then marks itself deleted and removes its step rows.
CREATE TABLE IF NOT EXISTS clone_workers (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL DEFAULT '',
    job_id TEXT NOT NULL DEFAULT '',
    job_name TEXT NOT NULL DEFAULT '',
    account_label TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL DEFAULT 'site_build',
    status TEXT NOT NULL DEFAULT 'created'
        CHECK (status IN ('created', 'running', 'finished', 'failed', 'deleted')),
    outcome TEXT NOT NULL DEFAULT '',
    finish_line TEXT NOT NULL DEFAULT '',
    budget_cents INTEGER NOT NULL DEFAULT 0,
    budget_used_cents INTEGER NOT NULL DEFAULT 0,
    money_job_id INTEGER,
    result_line TEXT NOT NULL DEFAULT '',
    worker_id TEXT NOT NULL DEFAULT '',
    lease_token TEXT NOT NULL DEFAULT '',
    lease_expires_at TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    deleted_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_clone_workers_status_updated
    ON clone_workers (status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_clone_workers_owner_updated
    ON clone_workers (owner_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_clone_workers_job
    ON clone_workers (job_id, status);

-- Small ephemeral step records owned by one clone. The clone deletes these
-- rows when it marks itself deleted.
CREATE TABLE IF NOT EXISTS clone_worker_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clone_id TEXT NOT NULL REFERENCES clone_workers(id) ON DELETE CASCADE,
    job_id TEXT NOT NULL DEFAULT '',
    step_index INTEGER NOT NULL DEFAULT 0,
    step_key TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'done', 'failed')),
    summary TEXT NOT NULL DEFAULT '',
    started_at TEXT,
    finished_at TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (clone_id, step_index)
);

CREATE INDEX IF NOT EXISTS idx_clone_worker_steps_clone
    ON clone_worker_steps (clone_id, step_index ASC);

-- Autonomous 15-minute pass log. Each row is a short digest the owner can read
-- in Nexus: what was checked, what Nexus did, and what still needs the owner.
CREATE TABLE IF NOT EXISTS nexus_passes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    trigger TEXT NOT NULL DEFAULT 'cron',
    status TEXT NOT NULL DEFAULT 'ok',
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    checked_json TEXT NOT NULL DEFAULT '{}',
    did_json TEXT NOT NULL DEFAULT '[]',
    needs_json TEXT NOT NULL DEFAULT '[]',
    notified INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_nexus_passes_user_finished
    ON nexus_passes (user_id, finished_at DESC);

-- Owner notices from autonomous passes. The unique key is what keeps one
-- notice per item instead of repeating it every 15 minutes.
CREATE TABLE IF NOT EXISTS nexus_notices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    dedupe_key TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'info',
    priority TEXT NOT NULL DEFAULT 'normal',
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    action_url TEXT NOT NULL DEFAULT '',
    action_label TEXT NOT NULL DEFAULT '',
    push_status TEXT NOT NULL DEFAULT 'pending',
    pushed_at TEXT,
    seen_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, dedupe_key)
);

CREATE INDEX IF NOT EXISTS idx_nexus_notices_user_created
    ON nexus_notices (user_id, created_at DESC);

-- One undo record for each change Nexus makes on its own. Old state is the
-- exact inverse input; provider keys are never stored here.
CREATE TABLE IF NOT EXISTS nexus_undo (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    description TEXT NOT NULL,
    where_text TEXT NOT NULL DEFAULT '',
    old_value_json TEXT NOT NULL DEFAULT 'null',
    new_value_json TEXT NOT NULL DEFAULT 'null',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'available'
        CHECK (status IN ('available', 'used')),
    undone_at TEXT,
    undone_result_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_nexus_undo_user_created
    ON nexus_undo (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_nexus_undo_expires
    ON nexus_undo (expires_at);

-- Money guard spend log. One row per paid job with the estimate and the
-- actual cost when a provider reports one. No secrets, cards or bills.
CREATE TABLE IF NOT EXISTS money_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    estimate_cents INTEGER NOT NULL DEFAULT 0,
    actual_cents INTEGER,
    service TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'succeeded', 'failed')),
    error TEXT NOT NULL DEFAULT '',
    day TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_money_jobs_day
    ON money_jobs (day, id DESC);

-- Watch mode: pages, GitHub repos and the shared mailbox. One row per watch.
-- Text snapshots hold readable page text only, never raw HTML or mail bodies.
CREATE TABLE IF NOT EXISTS watch_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('page', 'repo', 'mailbox')),
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    interval_key TEXT NOT NULL DEFAULT '1h'
        CHECK (interval_key IN ('15m', '1h', 'daily')),
    enabled INTEGER NOT NULL DEFAULT 1,
    baseline_set INTEGER NOT NULL DEFAULT 0,
    fingerprint TEXT NOT NULL DEFAULT '',
    baseline_text TEXT NOT NULL DEFAULT '',
    state_json TEXT NOT NULL DEFAULT '{}',
    last_checked_at TEXT NOT NULL DEFAULT '',
    last_changed_at TEXT NOT NULL DEFAULT '',
    last_change_text TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    failure_count INTEGER NOT NULL DEFAULT 0,
    paused INTEGER NOT NULL DEFAULT 0,
    paused_notice_sent INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_watch_items_user
    ON watch_items (user_id, id DESC);

-- Nexus assistant API keys for other apps. The raw secret is shown once and
-- only its SHA-256 hash and a short prefix are stored.
CREATE TABLE IF NOT EXISTS nexus_api_keys (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    prefix TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    scopes TEXT NOT NULL DEFAULT 'chat,read',
    requests_per_minute INTEGER NOT NULL DEFAULT 30,
    requests_per_day INTEGER NOT NULL DEFAULT 500,
    created_at TEXT NOT NULL,
    last_used_at TEXT,
    revoked_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_nexus_api_keys_user
    ON nexus_api_keys (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS nexus_api_key_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL DEFAULT 'ok',
    detail TEXT NOT NULL DEFAULT '',
    is_request INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_nexus_api_key_usage_key
    ON nexus_api_key_usage (key_id, created_at DESC);

-- Saved Nexus assistant conversations and their lines, including the plain
-- tool lines shown under each answer.
CREATE TABLE IF NOT EXISTS assistant_conversations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_assistant_conversations_user
    ON assistant_conversations (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS assistant_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES assistant_conversations(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    tool_lines TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_assistant_messages_conversation
    ON assistant_messages (conversation_id, id);

-- Local AI eval history. Every eval run keeps local vs borrowed accuracy,
-- cost and speed so the owner can see why a model was or was not promoted.
CREATE TABLE IF NOT EXISTS local_ai_evals (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    artifact_path TEXT NOT NULL DEFAULT '',
    dataset_built_at TEXT NOT NULL DEFAULT '',
    data_dir TEXT NOT NULL DEFAULT '',
    local_label TEXT NOT NULL DEFAULT 'local model',
    borrowed_label TEXT NOT NULL DEFAULT 'NexusRoute',
    overall_json TEXT NOT NULL DEFAULT '{}',
    tasks_json TEXT NOT NULL DEFAULT '[]',
    local_accuracy REAL NOT NULL DEFAULT 0,
    borrowed_accuracy REAL NOT NULL DEFAULT 0,
    local_ms REAL NOT NULL DEFAULT 0,
    borrowed_ms REAL NOT NULL DEFAULT 0,
    local_cost_cents INTEGER NOT NULL DEFAULT 0,
    borrowed_cost_cents INTEGER NOT NULL DEFAULT 0,
    eligible INTEGER NOT NULL DEFAULT 0,
    eligible_tasks_json TEXT NOT NULL DEFAULT '[]',
    promoted_at TEXT,
    promoted_by TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_local_ai_evals_created
    ON local_ai_evals (created_at DESC, id DESC);

-- Monthly client add-ons. One row per local-business client, then one table
-- for each add-on. The widget_key is the public key the client site embeds
-- and the missed-call webhook uses. Nothing here sends without a provider.
CREATE TABLE IF NOT EXISTS addon_clients (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    name TEXT NOT NULL,
    site_id TEXT,
    phone TEXT NOT NULL DEFAULT '',
    google_review_url TEXT NOT NULL DEFAULT '',
    missed_call_template TEXT NOT NULL DEFAULT '',
    booking_slots_json TEXT NOT NULL DEFAULT '[]',
    site_info TEXT NOT NULL DEFAULT '',
    widget_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_addon_clients_user
    ON addon_clients (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS addon_missed_calls (
    id TEXT PRIMARY KEY,
    client_id TEXT,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    provider TEXT NOT NULL DEFAULT '',
    from_number TEXT NOT NULL DEFAULT '',
    to_number TEXT NOT NULL DEFAULT '',
    call_status TEXT NOT NULL DEFAULT 'missed',
    message TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'sent', 'skipped', 'failed')),
    error TEXT NOT NULL DEFAULT '',
    provider_message_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_addon_missed_calls_user
    ON addon_missed_calls (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS addon_review_requests (
    id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL REFERENCES addon_clients(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    customer_name TEXT NOT NULL DEFAULT '',
    customer_phone TEXT NOT NULL DEFAULT '',
    job_note TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    google_review_url TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'sent', 'skipped', 'failed')),
    error TEXT NOT NULL DEFAULT '',
    provider_message_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    sent_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_addon_review_requests_user
    ON addon_review_requests (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS addon_bookings (
    id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL REFERENCES addon_clients(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    customer_name TEXT NOT NULL,
    customer_phone TEXT NOT NULL DEFAULT '',
    customer_email TEXT NOT NULL DEFAULT '',
    service TEXT NOT NULL DEFAULT '',
    slot TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'booked',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_addon_bookings_client
    ON addon_bookings (client_id, created_at DESC);

CREATE TABLE IF NOT EXISTS addon_social_posts (
    id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL REFERENCES addon_clients(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    batch_id TEXT NOT NULL,
    post_date TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'general',
    caption TEXT NOT NULL,
    image_prompt TEXT NOT NULL DEFAULT '',
    image_asset_id TEXT NOT NULL DEFAULT '',
    image_url TEXT NOT NULL DEFAULT '',
    image_error TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'scheduled', 'skipped')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_addon_social_posts_client
    ON addon_social_posts (client_id, post_date ASC);

CREATE TABLE IF NOT EXISTS addon_receptionist_settings (
    client_id TEXT PRIMARY KEY REFERENCES addon_clients(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    enabled INTEGER NOT NULL DEFAULT 0,
    greeting TEXT NOT NULL DEFAULT '',
    booking_rules TEXT NOT NULL DEFAULT '',
    voice_provider TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_addon_receptionist_settings_user
    ON addon_receptionist_settings (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS addon_calls (
    id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL REFERENCES addon_clients(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    provider TEXT NOT NULL DEFAULT '',
    call_sid TEXT NOT NULL DEFAULT '',
    caller_number TEXT NOT NULL DEFAULT '',
    to_number TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    ended_at TEXT,
    outcome TEXT NOT NULL DEFAULT 'in_progress'
        CHECK (outcome IN ('in_progress', 'booked', 'info_given',
            'asked_for_human', 'missed', 'failed')),
    status TEXT NOT NULL DEFAULT 'in_progress',
    action_text TEXT NOT NULL DEFAULT '',
    transcript_json TEXT NOT NULL DEFAULT '[]',
    state_json TEXT NOT NULL DEFAULT '{}',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_addon_calls_sid
    ON addon_calls (call_sid) WHERE call_sid != '';

CREATE INDEX IF NOT EXISTS idx_addon_calls_user
    ON addon_calls (user_id, started_at DESC);

CREATE INDEX IF NOT EXISTS idx_addon_calls_client
    ON addon_calls (client_id, started_at DESC);

-- Reel editor. A style.md belongs to one brand (Hilal or TZHHM clients).
-- A reel job runs in the background: queued, rendering, candidates_ready,
-- preview_ready, done or failed. Nothing here posts to any social network.
CREATE TABLE IF NOT EXISTS reel_styles (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    brand TEXT NOT NULL,
    name TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_reel_styles_user
    ON reel_styles (user_id, brand, updated_at DESC);

CREATE TABLE IF NOT EXISTS reel_uploads (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    kind TEXT NOT NULL DEFAULT 'recording',
    filename TEXT NOT NULL DEFAULT '',
    stored_name TEXT NOT NULL DEFAULT '',
    content_type TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    duration REAL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_reel_uploads_user
    ON reel_uploads (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS reel_jobs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'local-owner',
    client_id TEXT,
    brand TEXT NOT NULL DEFAULT 'hilal',
    series TEXT NOT NULL DEFAULT 'client_reel',
    kind TEXT NOT NULL DEFAULT 'reel',
    title TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL DEFAULT 'topic',
    topic TEXT NOT NULL DEFAULT '',
    script TEXT NOT NULL DEFAULT '',
    upload_id TEXT NOT NULL DEFAULT '',
    voice_upload_id TEXT NOT NULL DEFAULT '',
    voice_name TEXT NOT NULL DEFAULT 'en-US-GuyNeural',
    style_id TEXT NOT NULL DEFAULT '',
    style_md TEXT NOT NULL DEFAULT '',
    template TEXT NOT NULL DEFAULT 'clipper',
    reference_ids_json TEXT NOT NULL DEFAULT '[]',
    parent_id TEXT NOT NULL DEFAULT '',
    clip_id TEXT NOT NULL DEFAULT '',
    clip_start REAL,
    clip_end REAL,
    clip_label TEXT NOT NULL DEFAULT '',
    phase TEXT NOT NULL DEFAULT 'preview',
    status TEXT NOT NULL DEFAULT 'queued',
    stage TEXT NOT NULL DEFAULT 'queued',
    progress INTEGER NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT '',
    result_json TEXT NOT NULL DEFAULT '{}',
    candidates_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_reel_jobs_user
    ON reel_jobs (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_reel_jobs_status
    ON reel_jobs (status, updated_at ASC);

-- Agent swarm: reviewer findings, fixer actions and the overnight report.
CREATE TABLE IF NOT EXISTS swarm_reviews (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    job_kind TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    verdict TEXT NOT NULL DEFAULT 'pass',
    summary TEXT NOT NULL DEFAULT '',
    problems_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pass',
    fingerprint TEXT NOT NULL,
    fix_id TEXT NOT NULL DEFAULT '',
    lesson_id INTEGER,
    proposal_id TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, source, source_id, fingerprint)
);

CREATE INDEX IF NOT EXISTS idx_swarm_reviews_user
    ON swarm_reviews (user_id, reviewed_at DESC);

CREATE TABLE IF NOT EXISTS swarm_fixes (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    review_id TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    action TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'applied',
    detail TEXT NOT NULL DEFAULT '',
    before_json TEXT NOT NULL DEFAULT '{}',
    after_json TEXT NOT NULL DEFAULT '{}',
    proposal_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_swarm_fixes_user
    ON swarm_fixes (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_swarm_fixes_source
    ON swarm_fixes (user_id, source, source_id, action);

CREATE TABLE IF NOT EXISTS swarm_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    report_date TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    reviewed INTEGER NOT NULL DEFAULT 0,
    fixed INTEGER NOT NULL DEFAULT 0,
    needs_owner INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    report_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (user_id, report_date)
);

CREATE INDEX IF NOT EXISTS idx_swarm_reports_user
    ON swarm_reports (user_id, report_date DESC);

-- Best Self mode: autonomous goals, their steps, decisions and outcomes.
CREATE TABLE IF NOT EXISTS best_self_goals (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    goal TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued',
    outcome TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    plan_json TEXT NOT NULL DEFAULT '[]',
    approval_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_best_self_goals_user
    ON best_self_goals (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS best_self_steps (
    id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    step_index INTEGER NOT NULL DEFAULT 0,
    role TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    action_name TEXT NOT NULL DEFAULT '',
    action_index INTEGER NOT NULL DEFAULT -1,
    status TEXT NOT NULL DEFAULT 'pending',
    attempt INTEGER NOT NULL DEFAULT 1,
    input_json TEXT NOT NULL DEFAULT '{}',
    output_json TEXT NOT NULL DEFAULT '{}',
    summary TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    started_at TEXT,
    finished_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_best_self_steps_goal
    ON best_self_steps (goal_id, step_index ASC, created_at ASC);

CREATE TABLE IF NOT EXISTS best_self_decisions (
    id TEXT PRIMARY KEY,
    goal_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    reasoning TEXT NOT NULL DEFAULT '',
    plan_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_best_self_decisions_goal
    ON best_self_decisions (goal_id, created_at ASC);

-- Study Mode: one session per pasted text, image or file. Stuck points are
-- tied to a topic tag such as the Python lesson they came from.
CREATE TABLE IF NOT EXISTS study_sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    source_kind TEXT NOT NULL DEFAULT 'text',
    source_name TEXT NOT NULL DEFAULT '',
    material_preview TEXT NOT NULL DEFAULT '',
    lesson_key TEXT NOT NULL DEFAULT 'python',
    steps_json TEXT NOT NULL DEFAULT '[]',
    terms_json TEXT NOT NULL DEFAULT '[]',
    diagram_json TEXT NOT NULL DEFAULT '{}',
    quiz_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_study_sessions_user
    ON study_sessions (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS study_stuck_points (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    lesson_key TEXT NOT NULL DEFAULT 'python',
    step_index INTEGER NOT NULL DEFAULT 0,
    topic TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    resolved INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_study_stuck_user
    ON study_stuck_points (user_id, resolved, updated_at DESC);

-- Brand kits: one sentence becomes a reusable name, logo, social handles,
-- post ideas, product mockup images and a saved Builder site.
CREATE TABLE IF NOT EXISTS brand_kits (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    one_liner TEXT NOT NULL,
    name TEXT NOT NULL,
    tagline TEXT NOT NULL DEFAULT '',
    handle_ideas_json TEXT NOT NULL DEFAULT '[]',
    colors_json TEXT NOT NULL DEFAULT '[]',
    logo_prompt TEXT NOT NULL DEFAULT '',
    logo_url TEXT NOT NULL DEFAULT '',
    post_ideas_json TEXT NOT NULL DEFAULT '[]',
    product_mockups_json TEXT NOT NULL DEFAULT '[]',
    site_id TEXT NOT NULL DEFAULT '',
    site_title TEXT NOT NULL DEFAULT '',
    site_error TEXT NOT NULL DEFAULT '',
    image_errors_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_brand_kits_user
    ON brand_kits (user_id, created_at DESC);

-- Plugins: per-account switches for real Nexus skills, plus the linked phone
-- number for the SMS phone bot.
CREATE TABLE IF NOT EXISTS plugin_settings (
    user_id TEXT NOT NULL,
    plugin_id TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, plugin_id)
);

CREATE TABLE IF NOT EXISTS phone_bot_links (
    user_id TEXT PRIMARY KEY,
    phone_number TEXT NOT NULL,
    conversation_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_phone_bot_number
    ON phone_bot_links (phone_number);

-- Local runner: one paired token per account, queued workflows for his
-- machine, organizer rules and reported organizer runs.
CREATE TABLE IF NOT EXISTS local_runner_tokens (
    user_id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_seen_at TEXT
);

CREATE TABLE IF NOT EXISTS local_runner_jobs (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'organize',
    status TEXT NOT NULL DEFAULT 'queued',
    payload_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT NOT NULL DEFAULT '{}',
    error TEXT NOT NULL DEFAULT '',
    runner_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_local_runner_jobs_user
    ON local_runner_jobs (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS organizer_rules (
    user_id TEXT PRIMARY KEY,
    rules_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS organizer_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    source_folder TEXT NOT NULL DEFAULT '',
    result_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_organizer_runs_user
    ON organizer_runs (user_id, created_at DESC);

-- Device connectors (MCP servers): off by default, per-account, with approval
-- requests for risky tools and a visible call log.
CREATE TABLE IF NOT EXISTS mcp_servers (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    transport TEXT NOT NULL DEFAULT 'http',
    config_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'offline',
    status_detail TEXT NOT NULL DEFAULT '',
    tools_json TEXT NOT NULL DEFAULT '[]',
    last_used_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mcp_servers_user
    ON mcp_servers (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS mcp_approvals (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    server_id TEXT NOT NULL,
    server_name TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    arguments_json TEXT NOT NULL DEFAULT '{}',
    proposal_id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending',
    call_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mcp_tool_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    server_id TEXT NOT NULL DEFAULT '',
    server_name TEXT NOT NULL DEFAULT '',
    tool_name TEXT NOT NULL,
    input_summary TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    ok INTEGER NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    approval_id TEXT NOT NULL DEFAULT '',
    job_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mcp_tool_calls_user
    ON mcp_tool_calls (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS account_dials (
    user_id TEXT PRIMARY KEY,
    work_level TEXT NOT NULL DEFAULT 'normal',
    money_cap_cents INTEGER NOT NULL DEFAULT 500,
    people_cap INTEGER NOT NULL DEFAULT 20,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS music_connections (
    user_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL DEFAULT 'spotify',
    access_token TEXT NOT NULL DEFAULT '',
    refresh_token TEXT NOT NULL DEFAULT '',
    expires_at INTEGER NOT NULL DEFAULT 0,
    scope TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class DatabaseStatus:
    backend: str
    connected: bool
    detail: str | None = None


TURSO_CREDENTIALS_FILE_ENV = "NEXUS_TURSO_CREDENTIALS_FILE"
TURSO_CREDENTIALS_FILE_NAME = "secrets/turso-nexuscore.txt"


def _default_turso_paths() -> list[Path]:
    backend_root = Path(__file__).resolve().parents[1]
    repo_root = backend_root.parent
    return [
        Path.cwd() / TURSO_CREDENTIALS_FILE_NAME,
        repo_root / TURSO_CREDENTIALS_FILE_NAME,
        backend_root / TURSO_CREDENTIALS_FILE_NAME,
    ]


def _turso_file_credentials() -> tuple[str, str]:
    """Read a saved Turso connection file (URL: and TOKEN: lines)."""
    override = os.environ.get(TURSO_CREDENTIALS_FILE_ENV)
    if override is not None:
        paths = [Path(override)] if override.strip() else []
    else:
        paths = _default_turso_paths()
    for path in paths:
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            continue
        url = ""
        token = ""
        for line in raw.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            lower = stripped.lower()
            if lower.startswith("url:"):
                url = stripped.split(":", 1)[1].strip()
                continue
            if lower.startswith("token:"):
                token = stripped.split(":", 1)[1].strip()
                continue
            if not url and (stripped.startswith("libsql://") or stripped.startswith("https://")):
                url = stripped
            elif not token and len(stripped) > 20:
                token = stripped
        if url and token:
            return url, token
    return "", ""


def turso_credentials() -> tuple[str, str]:
    """Turso URL and token from the environment, else a local saved file."""
    env_url = (settings.turso_database_url or "").strip()
    env_token = (settings.turso_auth_token or "").strip()
    if env_url and env_token:
        return env_url, env_token
    file_url, file_token = _turso_file_credentials()
    return env_url or file_url, env_token or file_token


def _turso_settings() -> tuple[str, str]:
    return turso_credentials()


def _remote_configured() -> bool:
    url, token = _turso_settings()
    return bool(url or token)


def _safe_detail(exc: BaseException, token: str) -> str:
    message = str(exc).strip() or "No detail was returned."
    if token:
        message = message.replace(token, "[redacted]")
    return message


def database_backend() -> str:
    return "turso" if _remote_configured() else "local"


def registered_account_count() -> int:
    """How many people have created an account. The local-owner row is not one."""
    with closing(connect(settings.database_path)) as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS total FROM users WHERE email IS NOT NULL"
        ).fetchone()
    return int(row["total"])


def _remote_connection() -> Any:
    url, token = _turso_settings()
    if not url or not token:
        raise DatabaseUnavailable(
            "Turso is only partly configured. Set both TURSO_DATABASE_URL and "
            "TURSO_AUTH_TOKEN, or set neither to use the local database."
        )
    if url.startswith("turso://"):
        raise DatabaseUnavailable(
            "This build uses a libSQL database. Create the Turso database without "
            "--tursodb and use its libsql:// URL."
        )
    return connect_remote(url, token)


def connect(path: str | Path) -> Any:
    """Open the configured database. A Turso setting never falls back to disk."""
    if _remote_configured():
        return _remote_connection()

    connection = sqlite3.connect(Path(path), timeout=10.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _columns(connection: Any, table: str) -> set[str]:
    return {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}


def name_from_email(email: str | None) -> str | None:
    """A readable name from an email local part, or None when there is none.

    "mohammedhilal.shahid@example.com" becomes "Mohammedhilal Shahid". This is
    only a fallback for rows that have no stored name yet.
    """
    if not email:
        return None
    local = email.split("@", 1)[0]
    words = [word for word in re.split(r"[._+-]+", local) if word]
    if not words:
        return None
    return " ".join(word[:1].upper() + word[1:] for word in words)[:USER_NAME_MAX]


def assign_first_admin(connection: Any) -> None:
    """The earliest account owns the install. Set it once, never reassigned.

    Runs only while no account is an admin, so a later start cannot move the
    flag. The local-owner row is normally the earliest row.
    """
    connection.execute(
        """
        UPDATE users
        SET is_admin = 1
        WHERE NOT EXISTS (SELECT 1 FROM users WHERE is_admin = 1)
          AND id = (
              SELECT id FROM users
              ORDER BY created_at ASC, id ASC
              LIMIT 1
          )
        """
    )


def _fill_user_names(connection: Any) -> None:
    """Give older accounts a name once. A name set later is never reset.

    The owner's existing row is named "Hilal" rather than built from the email.
    Both steps touch only blank names, so they are safe on every startup.
    """
    connection.execute(
        "UPDATE users SET name = ? WHERE id = ?"
        " AND (name IS NULL OR TRIM(name) = '')",
        (LOCAL_OWNER_NAME, LOCAL_USER_ID),
    )
    missing = connection.execute(
        "SELECT id, email FROM users WHERE name IS NULL OR TRIM(name) = ''"
    ).fetchall()
    for row in missing:
        fallback = name_from_email(row["email"])
        if fallback:
            connection.execute(
                "UPDATE users SET name = ? WHERE id = ?", (fallback, row["id"])
            )


def _rebuild_memories(connection: Any) -> None:
    """Give every older memory a user and a per-user uniqueness rule.

    The old table had UNIQUE(normalized), so two people could not remember the
    same sentence. Rebuilding is the only way SQLite can remove a table-level
    constraint. Existing rows go to the local owner.
    """
    connection.execute("ALTER TABLE memories RENAME TO memories_legacy")
    connection.execute(
        """
        CREATE TABLE memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL DEFAULT 'local-owner',
            fact TEXT NOT NULL,
            normalized TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (user_id, normalized)
        )
        """
    )
    connection.execute(
        "INSERT INTO memories (user_id, fact, normalized, created_at, updated_at)"
        " SELECT ?, fact, normalized, created_at, updated_at FROM memories_legacy",
        (LOCAL_USER_ID,),
    )
    connection.execute("DROP TABLE memories_legacy")


def _acquire_init_lock() -> None:
    """Wait for the schema lock, but never forever.

    If a remote schema start stalls, request threads must not pile up behind a
    lock that is held until the process restarts.
    """
    if _INIT_LOCK.acquire(timeout=_INIT_WAIT_SECONDS):
        return
    error = DatabaseUnavailable(
        "The database schema lock did not free up in time. Try again."
    )
    error.transient = True
    raise error


def initialize(path: str | Path) -> None:
    """Create or upgrade the configured database.

    Local SQLite keeps its previous behaviour and checks on every store start.
    A remote schema is created once per process to avoid repeated round trips.
    """
    if not _remote_configured():
        _acquire_init_lock()
        try:
            _initialize(path)
        finally:
            _INIT_LOCK.release()
        return

    url, _ = _turso_settings()
    key = f"turso:{url}"
    _acquire_init_lock()
    try:
        if key in _INITIALIZED:
            return
        _initialize(path)
        _INITIALIZED.add(key)
    finally:
        _INIT_LOCK.release()


def _initialize(path: str | Path) -> None:
    if not _remote_configured():
        database = Path(path)
        database.parent.mkdir(parents=True, exist_ok=True)

    with closing(connect(path)) as connection:
        connection.executescript(SCHEMA)

        # Older databases were created before unread messages existed. Adding
        # the column here keeps their conversations and messages intact.
        if "unread" not in _columns(connection, "messages"):
            connection.execute(
                "ALTER TABLE messages ADD COLUMN unread INTEGER NOT NULL DEFAULT 0"
            )
        if "paste_id" not in _columns(connection, "messages"):
            connection.execute("ALTER TABLE messages ADD COLUMN paste_id TEXT")

        if "user_id" not in _columns(connection, "conversations"):
            connection.execute(
                "ALTER TABLE conversations ADD COLUMN user_id TEXT NOT NULL"
                f" DEFAULT '{LOCAL_USER_ID}'"
            )
        if "user_id" not in _columns(connection, "reminders"):
            connection.execute(
                "ALTER TABLE reminders ADD COLUMN user_id TEXT NOT NULL"
                f" DEFAULT '{LOCAL_USER_ID}'"
            )

        # Older accounts were created before a display name existed. Add the
        # column and give those rows a name without changing a later edit.
        if "name" not in _columns(connection, "users"):
            connection.execute("ALTER TABLE users ADD COLUMN name TEXT")
        # Google sign-in stores the account picture URL from Google. Older
        # accounts start blank and keep any picture they already have.
        if "picture" not in _columns(connection, "users"):
            connection.execute(
                "ALTER TABLE users ADD COLUMN picture TEXT NOT NULL DEFAULT ''"
            )
        _fill_user_names(connection)

        # The owner view needs one admin. Older databases get the flag here;
        # the earliest account (normally local-owner) takes it.
        if "personality" not in _columns(connection, "users"):
            connection.execute(
                "ALTER TABLE users ADD COLUMN personality TEXT NOT NULL DEFAULT ''"
            )
        if "is_admin" not in _columns(connection, "users"):
            connection.execute(
                "ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0"
            )
        # The guided tour keeps its place on the account, so it resumes after
        # a reload on any device. Existing accounts start at the first step.
        if "tour_status" not in _columns(connection, "users"):
            connection.execute(
                "ALTER TABLE users ADD COLUMN tour_status TEXT NOT NULL"
                " DEFAULT 'not_started'"
            )
        if "tour_step" not in _columns(connection, "users"):
            connection.execute(
                "ALTER TABLE users ADD COLUMN tour_step INTEGER NOT NULL DEFAULT 0"
            )
        # Existing accounts start in the owner's zone and can change it later.
        if "timezone" not in _columns(connection, "users"):
            connection.execute(
                "ALTER TABLE users ADD COLUMN timezone TEXT NOT NULL"
                " DEFAULT 'America/Toronto'"
            )
        # Signup role. Older accounts start blank so the app asks once.
        if "role" not in _columns(connection, "users"):
            connection.execute(
                "ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT ''"
            )
        if "role_prompted" not in _columns(connection, "users"):
            connection.execute(
                "ALTER TABLE users ADD COLUMN role_prompted INTEGER NOT NULL DEFAULT 0"
            )
        # The local owner is the owner and does calls too. Hosted accounts
        # that predate roles stay blank so the app asks them once.
        connection.execute(
            "UPDATE users SET role = 'both', role_prompted = 1"
            " WHERE id = ? AND role = ''",
            (LOCAL_USER_ID,),
        )
        # Older email tables were created before the atomic send claim existed.
        if "send_token" not in _columns(connection, "emails"):
            connection.execute("ALTER TABLE emails ADD COLUMN send_token TEXT")
        if "send_started_at" not in _columns(connection, "emails"):
            connection.execute("ALTER TABLE emails ADD COLUMN send_started_at REAL")
        # Shared AgentMail sending adds a thread id, provider label, company
        # link and an auto-send flag. Existing draft/sent rows stay intact.
        if "thread_id" not in _columns(connection, "emails"):
            connection.execute("ALTER TABLE emails ADD COLUMN thread_id TEXT")
        if "provider" not in _columns(connection, "emails"):
            connection.execute(
                "ALTER TABLE emails ADD COLUMN provider TEXT NOT NULL DEFAULT ''"
            )
        if "auto_sent" not in _columns(connection, "emails"):
            connection.execute(
                "ALTER TABLE emails ADD COLUMN auto_sent INTEGER NOT NULL DEFAULT 0"
            )
        if "in_reply_to" not in _columns(connection, "emails"):
            connection.execute("ALTER TABLE emails ADD COLUMN in_reply_to TEXT")
        if "company_id" not in _columns(connection, "emails"):
            connection.execute("ALTER TABLE emails ADD COLUMN company_id TEXT")
        if "company_name" not in _columns(connection, "emails"):
            connection.execute("ALTER TABLE emails ADD COLUMN company_name TEXT")
        # Older built sites predate the design vibe picker. Keep their rows and
        # start them on the Editorial default.
        if "vibe" not in _columns(connection, "built_sites"):
            connection.execute(
                "ALTER TABLE built_sites ADD COLUMN vibe TEXT NOT NULL"
                " DEFAULT 'editorial'"
            )
        if "preset" not in _columns(connection, "built_sites"):
            connection.execute(
                "ALTER TABLE built_sites ADD COLUMN preset TEXT NOT NULL DEFAULT ''"
            )
        # Older rows predate the saved review flag; start them unreviewed.
        if "reviewed" not in _columns(connection, "built_sites"):
            connection.execute(
                "ALTER TABLE built_sites ADD COLUMN reviewed INTEGER NOT NULL DEFAULT 0"
            )
        if "review_changed" not in _columns(connection, "built_sites"):
            connection.execute(
                "ALTER TABLE built_sites ADD COLUMN review_changed INTEGER NOT NULL DEFAULT 0"
            )
        # Cloudflare Worker hosting and custom domains add publish metadata to
        # existing built sites without changing their Render /s/<slug> link.
        for name, definition in (
            ("do_not_contact", "INTEGER NOT NULL DEFAULT 0"),
            ("do_not_contact_at", "TEXT"),
            ("do_not_contact_reason", "TEXT NOT NULL DEFAULT ''"),
            ("send_failure_count", "INTEGER NOT NULL DEFAULT 0"),
            ("reply_draft", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in _columns(connection, "researcher_leads"):
                connection.execute(
                    f"ALTER TABLE researcher_leads ADD COLUMN {name} {definition}"
                )
        for name, definition in (
            ("stage", "TEXT NOT NULL DEFAULT ''"),
            ("email", "TEXT NOT NULL DEFAULT ''"),
            ("city", "TEXT NOT NULL DEFAULT ''"),
            ("company_id", "TEXT"),
            ("lead_id", "TEXT"),
            ("last_contact_at", "TEXT"),
            ("sent_summary", "TEXT NOT NULL DEFAULT ''"),
            ("built_site_id", "TEXT"),
            ("built_site_url", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in _columns(connection, "partners"):
                connection.execute(
                    f"ALTER TABLE partners ADD COLUMN {name} {definition}"
                )
        built_site_columns = _columns(connection, "built_sites")
        for name, definition in (
            ("publish_provider", "TEXT NOT NULL DEFAULT ''"),
            ("worker_name", "TEXT NOT NULL DEFAULT ''"),
            ("worker_url", "TEXT NOT NULL DEFAULT ''"),
            ("publish_status", "TEXT NOT NULL DEFAULT ''"),
            ("last_published_at", "TEXT"),
            ("publish_error", "TEXT"),
            ("custom_domain", "TEXT NOT NULL DEFAULT ''"),
            ("domain_status", "TEXT NOT NULL DEFAULT ''"),
            ("domain_zone_id", "TEXT NOT NULL DEFAULT ''"),
            ("domain_zone_name", "TEXT NOT NULL DEFAULT ''"),
            ("domain_worker_domain_id", "TEXT NOT NULL DEFAULT ''"),
            ("domain_dns_records_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("domain_error", "TEXT NOT NULL DEFAULT ''"),
            ("domain_checked_at", "TEXT"),
            ("domain_connected_at", "TEXT"),
            ("sale_watch_last_checked_at", "TEXT"),
            ("sale_watch_error", "TEXT NOT NULL DEFAULT ''"),
            ("sale_watch_last_note", "TEXT NOT NULL DEFAULT ''"),
            ("sale_watch_last_changed_at", "TEXT"),
            ("draft", "INTEGER NOT NULL DEFAULT 0"),
            ("source_quote_id", "TEXT"),
            ("source_lead_id", "TEXT"),
            ("source_thread_id", "TEXT"),
            ("kind", "TEXT NOT NULL DEFAULT 'site'"),
            ("checklist_json", "TEXT NOT NULL DEFAULT ''"),
            ("checklist_html_hash", "TEXT NOT NULL DEFAULT ''"),
            ("checklist_checked_at", "TEXT"),
            ("launch_ready", "INTEGER NOT NULL DEFAULT 0"),
            ("launch_ready_at", "TEXT"),
            ("owner_approved", "INTEGER NOT NULL DEFAULT 0"),
            ("owner_approved_at", "TEXT"),
            ("owner_approved_by", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in built_site_columns:
                connection.execute(
                    f"ALTER TABLE built_sites ADD COLUMN {name} {definition}"
                )
        watch_columns = _columns(connection, "built_site_watches")
        added_applied = "applied_price_cents" not in watch_columns
        for name, definition in (
            ("applied_price_cents", "INTEGER"),
            ("applied_currency", "TEXT NOT NULL DEFAULT ''"),
            ("applied_price_text", "TEXT NOT NULL DEFAULT ''"),
            ("applied_on_sale", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if name not in watch_columns:
                connection.execute(
                    f"ALTER TABLE built_site_watches ADD COLUMN {name} {definition}"
                )
        if added_applied:
            connection.execute(
                "UPDATE built_site_watches SET applied_price_cents = price_cents,"
                " applied_currency = currency, applied_price_text = price_text,"
                " applied_on_sale = on_sale"
                " WHERE applied_price_cents IS NULL AND price_cents IS NOT NULL"
            )
        # Dynamic quote pricing adds suggestion and accepted-price fields to
        # existing quotes and mirrors the accepted price on the company row.
        company_columns = _columns(connection, "business_companies")
        for name, definition in (
            ("accepted_price_cents", "INTEGER"),
            ("accepted_price_note", "TEXT NOT NULL DEFAULT ''"),
            ("accepted_price_currency", "TEXT NOT NULL DEFAULT 'CAD'"),
            ("accepted_price_at", "TEXT"),
            ("call_sheet_outcome", "TEXT NOT NULL DEFAULT ''"),
            ("call_sheet_note", "TEXT NOT NULL DEFAULT ''"),
            ("call_sheet_day", "TEXT NOT NULL DEFAULT ''"),
            ("next_call_date", "TEXT"),
            ("do_not_call", "INTEGER NOT NULL DEFAULT 0"),
            ("do_not_call_at", "TEXT"),
            ("do_not_call_reason", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in company_columns:
                connection.execute(
                    f"ALTER TABLE business_companies ADD COLUMN {name} {definition}"
                )
        quote_columns = _columns(connection, "business_quotes")
        for name, definition in (
            ("source", "TEXT NOT NULL DEFAULT 'tzhhmsites quote form'"),
            ("source_ref", "TEXT NOT NULL DEFAULT ''"),
            ("price_status", "TEXT NOT NULL DEFAULT 'pending'"),
            ("price_recommended_cents", "INTEGER"),
            ("price_low_cents", "INTEGER"),
            ("price_high_cents", "INTEGER"),
            ("price_currency", "TEXT NOT NULL DEFAULT 'CAD'"),
            ("price_reasons_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("price_confidence", "TEXT NOT NULL DEFAULT ''"),
            ("price_confidence_note", "TEXT NOT NULL DEFAULT ''"),
            ("price_scope_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("price_error", "TEXT NOT NULL DEFAULT ''"),
            ("price_source", "TEXT NOT NULL DEFAULT ''"),
            ("price_suggested_at", "TEXT"),
            ("accepted_price_cents", "INTEGER"),
            ("accepted_price_note", "TEXT NOT NULL DEFAULT ''"),
            ("accepted_price_at", "TEXT"),
        ):
            if name not in quote_columns:
                connection.execute(
                    f"ALTER TABLE business_quotes ADD COLUMN {name} {definition}"
                )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_business_quotes_source_ref"
            " ON business_quotes (user_id, source_ref)"
        )
        # Worker lease fields. Older long_jobs tables get them without losing
        # saved steps or job rows.
        long_job_columns = _columns(connection, "long_jobs")
        for name, definition in (
            ("worker_id", "TEXT NOT NULL DEFAULT ''"),
            ("lease_token", "TEXT NOT NULL DEFAULT ''"),
            ("lease_expires_at", "TEXT"),
            ("last_step_at", "TEXT"),
            ("next_attempt_at", "TEXT"),
            ("awaiting_kind", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in long_job_columns:
                connection.execute(
                    f"ALTER TABLE long_jobs ADD COLUMN {name} {definition}"
                )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_built_sites_worker_name"
            " ON built_sites (worker_name)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_built_sites_custom_domain"
            " ON built_sites (custom_domain)"
        )
        assign_first_admin(connection)

        # The CREATE TABLE above leaves an older memories table untouched, and
        # its UNIQUE(normalized) would be cross-user. Rebuild only that case.
        if "user_id" not in _columns(connection, "memories"):
            _rebuild_memories(connection)

        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversations_user"
            " ON conversations (user_id, updated_at)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_memories_user"
            " ON memories (user_id, updated_at)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_reminders_user_due"
            " ON reminders (user_id, fired_at, due_at)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_reminders_due"
            " ON reminders (fired_at, due_at)"
        )
        connection.commit()


def is_transient_database_error(exc: BaseException) -> bool:
    """True for a Turso/libSQL error that a short retry may recover from."""
    text = str(exc).lower()
    remote = (
        isinstance(exc, DatabaseUnavailable)
        or "turso" in text
        or "hrana" in text
        or "libsql" in text
    )
    return remote and is_transient_error(text)


def database_health() -> DatabaseStatus:
    """Report the selected backend without ever using the local file as a fallback."""
    url, token = _turso_settings()
    if not url and not token:
        return DatabaseStatus(backend="local", connected=True)

    if not url or not token:
        return DatabaseStatus(
            backend="turso",
            connected=False,
            detail=(
                "Turso is only partly configured. Set both TURSO_DATABASE_URL and "
                "TURSO_AUTH_TOKEN."
            ),
        )

    attempts = len(HEALTH_RETRY_DELAYS_SECONDS) + 1
    for attempt in range(attempts):
        try:
            with closing(connect(settings.database_path)) as connection:
                connection.execute("SELECT 1").fetchone()
            return DatabaseStatus(backend="turso", connected=True)
        except DatabaseUnavailable as exc:
            if attempt < attempts - 1 and is_transient_database_error(exc):
                time.sleep(HEALTH_RETRY_DELAYS_SECONDS[attempt])
                continue
            return DatabaseStatus(backend="turso", connected=False, detail=str(exc))
        except Exception as exc:  # noqa: BLE001 - health must return a useful answer
            if attempt < attempts - 1 and is_transient_database_error(exc):
                time.sleep(HEALTH_RETRY_DELAYS_SECONDS[attempt])
                continue
            return DatabaseStatus(
                backend="turso",
                connected=False,
                detail="Turso database is not reachable. " + _safe_detail(exc, token),
            )
    return DatabaseStatus(backend="turso", connected=True)  # pragma: no cover


def database_health_snapshot(
    path: str | Path,
) -> tuple[DatabaseStatus, int | None]:
    """Check connectivity and count accounts in one database round trip."""
    url, token = _turso_settings()
    if not url and not token:
        try:
            initialize(path)
            with closing(connect(path)) as connection:
                row = connection.execute(
                    "SELECT COUNT(*) AS accounts FROM users WHERE email IS NOT NULL"
                ).fetchone()
            return DatabaseStatus(backend="local", connected=True), int(
                (row["accounts"] if row is not None else 0) or 0
            )
        except Exception as exc:  # noqa: BLE001 - health must always answer
            return (
                DatabaseStatus(
                    backend="local",
                    connected=False,
                    detail="The database health check failed. " + _safe_detail(exc, ""),
                ),
                None,
            )

    if not url or not token:
        return (
            DatabaseStatus(
                backend="turso",
                connected=False,
                detail=(
                    "Turso is only partly configured. Set both TURSO_DATABASE_URL and "
                    "TURSO_AUTH_TOKEN."
                ),
            ),
            None,
        )

    attempts = len(HEALTH_RETRY_DELAYS_SECONDS) + 1
    for attempt in range(attempts):
        try:
            initialize(path)
            with closing(connect(path)) as connection:
                row = connection.execute(
                    "SELECT (SELECT COUNT(*) FROM users"
                    " WHERE email IS NOT NULL) AS accounts"
                ).fetchone()
            return DatabaseStatus(backend="turso", connected=True), int(
                (row["accounts"] if row is not None else 0) or 0
            )
        except DatabaseUnavailable as exc:
            if attempt < attempts - 1 and is_transient_database_error(exc):
                time.sleep(HEALTH_RETRY_DELAYS_SECONDS[attempt])
                continue
            return DatabaseStatus(backend="turso", connected=False, detail=str(exc)), None
        except Exception as exc:  # noqa: BLE001 - health must return a useful answer
            if attempt < attempts - 1 and is_transient_database_error(exc):
                time.sleep(HEALTH_RETRY_DELAYS_SECONDS[attempt])
                continue
            return (
                DatabaseStatus(
                    backend="turso",
                    connected=False,
                    detail="Turso database is not reachable. "
                    + _safe_detail(exc, token),
                ),
                None,
            )
    return DatabaseStatus(backend="turso", connected=False), None  # pragma: no cover
