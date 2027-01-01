import { afterEach, describe, expect, it, vi } from 'vitest'
import { resetLiteModeForTests, setLitePreference } from './liteMode'
import {
  apiUrl,
  clearAuthToken,
  getAuthSession,
  LITE_MAX_RETRIES,
  LITE_RETRY_CAP_MS,
  COLD_START_RETRY_CAP_MS,
  readAuthToken,
  retryBackoffMs,
  resetRouterProviderUsage,
  sendChat,
  signIn,
  signOut,
} from './api'

afterEach(() => {
  clearAuthToken()
  resetLiteModeForTests()
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

function okResponse(body: unknown): Response {
  return {
    ok: true,
    status: 200,
    statusText: 'OK',
    json: async () => body,
  } as unknown as Response
}

function unauthorized(message: string): Response {
  return {
    ok: false,
    status: 401,
    statusText: 'Unauthorized',
    json: async () => ({ detail: message }),
  } as unknown as Response
}

const signedIn = {
  auth_required: true,
  local: false,
  setup_required: false,
  user: {
    id: 'person-1',
    email: 'sam@example.com',
    display_name: 'Sam',
    local: false,
    is_admin: false,
  },
  token: 'token-123',
}

describe('backend address', () => {
  it('falls back to the page origin when VITE_API_BASE_URL is not set', () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    expect(apiUrl('/api/status')).toBe('/api/status')
  })

  it('uses VITE_API_BASE_URL and removes a trailing slash', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://backend.example.test/')
    expect(apiUrl('/api/status')).toBe('https://backend.example.test/api/status')
  })

  it('calls its own origin when the base is same-origin or /', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'same-origin')
    expect(apiUrl('/api/status')).toBe('/api/status')
    vi.stubEnv('VITE_API_BASE_URL', '/')
    expect(apiUrl('/api/status')).toBe('/api/status')
  })

  it('keeps a same-origin production build relative', () => {
    vi.stubEnv('PROD', true)
    vi.stubEnv('VITE_API_BASE_URL', '')
    vi.stubEnv('VITE_API_BASE_SAME_ORIGIN', 'true')
    expect(apiUrl('/api/status')).toBe('/api/status')
    vi.unstubAllEnvs()
  })

  it('sends chat to the configured backend and explains a network failure', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://backend.example.test')
    const fetchMock = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'))
    vi.stubGlobal('fetch', fetchMock)

    await expect(sendChat('hello')).rejects.toThrow(
      'Cannot reach the Nexus backend. Check the backend address and that it is running.',
    )
    expect(fetchMock).toHaveBeenCalledWith(
      'https://backend.example.test/api/chat',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('retries once after a cold-start gateway error and then succeeds', async () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: false,
        status: 503,
        statusText: 'Service Unavailable',
        json: async () => ({ detail: 'Service unavailable' }),
      } as unknown as Response)
      .mockResolvedValueOnce(
        okResponse({
          conversation_id: 'chat-1',
          reply: 'Hello.',
          source: 'model',
          created_at: '2026-12-14T10:00:00+00:00',
        }),
      )
    vi.stubGlobal('fetch', fetchMock)

    await sendChat('hello')

    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('shows a waking-up message when the gateway error does not clear', async () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 502,
      statusText: 'Bad Gateway',
      json: async () => ({ detail: 'Bad gateway' }),
    } as unknown as Response)
    vi.stubGlobal('fetch', fetchMock)

    await expect(sendChat('hello')).rejects.toThrow(
      'Nexus is waking up. Wait a few seconds and try again.',
    )
    expect(fetchMock).toHaveBeenCalledTimes(4)
  })

  it('caps retry backoff and retries less in lite mode', async () => {
    // Exponential, then capped, for both 502s and timeouts.
    expect(retryBackoffMs(0, { lite: false })).toBe(1200)
    expect(retryBackoffMs(1, { lite: false })).toBe(2400)
    expect(retryBackoffMs(10, { lite: false })).toBe(COLD_START_RETRY_CAP_MS)
    expect(retryBackoffMs(0, { lite: true })).toBe(800)
    expect(retryBackoffMs(10, { lite: true })).toBe(LITE_RETRY_CAP_MS)

    vi.stubEnv('VITE_API_BASE_URL', '')
    setLitePreference('on', 'acct-retry')
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 502,
      statusText: 'Bad Gateway',
      json: async () => ({ detail: 'Bad gateway' }),
    } as unknown as Response)
    vi.stubGlobal('fetch', fetchMock)

    await expect(sendChat('hello')).rejects.toThrow(
      'Nexus is waking up. Wait a few seconds and try again.',
    )
    expect(fetchMock).toHaveBeenCalledTimes(LITE_MAX_RETRIES + 1)
  })

  it('stores the sign-in token and sends it as a Bearer header', async () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        statusText: 'OK',
        json: async () => signedIn,
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        statusText: 'OK',
        json: async () => ({
          conversation_id: 'chat-1',
          reply: 'Hello.',
          source: 'model',
          created_at: '2026-12-14T10:00:00+00:00',
        }),
      })
    vi.stubGlobal('fetch', fetchMock)

    await signIn('sam@example.com', 'a-good-password')

    expect(readAuthToken()).toBe('token-123')
    const signinHeaders = new Headers(fetchMock.mock.calls[0][1].headers)
    expect(signinHeaders.get('Authorization')).toBeNull()

    await sendChat('hello')

    const chatHeaders = new Headers(fetchMock.mock.calls[1][1].headers)
    expect(chatHeaders.get('Authorization')).toBe('Bearer token-123')
  })

  it('stores the token that a cookie session returns on refresh', async () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    const fetchMock = vi.fn().mockResolvedValue(okResponse(signedIn))
    vi.stubGlobal('fetch', fetchMock)

    const session = await getAuthSession()

    expect(session.user?.email).toBe('sam@example.com')
    expect(readAuthToken()).toBe('token-123')
    const headers = new Headers(fetchMock.mock.calls[0][1].headers)
    expect(headers.get('Authorization')).toBeNull()
  })

  it('keeps a stored token on a wrong password and clears it when a protected call is refused', async () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(okResponse(signedIn))
      .mockResolvedValueOnce(unauthorized('The email or password is incorrect.'))
      .mockResolvedValueOnce(unauthorized('Not signed in.'))
    vi.stubGlobal('fetch', fetchMock)

    await signIn('sam@example.com', 'a-good-password')
    expect(readAuthToken()).toBe('token-123')

    await expect(signIn('sam@example.com', 'wrong-password')).rejects.toThrow(
      'The email or password is incorrect.',
    )
    expect(readAuthToken()).toBe('token-123')

    await expect(sendChat('hello')).rejects.toThrow('Not signed in.')
    expect(readAuthToken()).toBeNull()
  })

  it('clears the stored token on sign out even when the backend is unreachable', async () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        statusText: 'OK',
        json: async () => signedIn,
      })
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
    vi.stubGlobal('fetch', fetchMock)

    await signIn('sam@example.com', 'a-good-password')
    expect(readAuthToken()).toBe('token-123')

    await expect(signOut()).rejects.toThrow('Cannot reach the Nexus backend.')
    expect(readAuthToken()).toBeNull()
  })

  it('posts a reset for an account provider usage counter', async () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    const fetchMock = vi.fn().mockResolvedValue(
      okResponse({
        day: '2026-12-15',
        requests: 0,
        requests_last_minute: 0,
        tokens_in: 0,
        tokens_out: 0,
        tokens_total: 0,
        limits: { requests_per_minute: 20, requests_per_day: 50, tokens_per_day: null },
        published: true,
        limit_lines: [],
        limit_percent: 0,
        near_limit: false,
        headline: '0 / 50 today',
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const usage = await resetRouterProviderUsage('openrouter')

    expect(usage.headline).toBe('0 / 50 today')
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/router/usage/openrouter/reset',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('explains an unreadable reply instead of a parse error', async () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        statusText: 'OK',
        json: async () => {
          throw new SyntaxError('Unexpected token <')
        },
      } as unknown as Response),
    )

    await expect(sendChat('hello')).rejects.toThrow(
      'Cannot reach the Nexus backend. Check the backend address and that it is running.',
    )
  })
})
