/**
 * External 15-minute scheduler for the Nexus autonomous pass.
 *
 * This is a separate Cloudflare Worker from the main Nexus hosting Worker.
 * It wakes the Render backend even after the free service has gone to sleep
 * and calls one owner-only/shared-secret backend endpoint.
 *
 * Required Worker secret: NEXUS_CRON_SECRET (same value as Render's env var).
 */

const DEFAULT_BACKEND = "https://nexus-backend-rhaj.onrender.com";

async function callPass(env, trigger) {
  const secret = (env.NEXUS_CRON_SECRET || "").trim();
  if (!secret) {
    console.error("NEXUS_CRON_SECRET is not set on the nexus-autonomy-cron Worker.");
    return { ok: false, error: "missing_secret" };
  }
  const backend = (env.NEXUS_BACKEND_URL || DEFAULT_BACKEND).replace(/\/+$/, "");
  const url = `${backend}/api/autonomy/pass`;
  let lastResult = { ok: false, error: "not_attempted" };
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      const response = await fetch(url, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Nexus-Cron-Secret": secret,
          "User-Agent": "nexus-autonomy-cron/1.0",
        },
        body: JSON.stringify({ trigger }),
        signal: AbortSignal.timeout(60000),
      });
      const text = await response.text();
      let body = null;
      try {
        body = JSON.parse(text);
      } catch {
        body = text.slice(0, 500);
      }
      lastResult = {
        ok: response.ok,
        status: response.status,
        attempt,
        body,
      };
      if (response.ok) {
        return lastResult;
      }
      console.error(
        `Nexus pass attempt ${attempt} returned ${response.status}: ${text.slice(0, 300)}`,
      );
    } catch (error) {
      lastResult = {
        ok: false,
        attempt,
        error: String(error && error.message ? error.message : error),
      };
      console.error(`Nexus pass attempt ${attempt} failed: ${lastResult.error}`);
    }
    if (attempt < 2) {
      await new Promise((resolve) => setTimeout(resolve, 3000));
    }
  }
  return lastResult;
}

export default {
  async scheduled(event, env, ctx) {
    const result = await callPass(env, "cron");
    if (!result.ok) {
      console.error("Nexus autonomy cron pass did not complete.", JSON.stringify(result));
    }
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/run") {
      if (request.method !== "POST") {
        return new Response("Use POST to run the pass.", { status: 405 });
      }
      const secret = (env.NEXUS_CRON_SECRET || "").trim();
      const provided = (request.headers.get("x-nexus-cron-secret") || "").trim();
      if (!secret || provided !== secret) {
        return new Response("Forbidden", { status: 403 });
      }
      const result = await callPass(env, "manual-worker");
      return Response.json(result, { status: result.ok ? 200 : 502 });
    }
    return Response.json({
      worker: "nexus-autonomy-cron",
      schedule: "*/15 * * * *",
      endpoint: "/api/autonomy/pass",
    });
  },
};
