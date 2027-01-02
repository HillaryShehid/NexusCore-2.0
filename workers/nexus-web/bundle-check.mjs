// Pure checks shared by the Worker deploy script and its unit test.
export const DEFAULT_BACKEND_URL =
  'https://desktop-ldm1bt6.tailed28fe.ts.net'
export const RAILWAY_URL =
  'https://nexus-backend-production-893e2b23.up.railway.app'
export const REQUIRED_TEXT = ['auth/google/start']
export const RENDER_HOST_PATTERN = /onrender\.com/i

/**
 * Return every reason a built JS bundle must not go live.
 * An empty list means the bundle has the expected backend URL, has no Render
 * host anywhere, and keeps the sign-in path. The Railway origin may still
 * appear as an allowed origin in the shared backend config and CSP.
 */
export function bundleProblems(
  bundle,
  { backendUrl = DEFAULT_BACKEND_URL, requiredText = REQUIRED_TEXT } = {},
) {
  const problems = []
  const text = typeof bundle === 'string' ? bundle : ''
  if (!text.includes(backendUrl)) problems.push('missing backend URL')
  if (RENDER_HOST_PATTERN.test(text)) problems.push('contains onrender.com')
  for (const marker of requiredText) {
    if (!text.includes(marker)) problems.push(`missing ${marker}`)
  }
  return problems
}
