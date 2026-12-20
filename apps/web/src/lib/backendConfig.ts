// The one live NexusCore backend. Frontend builds must target this Railway
// host; Render is retired and must never come back as a fallback.
export const RAILWAY_BACKEND_URL =
  'https://nexus-backend-production-893e2b23.up.railway.app'

export function normalizeApiBaseUrl(raw: string | null | undefined): string {
  return typeof raw === 'string' ? raw.trim().replace(/\/+$/, '') : ''
}

/**
 * Resolve the API base for a production build.
 *
 * Missing or blank env defaults to the Railway backend. Any other host (the
 * dead Render host, localhost, another domain) stops the build loudly.
 */
export function resolveBuildApiBaseUrl(raw: string | null | undefined): string {
  const normalized = normalizeApiBaseUrl(raw)
  const candidate = normalized || RAILWAY_BACKEND_URL
  let parsed: URL
  try {
    parsed = new URL(candidate)
  } catch {
    throw new Error(
      `Refusing to build: VITE_API_BASE_URL "${candidate}" is not a valid URL. Use ${RAILWAY_BACKEND_URL}.`,
    )
  }
  if (parsed.protocol !== 'https:') {
    throw new Error(
      `Refusing to build: VITE_API_BASE_URL "${candidate}" must use https. Use ${RAILWAY_BACKEND_URL}.`,
    )
  }
  if (parsed.username || parsed.password) {
    throw new Error(
      `Refusing to build: VITE_API_BASE_URL "${candidate}" must not contain credentials.`,
    )
  }
  const allowed = new URL(RAILWAY_BACKEND_URL)
  if (parsed.hostname.toLowerCase() !== allowed.hostname) {
    throw new Error(
      `Refusing to build: VITE_API_BASE_URL "${candidate}" points at a dead or non-Railway host. ` +
        `The only allowed backend is ${RAILWAY_BACKEND_URL}.`,
    )
  }
  if (parsed.port || parsed.pathname !== '/' || parsed.search || parsed.hash) {
    throw new Error(
      `Refusing to build: VITE_API_BASE_URL "${candidate}" must be the backend origin only, with no path, port, query or hash. Use ${RAILWAY_BACKEND_URL}.`,
    )
  }
  return RAILWAY_BACKEND_URL
}
