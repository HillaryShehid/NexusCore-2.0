# NexusCore 2.0

NexusCore 2.0 is a clean rebuild of an intelligent business operating system. This repository contains the frontend and backend foundation plus a working chat loop with durable memory, a greeting Nexus composes before being asked, and lead research. A real model answers when an endpoint is configured (see Model gateway); with none configured Nexus replies in a clearly labelled mock mode rather than pretending.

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

## Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
cp .env.example .env
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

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

This is the smallest piece of the original Nexus's autonomy — a durable event backbone plus a scheduled "what needs attention right now?" reconciliation — not a claim to have built that. Speaking because something happened (a call outcome, a lead found, a provider failure) is still ahead; for now Nexus speaks because it knows something.

## Memory

Durable facts persist in SQLite and are recalled into later conversations, so Nexus remembers across conversations rather than only within one. Memory is written only when the model explicitly marks a fact it was told (a `[[remember: ...]]` marker that is stripped from the visible reply), so guesses are never stored. Only facts that share words with the current question are recalled, so an unrelated question brings no old facts into the prompt. `GET /api/memories` lists what Nexus remembers and `DELETE /api/memories/{id}` removes an entry. The Nexus panel shows the same list: open the orb, choose **Remembers (n)** to read the stored facts, and **Forget** to delete one. Start OmniRoute separately and connect your provider accounts in its dashboard, then copy `backend/.env.example` to `backend/.env`. Until a real key is configured, Nexus replies in a clearly labelled mock mode rather than pretending a model answered.

## Researcher (leads)

`POST /api/research` turns a city and a niche into ranked, callable leads. No model is asked what businesses exist: names, phones and websites come from OpenStreetMap (free, keyless — Nominatim for the city's bounding box, then one Overpass query inside it), and each website is checked directly. A lead scores 90 with no website listed, 85 if the site does not load, plus 60 for no HTTPS, 50 for no mobile viewport and 30 for a stale copyright year.

```bash
curl -s http://127.0.0.1:8000/api/research \
  -H 'Content-Type: application/json' \
  -d '{"city": "Calgary", "niche": "roofing", "limit": 10}'
```

A live run for Calgary roofing returned 8 real businesses, three with no website at all and one whose site does not load. Public Overpass mirrors rate-limit hard, so several are tried in order; if every one fails the endpoint answers 502 instead of an empty list that would look like "no leads exist". The city-name lookup is deliberately done through geocoding: querying Overpass by area name is slow enough to time out, while a bounding-box query answers in seconds. There is no panel view for leads yet.

## Router and key pool

Nexus rotates through free provider keys instead of relying on one key. The pool
lives in `keys.json` (gitignored, readable only by you) and is managed on the
Router page at `/router`.

- Providers: Groq, Cerebras, Google Gemini, Mistral and OpenRouter. The base
  URLs in `app/services/key_router.py` are the providers' **API endpoints**, not
  their websites: a key pointed at `groq.com` can never work.
- Fastest mode tries Groq, then Cerebras. Smartest mode tries Gemini, then
  Mistral, then OpenRouter.
- A key that answers 429 sleeps for 60 seconds. A key that answers 401 or 403 is
  marked invalid and skipped until you remove it.
- When the pool has a usable key it answers before the single gateway in `.env`.
  With an empty pool, the `.env` gateway still answers.
- The API never returns a full key, only `first4…last4`. Set the file location
  with `NEXUSCORE_KEYS_PATH`.

Routes: `GET /api/router/stats`, `POST /api/router/keys`,
`DELETE /api/router/keys/{id}`, `POST /api/router/mode`, `POST /api/router/test`.

## Configuration and secrets

Copy the example environment files to `.env` or `.env.local` as appropriate. These local files are ignored by Git. Vite variables prefixed with `VITE_` are included in browser code and must never contain secrets. The backend example contains only non-secret application settings. Do not commit credentials or API keys.

## Current scope

The responsive dark command-center UI includes client-side routes for Overview (`/`), Business (`/business`), Builder (`/builder`), Research (`/research`), and Personal (`/personal`). Sidebar navigation, the Overview capability cards, the NexusCore logo, and browser history navigate between these pages. The section pages and navigation are implemented; their business, builder, research, and personal workflows remain planned. The backend provides a health check, conversation persistence in SQLite, durable memory, chat endpoints (`POST /api/chat`, `GET /api/conversations`) and lead research (`POST /api/research`). The floating Nexus panel sends a message, displays the reply, reloads its conversation after a restart, and has a **Remembers** view listing every stored fact with a Forget button. Until `OMNIROUTE_API_KEY` is set to a real key, replies are stored and labelled as placeholders rather than model output, and nothing is written to memory. Leads are API-only so far: there is no UI for them. Streaming, tools, and provider routing remain future work as described in [docs/BLUEPRINT.md](docs/BLUEPRINT.md).
