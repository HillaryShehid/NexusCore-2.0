import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CloneWorkersPanel from './CloneWorkersPanel'
import type { CloneWorker, CloneWorkerList, CloneWorkerSettings } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function buildClone(overrides: Partial<CloneWorker> = {}): CloneWorker {
  const stamp = '2026-12-22T12:00:00+00:00'
  return {
    id: 'clone-1',
    user_id: 'user-maya',
    owner_id: 'user-maya',
    account_label: 'Maya Chen',
    job_id: 'job-1',
    job_name: 'Willow & Stone homepage refresh',
    scope: 'site_build:job-1',
    status: 'running',
    outcome: '',
    state_label: 'Running',
    active: true,
    finish_line:
      'Finish when this one job finishes or fails, the budget runs out, or the lease expires.',
    budget_cents: 100,
    budget_used_cents: 3,
    budget_line: '$0.03 of $1.00',
    result_line: '',
    worker_id: 'clone-worker-1',
    lease_expires_at: stamp,
    created_at: stamp,
    started_at: stamp,
    finished_at: null,
    deleted_at: null,
    updated_at: stamp,
    elapsed_seconds: 125,
    ...overrides,
  }
}

function buildList(
  active: CloneWorker[],
  recent: CloneWorker[],
  settings: CloneWorkerSettings,
): CloneWorkerList {
  return {
    items: [...active, ...recent],
    active,
    recent,
    count: active.length,
    active_count: active.length,
    recent_count: recent.length,
    total: active.length + recent.length,
    all: true,
    settings,
  }
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('CloneWorkersPanel', () => {
  it('shows active clones with budget and finish line and recent results', async () => {
    const active = buildClone()
    const recent = buildClone({
      id: 'clone-2',
      job_id: 'job-2',
      job_name: 'Cedar House Bakery site',
      scope: 'site_build:job-2',
      status: 'deleted',
      outcome: 'finished',
      state_label: 'Finished',
      active: false,
      result_line: 'Finished 5 of 5 steps.',
      elapsed_seconds: 80,
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const method = (init?.method ?? 'GET').toUpperCase()
        if (url === '/api/jobs/clones' && method === 'GET') {
          return jsonResponse(buildList([active], [recent], { enabled: true, cap: 3 }))
        }
        throw new Error(`Unexpected request ${method} ${url}`)
      }),
    )

    render(<CloneWorkersPanel />)

    const panel = await screen.findByRole('region', { name: 'Clone workers' })
    expect(
      await screen.findByText('Willow & Stone homepage refresh'),
    ).toBeInTheDocument()
    expect(panel).toHaveTextContent('Account: Maya Chen')
    expect(panel).toHaveTextContent('Running: 2m 5s')
    expect(panel).toHaveTextContent('Budget used: $0.03 of $1.00')
    expect(panel).toHaveTextContent('Finish line:')
    expect(panel).toHaveTextContent('Finished 5 of 5 steps.')
    expect(
      screen.getByRole('button', {
        name: 'Kill clone for Willow & Stone homepage refresh',
      }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Clone workers on' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(screen.getByLabelText('Clone cap')).toHaveValue('3')
  })

  it('turns cloning off and saves a new clone cap', async () => {
    let settings: CloneWorkerSettings = { enabled: true, cap: 3 }
    const requests: Array<{ method: string; body: unknown }> = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const method = (init?.method ?? 'GET').toUpperCase()
        if (url === '/api/jobs/clones' && method === 'GET') {
          return jsonResponse(buildList([buildClone()], [], settings))
        }
        if (url === '/api/jobs/clones/settings' && method === 'PUT') {
          const body = JSON.parse(String(init?.body ?? '{}')) as CloneWorkerSettings
          requests.push({ method, body })
          settings = { enabled: body.enabled === true, cap: Number(body.cap) }
          return jsonResponse(settings)
        }
        throw new Error(`Unexpected request ${method} ${url}`)
      }),
    )

    render(<CloneWorkersPanel />)

    const off = await screen.findByRole('button', { name: 'Clone workers off' })
    fireEvent.click(off)
    await waitFor(() => expect(requests).toHaveLength(1))
    expect(requests[0].body).toEqual({ enabled: false, cap: 3 })
    expect(
      await screen.findByRole('button', { name: 'Clone workers off' }),
    ).toHaveAttribute('aria-pressed', 'true')
    expect(
      screen
        .getAllByRole('status')
        .some((item) => item.textContent?.includes('Clone workers are off.')),
    ).toBe(true)

    fireEvent.change(screen.getByLabelText('Clone cap'), { target: { value: '4' } })
    await waitFor(() => expect(requests).toHaveLength(2))
    expect(requests[1].body).toEqual({ enabled: false, cap: 4 })
    expect(screen.getByLabelText('Clone cap')).toHaveValue('4')
  })

  it('hides cleanly when the backend does not have the clone routes yet', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse({ detail: 'Not Found' }, 404)),
    )
    const { container } = render(<CloneWorkersPanel />)
    await waitFor(() => expect(container).toBeEmptyDOMElement())
  })
})
