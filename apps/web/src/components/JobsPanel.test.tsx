import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import JobsPanel from './JobsPanel'
import type { LongJob, LongJobList } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function buildJob(overrides: Partial<LongJob> = {}): LongJob {
  const stamp = '2026-12-22T12:00:00+00:00'
  return {
    id: 'job-1',
    user_id: 'user-1',
    kind: 'site_build',
    kind_label: 'Site build',
    scope: 'builder',
    name: 'Northwind Bakery site',
    prompt: 'Build a bakery site',
    customer: 'Northwind Bakery',
    status: 'paused',
    state_label: 'Paused',
    progress_label: 'Paused after step 4 of 9',
    steps_done: 4,
    total_steps: 9,
    failed_step: null,
    error: '',
    stop_requested: false,
    steps: [
      {
        index: 3,
        key: 'save',
        title: 'Save the finished site',
        status: 'pending',
        result: null,
        summary: '',
        error: '',
        attempts: 0,
        started_at: null,
        finished_at: null,
      },
    ],
    created_at: stamp,
    updated_at: stamp,
    finished_at: null,
    ...overrides,
  }
}

function listOf(items: LongJob[]): LongJobList {
  return { items, count: items.length, total: items.length, all: false }
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('JobsPanel', () => {
  it('shows each job on one row with kind, name, state and step count', async () => {
    const job = buildJob()
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = (init?.method ?? 'GET').toUpperCase()
      if (url === '/api/jobs?scope=builder' && method === 'GET') {
        return jsonResponse(listOf([job]))
      }
      throw new Error(`Unexpected request ${method} ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)

    render(<JobsPanel scope="builder" />)

    const panel = await screen.findByRole('region', { name: 'Jobs' })
    expect(await within(panel).findByText('Northwind Bakery site')).toBeInTheDocument()
    const row = within(panel).getByRole('listitem')
    expect(within(row).getByText('Site build')).toBeInTheDocument()
    expect(within(row).getByText('Paused')).toBeInTheDocument()
    expect(within(row).getByText('4/9 steps')).toBeInTheDocument()
    expect(within(row).getByText('Paused after step 4 of 9')).toBeInTheDocument()
    expect(within(panel).getByText('1 job')).toBeInTheDocument()
    expect(within(row).getByRole('button', { name: 'Resume' })).toBeInTheDocument()
    expect(within(row).getByRole('button', { name: 'Stop' })).toBeInTheDocument()
    expect(within(row).getByRole('button', { name: 'Delete' })).toBeInTheDocument()
  })

  it('resumes a paused job from the next step after pressing Resume', async () => {
    const paused = buildJob()
    const running = buildJob({
      status: 'running',
      state_label: 'Running',
      progress_label: 'Running step 5 of 9',
      steps_done: 4,
    })
    const requests: { url: string; method: string }[] = []
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = (init?.method ?? 'GET').toUpperCase()
      requests.push({ url, method })
      if (url === '/api/jobs?scope=builder' && method === 'GET') {
        return jsonResponse(listOf([paused]))
      }
      if (url === '/api/jobs/job-1/resume' && method === 'POST') {
        return jsonResponse(running)
      }
      throw new Error(`Unexpected request ${method} ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)

    render(<JobsPanel scope="builder" />)
    const row = await screen.findByRole('listitem')
    fireEvent.click(within(row).getByRole('button', { name: 'Resume' }))

    await waitFor(() =>
      expect(
        requests.some((item) => item.url === '/api/jobs/job-1/resume' && item.method === 'POST'),
      ).toBe(true),
    )
    expect(await screen.findByText('Running step 5 of 9')).toBeInTheDocument()
    expect(screen.getByText('Running')).toBeInTheDocument()
  })

  it('shows a failed step reason and retries that step on its own', async () => {
    const failed = buildJob({
      status: 'failed',
      state_label: 'Failed',
      progress_label: 'Failed at step 2 of 5',
      steps_done: 1,
      total_steps: 5,
      failed_step: 1,
      error: 'The model did not return a complete page. Try again.',
      steps: [
        {
          index: 1,
          key: 'draft',
          title: 'Draft the first page',
          status: 'failed',
          result: null,
          summary: '',
          error: 'The model did not return a complete page. Try again.',
          attempts: 1,
          started_at: '2026-12-22T12:00:00+00:00',
          finished_at: '2026-12-22T12:00:01+00:00',
        },
      ],
    })
    const retrying = {
      ...failed,
      status: 'running' as const,
      state_label: 'Running',
      progress_label: 'Running step 2 of 5',
      error: '',
      failed_step: null,
      steps: failed.steps.map((step) => ({ ...step, status: 'pending' as const, error: '' })),
    }
    const requests: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const method = (init?.method ?? 'GET').toUpperCase()
        requests.push(`${method} ${url}`)
        if (url === '/api/jobs?scope=builder' && method === 'GET') {
          return jsonResponse(listOf([failed]))
        }
        if (url === '/api/jobs/job-1/steps/1/retry' && method === 'POST') {
          return jsonResponse(retrying)
        }
        throw new Error(`Unexpected request ${method} ${url}`)
      }),
    )

    render(<JobsPanel scope="builder" />)
    const row = await screen.findByRole('listitem')
    expect(
      within(row).getByText('The model did not return a complete page. Try again.'),
    ).toBeInTheDocument()
    fireEvent.click(within(row).getByRole('button', { name: 'Retry step' }))

    await waitFor(() =>
      expect(requests).toContain('POST /api/jobs/job-1/steps/1/retry'),
    )
    expect(await screen.findByText('Running step 2 of 5')).toBeInTheDocument()
  })

  it('shows the background mode and the last step time for a running job', async () => {
    const running = buildJob({
      status: 'running',
      state_label: 'Running',
      progress_label: 'Running step 4 of 5',
      steps_done: 3,
      total_steps: 5,
      stop_requested: false,
      last_step_at: '2026-12-22T12:04:00+00:00',
      next_attempt_at: null,
      run_in_background: true,
      tab_closed_label: 'Running without the tab open',
      steps: [
        {
          index: 3,
          key: 'guide',
          title: 'Run the guide check',
          status: 'pending',
          result: null,
          summary: '',
          error: '',
          attempts: 0,
          started_at: null,
          finished_at: null,
        },
      ],
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const method = (init?.method ?? 'GET').toUpperCase()
        if (url === '/api/jobs?scope=builder' && method === 'GET') {
          return jsonResponse(listOf([running]))
        }
        throw new Error(`Unexpected request ${method} ${url}`)
      }),
    )

    render(<JobsPanel scope="builder" />)
    const row = await screen.findByRole('listitem')
    expect(within(row).getByText('Running without the tab open')).toBeInTheDocument()
    expect(within(row).getByText(/Last step:/)).toBeInTheDocument()
    expect(row.querySelector('time')).toHaveAttribute(
      'dateTime',
      '2026-12-22T12:04:00+00:00',
    )
    expect(within(row).getByRole('button', { name: 'Stop' })).toBeEnabled()
  })
})
