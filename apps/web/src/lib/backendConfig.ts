// The live NexusCore backends. Frontend builds target the Railway host by
// default; Render is retired and must never come back as a fallback.
export const RAILWAY_BACKEND_URL =
  'https://nexus-backend-production-893e2b23.up.railway.app'

// The Tailscale Funnel link of the laptop deployment (Caddy on :8080).
export const TAILSCALE_BACKEND_URL =
  'https://desktop-ldm1bt6.tailed28fe.ts.net'

// The only hosts an explicit VITE_API_BASE_URL may point at.
export const ALLOWED_BACKEND_ORIGINS = [
  RAILWAY_BACKEND_URL,
  TAILSCALE_BACKEND_URL,
] as const

// Values that mean "call /api on the page's own origin", so Caddy on the site
// host can proxy it to the backend.
const SAME_ORIGIN_TOKENS = new Set(['same-origin', 'same-origin/', '/'])

const ALLOWED_HINT = `${RAILWAY_BACKEND_URL} or ${TAILSCALE_BACKEND_URL}, or same-origin to call /api on the page host`

export function normalizeApiBaseUrl(raw: string | null | undefined): string {
  return typeof raw === 'string' ? raw.trim().replace(/\/+$/, '') : ''
}

/**
 * Resolve the API base for a production build.
 *
 * Missing or blank env defaults to the Railway backend. "same-origin" or "/"
 * gives an empty base, so every request is relative to the page host. Any
 * other host (the dead Render host, localhost, a random domain) stops the
 * build loudly, as do http, credentials, ports and paths.
 */
export function resolveBuildApiBaseUrl(raw: string | null | undefined): string {
  const trimmed = typeof raw === 'string' ? raw.trim() : ''
  if (SAME_ORIGIN_TOKENS.has(trimmed.toLowerCase())) return ''
  const normalized = normalizeApiBaseUrl(raw)
  const candidate = normalized || RAILWAY_BACKEND_URL
  let parsed: URL
  try {
    parsed = new URL(candidate)
  } catch {
    throw new Error(
      `Refusing to build: VITE_API_BASE_URL "${candidate}" is not a valid URL. Use ${ALLOWED_HINT}.`,
    )
  }
  if (parsed.protocol !== 'https:') {
    throw new Error(
      `Refusing to build: VITE_API_BASE_URL "${candidate}" must use https. Use ${ALLOWED_HINT}.`,
    )
  }
  if (parsed.username || parsed.password) {
    throw new Error(
      `Refusing to build: VITE_API_BASE_URL "${candidate}" must not contain credentials.`,
    )
  }
  const match = ALLOWED_BACKEND_ORIGINS.find(
    (origin) => new URL(origin).hostname === parsed.hostname.toLowerCase(),
  )
  if (!match) {
    throw new Error(
      `Refusing to build: VITE_API_BASE_URL "${candidate}" points at a host that is not an allowed backend. ` +
        `Allowed backends: ${ALLOWED_HINT}.`,
    )
  }
  if (parsed.port || parsed.pathname !== '/' || parsed.search || parsed.hash) {
    throw new Error(
      `Refusing to build: VITE_API_BASE_URL "${candidate}" must be the backend origin only, with no path, port, query or hash. Use ${ALLOWED_HINT}.`,
    )
  }
  return match
}
