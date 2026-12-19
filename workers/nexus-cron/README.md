# Nexus autonomy cron Worker

This separate Cloudflare Worker runs on `*/15 * * * *` and calls
`POST https://nexus-backend-rhaj.onrender.com/api/autonomy/pass` with the
`X-Nexus-Cron-Secret` header. It wakes the free Render backend even after it
has gone to sleep. It does not touch the main Nexus hosting Worker.

## Setup

1. Set the same long random value as `NEXUS_CRON_SECRET` in two places:
   - Render backend service environment variables.
   - This Worker's secret binding (`wrangler secret put NEXUS_CRON_SECRET`).
2. Deploy from this folder:

   ```bash
   npx wrangler deploy
   ```

3. Optional manual test (from anywhere, using the same secret):

   ```bash
   curl -X POST https://nexus-autonomy-cron.<your-subdomain>.workers.dev/run \
     -H "X-Nexus-Cron-Secret: $NEXUS_CRON_SECRET"
   ```

The Worker retries up to 3 more times with increasing waits (4 s, 10 s, 20 s)
when the first request hits a cold start, a 5xx/429 gateway error or a timeout.
It does not retry a 4xx error such as a wrong secret. The backend pass lock
makes overlapping triggers safe.

When the backend moves to Railway, set `NEXUS_BACKEND_URL` in `wrangler.toml`
to the new backend origin and redeploy this Worker. Keep the same
`NEXUS_CRON_SECRET` value on the new backend service.
