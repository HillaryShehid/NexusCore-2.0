import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PaymentsPage from './PaymentsPage'
import type { PaymentEntry, PaymentSummary } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const payments: PaymentEntry[] = [
  {
    id: 'pay-1',
    entry_date: '2026-12-14',
    counterparty: 'Maple Roofing',
    direction: 'in',
    amount_cents: 90000,
    currency: 'USD',
    status: 'paid',
    created_at: '2026-12-14T10:00:00+00:00',
    updated_at: '2026-12-14T10:00:00+00:00',
  },
  {
    id: 'pay-2',
    entry_date: '2026-12-13',
    counterparty: 'Font licence',
    direction: 'out',
    amount_cents: 12000,
    currency: 'USD',
    status: 'pending',
    created_at: '2026-12-13T10:00:00+00:00',
    updated_at: '2026-12-13T10:00:00+00:00',
  },
]

const filledSummary: PaymentSummary = {
  current_month: '2026-12',
  totals: [
    {
      currency: 'USD',
      in_cents: 90000,
      out_cents: 0,
      net_cents: 90000,
      count: 1,
    },
  ],
}

function installFetch(options: {
  payments?: PaymentEntry[]
  summary?: PaymentSummary
  requests?: { url: string; method: string; body?: unknown }[]
}) {
  const requests = options.requests ?? []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })

    if (url === '/api/payments' && method === 'GET') {
      return jsonResponse(options.payments ?? [])
    }
    if (url === '/api/payments/summary' && method === 'GET') {
      return jsonResponse(
        options.summary ?? { current_month: '2026-12', totals: [] },
      )
    }
    if (url === '/api/payments' && method === 'POST') {
      return jsonResponse({ ...payments[0], id: 'pay-3', ...body }, 201)
    }
    if (url.startsWith('/api/payments/') && method === 'PATCH') {
      return jsonResponse({ ...payments[0], ...body })
    }
    if (url.startsWith('/api/payments/') && method === 'DELETE') {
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

describe('Payments page', () => {
  it('shows an honest empty state and a zero total when nothing is stored', async () => {
    installFetch({})
    render(<PaymentsPage />)

    expect(await screen.findByText('No payments yet')).toBeInTheDocument()
    expect(screen.getByText(/This page holds your incoming and outgoing charges/i)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Add the first payment' })).toHaveAttribute(
      'href',
      '#payment-form',
    )
    const summary = screen.getByRole('region', { name: 'Payment summary' })
    expect(within(summary).getByText('Paid charges this month').parentElement).toHaveTextContent('0')
    expect(within(summary).getByText('Money in').parentElement).toHaveTextContent('$0.00')
  })

  it('shows stored charges and the current-month totals by currency', async () => {
    installFetch({ payments, summary: filledSummary })
    render(<PaymentsPage />)

    expect(await screen.findByText('Maple Roofing')).toBeInTheDocument()
    expect(screen.getByText('Font licence')).toBeInTheDocument()
    const charges = screen.getByRole('region', { name: 'Charges' })
    expect(within(charges).getByText('Paid')).toBeInTheDocument()
    expect(within(charges).getByText('Pending')).toBeInTheDocument()

    const summary = screen.getByRole('region', { name: 'Payment summary' })
    expect(within(summary).getByText('Money in').parentElement).toHaveTextContent('$900.00')
    expect(within(summary).getByText('Money out').parentElement).toHaveTextContent('$0.00')
    expect(within(summary).getByText('Net').parentElement).toHaveTextContent('$900.00')
    expect(screen.getByRole('region', { name: 'Current month by currency' })).toHaveTextContent(
      'USD',
    )
  })

  it('adds a payment through the API and refreshes the list', async () => {
    const requests = installFetch({ payments, summary: filledSummary })
    render(<PaymentsPage />)
    await screen.findByText('Maple Roofing')

    fireEvent.change(screen.getByLabelText('Payer or payee'), {
      target: { value: 'Cedar Contracting' },
    })
    fireEvent.change(screen.getByLabelText('Amount'), {
      target: { value: '300' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add payment' }))

    await waitFor(() =>
      expect(
        requests.some(
          (request) => request.method === 'POST' && request.url === '/api/payments',
        ),
      ).toBe(true),
    )
    const post = requests.find(
      (request) => request.method === 'POST' && request.url === '/api/payments',
    )
    expect(post?.body).toMatchObject({
      counterparty: 'Cedar Contracting',
      amount_cents: 30000,
      currency: 'USD',
      direction: 'in',
      status: 'pending',
    })
    expect(await screen.findByText('Added the Cedar Contracting payment.')).toBeInTheDocument()
  })
})
