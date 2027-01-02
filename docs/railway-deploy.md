# Move NexusCore from Render to Railway

Railway Free needs no credit card. It gives $5 of usage credit each month, one
project with up to 3 services, and up to 1 vCPU and 0.5 GB RAM per service.
A free service sleeps after 5 to 10 minutes without outbound traffic. It wakes on
the next request and may be slow or fail once. Free services have no custom
domains and no scheduled cron jobs.

The two Docker services fit the free plan:

- `nexus-backend`: Python API, about 90 MB RAM.
- `nexus-route`: OmniRoute gateway, limited to 320 MB heap and 430 MB RSS.

Keep Render running until the Railway services pass their health checks and
the cutover below is done.

## Files in this repo

- Backend Dockerfile: `backend/Dockerfile` (root directory `backend`). The
  existing repo-root `Dockerfile` stays unchanged for Render.
- Router Dockerfile: `omniroute/Dockerfile` (root directory `omniroute`).
- Local env files with the current Render values (ignored by Git, never commit):
  - `secrets/railway-nexus-backend.env`
  - `secrets/railway-nexus-route.env`

Both containers listen on `0.0.0.0` and use the `PORT` variable that Railway
sets. Render behavior stays the same.

## Steps in Railway

1. Go to <https://railway.com> and sign in with GitHub as HillaryShehid.
2. Choose **New Project** > **Deploy from GitHub repo** and select
   `HillaryShehid/NexusCore-2.0`, branch `main`.
3. If Railway creates one service from the repo, open it and rename it
   `nexus-backend`. Open **Settings** and set:
   - Source: `HillaryShehid/NexusCore-2.0`, branch `main`
   - Root Directory: `backend`
   - Dockerfile Path: `Dockerfile`
   - Healthcheck Path: `/api/health`
   - Leave the start command empty. The Dockerfile starts `uvicorn` on
     `0.0.0.0:${PORT:-8000}`.
4. Open **Variables** > **Raw Editor**, paste the uncommented lines from
   `secrets/railway-nexus-backend.env`, then edit the URL lines:
   - Set `OMNIROUTE_PUBLIC_URL` to the Railway `nexus-route` domain after step 7.
   - Set `NEXUS_PUBLIC_BACKEND_URL` to this backend's Railway domain.
   - Keep `NEXUS_PUBLIC_WEB_URL=https://nexuscore-2-0.hilalinventions.workers.dev`
     unless the frontend Worker moves.
   Click **Deploy**.
5. Open **Settings** > **Networking** > **Generate Domain** for
   `nexus-backend`. Copy the `https://<name>.up.railway.app` origin.
6. In the same project choose **New** > **GitHub Repo** > the same repository
   for the router. Name it `nexus-route`. In **Settings** set:
   - Root Directory: `omniroute`
   - Dockerfile Path: `Dockerfile`
   - Healthcheck Path: `/api/health`
   - Leave the start command empty. `omniroute/scripts/dev/run-standalone.mjs`
     reads `PORT` and binds `0.0.0.0`.
7. Open **Variables** > **Raw Editor**, paste the uncommented lines from
   `secrets/railway-nexus-route.env`, and set `OMNIROUTE_PUBLIC_URL` to this
   service's Railway domain after step 8. Click **Deploy**.
8. Open **Settings** > **Networking** > **Generate Domain** for `nexus-route`.
   Copy its `https://<name>.up.railway.app` origin.
9. Return to the `nexus-backend` variables and set `OMNIROUTE_PUBLIC_URL` to the
   router origin from step 8, and `NEXUS_PUBLIC_BACKEND_URL` to the backend
   origin from step 5. Save; Railway redeploys the backend.
10. Return to `nexus-route` and make sure `OMNIROUTE_PUBLIC_URL` is its own
    Railway origin from step 8. Save if it changed.
11. Check both services:
    - `GET https://<backend-domain>/api/health` returns 200.
    - `GET https://<router-domain>/api/health` returns 200.
    - `GET https://<router-domain>/healthz` returns 200.

The first request after sleep may take several seconds. The frontend now
retries network errors and 502/503/504 responses for about 12 seconds. The
autonomy cron Worker retries cold-start failures for about 34 seconds.

## Environment variables

Backend (`nexus-backend`) needs:

