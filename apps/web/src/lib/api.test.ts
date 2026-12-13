import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiUrl, sendChat } from './api'

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

describe('backend address', () => {
  it('falls back to the page origin when VITE_API_BASE_URL is not set', () => {
    vi.stubEnv('VITE_API_BASE_URL', '')
    expect(apiUrl('/api/status')).toBe('/api/status')
  })

  it('uses VITE_API_BASE_URL and removes a trailing slash', () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://backend.example.test/')
    expect(apiUrl('/api/status')).toBe('https://backend.example.test/api/status')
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
