import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import OwnerBackendFacts from './OwnerBackendFacts'
import { resetBackendVersionForTests } from '../lib/backendVersion'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

beforeEach(() => {
  resetBackendVersionForTests()
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  resetBackendVersionForTests()
})

describe('Owner backend facts', () => {
  it('checks on mount and shows version, count, start time and last checked', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        app_version: '0.1.0',
        build: 'abc123456789',
        route_count: 185,
        started_at: '2026-12-22T10:00:00+00:00',
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    render(<OwnerBackendFacts />)

    expect(await screen.findByText('0.1.0 · abc123456789')).toBeInTheDocument()
    expect(screen.getByText('185 routes')).toBeInTheDocument()
    expect(screen.getByText('Backend version')).toBeInTheDocument()
    expect(screen.getByText('Process started')).toBeInTheDocument()
    expect(screen.getByText('Last checked')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.queryByText('Not checked yet')).not.toBeInTheDocument()
      expect(screen.queryByText('Not known')).not.toBeInTheDocument()
    })
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining('/api/version'),
      expect.objectContaining({ credentials: 'include' }),
    )
  })

  it('stays honest when the version route is missing', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse({ detail: 'Not Found' }, 404)),
    )

    render(<OwnerBackendFacts />)

    expect(await screen.findAllByText('Not known')).toHaveLength(3)
    expect(screen.getByText('Last checked')).toBeInTheDocument()
  })
})
