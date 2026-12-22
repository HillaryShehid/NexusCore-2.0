import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import BackendVersionNotice from './BackendVersionNotice'
import {
  EXPECTED_BACKEND_ROUTE_COUNT,
  OUTDATED_BACKEND_NOTICE,
  resetBackendVersionForTests,
} from '../lib/backendVersion'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function backendInfo(routeCount: number) {
  return {
    app_version: '0.1.0',
    build: 'abc123456789',
    route_count: routeCount,
    started_at: '2026-12-22T10:00:00+00:00',
  }
}

beforeEach(() => {
  resetBackendVersionForTests()
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  resetBackendVersionForTests()
})

describe('Backend version notice', () => {
  it('shows the quiet notice for the owner when the version route is missing', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ detail: 'Not Found' }, 404))
    vi.stubGlobal('fetch', fetchMock)

    render(<BackendVersionNotice isOwner />)

    expect(await screen.findByText(OUTDATED_BACKEND_NOTICE)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Check again' })).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining('/api/version'),
      expect.objectContaining({ credentials: 'include' }),
    )
  })

  it('shows the notice when the reported route count is lower than expected', async () => {
    const expected = EXPECTED_BACKEND_ROUTE_COUNT ?? 185
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse(backendInfo(expected - 7))),
    )

    render(<BackendVersionNotice isOwner />)

    expect(await screen.findByText(OUTDATED_BACKEND_NOTICE)).toBeInTheDocument()
  })

  it('hides the notice when the backend matches or has more routes', async () => {
    const expected = EXPECTED_BACKEND_ROUTE_COUNT ?? 185
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(backendInfo(expected)))
    vi.stubGlobal('fetch', fetchMock)

    render(<BackendVersionNotice isOwner />)

    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    await waitFor(() => {
      expect(screen.queryByText(OUTDATED_BACKEND_NOTICE)).not.toBeInTheDocument()
    })
  })

  it('stays silent when the check cannot tell', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ detail: 'Down' }, 500))
    vi.stubGlobal('fetch', fetchMock)

    render(<BackendVersionNotice isOwner />)

    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    await waitFor(() => {
      expect(screen.queryByText(OUTDATED_BACKEND_NOTICE)).not.toBeInTheDocument()
    })
  })

  it('never shows the notice or checks for a normal account', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ detail: 'Not Found' }, 404))
    vi.stubGlobal('fetch', fetchMock)

    render(<BackendVersionNotice isOwner={false} />)

    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(screen.queryByText(OUTDATED_BACKEND_NOTICE)).not.toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('shows one notice per session and lets the owner check again', async () => {
    const expected = EXPECTED_BACKEND_ROUTE_COUNT ?? 185
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ detail: 'Not Found' }, 404))
      .mockResolvedValueOnce(jsonResponse(backendInfo(expected)))
      .mockResolvedValueOnce(jsonResponse(backendInfo(expected)))
    vi.stubGlobal('fetch', fetchMock)

    const first = render(<BackendVersionNotice isOwner />)
    expect(await screen.findByText(OUTDATED_BACKEND_NOTICE)).toBeInTheDocument()

    first.unmount()
    render(<BackendVersionNotice isOwner />)
    await waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(1))
    expect(screen.queryByText(OUTDATED_BACKEND_NOTICE)).not.toBeInTheDocument()
  })

  it('hides the notice after Check again sees a matching backend', async () => {
    const expected = EXPECTED_BACKEND_ROUTE_COUNT ?? 185
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ detail: 'Not Found' }, 404))
      .mockResolvedValueOnce(jsonResponse(backendInfo(expected)))
    vi.stubGlobal('fetch', fetchMock)

    render(<BackendVersionNotice isOwner />)
    expect(await screen.findByText(OUTDATED_BACKEND_NOTICE)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Check again' }))
    await waitFor(() => {
      expect(screen.queryByText(OUTDATED_BACKEND_NOTICE)).not.toBeInTheDocument()
    })
    expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(2)
  })
})
