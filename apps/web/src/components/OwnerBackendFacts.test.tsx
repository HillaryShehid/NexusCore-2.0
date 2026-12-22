import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import OwnerBackendFacts from './OwnerBackendFacts'
import { resetBackendVersionForTests } from '../lib/backendVersion'

const HOOK = 'https://railway.com/project/demo/service/backend?token=hook-secret-9876'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function versionInfo(routeCount = 188): Record<string, unknown> {
  return {
    app_version: '0.1.0',
    build: 'abc123456789',
    route_count: routeCount,
    started_at: '2026-12-22T10:00:00+00:00',
  }
}

function deployState(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    saved: false,
    hint: null,
    saved_at: null,
    last_asked_at: null,
    cooldown_remaining_seconds: 0,
    ...overrides,
  }
}

function mockBackend(options: {
  version?: () => Response | Promise<Response>
  deploy?: () => Response | Promise<Response>
  save?: () => Response | Promise<Response>
  clear?: () => Response | Promise<Response>
  trigger?: () => Response | Promise<Response>
} = {}) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    const method = init?.method ?? 'GET'
    if (path === '/api/version') {
      return Promise.resolve(options.version?.() ?? jsonResponse(versionInfo()))
    }
    if (path === '/api/admin/backend-deploy' && method === 'GET') {
      return Promise.resolve(options.deploy?.() ?? jsonResponse(deployState()))
    }
    if (path === '/api/admin/backend-deploy/hook' && method === 'PUT') {
      return Promise.resolve(
        options.save?.() ??
          jsonResponse(
            deployState({
              saved: true,
              hint: '…9876',
              saved_at: '2026-12-22T12:00:00+00:00',
            }),
          ),
      )
    }
    if (path === '/api/admin/backend-deploy/hook' && method === 'DELETE') {
      return Promise.resolve(options.clear?.() ?? jsonResponse(deployState()))
    }
    if (path === '/api/admin/backend-deploy/trigger' && method === 'POST') {
      return Promise.resolve(
        options.trigger?.() ??
          jsonResponse({
            ok: true,
            message:
              'Asked the backend to redeploy. Give it a few minutes, then Check again.',
          }),
      )
    }
    return Promise.resolve(jsonResponse({ detail: 'Not Found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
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
    const fetchMock = mockBackend()

    render(<OwnerBackendFacts />)

    expect(await screen.findByText('0.1.0 · abc123456789')).toBeInTheDocument()
    expect(screen.getByText('188 routes')).toBeInTheDocument()
    expect(screen.getByText('Backend version')).toBeInTheDocument()
    expect(screen.getByText('Process started')).toBeInTheDocument()
    expect(screen.getByText('Last checked')).toBeInTheDocument()
    expect(await screen.findByLabelText('Deploy hook URL')).toBeInTheDocument()
    expect(
      screen.getByText(/Railway, open the backend service/),
    ).toBeInTheDocument()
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
    mockBackend({
      version: () => jsonResponse({ detail: 'Not Found' }, 404),
      deploy: () => jsonResponse({ detail: 'Not Found' }, 404),
    })

    render(<OwnerBackendFacts />)

    expect(await screen.findAllByText('Not known')).toHaveLength(3)
    expect(screen.getByText('Last checked')).toBeInTheDocument()
    expect(
      await screen.findByText(/Redeploy controls are not on this backend yet/),
    ).toBeInTheDocument()
  })

  it('saves the hook in a body only and never shows the whole value again', async () => {
    localStorage.clear()
    sessionStorage.clear()
    const fetchMock = mockBackend()

    render(<OwnerBackendFacts />)

    const field = await screen.findByLabelText('Deploy hook URL')
    fireEvent.change(field, { target: { value: HOOK } })
    expect(field).toHaveValue(HOOK)
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    expect(await screen.findByText('Saved')).toBeInTheDocument()
    expect(screen.getByText(/ends in …9876/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Deploy hook URL')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Redo the backend' })).toBeInTheDocument()

    const saveCall = fetchMock.mock.calls.find(
      ([input, init]) =>
        String(input) === '/api/admin/backend-deploy/hook' && init?.method === 'PUT',
    )
    expect(saveCall).toBeTruthy()
    expect(String(saveCall?.[0])).not.toContain(HOOK)
    expect(String(saveCall?.[0])).not.toContain('http')
    expect(JSON.parse(String(saveCall?.[1]?.body))).toEqual({ hook_url: HOOK })
    expect(document.body.textContent ?? '').not.toContain(HOOK)
    expect(JSON.stringify(localStorage)).not.toContain(HOOK)
    expect(JSON.stringify(sessionStorage)).not.toContain(HOOK)
  })

  it('asks the backend to redeploy with a progress line and keeps Check again available', async () => {
    let finishTrigger: (response: Response) => void = () => undefined
    const triggerResponse = new Promise<Response>((resolve) => {
      finishTrigger = resolve
    })
    const fetchMock = mockBackend({
      deploy: () =>
        jsonResponse(
          deployState({
            saved: true,
            hint: '…9876',
            saved_at: '2026-12-22T12:00:00+00:00',
          }),
        ),
      trigger: () => triggerResponse,
    })

    render(<OwnerBackendFacts />)

    const redo = await screen.findByRole('button', { name: 'Redo the backend' })
    fireEvent.click(redo)

    expect(
      await screen.findByText('Asking the backend host to redeploy…'),
    ).toBeInTheDocument()
    expect(redo).toBeDisabled()
    const checkAgain = screen.getByRole('button', {
      name: 'Check backend version again',
    })
    expect(checkAgain).not.toBeDisabled()

    finishTrigger(
      jsonResponse({
        ok: true,
        message:
          'Asked the backend to redeploy. Give it a few minutes, then Check again.',
      }),
    )

    expect(
      await screen.findByText(
        'Asked the backend to redeploy. Give it a few minutes, then Check again.',
      ),
    ).toBeInTheDocument()
    expect(redo).not.toBeDisabled()
    expect(checkAgain).not.toBeDisabled()

    const versionCallsBefore = fetchMock.mock.calls.filter(
      ([input]) => String(input) === '/api/version',
    ).length
    fireEvent.click(checkAgain)
    await waitFor(() => {
      const versionCallsAfter = fetchMock.mock.calls.filter(
        ([input]) => String(input) === '/api/version',
      ).length
      expect(versionCallsAfter).toBeGreaterThan(versionCallsBefore)
    })

    const triggerCall = fetchMock.mock.calls.find(
      ([input, init]) =>
        String(input) === '/api/admin/backend-deploy/trigger' &&
        init?.method === 'POST',
    )
    expect(triggerCall).toBeTruthy()
    expect(String(triggerCall?.[0])).not.toContain('9876')
  })

  it('shows a plain refusal message and can clear the saved hook', async () => {
    mockBackend({
      deploy: () =>
        jsonResponse(
          deployState({
            saved: true,
            hint: '…9876',
            saved_at: '2026-12-22T12:00:00+00:00',
          }),
        ),
      trigger: () =>
        jsonResponse(
          { detail: 'A redeploy was asked for less than 2 minutes ago. Wait a moment, then try again.' },
          429,
        ),
    })

    render(<OwnerBackendFacts />)

    fireEvent.click(await screen.findByRole('button', { name: 'Redo the backend' }))
    expect(
      await screen.findByText(
        'A redeploy was asked for less than 2 minutes ago. Wait a moment, then try again.',
      ),
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Clear hook' }))
    expect(await screen.findByLabelText('Deploy hook URL')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Redo the backend' })).not.toBeInTheDocument()
  })
})
