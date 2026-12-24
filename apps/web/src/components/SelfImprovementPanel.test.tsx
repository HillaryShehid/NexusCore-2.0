import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SelfImprovementPanel from './SelfImprovementPanel'
import type { ImprovementProposal, ImprovementTrial } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const trial: ImprovementTrial = {
  id: 'tr-1',
  proposal_id: 'imp-guide',
  status: 'running',
  approved: false,
  minimum_sample: 3,
  target_value: 2 / 3,
  observed_sample: 2,
  observed_successes: 2,
  observed_failures: 0,
  observed_metric: 1,
  baseline: { sample: 4, successes: 1, failures: 3, success_rate: 0.25 },
  before: { hint: '', active: false },
  after: { hint: 'Run the guide check before saving.' },
  result: {},
  progress: '2 of 3 runs checked',
  proven: false,
  complete: false,
  created_at: '2026-12-22T12:00:00+00:00',
  updated_at: '2026-12-23T12:00:00+00:00',
  evaluated_at: null,
  kept_at: null,
  reverted_at: null,
}

const waiting: ImprovementProposal = {
  id: 'imp-limit',
  user_id: 'user-maya',
  account: 'Maya Chen',
  account_label: 'Maya Chen',
  job_kind: 'email',
  kind_label: 'Outreach email',
  title: 'Raise the job spending limit to $2.50',
  what_changes: 'Change the job spending limit from $1.00 to $2.50.',
  why: 'Outreach stopped at the budget limit twice.',
  evidence: {
    pattern: 'budget_stop',
    count: 2,
    run_ids: ['run-1', 'run-2'],
    lessons: ['Keep each job inside its budget.'],
  },
  change_type: 'core_setting',
  change_key: 'money_guard_job_limit_cents',
  before: { setting: 'money_guard_job_limit_cents', exists: true, value: '100' },
  after: { setting: 'money_guard_job_limit_cents', value: '250' },
  target: {
    metric: 'success_rate',
    value: 2 / 3,
    description: 'At least 2 of the next 3 Outreach email runs must succeed.',
    minimum_sample: 3,
  },
  baseline: { sample: 2, successes: 0, failures: 2, success_rate: 0 },
  trials: [],
  trial: null,
  status: 'awaiting_owner',
  status_label: 'Waiting for your OK',
  core_change: true,
  risk_level: 'high',
  waiting_for_owner: true,
  can_approve: true,
  can_reject: true,
  can_revert: false,
  open: true,
  created_at: '2026-12-23T12:00:00+00:00',
  updated_at: '2026-12-23T12:00:00+00:00',
  decided_at: null,
  kept_at: null,
  reverted_at: null,
}

