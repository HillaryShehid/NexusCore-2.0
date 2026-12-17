# NexusCore 2.0

NexusCore 2.0 is a clean rebuild of an intelligent business operating system. This repository contains the frontend and backend foundation plus a working chat loop with durable memory, a greeting Nexus composes before being asked, lead research, stored call records, internal threads and a leaderboard counted from stored activity. A real model answers when an endpoint is configured (see Model gateway); with none configured Nexus replies in a clearly labelled mock mode rather than pretending.

Accounts keep conversations, memories, reminders, calls and provider keys separate. A local install still opens without a sign-in; a hosted install requires one.

## Product direction

[docs/ORIGINAL_NEXUS_POV.md](docs/ORIGINAL_NEXUS_POV.md) preserves the historical product vision and original philosophy. [docs/BLUEPRINT.md](docs/BLUEPRINT.md) remains the current implementation blueprint and source of truth for what to build now. Read the historical vision for context and intent, then use the blueprint to guide current implementation decisions; the historical vision does not imply that planned capabilities are already implemented.

## Requirements

- Node.js 20.19+ and npm
- Python 3.11+

## Frontend

```bash
cd apps/web
npm install
npm run dev
```

Vite listens on `0.0.0.0:5173`, which makes the development server reachable through a forwarded Codespaces port. The frontend is independent of the backend. Its `/api` development proxy targets `http://127.0.0.1:8000` by default; override this with `VITE_API_PROXY_TARGET` in `apps/web/.env.local` if needed.

Frontend checks:

```bash
npm test
npm run build
```

## Split deployment: Cloudflare Pages + a public backend

The page and the API can run on different hosts. With no `VITE_API_BASE_URL`, the page calls `/api` on its own origin, so local development and the preview keep working.

### Deploy with no secrets

The backend starts with no environment variables set. Each missing setting falls back to a safe default and logs its choice:

- `NEXUS_SECRET_KEY`: generated once and stored. With Turso it is an `app_settings` row; without Turso it is a file at `NEXUSCORE_SECRET_KEY_PATH` (default `backend/data/secret_key`). A set value wins. The log says where the key lives, never the key.
- `NEXUS_SETUP_TOKEN`: not needed. With no account yet, the first person to open the page creates the owner account without a code. Set it to require a code on that first account.
- `NEXUS_AUTH_REQUIRED`: on for a known hosting variable (Render, Fly.io, Railway, Hugging Face Spaces, Cloud Run, Heroku, Azure App Service) or a public origin, off for local development.
- `NEXUS_ALLOWED_ORIGINS`: the four local development origins.
- `NEXUS_AUTH_COOKIE_SECURE`: off, but the cookie is Secure whenever the request is HTTPS.
- `VAPID_*`: phone ringing stays off; in-page reminders still work.
- `TURSO_*`: off, so the container uses local SQLite. Without Turso a free host loses accounts, chats and the generated key file on each restart. Set both variables to keep them.
- `TAVILY_API_KEY`: optional. When unset, `web_search` still works through keyless DuckDuckGo HTML, with Bing RSS as a second keyless fallback.
- `JINA_API_KEY`: optional. Jina Reader is only used for pages that need JavaScript rendering. It works without a key at a lower rate limit; a key raises the limit.

Set `NEXUS_SECRET_KEY` later only to the value that was generated. Read it from the `app_settings` row where `name = 'nexus_secret_key'`, or from the key file. A different value cannot decrypt the saved provider keys, so those keys must be added again.

`GET /api/health` shows `"accounts"` in its JSON. An older build does not, so that field confirms the new deploy is live.

### 1. Put the backend online

The root `Dockerfile` builds the API from `backend/pyproject.toml` and starts `uvicorn` on `$PORT` (default 8000). It copies no `.env`, keys or local data.

Render:

