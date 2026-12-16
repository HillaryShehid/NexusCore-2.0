/**
 * Durable state sync for the hosted NexusRoute console.
 *
 * Render free web services have an ephemeral disk: every restart, redeploy or
 * idle spin-down starts with an empty DATA_DIR and therefore an empty
 * storage.sqlite. This module keeps a compressed copy of the NexusRoute SQLite
 * snapshot in the NexusCore Turso database (table `omniroute_state`) and
 * restores it on boot when the local store is empty.
 *
 * A full SQLite snapshot is used on purpose: it keeps provider connections
 * (with their encrypted keys), provider nodes, combos, gateway API keys and
 * their hashes, settings and every other table together with the database
 * schema, so the restored console behaves exactly like the one before the
 * restart.
 *
 * The module has no imports outside Node built-ins so it can be unit tested
 * directly and loaded from the hosted wrapper (instrumentation-node.ts).
 */

import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import zlib from "node:zlib";

export const DURABLE_STATE_TABLE = "omniroute_state";
export const SNAPSHOT_FORMAT_SQLITE = "sqlite";
export const SNAPSHOT_FORMAT_SQLITE_GZIP = "sqlite+gzip";

const SNAPSHOT_IDS = ["current", "previous"] as const;
const SQLITE_HEADER = Buffer.from("SQLite format 3\u0000", "latin1");
const MIN_SQLITE_BYTES = 4096;
const MAX_SNAPSHOT_BYTES = 128 * 1024 * 1024;
const TABLE_NAME_PATTERN = /^[a-z][a-z0-9_]*$/;

const REQUIRED_SNAPSHOT_TABLES = [
  "provider_connections",
  "provider_nodes",
  "combos",
  "api_keys",
  "key_value",
] as const;

/**
 * Tables whose rows mean the local store already holds operator data. A fresh
 * NexusRoute schema created by a first boot has none of these rows, so it is
 * still treated as empty and hydrated from the durable snapshot.
 */
const CONFIG_TABLES_WITH_USER_ROWS = [
  "provider_connections",
  "provider_nodes",
  "combos",
  "api_keys",
  "teams",
  "webhooks",
  "proxy_registry",
  "sync_tokens",
  "registered_keys",
  "key_templates",
  "provider_models",
] as const;

const USER_SETTING_NAMESPACES = ["settings", "databaseSettings", "customModels", "modelAliases"] as const;
const IGNORED_SETTING_KEYS = ["_settingsRevision", "codexConnectionDefaultsMigrationV1"] as const;

const REQUEST_TIMEOUT_MS = 20_000;
const DEFAULT_POLL_MS = 3_000;
const DEFAULT_QUIET_MS = 1_500;
const DEFAULT_MIN_SNAPSHOT_MS = 15_000;
const DEFAULT_MAX_DELAY_MS = 45_000;

export interface DurableStateConfig {
  /** Turned into `<origin>/v2/pipeline` on first use. */
  url: string;
  token: string;
  table?: string;
}

export interface SnapshotMetadata {
  id: string;
  format: string;
  sha256: string;
  /** Byte length of the stored (possibly compressed) snapshot. */
  size: number;
  updatedAt: string;
}

export interface LoadedSnapshot {
  bytes: Buffer;
  meta: SnapshotMetadata;
}

export interface SaveSnapshotResult {
  saved: boolean;
  skipped?: boolean;
  compressed: boolean;
  meta: SnapshotMetadata;
}

export interface DurableStateLogger {
  info(message: string): void;
  warn(message: string): void;
}

export type DurableStateFetch = (
  input: string,
  init?: {
    method?: string;
    headers?: Record<string, string>;
    body?: string;
    signal?: AbortSignal;
  }
) => Promise<{ ok: boolean; status: number; text(): Promise<string> }>;

export interface LocalStoreInspection {
  exists: boolean;
  empty: boolean;
  reason: string;
}

export interface HydrateOptions {
  sqliteFile: string;
  env?: NodeJS.ProcessEnv;
  fetchImpl?: DurableStateFetch;
  logger?: DurableStateLogger;
}