const trialling: ImprovementProposal = {
  id: 'imp-guide',
  user_id: 'user-maya',
  account: 'Maya Chen',
  account_label: 'Maya Chen',
  job_kind: 'site_build',
  kind_label: 'Site build',
  title: 'Add a guide-check reminder to Site build runs',
  what_changes: 'Add a short prompt hint that asks the builder to run the guide check.',
  why: 'The guide check failed in 4 of the last 6 Site build runs.',
  evidence: {
    pattern: 'guide_missing',
    count: 4,
    run_ids: ['run-3', 'run-4'],
    lessons: ['Run the guide check before saving.'],
  },
  change_type: 'prompt_hint',
  change_key: 'hint:guide',
  before: { hint: '', active: false },
  after: { hint: 'Run the guide check before saving.' },
  target: {
    metric: 'success_rate',
    value: 2 / 3,
    description: 'At least 2 of the next 3 Site build runs must succeed.',
    minimum_sample: 3,
  },
  baseline: { sample: 4, successes: 1, failures: 3, success_rate: 0.25 },
  trials: [trial],
  trial,
  status: 'trialling',
  status_label: 'On trial',
  core_change: false,
  risk_level: 'low',
  waiting_for_owner: false,
  can_approve: false,
  can_reject: false,
  can_revert: true,
  open: true,
  created_at: '2026-12-22T12:00:00+00:00',
  updated_at: '2026-12-23T12:00:00+00:00',
  decided_at: null,
  kept_at: null,
  reverted_at: null,
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('SelfImprovementPanel', () => {
  it('shows why, target and trial progress, then approves and toggles the loop', async () => {
    let enabled = true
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
        if (url.startsWith('/api/improvements?') && method === 'GET') {
          return jsonResponse({
            items: [waiting, trialling],
            count: 2,
            total: 2,
            all: true,
            waiting_for_owner: 1,
            settings: { enabled },
          })
        }
        if (url === '/api/improvements/settings' && method === 'GET') {
          return jsonResponse({ enabled })
        }
        if (url === '/api/improvements/settings' && method === 'PUT') {
          enabled = (JSON.parse(String(init?.body)) as { enabled: boolean }).enabled
          return jsonResponse({ enabled })
        }
        if (url === '/api/improvements/imp-limit/approve' && method === 'POST') {
          return jsonResponse({
            ...waiting,
            status: 'trialling',
            status_label: 'On trial',
            waiting_for_owner: false,
            can_approve: false,
            can_reject: false,
            can_revert: true,
            trials: [{ ...trial, id: 'tr-2', proposal_id: 'imp-limit', observed_sample: 0, observed_successes: 0, observed_metric: null, progress: '0 of 3 runs checked', approved: true, baseline: waiting.baseline }],
            trial: { ...trial, id: 'tr-2', proposal_id: 'imp-limit', observed_sample: 0, observed_successes: 0, observed_metric: null, progress: '0 of 3 runs checked', approved: true, baseline: waiting.baseline },
          })
        }
        throw new Error(`Unexpected request ${method} ${url}`)
      }),
    )

    render(<SelfImprovementPanel />)

    const panel = await screen.findByRole('region', { name: 'Self-improvement' })
    expect(await screen.findByText('Raise the job spending limit to $2.50')).toBeInTheDocument()
    expect(panel).toHaveTextContent('Waiting for your OK: 1 change needs your approval.')
    expect(panel).toHaveTextContent('Outreach stopped at the budget limit twice.')
    expect(panel).toHaveTextContent(
      'At least 2 of the next 3 Outreach email runs must succeed.',
    )
    expect(panel).toHaveTextContent('Core change')
    expect(panel).toHaveTextContent('Trial progress: 2 of 3 runs checked')
    expect(panel).toHaveTextContent('2 worked, 0 did not')
    expect(panel).toHaveTextContent('Waiting for your OK.')
    expect(panel).toHaveTextContent('Baseline: 25% from 4 earlier runs · Target: 67%')
    expect(panel).toHaveTextContent('Keeps only after at least 3 real runs, never a single lucky run.')
    expect(panel).toHaveTextContent('2 proposals')

    const approve = screen.getByRole('button', {
      name: 'Approve Raise the job spending limit to $2.50',
    })
    fireEvent.click(approve)
    await waitFor(() =>
      expect(
        calls.some(
          (call) =>
            call.url === '/api/improvements/imp-limit/approve' &&
            call.method === 'POST',
        ),
      ).toBe(true),
    )
    expect(await screen.findByText(/Approved\. The change starts a small trial/)).toBeInTheDocument()
    expect(
      screen.getByRole('button', {
        name: 'Revert Raise the job spending limit to $2.50',
      }),
    ).toBeInTheDocument()
    expect(panel).not.toHaveTextContent(
      'Waiting for your OK: 1 change needs your approval.',
    )

    const toggle = screen.getByRole('switch', { name: 'Self-improvement loop' })
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    fireEvent.click(toggle)
    await waitFor(() =>
      expect(
        calls.some(
          (call) =>
            call.url === '/api/improvements/settings' &&
            call.method === 'PUT' &&
            (call.body as { enabled?: boolean }).enabled === false,
        ),
      ).toBe(true),
    )
    expect(await screen.findByText(/Self-improvement is off/)).toBeInTheDocument()
    expect(toggle).toHaveAttribute('aria-checked', 'false')
  })

  it('reverts a kept change and shows the exact before and after values', async () => {
    const calls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const method = (init?.method ?? 'GET').toUpperCase()
        calls.push(`${method} ${url}`)
        if (url.startsWith('/api/improvements?') && method === 'GET') {
          return jsonResponse({
            items: [trialling],
            count: 1,
            total: 1,
            all: true,
            waiting_for_owner: 0,
            settings: { enabled: true },
          })
        }
        if (url === '/api/improvements/settings' && method === 'GET') {
          return jsonResponse({ enabled: true })
        }
        if (url === '/api/improvements/imp-guide' && method === 'GET') {
          return jsonResponse(trialling)
        }
        if (url === '/api/improvements/imp-guide/revert' && method === 'POST') {
          return jsonResponse({
            ...trialling,
            status: 'reverted',
            status_label: 'Reverted',
            can_revert: false,
            open: false,
            reverted_at: '2026-12-24T12:00:00+00:00',
          })
        }
        throw new Error(`Unexpected request ${method} ${url}`)
      }),
    )
    render(<SelfImprovementPanel />)
    await screen.findByText('Add a guide-check reminder to Site build runs')
    fireEvent.click(
      screen.getByRole('button', {
        name: 'Show exact change for Add a guide-check reminder to Site build runs',
      }),
    )
    expect(await screen.findByText('Before')).toBeInTheDocument()
    expect(screen.getByText('After')).toBeInTheDocument()
    expect(screen.getByText(/"active": false/)).toBeInTheDocument()
    expect(screen.getByText(/"hint": "Run the guide check before saving\."/)).toBeInTheDocument()
    expect(calls).toContain('GET /api/improvements/imp-guide')

    fireEvent.click(
      screen.getByRole('button', {
        name: 'Revert Add a guide-check reminder to Site build runs',
      }),
    )
    await waitFor(() =>
      expect(calls).toContain('POST /api/improvements/imp-guide/revert'),
    )
    expect(await screen.findByText(/Reverted\. The exact earlier state is back/)).toBeInTheDocument()
  })

  it('hides cleanly when the backend does not have the improvement routes yet', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse({ detail: 'Not Found' }, 404)),
    )
    const { container } = render(<SelfImprovementPanel />)
    await waitFor(() => expect(container).toBeEmptyDOMElement())
  })
})
