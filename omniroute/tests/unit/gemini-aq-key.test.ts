import test from "node:test";
import assert from "node:assert/strict";

import { DefaultExecutor } from "../../open-sse/executors/default.ts";
import { PROVIDER_MODELS_CONFIG, assembleProviderModelsHeaders } from "../../src/app/api/providers/[id]/models/discovery/providerModelsConfig.ts";
import { validateProviderApiKey } from "../../src/lib/providers/validation.ts";

const AQ_KEY = "AQ.Ab8Rtestkey0123456789abcdef";

test("gemini AQ. key uses native generateContent URL and x-goog-api-key header", () => {
  const executor = new DefaultExecutor("gemini");

  assert.equal(
    executor.buildUrl("gemini-2.5-flash", false, 0, { apiKey: AQ_KEY }),
    "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
  );
  assert.equal(
    executor.buildUrl("gemini-2.5-flash", true, 0, { apiKey: AQ_KEY }),
    "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:streamGenerateContent?alt=sse"
  );

  const headers = executor.buildHeaders({ apiKey: AQ_KEY }, true);
  assert.equal(headers["x-goog-api-key"], AQ_KEY);
  assert.equal(headers["Authorization"], undefined);
});

test("gemini validation accepts an AQ. key on the native models endpoint", async () => {
  const calls: Array<{ url: string; headers: Record<string, string> }> = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (url: unknown, init?: RequestInit) => {
    const headers = Object.fromEntries(
      Object.entries((init?.headers ?? {}) as Record<string, string>).map(([key, value]) => [
        key.toLowerCase(),
        value,
      ])
    );
    calls.push({ url: String(url), headers });
    return new Response(
      JSON.stringify({
        models: [
          { name: "models/gemini-2.5-flash", supportedGenerationMethods: ["generateContent"] },
        ],
      }),
      { status: 200, headers: { "content-type": "application/json" } }
    );
  }) as typeof fetch;

  try {
    const result = await validateProviderApiKey({ provider: "gemini", apiKey: AQ_KEY });
    assert.equal(result.valid, true);
    assert.equal(result.error, null);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, "https://generativelanguage.googleapis.com/v1beta/models");
    assert.equal(calls[0].headers["x-goog-api-key"], AQ_KEY);
    assert.equal(calls[0].headers["authorization"], undefined);
    assert.equal(calls[0].url.includes("key="), false);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("gemini validation normalizes an OpenAI-compatible base URL override for AQ. keys", async () => {
  const calls: Array<{ url: string; headers: Record<string, string> }> = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (url: unknown, init?: RequestInit) => {
    const headers = Object.fromEntries(
      Object.entries((init?.headers ?? {}) as Record<string, string>).map(([key, value]) => [
        key.toLowerCase(),
        value,
      ])
    );
    calls.push({ url: String(url), headers });
    return new Response(JSON.stringify({ models: [] }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }) as typeof fetch;

  try {
    const result = await validateProviderApiKey({
      provider: "gemini",
      apiKey: AQ_KEY,
      providerSpecificData: {
        baseUrl: "https://generativelanguage.googleapis.com/v1beta/openai",
      },
    });
    assert.equal(result.valid, true);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, "https://generativelanguage.googleapis.com/v1beta/models");
    assert.equal(calls[0].headers["x-goog-api-key"], AQ_KEY);
    assert.equal(calls[0].headers["authorization"], undefined);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("gemini validation normalizes an OpenAI-compatible modelsUrl override for AQ. keys", async () => {
  const calls: Array<{ url: string; headers: Record<string, string> }> = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (url: unknown, init?: RequestInit) => {
    const headers = Object.fromEntries(
      Object.entries((init?.headers ?? {}) as Record<string, string>).map(([key, value]) => [
        key.toLowerCase(),
        value,
      ])
    );
    calls.push({ url: String(url), headers });
    return new Response(JSON.stringify({ models: [] }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }) as typeof fetch;

  try {
    const result = await validateProviderApiKey({
      provider: "gemini",
      apiKey: AQ_KEY,
      providerSpecificData: {
        modelsUrl: "https://generativelanguage.googleapis.com/v1beta/openai",
      },
    });
    assert.equal(result.valid, true);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, "https://generativelanguage.googleapis.com/v1beta/models");
    assert.equal(calls[0].headers["x-goog-api-key"], AQ_KEY);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("gemini model discovery authenticates with x-goog-api-key instead of ?key=", () => {
  const config = PROVIDER_MODELS_CONFIG.gemini;
  assert.ok(config);
  assert.equal(config.authQuery, undefined);

  const apiKeyHeaders = assembleProviderModelsHeaders(config, AQ_KEY, {
    apiKey: AQ_KEY,
    accessToken: null,
  });
  assert.equal(apiKeyHeaders["x-goog-api-key"], AQ_KEY);
  assert.equal(apiKeyHeaders["Authorization"], undefined);

  const staleTokenHeaders = assembleProviderModelsHeaders(config, "ya29.stale", {
    apiKey: AQ_KEY,
    accessToken: "ya29.stale",
  });
  assert.equal(staleTokenHeaders["x-goog-api-key"], AQ_KEY);
  assert.equal(staleTokenHeaders["Authorization"], undefined);

  const oauthHeaders = assembleProviderModelsHeaders(config, "ya29.oauth-token", {
    apiKey: "",
    accessToken: "ya29.oauth-token",
  });
  assert.equal(oauthHeaders["Authorization"], "Bearer ya29.oauth-token");
  assert.equal(oauthHeaders["x-goog-api-key"], undefined);
});

test("gemini embedding with an AQ. key uses the native embedContent endpoint", async () => {
  const { handleEmbedding } = await import("../../open-sse/handlers/embeddings.ts");
  const calls: Array<{ url: string; headers: Record<string, string>; body: unknown }> = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (url: unknown, init?: RequestInit) => {
    const headers = Object.fromEntries(
      Object.entries((init?.headers ?? {}) as Record<string, string>).map(([key, value]) => [
        key.toLowerCase(),
        value,
      ])
    );
    calls.push({
      url: String(url),
      headers,
      body: init?.body ? JSON.parse(String(init.body)) : null,
    });
    return new Response(JSON.stringify({ embedding: { values: [0.25, -0.75] } }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }) as typeof fetch;

  try {
    const result = await handleEmbedding({
      body: { model: "gemini/gemini-embedding-001", input: "hello" },
      credentials: { apiKey: AQ_KEY },
      log: null,
    });
    assert.equal(result.success, true);
    assert.equal(calls.length, 1);
    assert.equal(
      calls[0].url,
      "https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:embedContent"
    );
    assert.equal(calls[0].headers["x-goog-api-key"], AQ_KEY);
    assert.equal(calls[0].headers["authorization"], undefined);
    assert.ok(JSON.stringify(calls[0].body).includes("hello"));
  } finally {
    globalThis.fetch = originalFetch;
  }
});
