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
- `OMNIROUTE_MEMORY_MB=320`: keep the Node heap inside the free Render memory limit.
- `OMNIROUTE_RSS_PRESSURE_MB=430`: return a clean 503 before the process reaches the 512 MB Render limit.
- `NODE_ENV=production`.
- `DATA_DIR=/app/data`: SQLite location inside the container.
- `OMNIROUTE_HOSTED=true`: selects hosted mode and, because Render injects
  service environment variables as Docker build args, tells the last
  `runner-cli` Docker stage to skip the local CLI binaries and install the
  Playwright Chromium runtime instead. Ordinary local `docker build` runs keep
  the CLI image unchanged.
- `OMNIROUTE_BROWSER_POOL=off` and `WEB_COOKIE_USE_BROWSER=0`: keep the pooled
  browser off on the free instance. Hosted mode defaults the pool off when the
  variable is unset. Set `OMNIROUTE_BROWSER_POOL=on` to turn it back on.
- `OMNIROUTE_DISABLE_BACKGROUND_SERVICES=true`: skip background schedulers and
  the boot-time model catalog warmup on the free instance. Hosted mode defaults
  this off when the variable is unset. Set it to `false` to turn them back on.
- `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN`: the same NexusCore Turso
  database as the backend. Both must be set; with them OmniRoute keeps a
  compressed SQLite snapshot in the `omniroute_state` table and restores it on
  an empty boot. Leave both unset for local SQLite development, or set your
  own Turso database in `omniroute/.env` to try the sync locally.

The hosted image includes Playwright, Chromium and `chromium-headless-shell`.
Headless browser launches use low-memory flags and the smaller headless shell;
the full Chromium at `/usr/bin/chromium` remains available as
`CLOUDFLARE_PLAYGROUND_CHROME_PATH` if a fingerprint fallback is ever needed.
The pooled browser is off by default on the free instance, so no Chromium
process stays resident beside the gateway. Cloudflare Playground still launches
its own short-lived browser on demand and releases an idle pooled browser first;
its small same-origin page has been measured well inside the Render free plan's
512 MB memory budget. DuckDuckGo's browser path needs the pool, so set
`OMNIROUTE_BROWSER_POOL=on` if you want it on a larger plan. Its full chat page
uses more memory, and its network path from Render is blocked, so the hosted
service does not rely on keeping that full page resident.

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
idle spin-down, the OmniRoute container starts with an empty `/app/data`.

OmniRoute now keeps its state in NexusCore's durable Turso database when
`TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` are set on the `nexus-route`
service:

1. **Hydrate on boot.** Before OmniRoute opens SQLite, its startup hook
   (`src/server/nexus/durableState.ts`) checks the local store. If
   `storage.sqlite` is missing or has no operator data, it downloads the newest
   valid snapshot from the `omniroute_state` table and writes it to `DATA_DIR`
   before the server starts. A non-empty local store is never overwritten. If
   the durable copy cannot be read or validated, the boot continues but the
   sync watcher stays off for that instance, so a fresh empty database never
   replaces a good snapshot during a transient Turso outage.
2. **Snapshot on change.** While the gateway runs, a wrapper watcher checks
   SQLite change markers (`PRAGMA data_version` plus file/WAL stat) and saves a
   fresh consistent snapshot through SQLite's native backup path after writes
   settle. The snapshot is compressed with gzip (about 0.2 MB for a typical
   ~3.5 MB database), so Turso's free tier has plenty of room. The previous
   snapshot is kept as `id = 'previous'`; hydration falls back to it if the
   newest row is corrupt or fails its SQLite integrity check. During graceful
   shutdown the wrapper flushes one final snapshot before closing SQLite.
3. **What is kept.** The snapshot is the full SQLite database: provider
   connections (including encrypted keys), provider nodes, combos, gateway API
   keys with their hashes, settings, and every other OmniRoute table. Because
   the hash and the encrypted row are restored together, existing gateway keys
   keep working after a restart or redeploy. `STORAGE_ENCRYPTION_KEY` must stay
   the same across deploys so encrypted provider keys can still be read.

