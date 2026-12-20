# Nexus autonomy cron Worker

This separate Cloudflare Worker runs on `*/15 * * * *` and calls
`POST https://nexus-backend-production-893e2b23.up.railway.app/api/autonomy/pass` with the
`X-Nexus-Cron-Secret` header. It wakes the free Railway backend even after it
has gone to sleep. It does not touch the main Nexus hosting Worker.

## Setup

1. Set the same long random value as `NEXUS_CRON_SECRET` in two places:
   - Railway backend service variables (already set).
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

`NEXUS_BACKEND_URL` in `wrangler.toml` is the Railway backend origin. Keep the
same `NEXUS_CRON_SECRET` value on the Railway backend service and on this
Worker.
