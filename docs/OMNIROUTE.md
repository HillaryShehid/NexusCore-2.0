# Hosted OmniRoute (NexusRoute)

OmniRoute 3.8.56 is vendored under `omniroute/`. NexusCore runs it as a second
web service named `nexus-route`. The Nexus `/router` page stays the Nexus-styled
front door and has an **Open OmniRoute console** button. That button asks the
Nexus backend for a short-lived signed link, and OmniRoute swaps it for its
normal dashboard session. The OmniRoute admin API is never open without login,
and `/v1` stays API-key protected (`REQUIRE_API_KEY=true`).

## Services

| Piece | Host | Notes |
| --- | --- | --- |
| Nexus backend | Render `nexus-backend` (Docker) | Owns Nexus login and signs console links |
| OmniRoute gateway | Render `nexus-route` (Docker, `omniroute/Dockerfile`) | Serves `/v1`, `/api` and the themed dashboard |
| Nexus frontend | Cloudflare Workers | Shows `/router` with the Nexus-styled console panel |

## Backend environment

Set these on the Nexus backend Render service:

- `OMNIROUTE_PUBLIC_URL`: public URL of the OmniRoute service, for example
  `https://nexus-route.onrender.com`.
- `NEXUS_OMNIROUTE_SSO_SECRET`: a long random value shared with the OmniRoute
  service. It signs browser handoff links (5 minutes) and server-to-server
  management calls (3 minutes).

## OmniRoute environment

Set these on the OmniRoute Render service:

- `NEXUS_OMNIROUTE_SSO_SECRET`: the same value as the Nexus backend.
- `REQUIRE_API_KEY=true`: keep `/v1` behind OmniRoute gateway keys.
- `OMNIROUTE_MEMORY_MB=450`: keep Node inside the free Render memory limit.
- `NODE_ENV=production`.
- `DATA_DIR=/app/data`: SQLite location inside the container.
- `OMNIROUTE_PUBLIC_URL=https://nexus-route.onrender.com`: used for SSO
  redirects instead of the container's internal bind address.

`/api/auth/nexus-exchange` is public only as a route, but it requires a valid
signed token and a valid expiry before it sets the dashboard cookie. A request
without a valid token lands on `/login?error=nexus_sso`.

## Moving providers in

On `/router`, the **Copy my providers in** button copies the signed-in account's
stored NexusRoute pool into OmniRoute:

- custom OpenRouter entries become OmniRoute `openrouter` connections and keep
  their model IDs (including `nvidia/nemotron-3.5-super-vl:free` and
  `meta/muse-ember-1.1:free`);
- Pollinations becomes a keyless OpenAI-compatible provider node pointing at
  `https://text.pollinations.ai/openai`;
- Gemini, OpenRouter, Groq, Cerebras and Mistral entries become their native
  OmniRoute providers;
- other custom URLs become OpenAI-compatible provider nodes.

Raw keys are sent only server-to-server with the short-lived signed header and
are never returned by the Nexus API.

## SQLite data across Render restarts

Render free web services use ephemeral disks. On every restart, redeploy, or
idle spin-down, the OmniRoute container starts with an empty `storage.sqlite`
unless its state is restored. Two paths keep data:

1. **Persistent disk (needs a paid Render plan).** Add a Render disk mounted at
   `/app/data` to the `nexus-route` service. `DATA_DIR` already points there.
   This is the simplest reliable option.
2. **Durable backup copy (free plan).** NexusCore's provider migration is
   idempotent and can rebuild connections from the Nexus key pool after a
   restart. For combos, settings and keys created only in OmniRoute, use
   OmniRoute's own Settings → Database backup export/import, or wire the
   backend export/import routes to a durable store.

The Render free plan cannot attach a disk. Adding the disk needs a plan change
from the Render dashboard owner. On the free service, plan to click **Copy my
providers in** again after a restart; combos, OmniRoute-created keys, settings
and request logs are lost unless exported first.

## What is not hosted

This is the full web engine plus its OpenAI-compatible gateway. Left out of
the hosted service are desktop-only Electron shells, local CLI binaries and
CLI proxy bridges, browser-cookie or Playwright-backed providers, the MITM
traffic inspector, and the generated `docs/i18n` translation tree (removed only
to keep the repository size down).
