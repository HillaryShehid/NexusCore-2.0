import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import BusinessPage from './BusinessPage'
import type { LedgerEntry, LedgerSummary } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const emptyMonth = (month: string) => ({
  month,
  revenue_cents: 0,
  cost_cents: 0,
  net_cents: 0,
  entry_count: 0,
})

const filledSummary: LedgerSummary = {
  current_month: '2026-12',
  current: {
    month: '2026-12',
    revenue_cents: 150000,
    cost_cents: 2000,
    net_cents: 148000,
    entry_count: 2,
  },
  months: [
    {
      month: '2026-12',
      revenue_cents: 150000,
      cost_cents: 2000,
      net_cents: 148000,
      entry_count: 2,
    },
    {
      month: '2026-11',
      revenue_cents: 50000,
      cost_cents: 10000,
      net_cents: 40000,
      entry_count: 2,
    },
    emptyMonth('2026-10'),
    emptyMonth('2026-09'),
  ],
}

const entries: LedgerEntry[] = [
  {
    id: 'entry-1',
    entry_date: '2026-12-14',
    label: 'Website deposit',
    amount_cents: 150000,
    kind: 'revenue',
    note: 'First half',
    created_at: '2026-12-14T10:00:00+00:00',
    updated_at: '2026-12-14T10:00:00+00:00',
  },
  {
    id: 'entry-2',
    entry_date: '2026-12-13',
    label: 'Hosting',
    amount_cents: 2000,
    kind: 'cost',
    note: null,
    created_at: '2026-12-13T10:00:00+00:00',
    updated_at: '2026-12-13T10:00:00+00:00',
  },
]

function installFetch(options: {
  entries?: LedgerEntry[]
  summary?: LedgerSummary
  requests?: { url: string; method: string; body?: unknown }[]
}) {
  const requests = options.requests ?? []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })

    if (url === '/api/business/entries' && method === 'GET') {
      return jsonResponse(options.entries ?? [])
    }
    if (url === '/api/business/summary' && method === 'GET') {
      return jsonResponse(
        options.summary ?? {
          current_month: '2026-12',
          current: emptyMonth('2026-12'),
          months: [
            emptyMonth('2026-12'),
            emptyMonth('2026-11'),
            emptyMonth('2026-10'),
            emptyMonth('2026-09'),
          ],
        },
      )
    }
    if (url === '/api/business/entries' && method === 'POST') {
      return jsonResponse({ ...entries[0], id: 'entry-3', ...body }, 201)
    }
    if (url.startsWith('/api/business/entries/') && method === 'PATCH') {
      return jsonResponse({ ...entries[0], ...body })
    }
    if (url.startsWith('/api/business/entries/') && method === 'DELETE') {
      return jsonResponse({}, 204)
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return requests
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Business page', () => {
  it('shows an honest empty state and a zero summary when nothing is stored', async () => {
    installFetch({})
    render(<BusinessPage />)

    expect(await screen.findByText('No ledger entries yet')).toBeInTheDocument()
    expect(screen.getByText(/This page holds your monthly revenue and cost entries/i)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Add the first entry' })).toHaveAttribute(
      'href',
      '#business-entry-form',
    )
    const summary = screen.getByRole('region', { name: 'Business summary' })
    expect(within(summary).getByText('Revenue this month').parentElement).toHaveTextContent('$0.00')
    expect(within(summary).getByText('Entries').parentElement).toHaveTextContent('0')
  })

  it('shows stored entries and the current and previous month totals', async () => {
    installFetch({ entries, summary: filledSummary })
    render(<BusinessPage />)

    expect(await screen.findByText('Website deposit')).toBeInTheDocument()
    expect(screen.getByText('Hosting')).toBeInTheDocument()
    expect(screen.getByText('First half')).toBeInTheDocument()

    const summary = screen.getByRole('region', { name: 'Business summary' })
    expect(within(summary).getByText('Revenue this month').parentElement).toHaveTextContent(
      '$1,500.00',
    )
    expect(within(summary).getByText('Cost this month').parentElement).toHaveTextContent(
      '$20.00',
    )
    expect(within(summary).getByText('Net this month').parentElement).toHaveTextContent(
      '$1,480.00',
    )
    expect(screen.getByRole('region', { name: 'Last three months' })).toHaveTextContent(
      'November 2026',
    )
  })

  it('adds an entry through the API and refreshes the ledger', async () => {
    const requests = installFetch({ entries, summary: filledSummary })
    render(<BusinessPage />)
    await screen.findByText('Website deposit')

    fireEvent.change(screen.getByLabelText('Label'), {
      target: { value: 'Retainer' },
    })
    fireEvent.change(screen.getByLabelText('Amount'), {
      target: { value: '400.50' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add entry' }))

    await waitFor(() =>
      expect(
        requests.some(
          (request) =>
            request.method === 'POST' && request.url === '/api/business/entries',
        ),
      ).toBe(true),
    )
    const post = requests.find(
      (request) => request.method === 'POST' && request.url === '/api/business/entries',
    )
    expect(post?.body).toMatchObject({
      label: 'Retainer',
      amount_cents: 40050,
      kind: 'revenue',
    })
    expect(await screen.findByText('Added Retainer.')).toBeInTheDocument()
  })
})
