import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CallsPage from './CallsPage'
import type { Business, CallRecord, CallSummary } from '../lib/api'

type State = {
  summary: CallSummary
  businesses: Business[]
  calls: CallRecord[]
}

function business(overrides: Partial<Business> = {}): Business {
  return {
    id: 'biz_1',
    name: 'Maple Roofing',
    phone: '403-555-0100',
    category: 'Roofing',
    website: null,
    status: 'interested',
    created_at: '2026-12-01T10:00:00+00:00',
    updated_at: '2026-12-01T10:00:00+00:00',
    call_count: 1,
    last_call_at: '2026-12-01T10:00:00+00:00',
    last_outcome: 'interested',
    ...overrides,
  }
}

function jsonResponse(body: unknown, status = 200) {
  return {
    ok: status < 400,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function installFetch(state: State) {
  const requests: { url: string; method: string; body?: Record<string, unknown> }[] = []

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : undefined
    requests.push({ url, method, body })

    if (url.startsWith('/api/calls/summary')) return jsonResponse(state.summary)
    if (url.startsWith('/api/calls/follow-ups')) return jsonResponse([])
    if (url === '/api/businesses' && method === 'GET') return jsonResponse(state.businesses)
    if (url === '/api/calls' && method === 'GET') return jsonResponse(state.calls)
    if (url.startsWith('/api/calls/') && method === 'DELETE') {
      const id = Number(url.split('/').pop())
      state.calls = state.calls.filter((call) => call.id !== id)
      state.summary = { ...state.summary, total_calls: state.summary.total_calls - 1 }
      return jsonResponse({}, 204)
    }
    if (url === '/api/businesses' && method === 'POST') {
      const created = business({
        id: `biz_${state.businesses.length + 1}`,
        name: String(body?.name),
        phone: (body?.phone as string) ?? null,
        status: 'found',
        call_count: 0,
        last_call_at: null,
        last_outcome: null,
      })
      state.businesses = [created, ...state.businesses]
      state.summary = { ...state.summary, total_businesses: state.businesses.length }
      return jsonResponse(created, 201)
    }
    if (url === '/api/calls' && method === 'POST') {
      const created: CallRecord = {
        id: state.calls.length + 1,
        business_id: String(body?.business_id),
        business_name: state.businesses.find((item) => item.id === body?.business_id)?.name ?? 'Unknown',
        caller: String(body?.caller),
        outcome: 'interested',
        notes: (body?.notes as string) ?? null,
        follow_up: (body?.follow_up as string) ?? null,
        created_at: '2026-12-13T12:00:00+00:00',
      }
      state.calls = [created, ...state.calls]
      state.summary = { ...state.summary, calls_today: state.summary.calls_today + 1 }
      return jsonResponse(created, 201)
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })

  vi.stubGlobal('fetch', fetchMock)
  return requests
}

let state: State

beforeEach(() => {
  state = {
    summary: {
      calls_today: 3,
      follow_ups_due: 1,
      interested: 1,
      no_answer: 2,
      total_calls: 3,
      total_businesses: 1,
    },
    businesses: [business()],
    calls: [
      {
        id: 1,
        business_id: 'biz_1',
        business_name: 'Maple Roofing',
        caller: 'Talha',
        outcome: 'interested',
        notes: null,
        follow_up: null,
        created_at: '2026-12-13T10:00:00+00:00',
      },
    ],
  }
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Calls page', () => {
  it('shows the stored counts and records', async () => {
    installFetch(state)
    render(<CallsPage />)

    const list = screen.getByRole('region', { name: 'Businesses' })
    await waitFor(() => expect(within(list).getByText('Maple Roofing')).toBeInTheDocument())

    const summary = screen.getByRole('region', { name: 'Call summary' })
    expect(within(summary).getByText('Calls today').parentElement).toHaveTextContent('3')
    expect(within(summary).getByText('Follow-ups due').parentElement).toHaveTextContent('1')
    expect(within(summary).getByText('Interested').parentElement).toHaveTextContent('1')
    expect(screen.getByText('1 stored')).toBeInTheDocument()
    expect(screen.getByText('Talha')).toBeInTheDocument()
  })

  it('adds a business and lists it straight away', async () => {
    const requests = installFetch(state)
    render(<CallsPage />)
    await waitFor(() =>
      expect(within(screen.getByRole('region', { name: 'Businesses' })).getByText('Maple Roofing')).toBeInTheDocument(),
    )

    fireEvent.change(screen.getByLabelText('Business name'), {
      target: { value: 'Cedar Contracting' },
    })
    fireEvent.change(screen.getByLabelText('Phone'), { target: { value: '403-555-0199' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add business' }))

    const list = screen.getByRole('region', { name: 'Businesses' })
    expect(await within(list).findByText('Cedar Contracting')).toBeInTheDocument()
    expect(screen.getByText('Added Cedar Contracting.')).toBeInTheDocument()

    const post = requests.find((item) => item.method === 'POST' && item.url === '/api/businesses')
    expect(post?.body).toEqual({
      name: 'Cedar Contracting',
      phone: '403-555-0199',
    })
  })

  it('logs a call against the selected business', async () => {
    const requests = installFetch(state)
    render(<CallsPage />)
    await waitFor(() =>
      expect(within(screen.getByRole('region', { name: 'Businesses' })).getByText('Maple Roofing')).toBeInTheDocument(),
    )

    fireEvent.change(screen.getByLabelText('Outcome'), { target: { value: 'interested' } })
    fireEvent.change(screen.getByLabelText('Notes'), {
      target: { value: 'Asked for a five page site.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save call' }))

    expect(
      await screen.findByText('Saved the call with Maple Roofing: Interested.'),
    ).toBeInTheDocument()

    const post = requests.find((item) => item.method === 'POST' && item.url === '/api/calls')
    expect(post?.body).toEqual({
      business_id: 'biz_1',
      caller: 'Hilal',
      outcome: 'interested',
      notes: 'Asked for a five page site.',
    })
  })

  it('removes a mistyped call', async () => {
    installFetch(state)
    render(<CallsPage />)

    const recent = screen.getByRole('region', { name: 'Recent calls' })
    await waitFor(() => expect(within(recent).getByText('Talha')).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'Remove call with Maple Roofing' }))

    expect(await screen.findByText('Removed the call with Maple Roofing.')).toBeInTheDocument()
    await waitFor(() => expect(within(recent).queryByText('Talha')).not.toBeInTheDocument())
  })

  it('says so when the backend cannot be reached', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('down')))
    render(<CallsPage />)

    expect(await screen.findByRole('alert')).toHaveTextContent('Cannot reach the NexusCore backend')
  })
})
