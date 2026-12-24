import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import RunsLessonsPanel from './RunsLessonsPanel'
import type { RunLesson, RunRecord, RunStats } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const run: RunRecord = {
  id: 'run-1',
  run_id: 'run-1',
  user_id: 'user-maya',
  account_label: 'Maya Chen',
  account: 'Maya Chen',
  kind: 'site_build',
  kind_label: 'Site build',
  job_ref: 'job-1',
  title: 'Cedar House Bakery site',
  started_at: '2026-12-22T12:00:00+00:00',
  ended_at: '2026-12-22T12:01:00+00:00',
  duration_seconds: 60,
  outcome: 'failed',
  outcome_label: 'Failed',
  summary: 'Completed 2 of 5 steps before the guide check failed.',
  error: 'Guide check failed: missing legal page.',
  error_line: 'Guide check failed: missing legal page.',
  review:
    'What went wrong: Guide check failed. Lesson: Run the guide check before saving.',
  lesson: 'Run the guide check before saving.',
  cost_estimate_cents: 1,
  cost_actual_cents: null,
  cost_estimate: '$0.01',
  is_clone: false,
  clone: false,
  clone_id: '',
  steps: [],
}

const detail: RunRecord = {
  ...run,
  steps: [
    {
      index: 0,
      key: 'draft',
      title: 'Draft the first page',
      status: 'done',
      summary: 'Page draft ready (18 KB).',
      error: '',
    },
    {
      index: 1,
      key: 'guide',
      title: 'Run the guide check',
      status: 'failed',
      summary: '',
      error: 'Guide check failed: missing legal page.',
    },
  ],
}

const lesson: RunLesson = {
  id: 4,
  user_id: 'user-maya',
  account: 'Maya Chen',
  account_label: 'Maya Chen',
  job_kind: 'site_build',
  kind_label: 'Site build',
  lesson: 'Run the guide check before saving.',
  source_run_id: 'run-1',
  hit_count: 3,
  muted: false,
  created_at: '2026-12-22T12:00:00+00:00',
  updated_at: '2026-12-22T12:00:00+00:00',
  last_used_at: null,
}

function statsWindow(days: number) {
  return {
    days,
    since: '2026-12-15',
    total: days === 7 ? 2 : 5,
    by_kind: [{ kind: 'site_build', label: 'Site build', count: 1 }],
    by_outcome: [{ outcome: 'failed', label: 'Failed', count: 1 }],
    counts_by_kind: { site_build: 1 },
    counts_by_outcome: { failed: 1 },
  }
}

const stats: RunStats = {
  generated_at: '2026-12-22T12:00:00+00:00',
  ...statsWindow(7),
  windows: { '7': statsWindow(7), '30': statsWindow(30) },
  all: true,
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('RunsLessonsPanel', () => {
  it('shows runs with reviews, expands steps, and mutes or deletes lessons', async () => {
    let muted = false
    let deleted = false
    const calls: Array<{ method: string; url: string; body: unknown }> = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const method = (init?.method ?? 'GET').toUpperCase()
        calls.push({
          method,
          url,
          body: init?.body ? JSON.parse(String(init.body)) : null,
        })
        if (url.startsWith('/api/runs?')) {
          return jsonResponse({ items: [run], count: 1, total: 1, all: true })
        }
        if (url.startsWith('/api/runs/stats')) return jsonResponse(stats)
        if (url.startsWith('/api/runs/lessons?') && method === 'GET') {
          return jsonResponse({
            items: deleted ? [] : [{ ...lesson, muted }],
            count: deleted ? 0 : 1,
            total: deleted ? 0 : 1,
            all: true,
          })
        }
        if (url === '/api/runs/lessons/4' && method === 'PATCH') {
          muted = true
          return jsonResponse({ ...lesson, muted: true })
        }
        if (url === '/api/runs/lessons/4' && method === 'DELETE') {
          deleted = true
          return jsonResponse(undefined, 204)
        }
        if (url === '/api/runs/run-1' && method === 'GET') {
          return jsonResponse(detail)
        }
        throw new Error(`Unexpected request ${method} ${url}`)
      }),
    )

    render(<RunsLessonsPanel />)

    const panel = await screen.findByRole('region', { name: 'Runs and lessons' })
    expect(await screen.findByText('Cedar House Bakery site')).toBeInTheDocument()
    expect(panel).toHaveTextContent('Failed')
    expect(panel).toHaveTextContent(
      'What went wrong: Guide check failed. Lesson: Run the guide check before saving.',
    )
    expect(panel).toHaveTextContent('2 runs in the last 7 days')
    expect(panel).toHaveTextContent('Run the guide check before saving.')
    expect(panel).toHaveTextContent('Used 3 times')

    fireEvent.click(
      screen.getByRole('button', { name: 'Show steps for Cedar House Bakery site' }),
    )
    expect(await screen.findByText('Draft the first page')).toBeInTheDocument()
    expect(screen.getByText('Page draft ready (18 KB).')).toBeInTheDocument()
    expect(screen.getAllByText(/missing legal page/).length).toBeGreaterThan(0)
    expect(calls.some((call) => call.url === '/api/runs/run-1')).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: 'Mute lesson 4' }))
    await waitFor(() =>
      expect(
        calls.some(
          (call) =>
            call.url === '/api/runs/lessons/4' &&
            call.method === 'PATCH' &&
            (call.body as { muted?: boolean }).muted === true,
        ),
      ).toBe(true),
    )
    expect(await screen.findByText('Unmute')).toBeInTheDocument()
    expect(
      screen.getAllByRole('status').some((item) => item.textContent?.includes('Lesson muted')),
    ).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: 'Delete lesson 4' }))
    await waitFor(() =>
      expect(
        calls.some(
          (call) =>
            call.url === '/api/runs/lessons/4' && call.method === 'DELETE',
        ),
      ).toBe(true),
    )
    expect(await screen.findByText('No lessons kept yet.')).toBeInTheDocument()
  })

  it('switches the stats range between 7 and 30 days', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input)
        if (url.startsWith('/api/runs?')) {
          return jsonResponse({ items: [run], count: 1, total: 1, all: true })
        }
        if (url.startsWith('/api/runs/stats')) return jsonResponse(stats)
        if (url.startsWith('/api/runs/lessons')) {
          return jsonResponse({ items: [], count: 0, total: 0, all: true })
        }
        throw new Error(`Unexpected request ${url}`)
      }),
    )
    render(<RunsLessonsPanel />)
    await screen.findByRole('region', { name: 'Runs and lessons' })
    expect(await screen.findByText('2 runs in the last 7 days')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Last 30 days' }))
    expect(await screen.findByText('5 runs in the last 30 days')).toBeInTheDocument()
  })

  it('hides cleanly when the backend does not have the run routes yet', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse({ detail: 'Not Found' }, 404)),
    )
    const { container } = render(<RunsLessonsPanel />)
    await waitFor(() => expect(container).toBeEmptyDOMElement())
  })
})
