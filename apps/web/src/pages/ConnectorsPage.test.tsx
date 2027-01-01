import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ConnectorsPage from './ConnectorsPage'
import type { ServiceConnection } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const connections: ServiceConnection[] = [
  {
    id: 'google',
    name: 'Google sign-in',
    configured: true,
    status: 'ready',
    source: 'file',
    detail: 'OAuth client is loaded from this machine.',
    next_step: '',
  },
  {
    id: 'github',
    name: 'GitHub',
    configured: true,
    status: 'ready',
    source: 'none',
    detail: 'Repository HillaryShehid/NexusCore-2.0 through the GitHub API.',
    next_step: 'For private repositories set GITHUB_TOKEN.',
  },
  {
    id: 'cloudflare',
    name: 'Cloudflare',
    configured: false,
    status: 'needs_setup',
    source: 'none',
    detail: 'No Cloudflare API token is on this backend.',
    next_step: 'Set CLOUDFLARE_API_TOKEN in backend/.env.',
  },
  {
    id: 'turso',
    name: 'Turso',
    configured: false,
    status: 'needs_setup',
    source: 'none',
    detail: 'Using the local SQLite file.',
    next_step: 'Set TURSO_DATABASE_URL and TURSO_AUTH_TOKEN.',
  },
]

function installFetch() {
  const requests: { url: string; method: string }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    requests.push({ url, method })
    if (url.endsWith('/api/connectors') && method === 'GET') return jsonResponse({ servers: [] })
    if (url.includes('/api/connectors/calls')) return jsonResponse({ calls: [] })
    if (url.endsWith('/api/connectors/approvals')) return jsonResponse({ approvals: [] })
    if (url.endsWith('/api/connections') && method === 'GET') {
      return jsonResponse({ connections })
    }
    if (url.endsWith('/api/connections/cloudflare/test') && method === 'POST') {
      return jsonResponse({ ok: true, message: 'Cloudflare token is active for account acct-123.' })
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { requests }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Connectors service connections', () => {
  it('shows Google, GitHub, Cloudflare and Turso status from the backend', async () => {
    installFetch()
    render(
      <MemoryRouter>
        <ConnectorsPage />
      </MemoryRouter>,
    )

    expect(await screen.findByText('Service connections')).toBeInTheDocument()
    expect(await screen.findByText('Google sign-in')).toBeInTheDocument()
    expect(screen.getByText('GitHub')).toBeInTheDocument()
    expect(screen.getByText('Cloudflare')).toBeInTheDocument()
    expect(screen.getByText('Turso')).toBeInTheDocument()
    expect(screen.getAllByText('Connected').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('Not set up').length).toBeGreaterThanOrEqual(1)
    const googleSignIn = screen.getByRole('link', { name: 'Sign in with Google' })
    expect(googleSignIn.getAttribute('href')).toContain('/api/auth/google/start')
  })

  it('runs a live Cloudflare test from the backend', async () => {
    const { requests } = installFetch()
    render(
      <MemoryRouter>
        <ConnectorsPage />
      </MemoryRouter>,
    )

    await screen.findByText('Cloudflare')
    const testButtons = screen.getAllByRole('button', { name: 'Test connection' })
    fireEvent.click(testButtons[2])

    expect(
      await screen.findByText('Cloudflare token is active for account acct-123.'),
    ).toBeInTheDocument()
    expect(requests).toContainEqual({
      url: '/api/connections/cloudflare/test',
      method: 'POST',
    })
  })
})
