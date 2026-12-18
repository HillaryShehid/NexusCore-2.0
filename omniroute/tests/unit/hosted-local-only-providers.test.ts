/**
 * Hosted NexusRoute: the five local CLI no-auth providers must stay disabled,
 * out of the catalog, out of batch tests, and out of health/error summaries.
 * Local installs keep existing behavior.
 */
import test from "node:test";
import assert from "node:assert/strict";

import { NOAUTH_PROVIDERS } from "../../src/shared/constants/providers/noauth.ts";
import {
  LOCAL_ONLY_NOAUTH_PROVIDERS,
  getHostedLocalOnlyBlockedKeys,
  getHostedRuntimeInfo,
  getLocalOnlyNoAuthProviderKeys,
  hostedLocalOnlyMessage,
  isHostedRuntime,
  isLocalOnlyDisabledOnHosted,
  isLocalOnlyNoAuthProviderKey,
} from "../../open-sse/config/localOnlyNoAuthProviders.ts";
import {
  isNoAuthProviderBlocked,
  isProviderBlockedByIdOrAlias,
  withLocalOnlyBlockedProviders,
} from "../../src/shared/utils/noAuthProviders.ts";
import { lowMemoryChromiumArgs } from "../../open-sse/utils/playwrightChromium.ts";
import { isNoAuthProviderReadyForAutoRouting } from "../../open-sse/services/autoCombo/noAuthReadiness.ts";

const EXPECTED = [
  "auggie",
  "devin-cli-agentic",
  "zcode",
  "minimax-code",
  "codex-app-server",
];

test("all five local CLI providers carry localOnly metadata", () => {
  for (const id of EXPECTED) {
    const entry = (NOAUTH_PROVIDERS as Record<string, { id?: string; localOnly?: boolean }>)[id];
    assert.ok(entry, `missing NOAUTH entry ${id}`);
    assert.equal(entry.localOnly, true, `${id} must declare localOnly: true`);
  }
  assert.deepEqual(
    LOCAL_ONLY_NOAUTH_PROVIDERS.map((p) => p.id).sort(),
    [...EXPECTED].sort()
  );
});

test("isHostedRuntime honors explicit flag and Render fallback", () => {
  assert.equal(isHostedRuntime({}), false);
  assert.equal(isHostedRuntime({ RENDER: "true" }), true);
  assert.equal(isHostedRuntime({ RENDER: "true", OMNIROUTE_HOSTED: "false" }), false);
  assert.equal(isHostedRuntime({ OMNIROUTE_HOSTED: "1" }), true);
});

test("hosted mode forces all five local-only providers off by id and alias", () => {
  const hostedEnv = { OMNIROUTE_HOSTED: "true" };
  for (const key of getLocalOnlyNoAuthProviderKeys()) {
    assert.equal(isLocalOnlyNoAuthProviderKey(key), true);
    assert.equal(isLocalOnlyDisabledOnHosted(key, hostedEnv), true);
    assert.equal(isLocalOnlyDisabledOnHosted(key, {}), false);
  }

  // Save/restore the real env used by the helpers that read it directly.
  process.env.OMNIROUTE_HOSTED = "true";
  try {
    assert.deepEqual(
      withLocalOnlyBlockedProviders([], true).sort(),
      [...getLocalOnlyNoAuthProviderKeys()].sort()
    );
    assert.deepEqual(
      getHostedLocalOnlyBlockedKeys().sort(),
      [...getLocalOnlyNoAuthProviderKeys()].sort()
    );
    assert.equal(getHostedRuntimeInfo().hosted, true);
    for (const key of getLocalOnlyNoAuthProviderKeys()) {
      assert.equal(isNoAuthProviderBlocked([], key), true, `hosted ${key} must be blocked`);
      assert.equal(isProviderBlockedByIdOrAlias(key, []), true, `hosted ${key} alias must be blocked`);
      assert.equal(isNoAuthProviderReadyForAutoRouting(key), false);
      assert.match(hostedLocalOnlyMessage(key), /local-only/i);
      assert.match(hostedLocalOnlyMessage(key), /hosted NexusRoute/i);
    }
  } finally {
    delete process.env.OMNIROUTE_HOSTED;
  }
  assert.deepEqual(withLocalOnlyBlockedProviders(["openai"], false), ["openai"]);
});

test("hosted mode defaults the browser pool off unless explicitly enabled", async () => {
  const { getBrowserPoolStatus } = await import("../../open-sse/services/browserPool.ts");
  const prevHosted = process.env.OMNIROUTE_HOSTED;
  const prevPool = process.env.OMNIROUTE_BROWSER_POOL;
  try {
    delete process.env.OMNIROUTE_BROWSER_POOL;
    process.env.OMNIROUTE_HOSTED = "true";
    assert.equal(getBrowserPoolStatus().enabled, false);
    process.env.OMNIROUTE_BROWSER_POOL = "on";
    assert.equal(getBrowserPoolStatus().enabled, true);
    process.env.OMNIROUTE_HOSTED = "false";
    delete process.env.OMNIROUTE_BROWSER_POOL;
    assert.equal(getBrowserPoolStatus().enabled, true);
  } finally {
    if (prevHosted === undefined) delete process.env.OMNIROUTE_HOSTED;
    else process.env.OMNIROUTE_HOSTED = prevHosted;
    if (prevPool === undefined) delete process.env.OMNIROUTE_BROWSER_POOL;
    else process.env.OMNIROUTE_BROWSER_POOL = prevPool;
  }
});

test("low-memory Chromium flags include container-safe options", () => {
  const args = lowMemoryChromiumArgs({ headless: true });
  for (const flag of [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--renderer-process-limit=1",
    "--disable-blink-features=AutomationControlled",
    "--js-flags=--max-old-space-size=128",
  ]) {
    assert.ok(args.includes(flag), `missing ${flag}`);
  }
  assert.ok(!args.includes("--window-position=-32000,-32000"));
  assert.ok(lowMemoryChromiumArgs({ headless: false }).includes("--window-position=-32000,-32000"));
});

test("hosted availability check excludes every local-only provider key", async () => {
  const { getUnavailableLocalCliProviderKeys } =
    await import("../../src/shared/services/localCliAvailability.ts");
  const keys = getUnavailableLocalCliProviderKeys({
    env: { OMNIROUTE_HOSTED: "true", PATH: "" },
    platform: "linux",
    homedir: "/tmp/omniroute-no-home",
  });
  for (const key of getLocalOnlyNoAuthProviderKeys()) {
    assert.equal(keys.has(key), true, `hosted unavailable set must contain ${key}`);
  }
  const localKeys = getUnavailableLocalCliProviderKeys({
    env: { PATH: "" },
    platform: "linux",
    homedir: "/tmp/omniroute-no-home",
  });
  assert.equal(localKeys.has("minimax-code"), false);
  assert.equal(localKeys.has("codex-app-server"), false);
});
