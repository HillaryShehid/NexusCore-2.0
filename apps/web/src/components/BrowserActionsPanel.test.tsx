import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import BrowserActionsPanel from './BrowserActionsPanel'
import type { BrowserActionJob, BrowserActionSettings } from '../lib/api'
import { resetLiteModeForTests, setLitePreference } from '../lib/liteMode'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const waiting: BrowserActionJob = {
  id: 'ba-submit',
  user_id: 'user-maya',
  account_label: 'Maya Chen',
  kind: 'hosted_action',
  kind_label: 'Browser action',
  scope: 'builder',
  name: 'Renew business licence form',
  status: 'awaiting_owner',
  state_label: 'Waiting for your OK',
  progress_label: 'Waiting for your OK at step 4 of 4',
  steps_done: 3,
  total_steps: 4,
  error: '',
  stop_requested: false,
  url: 'https://business.example.gov/renew',
  page_title: 'Business licence renewal',
  plain_summary:
    'Waiting for your OK on business.example.gov. Filled 3 fields. The next button says: Submit application.',
  plan: [],
  filled_fields: [
    { index: 0, selector: '#business', label: 'Business name', value: 'TZHHMsites', secret: false, secret_name: '' },
    { index: 1, selector: '#email', label: 'Email', value: 'owner@tzhhmsites.ca', secret: false, secret_name: '' },
  ],
  final_step_index: 3,
  final_button: 'Submit application',
  awaiting_kind: 'final_step',
  awaiting_summary:
    'Waiting for your OK on business.example.gov. The next button says: Submit application.',
  screenshots: [
    {
      id: 'shot-1',
      label: 'Before final step',
      url: '/s/assets/shot-1',
      taken_at: '2026-12-24T10:00:00+00:00',
    },
  ],
  before_screenshot: {
    id: 'shot-1',
    label: 'Before final step',
    url: '/s/assets/shot-1',
    taken_at: '2026-12-24T10:00:00+00:00',
  },
  after_screenshot: null,
  can_approve: true,
  can_reject: true,
  can_stop: true,
  can_resume: false,
  secret_used: false,
  steps: [
    { index: 0, key: 'step_0:open', title: 'Open business.example.gov', status: 'done', result: null, summary: '', error: '', attempts: 1, started_at: null, finished_at: null },
    { index: 1, key: 'step_1:type', title: 'Fill Business name', status: 'done', result: null, summary: '', error: '', attempts: 1, started_at: null, finished_at: null },
    { index: 2, key: 'step_2:type', title: 'Fill Email', status: 'done', result: null, summary: '', error: '', attempts: 1, started_at: null, finished_at: null },
    { index: 3, key: 'step_3:click', title: 'Click Submit application', status: 'pending', result: null, summary: '', error: '', attempts: 0, started_at: null, finished_at: null },
  ],
  created_at: '2026-12-24T09:59:00+00:00',
  updated_at: '2026-12-24T10:00:00+00:00',
  finished_at: null,
}

const blocked: BrowserActionJob = {
  ...waiting,
  id: 'ba-signin',
  name: 'Check supplier invoice portal',
  url: 'https://portal.example.com/login',
  status: 'awaiting_owner',
  awaiting_kind: 'sign_in_needed',
  awaiting_summary:
    'Sign in needed. Nexus stopped on a login page and did not type a password.',
  plain_summary: 'Sign in needed. Nexus stopped on a login page.',
  final_button: 'Submit',
  filled_fields: [],
  can_approve: false,
  can_reject: true,
  screenshots: [
    {
      id: 'shot-blocked',
      label: 'Sign in needed',
      url: '/s/assets/shot-blocked',
      taken_at: '2026-12-24T10:00:00+00:00',
    },
  ],
  before_screenshot: {
    id: 'shot-blocked',
    label: 'Sign in needed',
    url: '/s/assets/shot-blocked',
    taken_at: '2026-12-24T10:00:00+00:00',
  },
}

const settings: BrowserActionSettings = {
  enabled: true,
  max_browsers: 1,
  allowed_sites: [],
}

afterEach(() => {
  vi.restoreAllMocks()
  resetLiteModeForTests()
})

