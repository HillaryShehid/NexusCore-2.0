# nexus-web Worker

This folder is the only deploy path for the NexusCore frontend Worker
`nexuscore-2-0`.

Run it from the repo root:

```sh
node workers/nexus-web/deploy.mjs
```

Or from `apps/web`:

```sh
npm run deploy:worker
```

The script:

1. Deletes `apps/web/dist` and `workers/nexus-web/dist` so no old build can leak.
2. Builds `apps/web` with `VITE_API_BASE_URL` set to the Railway backend.
3. Checks the fresh bundle has the Railway URL and `auth/google/start`, and that
   no built JS file contains `onrender.com`.
4. Copies the fresh build to `workers/nexus-web/dist` and deploys it.
5. Reads the live HTML and live bundle. If any check fails, it deploys again
   (up to 3 times) and exits non-zero if the live site is still wrong.

It reads the Cloudflare token from `CLOUDFLARE_API_TOKEN` or
`secrets/cloudflare-workers-token.txt`. Do not deploy from any other folder.