Setup on Render:

- Add `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` to the `nexus-route` service
  with the same values as the backend. In the Render dashboard, changing an
  environment variable redeploys the service; the snapshot already stored in
  Turso is restored on that boot.
- Set `OMNIROUTE_STATE_POLL_MS`, `OMNIROUTE_STATE_QUIET_MS`,
  `OMNIROUTE_STATE_MIN_SNAPSHOT_MS` or `OMNIROUTE_STATE_MAX_DELAY_MS` only if
  you need to tune the watcher (defaults: 3000 / 1500 / 15000 / 45000 ms).
- Leave both `TURSO_*` variables unset for ordinary local development: the
  local SQLite file works exactly as before and no network calls are made.
  Setting your own Turso database in `omniroute/.env` enables the same
  save/restore flow locally.
- A paid Render persistent disk mounted at `/app/data` is still the simplest
  option if the service ever moves to a paid plan, but the free plan no longer
  loses providers, combos, gateway keys or settings on restart.

Secrets stay out of Git: the Turso credentials live in Render environment
variables, and snapshots (which contain encrypted provider keys and key hashes)
are stored only in the private Turso database, never in the repository.

## Browser-backed no-auth providers

Cloudflare AI Playground (`cfp/*`) and DuckDuckGo AI Chat use Playwright and
Chromium inside the `nexus-route` container. Chromium runs headless with
low-memory flags (one renderer, a 128 MB page JS heap, `/dev/shm` disabled) and
the smaller headless shell. Cloudflare Playground loads a small same-origin
endpoint and opens its chat WebSocket from page context instead of loading the
full Playground app, which keeps the browser peak well inside 512 MB. It launches
that browser on demand per request even when the shared browser pool is off.
DuckDuckGo's browser path uses the shared pool, so it is off by default on the
free instance; set `OMNIROUTE_BROWSER_POOL=on` to enable it.

DuckDuckGo remains dependent on its upstream anti-abuse checks and on the
host's network path to `duck.ai`. The fast HTTP attempt waits at most 12 seconds
for response headers, then lets a valid streaming body finish; the whole
browser-backed attempt is bounded to 75 seconds. Hosted mode does not start
a Chromium pre-warm before the HTTP attempt, so a blocked or stalled network
path does not leave an idle browser in RAM. If DuckDuckGo rejects the hosted IP
or the request cannot reach it, the gateway returns a clear timeout or
anti-abuse message (for example an ERR_BN_LIMIT rate-limit message) instead of
a hang, a raw 503, or a browser launch error. If a hosted request still reaches
a browser challenge, the fallback checks memory first: a full provider chat
page needs about 340 MB more, which does not fit beside the gateway's ~440 MB
RSS in Render's 512 MB limit, so it returns a clear message with those numbers
instead of risking an OOM crash.

## Local-only no-auth providers

These no-auth providers run CLI programs and use an account signed in on the
user's own computer, so the hosted container marks them **Local-only**, keeps
them off, and hides them from provider forms, gateway routing, "Test all", and
health/error summaries:

- Augment (Auggie CLI)
- Devin CLI Agentic Bridge
- ZCode (GLM Coding Plan)
- MiniMax Code
- OpenAI Codex (App-Server)

They remain available in a local, non-hosted OmniRoute install. Hosted mode is
enabled by `OMNIROUTE_HOSTED=true` (also implied by Render's `RENDER=true`;
explicit `OMNIROUTE_HOSTED=false` wins for local runs).

## What is not hosted

This is the full web engine plus its OpenAI-compatible gateway. Left out of
the hosted service are desktop-only Electron shells, local CLI binaries and
CLI proxy bridges (the five providers above show as Local-only cards), the MITM
traffic inspector, and the generated `docs/i18n` translation tree (removed only
to keep the repository size down). Browser-cookie providers that need a personal
account (for example Gemini Web or Claude Web) still need that account in a
local browser session; the browser runtime itself is present for the no-auth
browser providers listed above.