describe('BrowserActionsPanel', () => {
  it('shows the waiting job, filled fields, stopped button and images, then approves', async () => {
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
        if (url === '/api/browser-actions' && method === 'GET') {
          return jsonResponse({
            items: [waiting],
            count: 1,
            total: 1,
            all: true,
            active_count: 0,
            settings,
          })
        }
        if (url === '/api/browser-actions/settings' && method === 'GET') {
          return jsonResponse(settings)
        }
        if (url === '/api/browser-actions/ba-submit/approve' && method === 'POST') {
          return jsonResponse({
            ...waiting,
            status: 'finished',
            state_label: 'Finished',
            can_approve: false,
            can_reject: false,
            can_stop: false,
            awaiting_kind: '',
          })
        }
        throw new Error(`Unexpected request ${method} ${url}`)
      }),
    )

    render(<BrowserActionsPanel isOwner />)

    const panel = await screen.findByRole('region', { name: 'Browser actions' })
    expect(await screen.findByText('Renew business licence form')).toBeInTheDocument()
    expect(panel).toHaveTextContent('Waiting for your OK')
    expect(panel).toHaveTextContent('Business name')
    expect(panel).toHaveTextContent('TZHHMsites')
    expect(panel).toHaveTextContent('owner@tzhhmsites.ca')
    expect(panel).toHaveTextContent('Stopped at button:')
    expect(panel).toHaveTextContent('Submit application')
    expect(panel).toHaveTextContent('3 of 4 steps done')
    expect(panel).toHaveTextContent('Browser settings')
    expect(screen.getByRole('img', { name: 'Before the final step' })).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Approve Renew business licence form' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Reject Renew business licence form' }),
    ).toBeInTheDocument()

    fireEvent.click(
      screen.getByRole('button', { name: 'Approve Renew business licence form' }),
    )
    await waitFor(() =>
      expect(
        calls.some(
          (call) =>
            call.method === 'POST' &&
            call.url === '/api/browser-actions/ba-submit/approve',
        ),
      ).toBe(true),
    )
    expect(
      await screen.findByText(/Approved\. The final step runs now/),
    ).toBeInTheDocument()
  })

  it('shows sign-in pages without an approve button and lets the owner reject', async () => {
    const calls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const method = (init?.method ?? 'GET').toUpperCase()
        calls.push(`${method} ${url}`)
        if (url === '/api/browser-actions' && method === 'GET') {
          return jsonResponse({
            items: [blocked],
            count: 1,
            total: 1,
            all: true,
            active_count: 0,
            settings,
          })
        }
        if (url === '/api/browser-actions/settings' && method === 'GET') {
          return jsonResponse(settings)
        }
        if (url === '/api/browser-actions/ba-signin/reject' && method === 'POST') {
          return jsonResponse({
            ...blocked,
            status: 'failed',
            state_label: 'Failed',
            awaiting_kind: '',
            can_reject: false,
            can_stop: false,
          })
        }
        throw new Error(`Unexpected request ${method} ${url}`)
      }),
    )

    render(<BrowserActionsPanel isOwner />)
    const panel = await screen.findByRole('region', { name: 'Browser actions' })
    expect(await screen.findByText('Check supplier invoice portal')).toBeInTheDocument()
    expect(panel).toHaveTextContent('Sign in needed')
    expect(panel).toHaveTextContent('Approve is off for this job')
    expect(
      screen.queryByRole('button', { name: 'Approve Check supplier invoice portal' }),
    ).not.toBeInTheDocument()

    fireEvent.click(
      screen.getByRole('button', { name: 'Reject Check supplier invoice portal' }),
    )
    await waitFor(() =>
      expect(calls).toContain('POST /api/browser-actions/ba-signin/reject'),
    )
    expect(
      await screen.findByText(/Rejected\. The job ended and a lesson was saved/),
    ).toBeInTheDocument()
  })

  it('saves settings for the owner, and hides approve and settings from members', async () => {
    let current: BrowserActionSettings = { ...settings }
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
        if (url === '/api/browser-actions' && method === 'GET') {
          return jsonResponse({
            items: [waiting],
            count: 1,
            total: 1,
            all: false,
            active_count: 0,
          })
        }
        if (url === '/api/browser-actions/settings' && method === 'GET') {
          return jsonResponse(current)
        }
        if (url === '/api/browser-actions/settings' && method === 'PUT') {
          current = JSON.parse(String(init?.body)) as BrowserActionSettings
          return jsonResponse(current)
        }
        throw new Error(`Unexpected request ${method} ${url}`)
      }),
    )

    const ownerView = render(<BrowserActionsPanel isOwner />)
    await screen.findByText('Browser settings')
    fireEvent.click(screen.getByRole('button', { name: 'Browser actions off' }))
    fireEvent.change(screen.getByLabelText('Max browsers'), {
      target: { value: '3' },
    })
    fireEvent.change(screen.getByLabelText('Allowed sites'), {
      target: { value: 'example.gov, portal.example.com' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save browser settings' }))
    await waitFor(() =>
      expect(
        calls.some(
          (call) =>
            call.method === 'PUT' &&
            call.url === '/api/browser-actions/settings' &&
            (call.body as BrowserActionSettings).enabled === false &&
            (call.body as BrowserActionSettings).max_browsers === 3 &&
            (call.body as BrowserActionSettings).allowed_sites.length === 2,
        ),
      ).toBe(true),
    )
    expect(await screen.findByText(/Browser actions are off/)).toBeInTheDocument()
    ownerView.unmount()

    calls.length = 0
    render(<BrowserActionsPanel isOwner={false} />)
    await screen.findByText('Renew business licence form')
    expect(screen.queryByText('Browser settings')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Approve Renew business licence form' }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Reject Renew business licence form' }),
    ).not.toBeInTheDocument()
    expect(calls.some((call) => call.url.endsWith('/settings'))).toBe(false)
  })

  it('shows text only with no screenshots in lite mode', async () => {
    setLitePreference('on')
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const method = (init?.method ?? 'GET').toUpperCase()
        if (url === '/api/browser-actions' && method === 'GET') {
          return jsonResponse({
            items: [waiting],
            count: 1,
            total: 1,
            all: true,
            active_count: 0,
            settings,
          })
        }
        if (url === '/api/browser-actions/settings' && method === 'GET') {
          return jsonResponse(settings)
        }
        throw new Error(`Unexpected request ${method} ${url}`)
      }),
    )
    render(<BrowserActionsPanel isOwner />)
    const panel = await screen.findByRole('region', { name: 'Browser actions' })
    expect(await screen.findByText('Renew business licence form')).toBeInTheDocument()
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
    expect(panel).toHaveTextContent('Images are hidden in lite mode')
    expect(panel).toHaveTextContent('Submit application')
  })

  it('hides cleanly when the backend does not have the browser action routes yet', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse({ detail: 'Not Found' }, 404)),
    )
    const { container } = render(<BrowserActionsPanel isOwner />)
    await waitFor(() => expect(container).toBeEmptyDOMElement())
  })
})
