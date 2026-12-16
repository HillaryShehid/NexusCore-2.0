import test from "node:test";
import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import {
  DURABLE_STATE_TABLE,
  hydrateAtBoot,
  loadSnapshot,
  saveSnapshot,
  snapshotDatabase,
  startDurableStateSync,
} from "../../src/server/nexus/durableState.ts";

type Row = Record<string, unknown>;

interface StatementLike {
  get(...params: unknown[]): unknown;
  all(...params: unknown[]): unknown[];
  run(...params: unknown[]): unknown;
}

interface DatabaseLike {
  prepare(sql: string): StatementLike;
  exec(sql: string): void;
  close(): void;
}

const require = createRequire(import.meta.url);
const sqlite = require("node:sqlite") as {
  DatabaseSync: new (path: string, options?: { readOnly?: boolean }) => DatabaseLike;
  backup: (source: DatabaseLike, destination: string) => Promise<void>;
};

const TEST_GATEWAY_KEY = "sk-testonly0001-gateway0-testcrc0";
const TEST_GATEWAY_KEY_HASH = crypto
  .createHash("sha256")
  .update(TEST_GATEWAY_KEY)
  .digest("hex");

function sha256(bytes: Buffer): string {
  return crypto.createHash("sha256").update(bytes).digest("hex");
}

function encodeCell(value: unknown): Row {
  if (value === null || value === undefined) return { type: "null" };
  if (typeof value === "bigint") return { type: "integer", value: value.toString() };
  if (typeof value === "number") {
    return Number.isInteger(value)
      ? { type: "integer", value: String(value) }
      : { type: "float", value };
  }
  if (typeof value === "string") return { type: "text", value };
  if (value instanceof Uint8Array) {
    return { type: "blob", base64: Buffer.from(value).toString("base64") };
  }
  return { type: "text", value: String(value) };
}

function decodeArg(arg: Row): unknown {
  if (arg.type === "text") return arg.value;
  if (arg.type === "integer") return Number(arg.value);
  if (arg.type === "null") return null;
  if (arg.type === "blob") return Buffer.from(String(arg.base64 || ""), "base64");
  throw new Error(`Unsupported fake Turso argument: ${String(arg.type)}`);
}

