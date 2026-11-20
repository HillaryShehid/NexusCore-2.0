# NexusCore 2.0

NexusCore 2.0 is a clean rebuild of an intelligent business operating system. This repository currently contains the frontend and backend foundation plus a working chat loop; real model integrations are not connected yet, so Nexus replies in a clearly labelled mock mode.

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

OmniRoute is the default model gateway. Nexus calls it through an OpenAI-compatible endpoint, so OmniRoute handles provider choice and fallback while Nexus keeps identity, memory and conversation state. The backend uses **OmniRoute's own variable names**, so a single `.env` serves both projects:

```bash
OMNIROUTE_BASE_URL=http://127.0.0.1:20128/v1
OMNIROUTE_API_KEY=sk_omniroute
NEXUS_OMNIROUTE_MODEL=auto
NEXUS_MODEL_TIMEOUT_SECONDS=30
```

The earlier `NEXUSCORE_LLM_*` names still work as a fallback.

## Memory

Durable facts persist in SQLite and are recalled into later conversations, so Nexus remembers across conversations rather than only within one. Memory is written only when the model explicitly marks a fact it was told (a `[[remember: ...]]` marker that is stripped from the visible reply), so guesses are never stored. `GET /api/memories` lists what Nexus remembers and `DELETE /api/memories/{id}` removes an entry. Start OmniRoute separately and connect your provider accounts in its dashboard, then copy `backend/.env.example` to `backend/.env`. Until a real key is configured, Nexus replies in a clearly labelled mock mode rather than pretending a model answered.

## Configuration and secrets

Copy the example environment files to `.env` or `.env.local` as appropriate. These local files are ignored by Git. Vite variables prefixed with `VITE_` are included in browser code and must never contain secrets. The backend example contains only non-secret application settings. Do not commit credentials or API keys.

## Current scope

The responsive dark command-center UI includes client-side routes for Overview (`/`), Business (`/business`), Builder (`/builder`), Research (`/research`), and Personal (`/personal`). Sidebar navigation, the Overview capability cards, the NexusCore logo, and browser history navigate between these pages. The section pages and navigation are implemented; their business, builder, research, and personal workflows remain planned. The backend provides a health check, conversation persistence in SQLite, and chat endpoints (`POST /api/chat`, `GET /api/conversations`). The floating Nexus panel sends a message, displays the reply, and reloads its conversation after a restart. Until `NEXUSCORE_LLM_API_KEY` is set to a real provider key, replies are stored and labelled as placeholders rather than model output. Streaming, tools, and provider routing remain future work as described in [docs/BLUEPRINT.md](docs/BLUEPRINT.md).