export interface HydrateResult {
  restored: boolean;
  reason:
    | "restored"
    | "not-configured"
    | "local-store-has-data"
    | "no-snapshot"
    | "invalid-snapshot"
    | "load-failed";
  /**
   * True only when the boot outcome makes it safe to upload a new snapshot.
   * A failed read or an unreadable durable copy must never be overwritten by
   * an empty freshly-created local database.
   */
  syncAllowed: boolean;
  sourceId?: string;
  sha256?: string;
  rawBytes?: number;
  updatedAt?: string;
  detail?: string;
}

export interface SqliteSnapshotAdapter {
  backup(destination: string): Promise<void>;
}

export interface StartSyncOptions {
  sqliteFile: string;
  captureSnapshot: () => Promise<Buffer>;
  allowWrites?: boolean;
  blockedReason?: string;
  env?: NodeJS.ProcessEnv;
  fetchImpl?: DurableStateFetch;
  logger?: DurableStateLogger;
  pollMs?: number;
  quietMs?: number;
  minSnapshotMs?: number;
  maxDelayMs?: number;
}

export interface DurableStateSyncHandle {
  enabled: boolean;
  stop(): void;
  flushNow(): Promise<SaveSnapshotResult | null>;
}

export class SnapshotInvalidError extends Error {}

interface HranaArg {
  type: "text" | "integer" | "blob" | "null";
  value?: string;
  base64?: string;
}

interface HranaRowValue {
  type?: string;
  value?: unknown;
  base64?: string;
}

interface HranaExecuteRequest {
  type: "execute";
  stmt: { sql: string; args?: HranaArg[]; want_rows: boolean };
}

interface HranaCloseRequest {
  type: "close";
}

type HranaRequest = HranaExecuteRequest | HranaCloseRequest;

interface HranaPipelineResult {
  type?: string;
  response?: {
    type?: string;
    result?: { rows?: HranaRowValue[][]; cols?: unknown[] };
  };
  error?: { message?: string; code?: string };
}

interface NodeSqliteStatement {
  get(...params: unknown[]): unknown;
  all(...params: unknown[]): unknown[];
  run(...params: unknown[]): unknown;
}

interface NodeSqliteDatabase {
  prepare(sql: string): NodeSqliteStatement;
  exec(sql: string): void;
  close(): void;
}

const defaultLogger: DurableStateLogger = {
  info: (message) => console.log(message),
  warn: (message) => console.warn(message),
};

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function sha256Hex(bytes: Buffer): string {
  return crypto.createHash("sha256").update(bytes).digest("hex");
}

function positiveInteger(value: number | undefined, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) && value > 0
    ? Math.floor(value)
    : fallback;
}

function nonNegativeInteger(value: number | undefined, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0
    ? Math.floor(value)
    : fallback;
}

function resolveFetch(fetchImpl?: DurableStateFetch): DurableStateFetch {
  if (fetchImpl) return fetchImpl;
  const globalFetch = globalThis.fetch;
  if (typeof globalFetch !== "function") {
    throw new Error("fetch is not available in this runtime.");
  }
  return globalFetch.bind(globalThis) as unknown as DurableStateFetch;
}

