import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import OwnerMoneyCard from './OwnerMoneyCard'

type Call = { path: string; init?: RequestInit }

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

const jobs = [
  {
    id: 12,
    kind: 'site_deploy',
    label: 'Publish bakery site',
    estimate_cents: 5,
    actual_cents: 0,
    cost_cents: 0,
    service: 'Cloudflare Workers',
    status: 'failed',
    failed: true,
    error: 'Cloudflare said no',
    day: '2026-12-22',
    started_at: '2026-12-22T10:00:00+00:00',
    finished_at: '2026-12-22T10:00:02+00:00',
    created_at: '2026-12-22T10:00:00+00:00',
  },
  {
    id: 11,
    kind: 'paid_model_call',
    label: 'Chat model call',
    estimate_cents: 4,
    actual_cents: 3,
    cost_cents: 3,
    service: 'openai/gpt-4o-mini',
    status: 'succeeded',
    failed: false,
    error: '',
    day: '2026-12-21',
    started_at: '2026-12-21T10:00:00+00:00',
    finished_at: '2026-12-21T10:00:02+00:00',
    created_at: '2026-12-21T10:00:00+00:00',
  },
]

function mockApi(initial: {
  spent_cents: number
  left_cents: number
  monthly_limit_cents: number
  job_limit_cents: number
  free_only?: boolean
}): Call[] {
  const calls: Call[] = []
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    calls.push({ path, init })
    if (path === '/api/admin/money' && (init?.method ?? 'GET') === 'GET') {
      return Promise.resolve(
        jsonResponse({
          month: '2026-12',
          spent_cents: initial.spent_cents,
          left_cents: initial.left_cents,
          monthly_limit_cents: initial.monthly_limit_cents,
          job_limit_cents: initial.job_limit_cents,
          free_only: initial.free_only === true,
          jobs,
        }),
      )
    }
    if (path === '/api/admin/money' && init?.method === 'PUT') {
      const body = JSON.parse(String(init.body)) as {
        monthly_limit_cents: number
        job_limit_cents: number
        free_only?: boolean
      }
      return Promise.resolve(
        jsonResponse({
          month: '2026-12',
          spent_cents: initial.spent_cents,
          left_cents: body.monthly_limit_cents - initial.spent_cents,
          monthly_limit_cents: body.monthly_limit_cents,
          job_limit_cents: body.job_limit_cents,
          free_only: body.free_only === true,
          jobs,
        }),
      )
    }
    return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return calls
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('owner money card', () => {
  it('shows this month total, what is left, limits and job costs', async () => {
    mockApi({
      spent_cents: 123,
      left_cents: 377,
      monthly_limit_cents: 500,
      job_limit_cents: 100,
    })
    render(<OwnerMoneyCard />)

    expect(await screen.findByTestId('money-spent')).toHaveTextContent('$1.23')
    expect(screen.getByTestId('money-left')).toHaveTextContent('$3.77')
    expect(screen.getByLabelText('Monthly limit (USD)')).toHaveValue(5)
    expect(screen.getByLabelText('Per-job limit (USD)')).toHaveValue(1)
    expect(screen.getByText('Publish bakery site')).toBeInTheDocument()
    expect(screen.getByText('Failed, so this job cost nothing.')).toBeInTheDocument()
    expect(screen.getByText('Chat model call')).toBeInTheDocument()
    expect(screen.getByText('openai/gpt-4o-mini · 2026-12-21')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('saves new owner limits in dollars and shows the new amount left', async () => {
    const calls = mockApi({
      spent_cents: 123,
      left_cents: 377,
      monthly_limit_cents: 500,
      job_limit_cents: 100,
    })
    render(<OwnerMoneyCard />)
    await screen.findByTestId('money-spent')

    fireEvent.change(screen.getByLabelText('Monthly limit (USD)'), {
      target: { value: '10.00' },
    })
    fireEvent.change(screen.getByLabelText('Per-job limit (USD)'), {
      target: { value: '2.00' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save limits' }))

    await waitFor(() =>
      expect(screen.getByTestId('money-left')).toHaveTextContent('$8.77'),
    )
    expect(screen.getByText('Limits saved.')).toBeInTheDocument()
    const put = calls.find((call) => call.init?.method === 'PUT')
    expect(put).toBeTruthy()
    expect(JSON.parse(String(put?.init?.body))).toEqual({
      monthly_limit_cents: 1000,
      job_limit_cents: 200,
      free_only: false,
    })
  })

  it('shows and saves the free-only guard', async () => {
    const calls = mockApi({
      spent_cents: 0,
      left_cents: 500,
      monthly_limit_cents: 500,
      job_limit_cents: 100,
      free_only: false,
    })
    render(<OwnerMoneyCard />)
    await screen.findByTestId('money-spent')

    const toggle = screen.getByRole('checkbox', { name: /Free-only guard/i })
    expect(toggle).not.toBeChecked()
    expect(
      screen.getByText(/When on, any job estimated above \$0\.00 is stopped/),
    ).toBeInTheDocument()

    fireEvent.click(toggle)
    fireEvent.click(screen.getByRole('button', { name: 'Save limits' }))

    await waitFor(() =>
      expect(
        screen.getByText(
          'Limits saved. Free-only guard is on: paid jobs are stopped before they run.',
        ),
      ).toBeInTheDocument(),
    )
    const put = calls.find((call) => call.init?.method === 'PUT')
    expect(JSON.parse(String(put?.init?.body))).toMatchObject({ free_only: true })
    expect(toggle).toBeChecked()
  })
})