- Create a Web Service from this repository and choose Docker.
- Render sets `PORT`; leave it.
- The service starts with no environment variables. Sign-in turns on because Render sets a host variable, and the first account needs no setup code.
- For a stable public install, add:
  - `NEXUS_ALLOWED_ORIGINS` with the page origin, so the browser can call the API.
  - `NEXUS_SECRET_KEY` with a long random value, or keep the generated one stable as described in [Deploy with no secrets](#deploy-with-no-secrets).
  - `NEXUS_SETUP_TOKEN` if the first account must enter a code. Without it, the first visitor claims the install.
  - `NEXUS_AUTH_COOKIE_SECURE=1` when the page and API are on different sites, or when the TLS proxy does not send `X-Forwarded-Proto`.
  - `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` so data survives a free Render restart. See [Durable hosted database](#durable-hosted-database-with-turso).
  - `NEXUS_PUBLIC_WEB_URL` only if the web page host differs from `https://nexus-web-guvo.onrender.com`, and `NEXUS_PUBLIC_BACKEND_URL` only if the API host differs from the request host. Link all OAuth returns to these origins. No OAuth client id or client secret is needed.
  - `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` and `VAPID_SUBJECT` to turn on phone ringing. See [Ring my phone with Web Push](#ring-my-phone-with-web-push).
  - `TAVILY_API_KEY` and `JINA_API_KEY` if you want the better search and page-rendering limits. Both are optional; search works and pages still load without them.
- Use `/api/health` as the health check path.

Hugging Face Spaces:

- Create a Docker Space and push this repository to it.
- Add `PORT=7860`. The rest are optional: add `NEXUS_ALLOWED_ORIGINS` for the page origin, the three `VAPID_*` variables for phone ringing, and both `TURSO_*` variables to keep data across restarts.
- The Space URL is the backend host. The API is under `/api`.

Add this front matter to the Space README so Hugging Face builds it as a Docker Space:

```yaml
---
sdk: docker
app_port: 7860
---
```

### 2. Put the page on Cloudflare Pages

- Root directory: `apps/web`
- Build command: `npm run build`
- Build output directory: `dist`
- Build environment variables: `NODE_VERSION=22` and `VITE_API_BASE_URL=https://<backend-host>`

Set `VITE_API_BASE_URL` to the backend origin only: no trailing slash and no `/api`. Vite reads it at build time, so redeploy after changing it. Pages already serves `index.html` for client-side routes; do not add a catch-all `_redirects` rule.

### 3. Allow the page

Set `NEXUS_ALLOWED_ORIGINS` on the backend to the exact page origin, for example `https://<project>.pages.dev`. Use commas for more origins. The backend must restart after a change. Local origins on ports 3000 and 5173 are allowed by default.

If the page says "Cannot reach the Nexus backend", check both variables: `VITE_API_BASE_URL` in the Pages build and `NEXUS_ALLOWED_ORIGINS` on the backend.

With the two `TURSO_*` variables set, accounts, sessions, conversations, messages, memories, reminders, push subscriptions, calls and encrypted provider key pools use the remote database and survive a host restart. Without them, they use local SQLite inside the backend container and reset when the host restarts or redeploys unless you attach a disk and set `NEXUSCORE_DATABASE_PATH`. Set Turso on a free Render service so provider keys survive too.

Open the page and choose **Create account**. The first account claims the chats, memories, reminders and keys that were already on that server, so an existing single-person install keeps its data. It asks for `NEXUS_SETUP_TOKEN` only when you set one. Every later account starts empty. There is no email verification, no reset mail and no third-party login; keep the password safe.

The key grabber still needs the backend on your own computer because it watches that machine's clipboard.

Local mode is for a trusted machine only. If you expose the API beyond localhost, set `NEXUS_AUTH_REQUIRED=1`; otherwise anyone who can reach it is the local owner.

## Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
cp .env.example .env
# Optional: set NEXUS_SECRET_KEY to a long random value here. When it is empty,
# one is generated and saved in backend/data/secret_key.
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Local mode uses the fixed local owner and needs no account. Use `--host 127.0.0.1` unless you intentionally need the server reachable from another device; anyone who can reach an unauthenticated local server can read that owner's chats and use their keys.

The health endpoint is available at `http://127.0.0.1:8000/api/health` and the interactive API documentation at `http://127.0.0.1:8000/docs`. In Codespaces, forward port `8000` to access the backend from outside the container. The frontend and backend can be started independently in separate terminals.

Backend tests:

```bash
cd backend
python -m pytest
```

## Model gateway

With no endpoint configured, Nexus answers in a clearly labelled mock mode. The fastest way to see a real reply for free is the anonymous Pollinations endpoint — OpenAI-compatible, no key, no account, one reply every 45 seconds per IP:

```bash
OMNIROUTE_BASE_URL=https://text.pollinations.ai/openai
OMNIROUTE_API_KEY=anonymous
NEXUS_OMNIROUTE_MODEL=openai
NEXUS_MODEL_TIMEOUT_SECONDS=60
```

That is a bridge for trying Nexus, not a daily driver. For real use, OmniRoute is the default gateway. Nexus calls it through an OpenAI-compatible endpoint, so OmniRoute handles provider choice and fallback while Nexus keeps identity, memory and conversation state. The backend uses **OmniRoute's own variable names**, so a single `.env` serves both projects:

```bash
OMNIROUTE_BASE_URL=http://127.0.0.1:20128/v1
OMNIROUTE_API_KEY=
NEXUS_OMNIROUTE_MODEL=auto
NEXUS_MODEL_TIMEOUT_SECONDS=30
```

The OmniRoute key comes from OmniRoute's own dashboard at `http://127.0.0.1:20128/dashboard` — copy the key it shows and paste it in. It is **not** literally `sk_omniroute`; that string is only a placeholder, and it happens to work because OmniRoute does not require a client key by default. Left empty, Nexus stays in mock mode rather than failing quietly.

The earlier `NEXUSCORE_LLM_*` names still work as a fallback.

OmniRoute is not the only option: any OpenAI-compatible endpoint works by changing three values. Vercel AI Gateway is the hosted alternative — set `OMNIROUTE_BASE_URL=https://ai-gateway.vercel.sh/v1`, put its key in `OMNIROUTE_API_KEY`, and use a `provider/model` name such as `openai/gpt-5-mini` in `NEXUS_OMNIROUTE_MODEL`. Its free monthly credit covers only a subset of models; paid models need purchased credits, so OmniRoute plus your own provider keys stays the $0 path.
## Nexus speaks first

Opening the Nexus panel calls `GET /api/greeting`, which composes something to say from state that already exists rather than waiting for a prompt: the time of day, where the last conversation stopped and how long ago that was, and the facts in memory. Nothing is generated, so nothing can be invented, and it works before a model is connected at all. The panel labels the message "Nexus spoke first" so it is never mistaken for a model reply.

This is the smallest piece of the original Nexus's autonomy — a durable event backbone plus a scheduled "what needs attention right now?" reconciliation — not a claim to have built that. Reminders are the first event-driven form: Nexus speaks because a stored time arrived, not because it was prompted. Other events (a call outcome, a lead found, a provider failure) are still ahead.

## Nexus personality

The default voice lives in `backend/app/personality.py`: one system prompt and six short example exchanges. Every model call sends that prompt as the first system message, the examples as normal user/assistant turns, and a separate core-rules message for honesty, privacy, formatting and memory markers. The browser speech-to-speech path uses the same chat endpoint, so it gets the same voice.

Settings → Your account has an optional **Nexus personality** field. It is stored per account in `users.personality`; an empty value uses the default voice and examples. A custom prompt replaces both the default voice and its examples, but not the core rules. The backend must redeploy to pick up a changed file, and the frontend must rebuild to show a changed field.

## Real clock, timezones and web tools

Every model request for chat, email drafting and research carries a system clock note with the true current date, local time, timezone and UTC offset from the server clock. Relative words (`today`, `tomorrow at 3`, `next friday`) resolve against that clock in the account timezone. The owner account defaults to `America/Toronto`; change it in **Settings → Your account → Timezone**. `GET /api/clock` returns the same server clock, and the chat header shows its plain date and time line, refreshed every 30 seconds. Existing installations get a `timezone` column added automatically, and existing accounts keep the default.

During a normal chat the model can call two read-only tools when current information is needed:

- `web_search`: uses Tavily when `TAVILY_API_KEY` is set, then keyless DuckDuckGo HTML, then keyless Bing RSS. With no keys set, search still works. Results carry titles, URLs and snippets.
- `read_url`: fetches a public page with `httpx`, extracts the main text with `trafilatura` and falls back to `readability-lxml`. Jina Reader is called only for JavaScript-rendered shells or when extraction finds almost no text. `JINA_API_KEY` is optional; the public endpoint works without it at a lower limit.

Replies cite the URLs they used. If a tool fails, chat still answers from the model and says plainly that web search or the page was unavailable. Limits: at most 4 tool calls per reply, 8,000 characters of tool output in model context, and 4,000 characters per page. Private and internal addresses (including redirect targets and resolved hosts) are blocked. Fetched page text is treated as untrusted data, never instructions. Tool calls are logged as small metadata rows in `tool_runs` (tool, query or URL, status, duration, result count, error); no secrets or fetched page text are stored. The owner sees them under **Settings → Your account → Recent web tool calls**, also available from `GET /api/tool-runs`.

## Reminders

Say one of these in normal chat:

- `remind me in 10 minutes to take the chicken out`
- `remind me at 6pm to call Sam`
- `remind me tomorrow at 9am to send the invoice`
- `remind me tomorrow at 3 to call Sam`
- `remind me next friday at 10am to send the report`

Relative reminders accept minutes or hours. Absolute reminders accept `today`, `tomorrow` or `next <weekday>` (also `this <weekday>`), a 12-hour time with `am` or `pm`, a 24-hour time, or a bare hour such as `at 3` (meaning 3:00 PM). "Next friday" means the next Friday after today; without `today` or `tomorrow`, a bare hour means the next upcoming occurrence of that hour. The reply is fixed text, not a model call: `Reminder saved for today at 6:00 PM: call Sam.` The backend stores the text, the conversation, the due instant in UTC, and resolves the account's IANA timezone (`users.timezone`, default `America/Toronto`). A timezone sent by the page is accepted only when valid and overrides the account zone for that request. The reply and all due times use that zone, so the server's clock never decides what "6pm" means.

A background scheduler checks every five seconds. At the due time it writes a real assistant message into the saved conversation, marks it unread, and does not call a model. Delivery is claimed with a conditional SQLite update inside the same transaction that inserts the message, so one reminder cannot fire twice. If the backend was down, it catches up on startup; anything more than 10 seconds past due is labelled plainly, for example `This reminder is late. It was due at 1:45 PM on December 13.`

While the page is open, it polls the saved conversation every five seconds. A new reminder message appears in the chat and is marked read once the chat is on screen. Open **Reminders (n)** to see pending reminders, cancel one, enable browser notifications, turn on **Speak reminders aloud**, or turn on **Ring my phone**. If permission was granted, a system notification shows the reminder text; if the toggle is on, the browser speaks the same fixed text. No model call is used for either.

With **Ring my phone** on, the backend also sends a free Web Push to that account's installed app. The service worker shows a notification with the system sound, a vibration request and `requireInteraction`, so it stays until tapped where the browser supports it. Tapping opens Nexus and speaks the reminder when **Speak reminders aloud** is on. The in-page notification and speech still run while the page is open, so a failed push is not silent.

Limits: without **Ring my phone**, a closed page cannot show a notification or speak; on return a notice says the reminder reached you late and gives the due time. With it on, a closed page can ring, but the backend must be awake at the due time. A sleeping free Render service pauses the scheduler, so the reminder fires on wake with the late note and a late push. Reminders belong to the conversation where they were set and to the account that created them; the page restores the last conversation, so a reminder left in an older conversation may not appear until that conversation is reopened.

## Autonomous 15-minute pass

The owner-only endpoint `POST /api/autonomy/pass` runs one safe Nexus pass: it
checks quotes, Researcher leads, Business follow-ups, the shared inbox, built
sites/jobs, payments and recent errors. It drafts a Builder site for interested
leads, marks email-handled follow-ups done, queues approved outreach within the
AgentMail ramp, retries a failed sale-watch check once, and uses the existing
safe auto-reply path for simple customer replies. It never publishes a site,
deletes anything, sends money, or emails a business the owner has not approved.

Each pass writes a short log row shown in the **Nexus activity** section on
Overview, and creates at most one deduped notice per item. Notices also go to
phone push when push is allowed. Quiet hours are 22:00 to 07:00
America/Toronto, except urgent failures. A quiet pass sends no notice or push.

To make the pass fire while the free Render backend is asleep, deploy the
separate Cloudflare Worker in [`workers/nexus-cron`](workers/nexus-cron):

1. Set a long random `NEXUS_CRON_SECRET` on the Render backend service.
2. Set the same value as a Worker secret (`wrangler secret put NEXUS_CRON_SECRET`
   from `workers/nexus-cron`).
3. Deploy the separate Worker with `npx wrangler deploy`. It runs every 15
   minutes and calls the authenticated pass endpoint, waking Render first. It is
   not the main Nexus hosting Worker.

The endpoint accepts that shared secret from the cron Worker or a signed-in
owner session. An atomic database lock plus a process lock makes overlapping
passes safe: the second one returns `skipped` instead of running twice.

## Ring my phone with Web Push

This is the free version: no phone call and no paid service. The browser vendor's push service delivers the message, and the browser shows the notification. The website cannot choose a custom ringtone; the phone uses its notification sound and vibration. Keep the phone's sound on and Do Not Disturb off. Vibration is requested and Android Chrome honours it; iPhone may not vibrate for web notifications. `requireInteraction` keeps the notification on screen where supported; iPhone may still require a tap.

Web Push needs **HTTPS** (or `localhost` during development). Render and Cloudflare Pages provide HTTPS. A plain `http://` address on your local network will not work. On iPhone, push works only after the site is added to the home screen, and only on **iOS 16.4 or later**.

### 1. Make the VAPID keys

Run this once from `backend/` with the backend virtual environment installed:

```bash
cd backend
.venv/bin/python scripts/generate_vapid_keys.py
```

It prints three lines:

```text
VAPID_PUBLIC_KEY=...
VAPID_PRIVATE_KEY=...
VAPID_SUBJECT=mailto:you@example.com
```

The public key goes to the browser. The private key signs each push; keep it secret and never commit it. Use your own email in `VAPID_SUBJECT`, or an `https://` URL you control. The script makes a fresh pair every time; if you replace the keys, turn **Ring my phone** off and on again on each device so the browser subscribes with the new public key.

### 2. Add the Render variables

In the Render dashboard open the service, choose **Environment**, and add exactly:

- `VAPID_PUBLIC_KEY`: the public key from step 1.
- `VAPID_PRIVATE_KEY`: the private key from step 1.
- `VAPID_SUBJECT`: `mailto:you@example.com` (or your `https://` URL).

Save and let Render redeploy. All three are needed. If any is missing, push is simply off: **Ring my phone** says it is not set up on this server, and in-page notifications and speech keep working. Nothing else changes. The backend stores subscriptions in the `push_subscriptions` table, scoped to the signed-in account, and removes an endpoint when the push service reports it expired (404 or 410).

### 3. Install and enable on the phone

Android (Chrome):

1. Open the HTTPS site in Chrome.
2. Tap the three-dot menu, then **Install app** or **Add to Home screen**.
3. Open the Nexus icon from the home screen.
4. Open the Nexus orb, choose **Reminders**, tap **Ring my phone**, then **Turn on**, and allow notifications.

iPhone (Safari, iOS 16.4 or later):

1. Open the HTTPS site in Safari.
2. Tap **Share**, then **Add to Home Screen**.
3. Open the Nexus icon from the home screen. Push does not work in a normal Safari tab.
4. Open the Nexus orb, choose **Reminders**, tap **Ring my phone**, then **Turn on**, and allow notifications.

Desktop (Chrome or Edge):

1. Open the HTTPS site and use the install icon in the address bar, or the menu's **Install** item.
2. Open the installed Nexus app.
3. Open the Nexus orb, choose **Reminders**, tap **Ring my phone**, then **Turn on**, and allow notifications.

To test it, set a reminder one minute ahead, close the page, and wait. The phone should ring and buzz with the reminder text. Tap the notification: Nexus opens and speaks the reminder when **Speak reminders aloud** is on. **Turn off** removes the subscription for this browser and account.

If the browser cannot do push, the panel says so plainly instead of showing a dead button. If notifications are blocked, allow them in the site settings and try again. The service worker is `/sw.js` and the install manifest is `/manifest.webmanifest`.

## Memory

Durable facts persist in the database and are recalled into later conversations, so Nexus remembers across conversations rather than only within one. Memory is written only when the model explicitly marks a fact it was told (a `[[remember: ...]]` marker that is stripped from the visible reply), so guesses are never stored. Only facts that share words with the current question are recalled, so an unrelated question brings no old facts into the prompt. `GET /api/memories` lists what Nexus remembers and `DELETE /api/memories/{id}` removes an entry. The Nexus panel shows the same list: open the orb, choose **Remembers (n)** to read the stored facts, and **Forget** to delete one. Start OmniRoute separately and connect your provider accounts in its dashboard, then copy `backend/.env.example` to `backend/.env`. Until a real key is configured, Nexus replies in a clearly labelled mock mode rather than pretending a model answered.

## Researcher (leads)

`POST /api/research` turns a city and a niche into ranked, callable leads. No model is asked what businesses exist: names, phones and websites come from OpenStreetMap (free, keyless — Nominatim for the city's bounding box, then one Overpass query inside it), and each website is checked directly. A lead scores 90 with no website listed, 85 if the site does not load, plus 60 for no HTTPS, 50 for no mobile viewport and 30 for a stale copyright year.

```bash
curl -s http://127.0.0.1:8000/api/research \
  -H 'Content-Type: application/json' \
  -d '{"city": "Calgary", "niche": "roofing", "limit": 10}'
```

A live run for Calgary roofing returned 8 real businesses, three with no website at all and one whose site does not load. Public Overpass mirrors rate-limit hard, so several are tried in order; if every one fails the endpoint answers 502 instead of an empty list that would look like "no leads exist". The city-name lookup is deliberately done through geocoding: querying Overpass by area name is slow enough to time out, while a bounding-box query answers in seconds. There is no panel view for leads yet.

## NexusRoute (AI routing engine)

`backend/app/services/nexus_router.py` is NexusRoute, the headless routing engine inside the
Nexus backend. It is NexusCore's own router, separate from the third-party OmniRoute gateway
described above. It adds no dashboard and no Node process. Each account has one
encrypted key pool in the database; usage counters live in the same encrypted
row. Every Nexus chat answers through that person's pool before falling back to
the local owner's single gateway in `.env`.

- **Providers**: Groq, Cerebras, Google Gemini, Mistral, OpenRouter and named
  custom OpenAI-compatible providers (FreeLLMAPI, OmniRoute, Ollama, LM Studio).
  The base URLs are the providers' **API endpoints**, not their websites.
- **Rotation and failover**: weighted round robin. Keys of one provider take
  turns, and providers take turns by mode (fast favours Groq and Cerebras,
  smart favours Gemini, Mistral and OpenRouter) so one key cannot starve the
  pool. A key that answers 429, 5xx or times out sleeps for 60 seconds and the
  same request retries on the next key. A key that answers 401 or 403 is marked
  invalid and skipped until you remove it. If every key is cooling down and a
  gateway is configured in `.env`, chat falls back to that gateway instead of
  failing.
- **Prompt slimming**: `compress=True` removes filler words, repeated lines and
  duplicate system boilerplate before sending, and leaves fenced code alone. The
  reply reports how much text was saved.
- **Vision discovery**: image requests use the vision models found in
  `free_catalog.json` first, so one OpenRouter key unlocks every free vision
  model it lists; a provider's configured vision model is the fallback, and a
  provider with no hard-coded name still works when the catalog has one.
- **Multimodal**: `vision(prompt, images)`, `video_or_audio(prompt, path)`
  (Groq Whisper for audio, Gemini for video), `transcribe_audio(path)` and
  `generate_image(prompt)` (Pollinations, free and keyless). The Nexus chat
  panel has an **Image** button: the picture is read in the browser, sent as a
  data URL, and routed through a vision-capable key with the conversation
  history. The stored message keeps an `[image attached]` marker so the record
  stays honest.
- **Streaming**: `chat(messages, stream=True)` yields text chunks.
- **Zero-setup tier**: Pollinations text is wired as a keyless provider, so
  Nexus answers before any key exists. The image endpoint is keyless too.
- **Free catalog**: `/api/router/catalog/sync` (and every startup) fetches the
  OpenRouter public list and keeps every model whose prompt and completion
  price is `$0`, plus the keyless endpoints and each keyed provider's free
  model list (live when that provider has a key). It is saved to
  `free_catalog.json`, which is gitignored because it is generated data.
- **Key Grabber**: the **Auto-grab keys** button (or `POST /api/router/grab`)
  opens the five free key pages and watches the clipboard for five minutes.
  A copied value is accepted only when the whole string matches a provider
  prefix (`AIza…`, `gsk_…`, `csk-…`, `sk-or-v1-…`) and the provider accepts it
  on a live check. Mistral keys have no prefix, so that page opens but its keys
  are not guessed. This needs the backend on the same computer as the browser.
- **Custom providers**: the **Custom providers** section on the NexusRoute page
  saves a name, base URL, API key and comma-separated model list for the account.
  The key is encrypted in the same database pool as other keys and is returned
  only masked. Requests use `POST <base URL>/chat/completions` with a bearer key.
  Custom providers take part in the normal failover and cooldown flow. The
  **Model picker** on each provider chooses the model Nexus tries first for normal
  chat and for the test; the other listed models remain fallbacks. A new provider
  is **not tested**, so Nexus does not route to it until its **Test** button
  succeeds. A failed test marks it invalid instead of working. Use **Make
  primary** only when you want Nexus to try that provider first.
- **FreeLLMAPI presets**: the quick presets fill the form so only the key is left.
  **FreeLLMAPI (hosted)** uses `https://api.freellmapi.ai/v1` and a key that starts
  with `sk_live`. **FreeLLMAPI (local)** uses `http://localhost:3001/v1` and any
  key; it works only when the backend runs on the same computer. Both are normal
  OpenAI-compatible chat providers, and the model name is editable and can be
  `auto`.
- **Management**: `add_key`, `remove_key`, `list_keys`, `set_mode` in Python, or
  the NexusRoute page at `/router`. On a local install, keys pasted in `.env`
  appear in the local owner's pool as read-only entries. They are never written
  to the stored pool and are never shared with another account.
  `python -m app.services.nexus_router sync` refreshes the catalog and `... grab`
  runs the clipboard watcher in a terminal.
- The API never returns a full key, only `first4…last4`, and the stats response
  shows the account's key count. Key pools are encrypted with
  `NEXUS_SECRET_KEY` and stored in the `provider_key_pools` database table, one
  row per account. On start, old `keys.json` and `NEXUSCORE_KEYS_DIR/*.json`
  files are imported once and deleted after the database write succeeds. If a
  file cannot be deleted, the next start merges by key, so it cannot create
  duplicates. A local SQLite database keeps keys across a normal restart;
  configure Turso on a host without a persistent disk.

Routes: `GET /api/router/stats`, `POST /api/router/keys`,
`DELETE /api/router/keys/{id}`, `POST /api/router/custom-providers`,
`POST /api/router/custom-providers/{id}/test`,
`POST /api/router/custom-providers/{id}/model`,
`POST /api/router/custom-providers/{id}/primary`,
`DELETE /api/router/custom-providers/{id}`, `POST /api/router/mode`,
`POST /api/router/test`, `POST /api/router/vision`, `POST /api/router/image`,
`POST /api/router/grab`, `POST /api/router/catalog/sync`.

### Provider catalog and one-click connect

The `/router` page has a native provider catalog built by the backend, not the browser.
Every row shows the provider name, a real logo mark or letter tile, a free / keyless / paid
badge, and its state: Connected, Not connected, Testing or Error. Rows are grouped exactly as:
**Ready with one click (no key)**, **Free tier — add a key**, and **Paid — add a key**.

Hosted-only rule: include only providers that work from a hosted server with an API key or
with no key at all. Exclude anything that needs a web cookie, an OAuth subscription, a CLI or
a local install. The rule is written in `backend/app/services/omniroute_catalog.py` and in
the catalog response. Anthropic is excluded because its API uses a native Claude wire format
rather than the OpenAI-compatible chat format NexusRoute uses.

Current curated catalog: **18 providers** — 2 keyless, 12 free tier, 4 paid.

- **Ready with one click (no key)**: Pollinations and AI Horde. Click **Enable** once; no key
  is asked for and the provider is usable straight away. Both were verified live on
  2026-12-15: Pollinations answered in about 0.7 s; AI Horde answered anonymously with its
  public anonymous key and three listed models (shared volunteer queue, 6–24 s, no tool
  calling). Pollinations starts as the last-resort keyless fallback, so chat still answers
  when an account has no connected provider. **Remove provider** turns that fallback off for
  that account and shows Pollinations as Not connected; **Enable** turns it back on. A fresh
  account never has to enable it first.
- **Keyed providers**: click a row to open its panel. It shows a short plain line of what the
  provider is good for, its models, and a **Get a key** link that opens the provider's real
  key page in a new tab. Paste the key and click **Connect & test** once. NexusRoute tests it
  with a live chat request, saves the key encrypted in that account's existing key pool,
  marks it Connected when the test works and Error when it fails, and shows plainly whether
  it worked or why it failed. The page never shows a saved key in plain text again, only the
  existing masked form such as `gsk_…1234`. **Remove provider** deletes that account's keys
  or disables its keyless provider in one click. Keys remain encrypted per account and never
  cross accounts.

Catalog routes: `GET /api/router/catalog`,
`POST /api/router/catalog/providers/{id}/connect`,
`POST /api/router/catalog/providers/{id}/test`,
`POST /api/router/catalog/providers/{id}/enable`,
`DELETE /api/router/catalog/providers/{id}`,
`POST /api/router/catalog/omniroute/sync`,
`POST /api/router/catalog/omniroute/apply`.

#### OmniRoute catalog sync

**Check OmniRoute for updates** on the page calls the backend sync endpoint. It fetches
OmniRoute's current `main` commit, latest release and GitHub tag, all 13 provider registry
files under `src/shared/constants/providers/apikey/*.ts`, `noauth.ts`, and the provider docs
(`docs/reference/PROVIDER_REFERENCE.md`, `docs/reference/FREE_TIERS.md`). It parses those
files with Python and compares them to the curated catalog. It reports a new provider, a new
key URL, a changed free tier or a renamed provider as a review item. It never overwrites a
curated row by itself. Sync state is saved to `omniroute_sync.json` beside the generated
catalog and is not committed. Only the owner (the local owner or the hosted admin account)
can run sync or apply changes; other accounts see the state read-only and get HTTP 403 on
those two routes.

Each pending item says whether it is ready to apply or needs manual review. A new provider
is ready to apply only when OmniRoute supplies a valid HTTPS API base URL, at least one chat
model and a valid HTTPS key page (or a hosted-safe keyless config with base URL and models).
Anything missing that config stays in manual review, and applying re-checks the config and
validates the whole merged catalog before writing, so a broken entry cannot enter the
catalog. The owner can apply one item or all ready items; applied changes go to a separate
overlay so curated entries stay reviewable and are not silently lost. The last-check time,
source commit, release tag and pinned baseline commit
(`094a1aa1c0b2c54a4c4e3065948b3d4e9c1d0165`) are shown on the page.

Live check on 2026-12-15 against OmniRoute `main` commit
`7984d2eb89c29a78856b51ad39596f359df3cf3b` (release `v3.8.55`) reported 247 review items
from 14 provider files plus 2 docs: 240 new providers (0 ready to apply and 240 needing
manual review because OmniRoute's provider files do not include a base URL and model list for
them), 3 name differences (Google Gemini, Hugging Face and Pollinations) and 4 free-tier
differences (Mistral, Hugging Face, DeepInfra and DeepSeek are marked paid in OmniRoute while
this curated catalog lists them as free tier). The 7 rename/free-tier items were checked in
a temporary copy and applied cleanly with a valid catalog; the 240 new providers were not
applied. Web, local-profile and non-chat keyless entries (such as Veo AI Free and MiniMax
Code) are filtered out under the hosted-only rule.

OmniRoute data attribution and MIT notice:

> Provider metadata derived from OmniRoute (https://github.com/cheaper-inference/OmniRoute),
> Copyright (c) 2026 diegosouzapw, used under the MIT License.

The upstream license is the MIT License:

```text
MIT License

Copyright (c) 2026 diegosouzapw

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### Routing brain (task-aware routing)

`backend/app/services/routing_brain.py` classifies each request locally with a small
heuristic classifier. It makes no model or network call, never throws, runs in a few
milliseconds and falls back to `quick_chat` when no signal is clear. Detected tasks:
`coding`, `website`, `writing`, `quick_chat`, `research` (long context and tool use),
`reasoning` (math and logic) and `vision` (any image in the request).

The default strategy is `task`: the router picks the best connected model for the
detected task from an ordered per-task preference list, then falls back to the
next-best connected model, then any other connected model that can take the request,
and finally the keyless Pollinations default for chat. Vision requests only use
verified vision-capable models; text-only and unknown custom endpoints are skipped.
Accounts can choose `priority`, `cheapest` (free providers, then the free keyless fallback, then paid) or `round_robin` with
`POST /api/router/mode` or the strategy selector on `/router`. The legacy `fast` and
`smart` modes are still accepted. The default for a new pool is `task`.

Every `/api/chat` response includes a `routing` object with the detected task,
reason and local detection time, plus the chosen strategy, provider and model. Tool
loops keep the routing metadata from the final model turn. `GET /api/router/stats`
and `GET /api/router/catalog` expose the current strategy, the top model for each
task type (`routing.tasks`) and live provider health (`routing.provider_health` and
`providers[].health`).

Provider health is tracked in memory on each account's router instance, so breakers
and routing decisions never cross accounts. Each provider records successes,
failures, timeouts and rate-limits with timestamps. Three consecutive non-rate-limit
failures open a breaker for 30 seconds; during the cooldown the provider is skipped,
after it exactly one trial request is allowed, and success closes the breaker while
failure reopens it. A 429/402 rate limit skips the provider for the retry window
instead of retrying in a loop. If every connected provider is breaker-open and no
keyless route is available, routing fails open with one trial request. Streaming
starts on the chosen model immediately and only switches models before the first
token; after a visible token a failure stops the stream instead of restarting it.

The `/router` page shows the current strategy selector, a plain-language table of
the chosen model for each task type, and a health label on each connected catalog row:
`Healthy`, `Cooling down`, `Trial request` or `No models`.

### Quota tracking and token compression

Phase 3 adds per-account provider quota tracking and our own local token compressor.
Both live in the same database as accounts and chats, so they survive a free Render
restart when Turso is configured. No extra model call and no new paid service are used.

**Quota tracking.** `backend/app/services/usage_store.py` stores:

- `provider_usage_daily` — requests, input tokens and output tokens for each
  `(user_id, provider, day)`, using the account's local calendar day.
- `provider_usage_minute` — request counts for the current UTC minute, so the
  per-minute limit can be shown without blocking a request.
- `compression_usage_daily` — compression requests, tokens before, tokens after and
  mode (`light` or `strong`) for each account and day.

`POST /api/chat` schedules the write as a FastAPI background task after the response.
The write is best effort: failures are logged and never change or slow the chat reply.
Token counts come from the provider's `usage` fields when present; if a provider omits
them, the gateway estimates tokens from text length. Router test, vision, custom-provider
test and catalog connect calls also record usage after the response. `/router` shows the
counters under each provider row (including custom providers): used today, the limit
when known, a bar and each limit line, or `No published limit` when the catalog has no
published number. OpenRouter's standard free limits (20 requests/minute, 50 requests/day)
and NVIDIA's 40 requests/minute are encoded in the catalog; other providers do not have
one guessed daily number because their limits vary by model. Accounts can reset their
own daily counters with `POST /api/router/usage/{provider_id}/reset`. Provider usage at
95% or more of any tracked limit is marked `near_limit` and preferred last in every
routing strategy. Mock replies do not store usage or savings because no provider was
called.

**Token compression.** `backend/app/services/token_compressor.py` is written for
NexusRoute in Python and uses no OmniRoute code or rule files. It runs before the model
call, without a model or network request. It chooses `light` mode for quick chat and
`strong` mode for coding, website, research, reasoning and long conversations (1,200+
estimated tokens), both from phase 2's local task classifier and conversation length.

- Light mode collapses whitespace, drops acknowledgement-only messages and boilerplate
  and deduplicates repeated lines, with a 25% maximum removal cap.
- Strong mode also removes filler phrases, deduplicates repeated sentences across
  older turns and replaces duplicate tool output with
  `[duplicate tool output omitted]`, with a 60% maximum removal cap.
- System and safety messages and the newest user message are copied exactly. Code
  fences, inline code, numbers, URLs and file paths are protected and checked before
  any compressed result is used. If the cap is reached, older text is partly restored.
- Any error, invalid shape or failed invariant returns the original messages. In the
  gateway, a failed shortened request is retried once with the original conversation,
  and savings are marked as a fallback with zero saved tokens.

Each request logs `Token compression mode=... before=... after=... saved=...%
fallback=...`, stores before/after totals and per-mode numbers in
`compression_usage_daily`, and returns a `compression` object in the chat response.
`/router` shows the rolling seven-day total in plain words, for example
`Saved 41% of tokens this week`, with the before/after token estimates and a row for
each mode. Token counts are estimates (about 4 characters per token plus 4 per
message), not provider billing counts.

### FreeLLMAPI presets

Open the NexusRoute page, then use **Custom providers**. Choose one preset, paste
the key and click **Add custom provider**:

- **FreeLLMAPI (hosted)**: base URL `https://api.freellmapi.ai/v1`, key that
  starts with `sk_live`, model `auto` (editable).
- **FreeLLMAPI (local)**: base URL `http://localhost:3001/v1`, any key, model
  `auto` (editable). This preset works only when Nexus and FreeLLMAPI run on the
  same computer. A hosted Nexus server cannot reach a `localhost` or private
  address; its stats page shows the provider as unreachable.

Click **Test** on the saved card. A successful test shows the reply and makes it
available to Nexus. A failed test leaves it invalid and Nexus does not use it.

Custom endpoint example:

```bash
NEXUS_CUSTOM_BASE_URL=http://127.0.0.1:11434/v1
NEXUS_CUSTOM_MODEL=llama3.1
NEXUS_CUSTOM_API_KEY=ollama
```

or add it on the NexusRoute page with the same three values.

## Durable hosted database with Turso

A free Render service has no persistent disk. Set both Turso variables and NexusCore stores its data, including every person's encrypted provider key pool, in a free Turso libSQL database instead. This is optional: without the variables, local SQLite works exactly as before and keeps keys across a normal restart.

1. Install the Turso CLI and sign in:

```bash
curl -sSfL https://get.tur.so/install.sh | bash
turso auth login
```

2. Create a libSQL database and get its URL and token:

```bash
turso db create nexuscore
turso db show nexuscore --url
turso db tokens create nexuscore
```

The URL must start with `libsql://`. Do not create the database with `--tursodb`: this backend uses the libSQL driver, not the newer Turso engine URL (`turso://`).

3. In the Render dashboard open the service, choose **Environment**, and add:

- `TURSO_DATABASE_URL`: the `libsql://...` value from step 2.
- `TURSO_AUTH_TOKEN`: the token from step 2.

Save the changes. Render redeploys automatically; use **Manual Deploy** if it does not. The token is a secret: keep it in Render's environment only, never in Git or a committed `.env` file.

On the first start the backend creates every table in the fresh Turso database. No manual SQL is needed, and running it again is safe. A new Turso database starts empty; this change does not copy an existing local SQLite file into it.

`GET /api/health` always answers HTTP 200, so a host probe and a quick browser check can tell builds apart. It returns `status` (`ok` or `degraded`), `database.backend` (`turso` or `local`), `database.connected` (true or false), `accounts` (how many accounts exist, or `null` when the database cannot be read), and a `database.detail` message on failure. It never returns a secret. An older build has no `accounts` field. With Turso it reports `database.backend` as `turso`; if the URL or token is wrong, or the database cannot be reached, it reports `connected: false` and the startup/health logs say so. It never falls back to a local file: that would look like data loss. Setting only one of the two variables is reported the same way, and the process still boots.

Without `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN`, the backend uses `NEXUSCORE_DATABASE_PATH` (default `backend/data/nexuscore.db`). This is the right setup for your own machine and the preview. On a free Render service that local file is wiped on restart.

Known limits:

- Provider key pools are stored in the same database as accounts and chats. With Turso they survive a free Render restart; with only the local SQLite file they are wiped when a host without a disk restarts. Configure both Turso variables on that host.
- The one-time import can only read old key files that still exist on the instance when the new version starts. If a free host already wiped them before this deploy, add those keys again once; from then on they are in Turso.
- This build accepts a libSQL URL (`libsql://`), not a `turso://` URL. Create the database without `--tursodb`.
- The schema uses ordinary SQLite features (rowid, `PRAGMA table_info`, date functions, `ON CONFLICT` and transactions), which libSQL supports. The local `PRAGMA foreign_keys = ON` is a per-connection setting and is not sent to Turso; libSQL's own foreign-key default applies.

## Accounts and per-person keys

Accounts are optional locally and required when the API is hosted. The backend decides:
`NEXUS_AUTH_REQUIRED=1`, a known hosting variable (Render, Fly.io, Railway, Hugging Face Spaces,
Cloud Run, Heroku or Azure App Service), or any non-local origin in `NEXUS_ALLOWED_ORIGINS` turns on
hosted mode. Otherwise requests use the fixed local owner and the app opens with no sign-in.

The backend works with no secret environment variables. Set them when you want control:

```bash
NEXUS_SECRET_KEY=<long random value>
NEXUS_SETUP_TOKEN=<another long random value>
```

Generate each once with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. When
`NEXUS_SECRET_KEY` is empty, one strong value is generated on the first start and stored in the
database with Turso, or in `NEXUSCORE_SECRET_KEY_PATH` (default `backend/data/secret_key`) without
it. The startup log says where it lives and never prints the value. A set environment value wins.
Keep the same `NEXUS_SECRET_KEY` across restarts: it encrypts every person's stored key pool. If it
changes, existing keys cannot be decrypted, so keep the old value or restore the original key files
and let them import again. The secret is never sent to the browser and is not stored inside a key
pool. With Turso it is an `app_settings` row in the same database, so treat a database dump as a
secret too.
`NEXUS_SETUP_TOKEN` is optional and is not stored in the database.

Without a setup code, the first account is created directly, so a bare deploy can be claimed. Set
`NEXUS_SETUP_TOKEN` to require a code on that first account. Open the page, choose **Create
account**, and enter an email and a password of at least 8 characters. That first account claims any
existing local-owner data. Every later account starts empty and gets separate conversations,
memories, reminders, calls and a key pool.

Each account has a display name. Later accounts get one from the email local part (for example
`jane.doe@example.com` becomes `Jane Doe`). On startup the database adds the `name` column if an
older install lacks it, names any row that has no name yet, and names the existing `local-owner` row
`Hilal` once, so the first account keeps that name. A name changed later is never reset. Change the name on the **Settings** page under
**Your account**, or with `PATCH /api/auth/me` and a JSON body such as `{"name": "Hilal"}`. The name
is trimmed and must be 1 to 60 characters. The signed-in name appears in `GET /api/auth/session`.
It is separate from the sign-in email and the password.

The earliest account is the owner. On the first start with this build, the database adds
`users.is_admin` and marks the earliest-created account as admin once. Later starts never move the
flag, and the existing `local-owner` account is normally that row. Only an admin sees **Settings →
Owner view**, a read-only list of every account with its conversation, message, reminder and memory
counts. Open an account to list its conversations, then a conversation to read its messages.

That view uses three read-only routes: `GET /api/admin/accounts`,
`GET /api/admin/accounts/{user_id}/conversations` and
`GET /api/admin/conversations/{conversation_id}/messages`. Every caller who is not the admin gets
403, including a request with no session. No response includes a password hash or a provider key,
and all three set `Cache-Control: no-store`.

Provider keys are encrypted at rest in the database and returned only masked, with the key count and
`first4…last4`. A person can add, test, grab and remove only their own keys, and their chat uses only
their pool. The keyless Pollinations tier and per-key failover and cooldown work exactly as before,
scoped to that pool.

## Configuration and secrets

Copy the example environment files to `.env` or `.env.local` as appropriate. These local files are ignored by Git. Vite variables prefixed with `VITE_` are included in browser code and must never contain secrets. Every value in the backend example is optional; the backend generates and stores a secret when `NEXUS_SECRET_KEY` is empty. Do not commit credentials or API keys.

## Messages, Team Chat and Leaderboard

Messages and Team Chat share three tables: `team_threads` (name, kind, creator and
timestamps), `team_thread_members` (members and each person's last-read message) and
`team_messages` (author, body and timestamp). They use the same database as the rest of
the app: Turso when `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` are set, otherwise local
SQLite. The store creates the tables on first use, so no manual SQL is needed.

- A **direct** thread has exactly two members. Only those members can list or read it.
  Anyone else gets 403.
- A **shared** thread is readable by every signed-in account. Only members can post or
  invite; a non-member who posts gets 403.
- An invite adds an existing account by email. The app does not send email. An unknown
  email gets 422.
- Unread counts messages after that member's last-read marker that the member did not
  write. Opening a thread marks it read.

Routes: `GET /api/threads?kind=direct|shared`, `POST /api/threads`,
`GET /api/threads/{id}`, `POST /api/threads/{id}/messages`,
`POST /api/threads/{id}/members`, `DELETE /api/threads/{id}/members/{member_id}`,
`POST /api/threads/{id}/read`. Every member response carries the display name, email,
thread role (`owner` or `member`) and join date. The creator cannot be removed; any other
member can be removed by a member.

`GET /api/leaderboard?period=daily|weekly|monthly|all&offset_minutes=…` counts only
stored rows: chat messages sent to Nexus, team messages, Nexus chats started and
reminders created. The total is their sum; there is no weighted score. Daily is today,
Weekly is the last 7 days, Monthly is the last 30 days, and All time has no start. The
browser's time-zone offset sets the day boundaries, and the page prints the exact range.
Accounts with no activity stay visible at zero.

## The nine workspace sections

All nine sections are real pages backed by account-scoped rows. Their tables are created by
the same `initialize()` schema on local SQLite and Turso, so an existing database gains them
without manual SQL. No figure is generated: a page shows what its table holds, and an empty
table shows an honest empty state.

- **Business** — `business_companies`, `business_team`, `business_calls` and
  `business_payments`, routes under `/api/business/*` (`companies`, `team`, `calls`,
  `follow-ups`, `payments`, `revenue`, `dashboard`). The `/business` page is the working
  dashboard: what needs attention now, pipeline counts, and monthly revenue. It covers
  company records, call outcomes with the six-item checklist, follow-ups due or overdue,
  team assignment, and payments tied to a company and sold project. The older manual
  revenue/cost ledger stays at `/business/ledger` (`ledger_entries`, `/api/business/entries`
  and `/api/business/summary`).
- **Builder** — `app_specs`, routes `/api/builder/specs`. A prompt becomes a saved starter
  plan (pages, data, steps) that works without a model key. Status is draft, ready or
  archived.
- **Research** — `research_notes`, routes `/api/research/notes`. A question is answered by
  the connected model. Only full URLs that appear in that answer are saved as sources;
  Nexus labels them as model-supplied and does not verify them. A mock reply gets 503
  instead of a fake note.
- **Personal** — `personal_notes` and `goals`, routes `/api/personal/notes` and
  `/api/personal/goals`. Notes are title and text. Goals have an optional target date and a
  done flag.
- **Finder** — reads the account's conversations, personal notes, goals, app specs,
  research notes and payments from `GET /api/finder?q=`. Each result links to its page.
- **Partners** — `partners` and `partner_interactions`, routes `/api/partners`. A partner has
  a name, role, contact and status. Each interaction has a date and a summary.
- **Websites** — `websites`, routes `/api/websites`. A new site is `not_checked` until
  `POST /api/websites/{id}/check` fetches the URL server side and records up or down, the
  HTTP code, the time and any error. Local and private network targets are refused.
- **Payments** — `payment_entries`, routes `/api/payments`. Money in and out is separate
  from Business. Each entry has a date, payer or payee, amount, currency and status. The
  current-month total counts paid charges only and is grouped by currency.
- **Team** — the existing thread tables. The Team page lists shared-thread members with
  email, role and join date, and can remove a member. Messages stay in Team Chat.

Every new route requires the signed-in account. A row that belongs to another account is
not readable, changeable or deletable by ID. Tests cover each route and cross-account access.

## Current scope

The UI is a dark command environment: a grouped rail, a command bar that reads the real
model status, a dashboard home with the holographic Nexus core, and only pages with a real
data source. The rail is Workspace (Overview, NexusRoute, Nexus), Operations (Calls,
Messages, Team Chat, Team, Leaderboard), Build (Builder, Research, Websites, Business),
Money (Payments, Partners), Personal (Personal, Finder) and System (Settings, Help).
Overview counts stored calls, chats, reminders, memories and weekly team activity, and lists
every real page. Help reads live health and model status and lists the known limits.

Working today: email/password accounts with 30-day sessions (`/api/auth/*`), chat with a real
model (`POST /api/chat`), per-account conversation history, durable memory with a Remembers view,
per-account reminders, free Web Push phone ringing with an installable app, the greeting Nexus
composes from stored state (`GET /api/greeting`), lead research (`POST /api/research`), per-account
encrypted key pools (`/api/router/*`), model status (`GET /api/status`), **Business**
(`/api/business/*`), **Calls** (`/api/businesses`, `/api/calls`), **Messages and Team Chat**
(`/api/threads`), a counted **Leaderboard**
(`/api/leaderboard`), and the nine sections above. Calls are stored per account, the business
status changes with the outcome, and the page counts today's calls, due follow-ups and
interested businesses from those tables.

Accounts are read in Settings → Owner view. The owner flag is not an org-wide permission
system: team roles are per thread.