- `NEXUS_ALLOWED_ORIGINS`
- `OMNIROUTE_PUBLIC_URL` (router's Railway origin)
- `NEXUS_PUBLIC_BACKEND_URL` (backend's Railway origin)
- `NEXUS_PUBLIC_WEB_URL` (frontend Worker origin)
- `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`
- `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`
- `NEXUS_OMNIROUTE_SSO_SECRET`
- `AGENTMAIL_API_KEY`
- `AGENTMAIL_FROM_NAME=Hilal Shahid`
- `CLOUDFLARE_API_TOKEN`
- `NEXUS_CRON_SECRET`
- `NEXUS_AUTH_COOKIE_SECURE=1` (required for the separate frontend/backend
  setup: the Cloudflare Worker frontend and the Railway backend are on
  different sites, so the session cookie must be Secure and SameSite=None to
  work cross-site over HTTPS. Set it in the Railway backend variables; do not
  leave it off or treat it as optional only for sign-in problems.)
- Optional: `TAVILY_API_KEY`, `JINA_API_KEY`.

Router (`nexus-route`) needs:

- `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`
- `OMNIROUTE_HOSTED=true`
- `OMNIROUTE_PUBLIC_URL` (router's Railway origin)
- `OMNIROUTE_MEMORY_MB=320`
- `OMNIROUTE_RSS_PRESSURE_MB=430`
- `OMNIROUTE_BROWSER_POOL=off`
- `OMNIROUTE_BROWSER_POOL_IDLE_MS=15000`
- `WEB_COOKIE_USE_BROWSER=0`
- `OMNIROUTE_DISABLE_BACKGROUND_SERVICES=true`
- `REQUIRE_API_KEY=true`
- `STORAGE_ENCRYPTION_KEY` (the existing Render value; do not change it)
- `JWT_SECRET`
- `DISABLE_SQLITE_AUTO_BACKUP=true`
- `NEXUS_OMNIROUTE_SSO_SECRET`
- `NODE_ENV=production`

Do not set `NEXUS_SECRET_KEY` to a new value. The backend uses the existing
secret stored in Turso. The Turso database keeps accounts, chats and keys across
free-plan sleeps.

## What cannot work on the Railway Free plan

- No custom domains. The services use generated `*.up.railway.app` domains.
- No Railway cron jobs. Keep the existing Cloudflare Worker
  `nexus-autonomy-cron`; it calls the backend every 15 minutes and also wakes it.
- No persistent disk. Turso holds the durable data. The router restores its
  SQLite snapshot from Turso.
- 0.5 GB RAM per service. Keep the router memory variables above. Do not turn
  on the browser pool.
- Services sleep after 5 to 10 minutes without outbound traffic. The first
  request wakes the service.

## Changes needed after Railway gives the new URLs

Do these only at cutover. Until then, leave Render config and the current URLs
in place.

1. Railway backend variables:
   - `OMNIROUTE_PUBLIC_URL=https://<railway-route-domain>`
   - `NEXUS_PUBLIC_BACKEND_URL=https://<railway-backend-domain>`
   - `NEXUS_PUBLIC_WEB_URL` = current frontend origin
     (`https://nexuscore-2-0.hilalinventions.workers.dev` unless it changes)
   - `NEXUS_ALLOWED_ORIGINS` = keep the frontend Worker origin; old Render web
     origin can be removed after the cutover.
2. Railway router variables:
   - `OMNIROUTE_PUBLIC_URL=https://<railway-route-domain>`
3. Frontend build and Cloudflare Worker `nexuscore-2-0` (outside this repo):
   - Run `node workers/nexus-web/deploy.mjs`. It builds `apps/web` with the
     Railway backend and fails if any built bundle has a Render host or lacks
     the Railway URL. No trailing slash and no `/api`.
4. Cloudflare autonomy cron Worker (`workers/nexus-cron`):
   - `workers/nexus-cron/wrangler.toml`: change `NEXUS_BACKEND_URL` from
     `https://nexus-backend-rhaj.onrender.com` to
     `https://<railway-backend-domain>`, then run `npx wrangler deploy` from
     `workers/nexus-cron`.
   - `workers/nexus-cron/index.js`: change `DEFAULT_BACKEND` to the same URL.
   - `workers/nexus-cron/README.md`: update the URL in the text.
   - Keep the same `NEXUS_CRON_SECRET` Worker secret and backend variable.
5. Code and doc defaults in this repo (fallbacks when env vars are unset):
   - `backend/app/core/config.py`: `public_web_url` default
     `https://nexus-web-guvo.onrender.com`.
   - `backend/app/services/omniroute_bridge.py`: `DEFAULT_OMNIROUTE_URL`
     `https://nexus-route.onrender.com`.
   - `backend/app/services/image_generation.py`: `DEFAULT_BACKEND_BASE`
     `https://nexus-backend-rhaj.onrender.com`.
   - `apps/web/src/components/RouterOmniRoutePanel.tsx`: fallback
     `https://nexus-route.onrender.com/v1`.
   - `backend/scripts/deploy_tzhhmsites.py`: `BACKEND_ORIGIN`
     `https://nexus-backend-rhaj.onrender.com`.
   - `sites/tzhhmsites/index.html`: `API_URL`
     `https://nexus-backend-rhaj.onrender.com/api/quotes`. The `tzhhmsites`
     Worker CSP and form origin come from the deploy script above.
   - `backend/.env.example`, `README.md`, `docs/OMNIROUTE.md`: replace the old
     Render host examples.
   - `apps/web/src/lib/demoClient.ts` (demo data only) and existing tests that
     use Render host names: update when the code defaults change.
6. Cloudflare `tzhhmsites` Worker: after `BACKEND_ORIGIN` changes, redeploy it
   with `python backend/scripts/deploy_tzhhmsites.py` so its CSP allows the new
   backend origin.
7. Optional after cutover: change `DEFAULT_BACKEND` in
   `workers/nexus-cron/index.js` and the fallback URLs above to the Railway
   origins, then run the backend, frontend and Worker checks before deploying.