/** A tiny in-memory Hrana (/v2/pipeline) server backed by node:sqlite. */
async function startFakeTurso() {
  const store = new sqlite.DatabaseSync(":memory:");
  const stats = { requests: 0, writes: 0 };
  let failReads = false;
  const server = http.createServer((req, res) => {
    if (req.method !== "POST" || !req.url?.endsWith("/v2/pipeline")) {
      res.statusCode = 404;
      res.end("not found");
      return;
    }
    if (req.headers.authorization !== "Bearer test-token") {
      res.statusCode = 401;
      res.end(JSON.stringify({ error: "unauthorized" }));
      return;
    }
    let body = "";
    req.on("data", (chunk) => {
      body += chunk;
    });
    req.on("end", () => {
      stats.requests += 1;
      let payload: { requests?: Row[] };
      try {
        payload = JSON.parse(body) as { requests?: Row[] };
      } catch {
        res.statusCode = 400;
        res.end(JSON.stringify({ error: "invalid json" }));
        return;
      }
      const results: Row[] = [];
      for (const request of payload.requests || []) {
        if (request.type === "close") {
          results.push({ type: "ok", response: { type: "close" } });
          continue;
        }
        if (request.type !== "execute") {
          results.push({ type: "error", error: { message: "unsupported request" } });
          continue;
        }
        const stmt = (request.stmt || {}) as {
          sql?: string;
          args?: Row[];
          want_rows?: boolean;
        };
        try {
          if (failReads && /^\s*SELECT/i.test(String(stmt.sql || ""))) {
            results.push({
              type: "error",
              error: { message: "simulated Turso outage", code: "SQLITE_ERROR" },
            });
            continue;
          }
          const args = (stmt.args || []).map(decodeArg);
          const prepared = store.prepare(String(stmt.sql || ""));
          if (stmt.want_rows) {
            const rows = (prepared.all(...args) as Row[]).map((row) =>
              Object.values(row).map(encodeCell)
            );
            results.push({
              type: "ok",
              response: { type: "execute", result: { cols: [], rows } },
            });
          } else {
            prepared.run(...args);
            stats.writes += 1;
            results.push({
              type: "ok",
              response: { type: "execute", result: { cols: [], rows: [], affected_row_count: 1 } },
            });
          }
        } catch (error) {
          results.push({
            type: "error",
            error: {
              message: error instanceof Error ? error.message : String(error),
              code: "SQLITE_ERROR",
            },
          });
        }
      }
      res.setHeader("content-type", "application/json");
      res.end(JSON.stringify({ results }));
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("fake Turso did not bind");
  const url = `http://127.0.0.1:${address.port}`;
  return {
    url,
    token: "test-token",
    store,
    stats,
    setFailReads(value: boolean) {
      failReads = value;
    },
    async close() {
      await new Promise<void>((resolve) => server.close(() => resolve()));
      store.close();
    },
  };
}

function createSchema(db: DatabaseLike): void {
  db.exec(`
    CREATE TABLE IF NOT EXISTS provider_connections (
      id TEXT PRIMARY KEY,
      provider TEXT NOT NULL,
      name TEXT,
      api_key TEXT,
      is_active INTEGER DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS provider_nodes (
      id TEXT PRIMARY KEY,
      name TEXT,
      prefix TEXT,
      base_url TEXT
    );
    CREATE TABLE IF NOT EXISTS combos (
      id TEXT PRIMARY KEY,
      name TEXT,
      data TEXT
    );
    CREATE TABLE IF NOT EXISTS api_keys (
      id TEXT PRIMARY KEY,
      name TEXT,
      key TEXT,
      key_hash TEXT,
      key_prefix TEXT
    );
    CREATE TABLE IF NOT EXISTS key_value (
      namespace TEXT NOT NULL,
      key TEXT NOT NULL,
      value TEXT,
      PRIMARY KEY (namespace, key)
    );
  `);
}

function seedOmniData(db: DatabaseLike): void {
  createSchema(db);
  db.prepare(
    "INSERT INTO provider_connections (id, provider, name, api_key, is_active) VALUES (?, ?, ?, ?, ?)"
  ).run("conn-openrouter", "openrouter", "OpenRouter free", "enc:v1:test-openrouter", 1);
  db.prepare(
    "INSERT INTO provider_connections (id, provider, name, api_key, is_active) VALUES (?, ?, ?, ?, ?)"
  ).run("conn-gemini", "gemini", "Google Gemini key", "enc:v1:test-gemini", 1);
  db.prepare(
    "INSERT INTO provider_nodes (id, name, prefix, base_url) VALUES (?, ?, ?, ?)"
  ).run(
    "openai-compatible-chat-pollinations",
    "Pollinations keyless",
    "pollinations-keyless",
    "https://text.pollinations.ai/openai"
  );
  const combo = {
    name: "my combo hila",
    strategy: "priority",
    models: [
      { model: "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free", providerId: "openrouter" },
      { model: "openrouter/nvidia/nemotron-3.5-super-vl:free", providerId: "openrouter" },
      { model: "pollinations-keyless/openai", providerId: "pollinations-keyless" },
    ],
  };
  db.prepare("INSERT INTO combos (id, name, data) VALUES (?, ?, ?)").run(
    "combo-my-combo-hila",
    combo.name,
    JSON.stringify(combo)
  );
  db.prepare(
    "INSERT INTO api_keys (id, name, key, key_hash, key_prefix) VALUES (?, ?, ?, ?, ?)"
  ).run(
    "b69b3d10-c073-4363-9d14-7999c059f131",
    "Hilal gateway key",
    "enc:v1:test-gateway-secret",
    TEST_GATEWAY_KEY_HASH,
    TEST_GATEWAY_KEY.slice(0, 12)
  );
  db.prepare("INSERT INTO key_value (namespace, key, value) VALUES (?, ?, ?)").run(
    "settings",
    "setupComplete",
    "true"
  );
}

function makeTempDir(prefix: string): string {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

async function createSnapshotFile(seed: (db: DatabaseLike) => void): Promise<{
  dir: string;
  file: string;
  bytes: Buffer;
}> {
  const dir = makeTempDir("omniroute-durable-source-");
  const file = path.join(dir, "storage.sqlite");
  const db = new sqlite.DatabaseSync(file);
  try {
    seed(db);
  } finally {
    db.close();
  }
  return { dir, file, bytes: fs.readFileSync(file) };
}

async function waitFor(
  predicate: () => boolean | Promise<boolean>,
  timeoutMs = 8000
): Promise<void> {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    if (await predicate()) return;
    await new Promise((resolve) => setTimeout(resolve, 25));
  }
  throw new Error("Timed out waiting for condition");
}

test("saveSnapshot compresses, skips duplicates, and rotates previous", async (t) => {
  const turso = await startFakeTurso();
  t.after(() => turso.close());
  const config = { url: turso.url, token: turso.token };

  const v1 = await createSnapshotFile(seedOmniData);
  t.after(() => fs.rmSync(v1.dir, { recursive: true, force: true }));
  const first = await saveSnapshot(config, v1.bytes);
  assert.equal(first.saved, true);
  assert.equal(first.meta.format, "sqlite+gzip");
  assert.equal(first.meta.sha256, sha256(v1.bytes));
  assert.ok(first.meta.size < v1.bytes.length, "snapshot should be stored compressed");

  const loaded = await loadSnapshot(config);
  assert.ok(loaded);
  assert.deepEqual(loaded.bytes, v1.bytes);
  assert.equal(loaded.meta.id, "current");
  assert.equal(loaded.meta.sha256, first.meta.sha256);

  const duplicate = await saveSnapshot(config, v1.bytes);
  assert.equal(duplicate.saved, false);
  assert.equal(duplicate.skipped, true);

  const v2 = await createSnapshotFile((db) => {
    seedOmniData(db);
    db.prepare("INSERT INTO key_value (namespace, key, value) VALUES (?, ?, ?)").run(
      "settings",
      "newSetting",
      "1"
    );
  });
  t.after(() => fs.rmSync(v2.dir, { recursive: true, force: true }));
  const second = await saveSnapshot(config, v2.bytes);
  assert.equal(second.saved, true);

  const current = await loadSnapshot(config, { id: "current" });
  const previous = await loadSnapshot(config, { id: "previous" });
  assert.deepEqual(current?.bytes, v2.bytes);
  assert.deepEqual(previous?.bytes, v1.bytes);
});

test("hydrateAtBoot restores an empty boot directory with providers, combo, gateway key hash, and settings", async (t) => {
  const turso = await startFakeTurso();
  t.after(() => turso.close());
  const config = { url: turso.url, token: turso.token };
  const source = await createSnapshotFile(seedOmniData);
  t.after(() => fs.rmSync(source.dir, { recursive: true, force: true }));
  await saveSnapshot(config, source.bytes);

  const bootDir = makeTempDir("omniroute-durable-boot-");
  t.after(() => fs.rmSync(bootDir, { recursive: true, force: true }));
  const sqliteFile = path.join(bootDir, "storage.sqlite");
  fs.writeFileSync(`${sqliteFile}-wal`, "stale wal from an older local database");
  const logs: string[] = [];
  const result = await hydrateAtBoot({
    sqliteFile,
    env: { TURSO_DATABASE_URL: turso.url, TURSO_AUTH_TOKEN: turso.token },
    logger: { info: (message) => logs.push(message), warn: (message) => logs.push(message) },
  });
  assert.equal(result.restored, true);
  assert.equal(result.reason, "restored");
  assert.equal(result.syncAllowed, true);
  assert.equal(result.sourceId, "current");
  assert.equal(result.rawBytes, source.bytes.length);
  assert.equal(fs.existsSync(`${sqliteFile}-wal`), false);

  const db = new sqlite.DatabaseSync(sqliteFile);
  try {
    const providers = db
      .prepare("SELECT provider, name FROM provider_connections ORDER BY provider")
      .all() as Row[];
    assert.deepEqual(
      providers.map((row) => row.provider),
      ["gemini", "openrouter"]
    );
    assert.equal(
      (db.prepare("SELECT COUNT(*) AS n FROM provider_nodes WHERE prefix = ?").get(
        "pollinations-keyless"
      ) as Row).n,
      1
    );
    const comboRow = db.prepare("SELECT name, data FROM combos WHERE name = ?").get(
      "my combo hila"
    ) as Row;
    assert.ok(comboRow);
    const combo = JSON.parse(String(comboRow.data)) as { strategy: string; models: unknown[] };
    assert.equal(combo.strategy, "priority");
    assert.equal(combo.models.length, 3);

    const keyRow = db
      .prepare("SELECT id, name, key_hash, key_prefix FROM api_keys WHERE name = ?")
      .get("Hilal gateway key") as Row;
    assert.ok(keyRow);
    assert.equal(keyRow.id, "b69b3d10-c073-4363-9d14-7999c059f131");
    assert.equal(
      keyRow.key_hash,
      crypto.createHash("sha256").update(TEST_GATEWAY_KEY).digest("hex")
    );
    assert.equal(keyRow.key_prefix, TEST_GATEWAY_KEY.slice(0, 12));

    const setting = db
      .prepare("SELECT value FROM key_value WHERE namespace = 'settings' AND key = 'setupComplete'")
      .get() as Row;
    assert.equal(setting.value, "true");
    const integrity = db.prepare("PRAGMA integrity_check").all() as Row[];
    assert.equal(Object.values(integrity[0])[0], "ok");
  } finally {
    db.close();
  }
});

test("hydrateAtBoot treats a schema-only local database as an empty boot", async (t) => {
  const turso = await startFakeTurso();
  t.after(() => turso.close());
  const config = { url: turso.url, token: turso.token };
  const source = await createSnapshotFile(seedOmniData);
  t.after(() => fs.rmSync(source.dir, { recursive: true, force: true }));
  await saveSnapshot(config, source.bytes);

  const bootDir = makeTempDir("omniroute-durable-schemaonly-");
  t.after(() => fs.rmSync(bootDir, { recursive: true, force: true }));
  const sqliteFile = path.join(bootDir, "storage.sqlite");
  const emptyDb = new sqlite.DatabaseSync(sqliteFile);
  try {
    createSchema(emptyDb);
    emptyDb
      .prepare("INSERT INTO key_value (namespace, key, value) VALUES (?, ?, ?)")
      .run("settings", "_settingsRevision", "1");
  } finally {
    emptyDb.close();
  }

  const result = await hydrateAtBoot({
    sqliteFile,
    env: { TURSO_DATABASE_URL: turso.url, TURSO_AUTH_TOKEN: turso.token },
    logger: { info() {}, warn() {} },
  });
  assert.equal(result.restored, true);
  const db = new sqlite.DatabaseSync(sqliteFile);
  try {
    assert.equal(
      (db.prepare("SELECT COUNT(*) AS n FROM combos WHERE name = ?").get("my combo hila") as Row).n,
      1
    );
  } finally {
    db.close();
  }
});

test("hydrateAtBoot leaves a non-empty local store untouched", async (t) => {
  const turso = await startFakeTurso();
  t.after(() => turso.close());
  const config = { url: turso.url, token: turso.token };
  const source = await createSnapshotFile(seedOmniData);
  t.after(() => fs.rmSync(source.dir, { recursive: true, force: true }));
  await saveSnapshot(config, source.bytes);

  const local = await createSnapshotFile((db) => {
    createSchema(db);
    db.prepare(
      "INSERT INTO provider_connections (id, provider, name, api_key, is_active) VALUES (?, ?, ?, ?, ?)"
    ).run("local-only", "openrouter", "Local only", "enc:v1:local", 1);
  });
  t.after(() => fs.rmSync(local.dir, { recursive: true, force: true }));

  const result = await hydrateAtBoot({
    sqliteFile: local.file,
    env: { TURSO_DATABASE_URL: turso.url, TURSO_AUTH_TOKEN: turso.token },
    logger: { info() {}, warn() {} },
  });
  assert.equal(result.restored, false);
  assert.equal(result.reason, "local-store-has-data");
  assert.equal(result.syncAllowed, true);
  assert.deepEqual(fs.readFileSync(local.file), local.bytes);
});

test("hydrateAtBoot rejects corrupted snapshots and falls back to the previous snapshot", async (t) => {
  const turso = await startFakeTurso();
  t.after(() => turso.close());
  const config = { url: turso.url, token: turso.token };
  const v1 = await createSnapshotFile(seedOmniData);
  const v2 = await createSnapshotFile((db) => {
    seedOmniData(db);
    db.prepare("INSERT INTO key_value (namespace, key, value) VALUES (?, ?, ?)").run(
      "settings",
      "updated",
      "yes"
    );
  });
  t.after(() => fs.rmSync(v1.dir, { recursive: true, force: true }));
  t.after(() => fs.rmSync(v2.dir, { recursive: true, force: true }));
  await saveSnapshot(config, v1.bytes);
  await saveSnapshot(config, v2.bytes);

  // Corrupt the newest snapshot (bytes no longer match the recorded size/hash).
  turso.store
    .prepare(`UPDATE ${DURABLE_STATE_TABLE} SET bytes = ? WHERE id = 'current'`)
    .run(Buffer.from("not a sqlite snapshot"));

  const bootDir = makeTempDir("omniroute-durable-corrupt-");
  t.after(() => fs.rmSync(bootDir, { recursive: true, force: true }));
  const sqliteFile = path.join(bootDir, "storage.sqlite");
  const warnings: string[] = [];
  const fallback = await hydrateAtBoot({
    sqliteFile,
    env: { TURSO_DATABASE_URL: turso.url, TURSO_AUTH_TOKEN: turso.token },
    logger: { info() {}, warn: (message) => warnings.push(message) },
  });
  assert.equal(fallback.restored, true);
  assert.equal(fallback.sourceId, "previous");
  assert.ok(warnings.some((message) => message.includes("'current' is invalid")));
  const restored = new sqlite.DatabaseSync(sqliteFile);
  try {
    const row = restored
      .prepare("SELECT value FROM key_value WHERE namespace = 'settings' AND key = 'updated'")
      .get() as Row | undefined;
    assert.equal(row, undefined);
  } finally {
    restored.close();
  }

  // With both rows corrupted, hydration must fail safely and leave no file.
  turso.store
    .prepare(`UPDATE ${DURABLE_STATE_TABLE} SET bytes = ? WHERE id = 'previous'`)
    .run(Buffer.from("also corrupt"));
  const secondDir = makeTempDir("omniroute-durable-corrupt2-");
  t.after(() => fs.rmSync(secondDir, { recursive: true, force: true }));
  const secondFile = path.join(secondDir, "storage.sqlite");
  const failed = await hydrateAtBoot({
    sqliteFile: secondFile,
    env: { TURSO_DATABASE_URL: turso.url, TURSO_AUTH_TOKEN: turso.token },
    logger: { info() {}, warn() {} },
  });
  assert.equal(failed.restored, false);
  assert.equal(failed.reason, "invalid-snapshot");
  assert.equal(failed.syncAllowed, false);
  assert.equal(fs.existsSync(secondFile), false);
});

test("hydrateAtBoot is a no-op when Turso variables are absent", async (t) => {
  const dir = makeTempDir("omniroute-durable-off-");
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const sqliteFile = path.join(dir, "storage.sqlite");
  const result = await hydrateAtBoot({
    sqliteFile,
    env: {},
    logger: { info() {}, warn() {} },
  });
  assert.equal(result.restored, false);
  assert.equal(result.reason, "not-configured");
  assert.equal(result.syncAllowed, false);
  assert.equal(fs.existsSync(sqliteFile), false);
});

test("hydrateAtBoot load failure keeps durable rows intact and blocks sync writes", async (t) => {
  const turso = await startFakeTurso();
  t.after(() => turso.close());
  const config = { url: turso.url, token: turso.token };
  const source = await createSnapshotFile(seedOmniData);
  t.after(() => fs.rmSync(source.dir, { recursive: true, force: true }));
  await saveSnapshot(config, source.bytes);
  const beforeRows = turso.store
    .prepare(`SELECT id, sha256, size, updated_at FROM ${DURABLE_STATE_TABLE} ORDER BY id`)
    .all();

  // Simulate a transient Turso outage during boot hydration.
  turso.setFailReads(true);
  const bootDir = makeTempDir("omniroute-durable-loadfail-");
  t.after(() => fs.rmSync(bootDir, { recursive: true, force: true }));
  const sqliteFile = path.join(bootDir, "storage.sqlite");
  const logs: string[] = [];
  const logger = { info: (message: string) => logs.push(message), warn: (message: string) => logs.push(message) };
  const result = await hydrateAtBoot({
    sqliteFile,
    env: { TURSO_DATABASE_URL: turso.url, TURSO_AUTH_TOKEN: turso.token },
    logger,
  });
  assert.equal(result.restored, false);
  assert.equal(result.reason, "load-failed");
  assert.equal(result.syncAllowed, false);
  assert.equal(fs.existsSync(sqliteFile), false);

  const requestsBefore = turso.stats.requests;
  const handle = await startDurableStateSync({
    sqliteFile,
    captureSnapshot: async () => source.bytes,
    env: { TURSO_DATABASE_URL: turso.url, TURSO_AUTH_TOKEN: turso.token },
    logger,
    allowWrites: result.syncAllowed,
    blockedReason: result.reason,
    pollMs: 25,
    quietMs: 0,
    minSnapshotMs: 0,
    maxDelayMs: 0,
  });
  t.after(() => handle.stop());
  assert.equal(handle.enabled, false);
  await new Promise((resolve) => setTimeout(resolve, 120));
  assert.equal(turso.stats.requests, requestsBefore, "blocked sync must not contact Turso");
  assert.equal(await handle.flushNow(), null);
  const afterRows = turso.store
    .prepare(`SELECT id, sha256, size, updated_at FROM ${DURABLE_STATE_TABLE} ORDER BY id`)
    .all();
  assert.deepEqual(afterRows, beforeRows);
  assert.ok(logs.some((line) => line.includes("Could not read the durable snapshot from Turso")));
  assert.ok(logs.some((line) => line.includes("Durable sync disabled at boot")));
});

test("flushNow pushes pending changes immediately for graceful shutdown", async (t) => {
  const turso = await startFakeTurso();
  t.after(() => turso.close());
  const config = { url: turso.url, token: turso.token };
  const workDir = makeTempDir("omniroute-durable-flush-");
  t.after(() => fs.rmSync(workDir, { recursive: true, force: true }));
  const sqliteFile = path.join(workDir, "storage.sqlite");
  const db = new sqlite.DatabaseSync(sqliteFile);
  t.after(() => {
    try {
      db.close();
    } catch {
      // Already closed on some paths.
    }
  });
  db.exec("PRAGMA journal_mode=WAL");
  seedOmniData(db);

  const handle = await startDurableStateSync({
    sqliteFile,
    captureSnapshot: () =>
      snapshotDatabase({
        async backup(destination: string) {
          await sqlite.backup(db, destination);
        },
      }),
    env: { TURSO_DATABASE_URL: turso.url, TURSO_AUTH_TOKEN: turso.token },
    logger: { info() {}, warn() {} },
    pollMs: 10_000,
    quietMs: 60_000,
    minSnapshotMs: 60_000,
    maxDelayMs: 600_000,
  });
  t.after(() => handle.stop());
  assert.equal(handle.enabled, true);

  await waitFor(() => {
    try {
      const row = turso.store
        .prepare(`SELECT COUNT(*) AS n FROM ${DURABLE_STATE_TABLE} WHERE id = 'current'`)
        .get() as Row;
      return Number(row.n) === 1;
    } catch {
      return false;
    }
  });

  db.prepare("INSERT INTO key_value (namespace, key, value) VALUES (?, ?, ?)").run(
    "settings",
    "shutdownFlush",
    "1"
  );
  const flushed = await handle.flushNow();
  assert.equal(flushed?.saved, true);
  const snapshot = await loadSnapshot(config);
  assert.ok(snapshot);
  const dir = makeTempDir("omniroute-durable-flush-read-");
  try {
    const file = path.join(dir, "check.sqlite");
    fs.writeFileSync(file, snapshot.bytes);
    const check = new sqlite.DatabaseSync(file);
    try {
      const row = check
        .prepare("SELECT value FROM key_value WHERE namespace = 'settings' AND key = 'shutdownFlush'")
        .get() as Row | undefined;
      assert.equal(row?.value, "1");
    } finally {
      check.close();
    }
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("startDurableStateSync snapshots writes after they settle and stays quiet while idle", async (t) => {
  const turso = await startFakeTurso();
  t.after(() => turso.close());
  const config = { url: turso.url, token: turso.token };
  const workDir = makeTempDir("omniroute-durable-sync-");
  t.after(() => fs.rmSync(workDir, { recursive: true, force: true }));
  const sqliteFile = path.join(workDir, "storage.sqlite");
  const db = new sqlite.DatabaseSync(sqliteFile);
  t.after(() => {
    try {
      db.close();
    } catch {
      // Already closed by the test body on some paths.
    }
  });
  db.exec("PRAGMA journal_mode=WAL");
  seedOmniData(db);

  const logs: string[] = [];
  const handle = await startDurableStateSync({
    sqliteFile,
    captureSnapshot: () =>
      snapshotDatabase({
        async backup(destination: string) {
          await sqlite.backup(db, destination);
        },
      }),
    env: { TURSO_DATABASE_URL: turso.url, TURSO_AUTH_TOKEN: turso.token },
    logger: { info: (message) => logs.push(message), warn: (message) => logs.push(message) },
    pollMs: 25,
    quietMs: 50,
    minSnapshotMs: 25,
    maxDelayMs: 300,
  });
  t.after(() => handle.stop());
  assert.equal(handle.enabled, true);

  await waitFor(() => {
    try {
      const row = turso.store
        .prepare(`SELECT COUNT(*) AS n FROM ${DURABLE_STATE_TABLE} WHERE id = 'current'`)
        .get() as Row;
      return Number(row.n) === 1;
    } catch {
      return false;
    }
  });
  assert.ok(logs.some((line) => line.includes("Saved OmniRoute state snapshot")));

  db.prepare("INSERT INTO key_value (namespace, key, value) VALUES (?, ?, ?)").run(
    "settings",
    "afterWrite",
    "1"
  );
  await waitFor(async () => {
    const snapshot = await loadSnapshot(config);
    if (!snapshot) return false;
    const dir = makeTempDir("omniroute-durable-read-");
    try {
      const file = path.join(dir, "check.sqlite");
      fs.writeFileSync(file, snapshot.bytes);
      const check = new sqlite.DatabaseSync(file);
      try {
        const row = check
          .prepare("SELECT value FROM key_value WHERE namespace = 'settings' AND key = 'afterWrite'")
          .get() as Row | undefined;
        return row?.value === "1";
      } finally {
        check.close();
      }
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  });

  const writesAfterChange = turso.stats.writes;
  await new Promise((resolve) => setTimeout(resolve, 300));
  assert.equal(turso.stats.writes, writesAfterChange, "idle gateway must not re-upload snapshots");

  db.prepare("INSERT INTO combos (id, name, data) VALUES (?, ?, ?)").run(
    "combo-second",
    "second combo",
    JSON.stringify({ name: "second combo", strategy: "priority", models: [] })
  );
  await waitFor(() => turso.stats.writes > writesAfterChange);
});