function tursoPipelineUrl(rawUrl: string): string {
  const trimmed = (rawUrl || "").trim().replace(/\/+$/, "");
  if (!trimmed) throw new Error("TURSO_DATABASE_URL is empty.");
  if (trimmed.endsWith("/v2/pipeline")) return trimmed;
  if (/^libsql:\/\//i.test(trimmed)) {
    return `https://${trimmed.slice("libsql://".length)}/v2/pipeline`;
  }
  if (/^https?:\/\//i.test(trimmed)) return `${trimmed}/v2/pipeline`;
  throw new Error("TURSO_DATABASE_URL must start with libsql://, https:// or http://.");
}

export function durableStateTableName(config: DurableStateConfig): string {
  const table = (config.table || DURABLE_STATE_TABLE).trim();
  if (!TABLE_NAME_PATTERN.test(table)) {
    throw new Error("Invalid durable state table name.");
  }
  return table;
}

/**
 * Both variables must be present, exactly like the NexusCore backend. When
 * they are absent the durable sync stays off and local SQLite works as before.
 */
export function resolveDurableStateConfig(
  env: NodeJS.ProcessEnv = process.env
): DurableStateConfig | null {
  const url = (env.TURSO_DATABASE_URL || "").trim();
  const token = (env.TURSO_AUTH_TOKEN || "").trim();
  if (!url || !token) return null;
  return { url, token, table: DURABLE_STATE_TABLE };
}

export function durableStateConfigured(env: NodeJS.ProcessEnv = process.env): boolean {
  return resolveDurableStateConfig(env) !== null;
}

function createTableSql(table: string): string {
  return `CREATE TABLE IF NOT EXISTS ${table} (
    id TEXT PRIMARY KEY,
    format TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    bytes BLOB NOT NULL
  )`;
}

async function openSqlite(filePath: string): Promise<NodeSqliteDatabase> {
  const sqlite = (await import("node:sqlite" as never)) as {
    DatabaseSync: new (path: string, options?: { readOnly?: boolean }) => NodeSqliteDatabase;
  };
  return new sqlite.DatabaseSync(filePath);
}

async function hranaPipeline(
  config: DurableStateConfig,
  requests: HranaRequest[],
  fetchImpl: DurableStateFetch
): Promise<HranaPipelineResult[]> {
  const endpoint = tursoPipelineUrl(config.url);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  (timer as unknown as { unref?: () => void }).unref?.();
  let response: { ok: boolean; status: number; text(): Promise<string> } | null = null;
  let text = "";
  try {
    // Keep the abort timer armed through the body read: a stalled response
    // body must not hang boot hydration or leave the watcher permanently busy.
    const fetched = await fetchImpl(endpoint, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${config.token}`,
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({ requests: [...requests, { type: "close" } as HranaCloseRequest] }),
      signal: controller.signal,
    });
    response = fetched;
    text = await fetched.text();
  } catch (error) {
    throw new Error(`Turso request failed: ${errorMessage(error)}`);
  } finally {
    clearTimeout(timer);
  }

  if (!response) throw new Error("Turso request failed: empty response.");
  if (!response.ok) {
    throw new Error(`Turso HTTP ${response.status}: ${text.slice(0, 200)}`);
  }
  let parsed: { results?: HranaPipelineResult[] };
  try {
    parsed = JSON.parse(text) as { results?: HranaPipelineResult[] };
  } catch {
    throw new Error("Turso returned an invalid JSON response.");
  }
  const results = Array.isArray(parsed.results) ? parsed.results : [];
  for (let index = 0; index < requests.length; index += 1) {
    const result = results[index];
    if (!result) throw new Error("Turso returned an incomplete pipeline response.");
    if (result.type === "error") {
      throw new Error(result.error?.message || "Turso pipeline request failed.");
    }
  }
  return results;
}

async function hranaExecute(
  config: DurableStateConfig,
  sql: string,
  args: HranaArg[],
  wantRows: boolean,
  fetchImpl: DurableStateFetch
): Promise<HranaRowValue[][]> {
  const [result] = await hranaPipeline(
    config,
    [{ type: "execute", stmt: { sql, args, want_rows: wantRows } }],
    fetchImpl
  );
  return result?.response?.result?.rows ?? [];
}

function decodeText(value: HranaRowValue | undefined): string | null {
  if (!value || value.type === "null") return null;
  if (value.type === "text") return typeof value.value === "string" ? value.value : String(value.value ?? "");
  if (value.type === "integer" || value.type === "float") return String(value.value ?? "");
  if (value.type === "blob" && typeof value.base64 === "string") {
    return Buffer.from(value.base64, "base64").toString("utf8");
  }
  return value.value === undefined || value.value === null ? null : String(value.value);
}

function decodeBytes(value: HranaRowValue | undefined): Buffer | null {
  if (!value || value.type === "null") return null;
  if (value.type === "blob" && typeof value.base64 === "string") {
    return Buffer.from(value.base64, "base64");
  }
  return null;
}

function decodeInteger(value: HranaRowValue | undefined): number | null {
  if (!value || value.type === "null") return null;
  const parsed = Number(value.value);
  return Number.isFinite(parsed) ? parsed : null;
}

function isNoSuchTableError(error: unknown): boolean {
  return /no such table/i.test(errorMessage(error));
}

export async function validateSnapshotSqlite(bytes: Buffer): Promise<void> {
  if (!Buffer.isBuffer(bytes) || bytes.length < MIN_SQLITE_BYTES) {
    throw new SnapshotInvalidError("SQLite snapshot is too small.");
  }
  if (bytes.length > MAX_SNAPSHOT_BYTES) {
    throw new SnapshotInvalidError("SQLite snapshot is too large.");
  }
  if (!bytes.subarray(0, SQLITE_HEADER.length).equals(SQLITE_HEADER)) {
    throw new SnapshotInvalidError("Snapshot is not a SQLite database.");
  }
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), "omniroute-state-check-"));
  const tempFile = path.join(tempDir, "snapshot.sqlite");
  try {
    fs.writeFileSync(tempFile, bytes, { mode: 0o600 });
    const db = await openSqlite(tempFile);
    try {
      const integrityRows = db.prepare("PRAGMA integrity_check").all() as Array<
        Record<string, unknown>
      >;
      const verdict = integrityRows.length > 0 ? Object.values(integrityRows[0])[0] : null;
      if (verdict !== "ok") {
        throw new SnapshotInvalidError("SQLite snapshot failed its integrity check.");
      }
      const tables = new Set<string>();
      for (const row of db
        .prepare("SELECT name FROM sqlite_master WHERE type='table'")
        .all() as Array<Record<string, unknown>>) {
        if (typeof row.name === "string") tables.add(row.name);
      }
      const missing = REQUIRED_SNAPSHOT_TABLES.filter((table) => !tables.has(table));
      if (missing.length > 0) {
        throw new SnapshotInvalidError(
          `SQLite snapshot is missing tables: ${missing.join(", ")}.`
        );
      }
    } finally {
      db.close();
    }
  } finally {
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
}

/**
 * Inspect the local SQLite file before NexusRoute opens it. A missing file, an
 * empty file, a schema without rows, or an untouched first-boot schema counts
 * as empty and should be hydrated from the durable snapshot.
 */
export async function inspectLocalStore(sqliteFile: string): Promise<LocalStoreInspection> {
  let stat: fs.Stats;
  try {
    stat = fs.statSync(sqliteFile);
  } catch {
    return { exists: false, empty: true, reason: "missing" };
  }
  if (!stat.isFile()) return { exists: true, empty: false, reason: "not-a-file" };
  if (stat.size < MIN_SQLITE_BYTES) return { exists: true, empty: true, reason: "too-small" };

  let db: NodeSqliteDatabase;
  try {
    db = await openSqlite(sqliteFile);
  } catch {
    return { exists: true, empty: false, reason: "unreadable" };
  }
  try {
    let verdict: unknown = null;
    try {
      const rows = db.prepare("PRAGMA quick_check").all() as Array<Record<string, unknown>>;
      verdict = rows.length > 0 ? Object.values(rows[0])[0] : null;
    } catch {
      verdict = null;
    }
    if (verdict !== "ok") return { exists: true, empty: false, reason: "unreadable" };

    const tables = new Set<string>();
    try {
      for (const row of db
        .prepare("SELECT name FROM sqlite_master WHERE type='table'")
        .all() as Array<Record<string, unknown>>) {
        if (typeof row.name === "string") tables.add(row.name);
      }
    } catch {
      return { exists: true, empty: false, reason: "unreadable" };
    }

    for (const table of CONFIG_TABLES_WITH_USER_ROWS) {
      if (!tables.has(table)) continue;
      try {
        const row = db.prepare(`SELECT COUNT(*) AS n FROM "${table}"`).get() as
          | { n?: number | bigint }
          | undefined;
        if (Number(row?.n ?? 0) > 0) {
          return { exists: true, empty: false, reason: `has-${table}` };
        }
      } catch {
        // A table with an unexpected shape does not prove the store is empty;
        // keep checking the other tables.
      }
    }

    if (tables.has("key_value")) {
      const namespacePlaceholders = USER_SETTING_NAMESPACES.map(() => "?").join(", ");
      const ignoredPlaceholders = IGNORED_SETTING_KEYS.map(() => "?").join(", ");
      try {
        const row = db
          .prepare(
            `SELECT COUNT(*) AS n FROM key_value WHERE namespace IN (${namespacePlaceholders}) AND key NOT IN (${ignoredPlaceholders})`
          )
          .get(...USER_SETTING_NAMESPACES, ...IGNORED_SETTING_KEYS) as
          | { n?: number | bigint }
          | undefined;
        if (Number(row?.n ?? 0) > 0) {
          return { exists: true, empty: false, reason: "has-settings" };
        }
      } catch {
        // Fall through: no user settings found.
      }
    }

    return { exists: true, empty: true, reason: tables.size === 0 ? "no-tables" : "no-user-data" };
  } finally {
    db.close();
  }
}

export interface LoadSnapshotOptions {
  id?: string;
  fetchImpl?: DurableStateFetch;
}

export async function loadSnapshot(
  config: DurableStateConfig,
  options: LoadSnapshotOptions = {}
): Promise<LoadedSnapshot | null> {
  const id = options.id || "current";
  const fetchImpl = resolveFetch(options.fetchImpl);
  const table = durableStateTableName(config);
  let rows: HranaRowValue[][];
  try {
    rows = await hranaExecute(
      config,
      `SELECT id, format, sha256, size, updated_at, bytes FROM ${table} WHERE id = ?`,
      [{ type: "text", value: id }],
      true,
      fetchImpl
    );
  } catch (error) {
    if (isNoSuchTableError(error)) return null;
    throw error;
  }
  const row = rows[0];
  if (!row) return null;
  const rowId = decodeText(row[0]) || id;
  const format = decodeText(row[1]) || "";
  const sha256 = decodeText(row[2]) || "";
  const size = decodeInteger(row[3]);
  const updatedAt = decodeText(row[4]) || "";
  const storedBytes = decodeBytes(row[5]);
  if (!storedBytes) throw new SnapshotInvalidError("Snapshot bytes are missing.");
  if (size !== null && storedBytes.length !== size) {
    throw new SnapshotInvalidError("Snapshot size does not match its metadata.");
  }
  if (storedBytes.length > MAX_SNAPSHOT_BYTES) {
    throw new SnapshotInvalidError("Snapshot is too large.");
  }
  let raw: Buffer;
  if (format === SNAPSHOT_FORMAT_SQLITE) {
    raw = storedBytes;
  } else if (format === SNAPSHOT_FORMAT_SQLITE_GZIP) {
    try {
      raw = zlib.gunzipSync(storedBytes);
    } catch {
      throw new SnapshotInvalidError("Snapshot gzip data is corrupt.");
    }
  } else {
    throw new SnapshotInvalidError(`Unsupported snapshot format: ${format || "unknown"}.`);
  }
  if (raw.length > MAX_SNAPSHOT_BYTES) {
    throw new SnapshotInvalidError("Snapshot is too large.");
  }
  if (sha256Hex(raw) !== sha256) {
    throw new SnapshotInvalidError("Snapshot checksum does not match.");
  }
  return {
    bytes: raw,
    meta: { id: rowId, format, sha256, size: storedBytes.length, updatedAt },
  };
}

export interface SaveSnapshotOptions {
  force?: boolean;
  fetchImpl?: DurableStateFetch;
}

export async function saveSnapshot(
  config: DurableStateConfig,
  rawBytes: Buffer,
  options: SaveSnapshotOptions = {}
): Promise<SaveSnapshotResult> {
  const fetchImpl = resolveFetch(options.fetchImpl);
  const table = durableStateTableName(config);
  const raw = Buffer.isBuffer(rawBytes) ? rawBytes : Buffer.from(rawBytes);
  await validateSnapshotSqlite(raw);

  const sha256 = sha256Hex(raw);
  const gzipped = zlib.gzipSync(raw, { level: 6 });
  const compressed = gzipped.length < raw.length;
  const stored = compressed ? gzipped : raw;
  const format = compressed ? SNAPSHOT_FORMAT_SQLITE_GZIP : SNAPSHOT_FORMAT_SQLITE;
  const updatedAt = new Date().toISOString();

  const metaResults = await hranaPipeline(
    config,
    [
      {
        type: "execute",
        stmt: { sql: createTableSql(table), want_rows: false },
      },
      {
        type: "execute",
        stmt: {
          sql: `SELECT id, format, sha256, size, updated_at FROM ${table} WHERE id = 'current'`,
          want_rows: true,
        },
      },
    ],
    fetchImpl
  );
  const currentRow = metaResults[1]?.response?.result?.rows?.[0];
  if (currentRow && !options.force) {
    const currentSha = decodeText(currentRow[2]);
    if (currentSha === sha256) {
      return {
        saved: false,
        skipped: true,
        compressed,
        meta: {
          id: "current",
          format: decodeText(currentRow[1]) || format,
          sha256,
          size: decodeInteger(currentRow[3]) ?? stored.length,
          updatedAt: decodeText(currentRow[4]) || updatedAt,
        },
      };
    }
  }

  await hranaPipeline(
    config,
    [
      {
        type: "execute",
        stmt: {
          sql: `INSERT OR REPLACE INTO ${table} (id, format, sha256, size, updated_at, bytes)
                SELECT 'previous', format, sha256, size, updated_at, bytes FROM ${table} WHERE id = 'current'`,
          want_rows: false,
        },
      },
      {
        type: "execute",
        stmt: {
          sql: `INSERT INTO ${table} (id, format, sha256, size, updated_at, bytes)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  format = excluded.format,
                  sha256 = excluded.sha256,
                  size = excluded.size,
                  updated_at = excluded.updated_at,
                  bytes = excluded.bytes`,
          args: [
            { type: "text", value: "current" },
            { type: "text", value: format },
            { type: "text", value: sha256 },
            { type: "integer", value: String(stored.length) },
            { type: "text", value: updatedAt },
            { type: "blob", base64: stored.toString("base64") },
          ],
          want_rows: false,
        },
      },
    ],
    fetchImpl
  );

  return {
    saved: true,
    compressed,
    meta: { id: "current", format, sha256, size: stored.length, updatedAt },
  };
}

function unlinkIfExists(filePath: string): void {
  try {
    fs.unlinkSync(filePath);
  } catch (error) {
    if ((error as NodeJS.ErrnoException | null)?.code !== "ENOENT") throw error;
  }
}

function writeRestoredSnapshot(sqliteFile: string, bytes: Buffer): void {
  fs.mkdirSync(path.dirname(sqliteFile), { recursive: true });
  const tempFile = `${sqliteFile}.restore-${process.pid}-${crypto.randomBytes(4).toString("hex")}.tmp`;
  const fd = fs.openSync(tempFile, "wx", 0o600);
  try {
    try {
      fs.writeFileSync(fd, bytes);
      fs.fsyncSync(fd);
    } finally {
      fs.closeSync(fd);
    }
    try {
      fs.chmodSync(tempFile, 0o600);
    } catch {
      // chmod is best effort on platforms without POSIX permissions.
    }
    // A stale WAL/SHM/journal beside a replaced database would be replayed
    // against the restored file, so remove the sidecars before the rename.
    unlinkIfExists(`${sqliteFile}-wal`);
    unlinkIfExists(`${sqliteFile}-shm`);
    unlinkIfExists(`${sqliteFile}-journal`);
    fs.renameSync(tempFile, sqliteFile);
  } catch (error) {
    try {
      unlinkIfExists(tempFile);
    } catch {
      // Keep the original error.
    }
    throw error;
  }
}

/**
 * Restore the newest valid durable snapshot when the local store has no
 * operator data. Runs before NexusRoute opens SQLite at boot.
 */
export async function hydrateAtBoot(options: HydrateOptions): Promise<HydrateResult> {
  const config = resolveDurableStateConfig(options.env);
  if (!config) return { restored: false, reason: "not-configured", syncAllowed: false };
  const logger = options.logger ?? defaultLogger;
  const inspection = await inspectLocalStore(options.sqliteFile);
  if (!inspection.empty) {
    return {
      restored: false,
      reason: "local-store-has-data",
      syncAllowed: true,
      detail: inspection.reason,
    };
  }

  let sawInvalid = false;
  for (const id of SNAPSHOT_IDS) {
    let snapshot: LoadedSnapshot | null;
    try {
      snapshot = await loadSnapshot(config, { id, fetchImpl: options.fetchImpl });
    } catch (error) {
      if (error instanceof SnapshotInvalidError) {
        sawInvalid = true;
        logger.warn(`[NEXUS-STATE] Durable snapshot '${id}' is invalid: ${errorMessage(error)}`);
        continue;
      }
      const message = errorMessage(error);
      logger.warn(`[NEXUS-STATE] Could not read the durable snapshot from Turso: ${message}`);
      return { restored: false, reason: "load-failed", syncAllowed: false, detail: message };
    }
    if (!snapshot) continue;
    try {
      await validateSnapshotSqlite(snapshot.bytes);
    } catch (error) {
      sawInvalid = true;
      logger.warn(
        `[NEXUS-STATE] Durable snapshot '${id}' failed SQLite validation: ${errorMessage(error)}`
      );
      continue;
    }
    writeRestoredSnapshot(options.sqliteFile, snapshot.bytes);
    return {
      restored: true,
      reason: "restored",
      syncAllowed: true,
      sourceId: snapshot.meta.id,
      sha256: snapshot.meta.sha256,
      rawBytes: snapshot.bytes.length,
      updatedAt: snapshot.meta.updatedAt,
    };
  }
  return {
    restored: false,
    reason: sawInvalid ? "invalid-snapshot" : "no-snapshot",
    syncAllowed: !sawInvalid,
  };
}

/**
 * Create a consistent SQLite snapshot through the live database's native
 * backup API. Works while the gateway is handling requests.
 */
export async function snapshotDatabase(adapter: SqliteSnapshotAdapter): Promise<Buffer> {
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), "omniroute-state-snapshot-"));
  const destination = path.join(tempDir, "snapshot.sqlite");
  try {
    await adapter.backup(destination);
    return fs.readFileSync(destination);
  } finally {
    fs.rmSync(tempDir, { recursive: true, force: true });
  }
}

let activeSyncHandle: DurableStateSyncHandle | null = null;

function statSignature(filePath: string): string {
  try {
    const stat = fs.statSync(filePath);
    return `${Math.round(stat.mtimeMs)}:${stat.size}`;
  } catch {
    return "0:0";
  }
}

function closeObserverSafely(observer: NodeSqliteDatabase | null): void {
  if (!observer) return;
  try {
    observer.close();
  } catch {
    // Closing a broken/closed observer is best effort.
  }
}

/**
 * Watch the local SQLite database for changes and push a compressed snapshot
 * to Turso after writes settle. Polling uses a separate read connection's
 * `PRAGMA data_version` plus file/WAL stat signatures, so it costs almost
 * nothing while the gateway is idle and does not add hooks to every route.
 */
export async function startDurableStateSync(
  options: StartSyncOptions
): Promise<DurableStateSyncHandle> {
  const config = resolveDurableStateConfig(options.env);
  if (!config) {
    return { enabled: false, stop() {}, async flushNow() { return null; } };
  }
  const logger = options.logger ?? defaultLogger;
  if (options.allowWrites === false) {
    logger.warn(
      `[NEXUS-STATE] Durable sync disabled at boot (${options.blockedReason || "restore not safe"}); the existing durable snapshot was left untouched.`
    );
    return { enabled: false, stop() {}, async flushNow() { return null; } };
  }
  const fetchImpl = resolveFetch(options.fetchImpl);
  const table = durableStateTableName(config);
  const env = options.env ?? process.env;
  const envNumber = (name: string): number | undefined => {
    const raw = env[name];
    if (raw === undefined || raw.trim() === "") return undefined;
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : undefined;
  };
  const pollMs = positiveInteger(
    options.pollMs ?? envNumber("OMNIROUTE_STATE_POLL_MS"),
    DEFAULT_POLL_MS
  );
  const quietMs = nonNegativeInteger(
    options.quietMs ?? envNumber("OMNIROUTE_STATE_QUIET_MS"),
    DEFAULT_QUIET_MS
  );
  const minSnapshotMs = nonNegativeInteger(
    options.minSnapshotMs ?? envNumber("OMNIROUTE_STATE_MIN_SNAPSHOT_MS"),
    DEFAULT_MIN_SNAPSHOT_MS
  );
  const maxDelayMs = nonNegativeInteger(
    options.maxDelayMs ?? envNumber("OMNIROUTE_STATE_MAX_DELAY_MS"),
    DEFAULT_MAX_DELAY_MS
  );

  activeSyncHandle?.stop();

  let stopped = false;
  let timer: ReturnType<typeof setInterval> | null = null;
  let observer: NodeSqliteDatabase | null = null;
  let busy = false;
  let dirty = true;
  let dirtySince = Date.now();
  let lastChangeAt = 0;
  let lastObserved = "";
  let lastSaved = "";
  let lastAttemptAt = 0;
  let failureLoggedAt = 0;

  const ensureObserver = async (): Promise<void> => {
    if (observer) return;
    try {
      observer = await openSqlite(options.sqliteFile);
    } catch {
      observer = null;
    }
  };

  const readSignature = async (): Promise<string> => {
    await ensureObserver();
    let dataVersion = "0";
    if (observer) {
      try {
        const row = observer.prepare("PRAGMA data_version").get() as
          | Record<string, unknown>
          | undefined;
        dataVersion = String(row ? Object.values(row)[0] : 0);
      } catch {
        closeObserverSafely(observer);
        observer = null;
      }
    }
    return [
      dataVersion,
      statSignature(options.sqliteFile),
      statSignature(`${options.sqliteFile}-wal`),
    ].join("|");
  };

  const attempt = async (force = false): Promise<SaveSnapshotResult | null> => {
    if (stopped || busy) return null;
    busy = true;
    try {
      const signatureAtStart = await readSignature();
      lastAttemptAt = Date.now();
      const bytes = await options.captureSnapshot();
      const result = await saveSnapshot(config, bytes, { force, fetchImpl });
      lastSaved = signatureAtStart;
      const current = await readSignature();
      if (current !== lastObserved) {
        lastObserved = current;
        lastChangeAt = Date.now();
        dirty = true;
        dirtySince = Date.now();
      } else if (lastObserved === signatureAtStart) {
        dirty = false;
        dirtySince = 0;
      }
      if (result.saved) {
        logger.info(
          `[NEXUS-STATE] Saved NexusRoute state snapshot (${result.meta.size} bytes, ${result.meta.format}).`
        );
      }
      return result;
    } catch (error) {
      const now = Date.now();
      if (now - failureLoggedAt >= 60_000) {
        failureLoggedAt = now;
        logger.warn(`[NEXUS-STATE] Snapshot sync failed (will retry): ${errorMessage(error)}`);
      }
      return null;
    } finally {
      busy = false;
    }
  };

  const tick = async (initial: boolean): Promise<void> => {
    if (stopped) return;
    const signature = await readSignature();
    const now = Date.now();
    if (signature !== lastObserved) {
      const hadObservation = lastObserved !== "";
      lastObserved = signature;
      lastChangeAt = now;
      if (hadObservation && !dirty) {
        dirty = true;
        dirtySince = now;
      }
    }
    if (!dirty) {
      if (lastObserved !== lastSaved) {
        dirty = true;
        dirtySince = now;
      } else {
        return;
      }
    }
    if (busy) return;
    const quietOk = now - lastChangeAt >= quietMs;
    const maxDelayOk = dirtySince > 0 && now - dirtySince >= maxDelayMs;
    const minOk = lastAttemptAt === 0 || now - lastAttemptAt >= minSnapshotMs;
    if (!initial && !((quietOk || maxDelayOk) && minOk)) return;
    await attempt(false);
  };

  await ensureObserver();
  lastObserved = await readSignature();
  lastChangeAt = 0;
  dirty = true;
  dirtySince = Date.now();

  const handle: DurableStateSyncHandle = {
    enabled: true,
    stop() {
      stopped = true;
      if (timer) {
        clearInterval(timer);
        timer = null;
      }
      closeObserverSafely(observer);
      observer = null;
      if (activeSyncHandle === handle) activeSyncHandle = null;
    },
    async flushNow() {
      if (stopped) return null;
      // Let an in-flight snapshot finish first, then push the latest state.
      const deadline = Date.now() + REQUEST_TIMEOUT_MS;
      while (busy && Date.now() < deadline) {
        await new Promise((resolve) => setTimeout(resolve, 100));
      }
      if (stopped || busy) return null;
      return attempt(false);
    },
  };
  activeSyncHandle = handle;

  logger.info(
    `[NEXUS-STATE] Durable sync enabled (table ${table}, snapshot changes within ${Math.round(
      pollMs / 1000
    )}s polls).`
  );

  // Snapshot immediately once at startup (skipped automatically when the
  // durable copy already matches), then watch for changes.
  void tick(true).catch((error) => {
    logger.warn(`[NEXUS-STATE] Initial durable snapshot failed: ${errorMessage(error)}`);
  });
  timer = setInterval(() => {
    void tick(false).catch((error) => {
      logger.warn(`[NEXUS-STATE] Durable snapshot tick failed: ${errorMessage(error)}`);
    });
  }, pollMs);
  (timer as unknown as { unref?: () => void }).unref?.();

  return handle;
}

/**
 * Push a final snapshot during graceful shutdown, before cleanup closes the
 * live SQLite connection. No-op when durable sync is not running.
 */
export async function flushDurableStateNow(): Promise<SaveSnapshotResult | null> {
  return activeSyncHandle ? activeSyncHandle.flushNow() : null;
}
