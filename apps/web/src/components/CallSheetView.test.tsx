import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CallSheetView from './CallSheetView'
import type { BusinessCallSheet } from '../lib/api'

type Call = { path: string; method: string; body?: unknown }

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

function sampleSheet(overrides: Partial<BusinessCallSheet> = {}): BusinessCallSheet {
  return {
    company_id: 'co-1',
    company_name: 'Willow & Stone Coffee',
    contact_name: 'Hana Sato',
    phone: '+1 503-555-0187',
    source: 'Replied interested',
    status: 'interested',
    site_built: true,
    site_status: 'Built and published: Willow & Stone Coffee',
    site_title: 'Willow & Stone Coffee',
    site_url: 'https://willow.hilalinventions.workers.dev',
    price_quoted: 'Quoted $600 CAD',
    price_quoted_cents: 60000,
    last_message: 'They replied: Yes, we want online ordering.',
    last_message_day: '2026-12-20',
    last_contact_day: '2026-12-20',
    next_step: 'Site is built. Ask for their text or feedback.',
    next_call_date: '',
    call_sheet_outcome: '',
    call_sheet_note: '',
    talking_points: [
      'They replied interested. Mention their reply and ask what matters most.',
      'They asked for: Online ordering for wholesale beans.',
      'You quoted $600 CAD. Confirm the deposit.',
      'The site is built and waiting for their text.',
    ],
    ...overrides,
  }
}

function mockApi(options: { sheet?: BusinessCallSheet; outcome?: unknown } = {}): Call[] {
  const calls: Call[] = []
  const sheet = options.sheet ?? sampleSheet()
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ path, method, body })
    if (path === '/api/business/call-sheets/co-1' && method === 'GET') {
      return Promise.resolve(jsonResponse(sheet))
    }
    if (path === '/api/business/call-sheets/co-1/outcome' && method === 'POST') {
      const payload = body as { outcome: string; note: string; next_date?: string | null }
      return Promise.resolve(
        jsonResponse(
          options.outcome ?? {
            do_not_call: false,
            hidden_reason: '',
            sheet: sampleSheet({
              next_step: payload.next_date
                ? `Call back on ${payload.next_date}.`
                : sheet.next_step,
              next_call_date: payload.next_date ?? '',
              call_sheet_outcome: payload.outcome,
              call_sheet_note: payload.note,
            }),
          },
        ),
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

describe('call sheet', () => {
  it('shows company facts, 3 to 5 talking points, Call link, and Copy number', async () => {
    const calls = mockApi()
    const writeText = vi.fn(async () => undefined)
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    })
    render(<CallSheetView companyId="co-1" onBack={vi.fn()} />)

    expect(
      await screen.findByRole('heading', { name: 'Willow & Stone Coffee' }),
    ).toBeInTheDocument()
    const callLink = screen.getByRole('link', {
      name: 'Call Willow & Stone Coffee at +1 503-555-0187',
    })
    expect(callLink).toHaveAttribute('href', 'tel:+15035550187')
    expect(screen.getByText('Hana Sato')).toBeInTheDocument()
    expect(screen.getByText('Quoted $600 CAD')).toBeInTheDocument()
    expect(screen.getByText('Built and published: Willow & Stone Coffee')).toBeInTheDocument()
    expect(screen.getByText(/They replied: Yes, we want online ordering/)).toBeInTheDocument()
    expect(
      screen.getByText('Site is built. Ask for their text or feedback.'),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Before the call' })).toBeInTheDocument()
    for (const point of sampleSheet().talking_points) {
      expect(screen.getByText(point)).toBeInTheDocument()
    }
    expect(screen.getByRole('heading', { name: 'After the call' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Copy number/ }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('+1 503-555-0187'))
    expect(screen.getByRole('button', { name: /Copied/ })).toBeInTheDocument()
    expect(calls.some((call) => call.method === 'GET')).toBe(true)
  })

  it('saves Interested with one line and a next date, then updates the sheet', async () => {
    const calls = mockApi()
    const onChanged = vi.fn()
    render(<CallSheetView companyId="co-1" onBack={vi.fn()} onChanged={onChanged} />)
    await screen.findByRole('heading', { name: 'Willow & Stone Coffee' })

    fireEvent.change(screen.getByLabelText('Outcome'), {
      target: { value: 'interested' },
    })
    fireEvent.change(screen.getByLabelText('One line about the call'), {
      target: { value: 'Wants the 2 page build.' },
    })
    fireEvent.change(screen.getByLabelText('Next date (optional)'), {
      target: { value: '2027-01-05' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save outcome' }))

    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1))
    const post = calls.find((call) => call.method === 'POST')
    expect(post?.path).toBe('/api/business/call-sheets/co-1/outcome')
    expect(post?.body).toEqual({
      outcome: 'interested',
      note: 'Wants the 2 page build.',
      next_date: '2027-01-05',
    })
    expect(screen.getByRole('status')).toHaveTextContent('Outcome saved')
    expect(screen.getByText('Call back on 2027-01-05.')).toBeInTheDocument()
  })

  it('saves Do not call again and tells the list to hide the company', async () => {
    const calls = mockApi({
      outcome: {
        do_not_call: true,
        hidden_reason: 'Asked to stop calling.',
        sheet: null,
      },
    })
    const onHidden = vi.fn()
    render(<CallSheetView companyId="co-1" onBack={vi.fn()} onHidden={onHidden} />)
    await screen.findByRole('heading', { name: 'Willow & Stone Coffee' })

    fireEvent.change(screen.getByLabelText('Outcome'), {
      target: { value: 'do_not_call' },
    })
    expect(screen.queryByLabelText('Next date (optional)')).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('One line about the call'), {
      target: { value: 'Asked to stop calling.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save outcome' }))

    await waitFor(() => expect(onHidden).toHaveBeenCalledWith('Asked to stop calling.'))
    const post = calls.find((call) => call.method === 'POST')
    expect(post?.body).toEqual({
      outcome: 'do_not_call',
      note: 'Asked to stop calling.',
      next_date: null,
    })
  })

  it('shows Ask for the number when the phone is missing and hides Call', async () => {
    mockApi({
      sheet: sampleSheet({
        phone: '',
        talking_points: [
          'No phone on record. Ask for the number before you call.',
          'No contact name on record. Ask who handles the website.',
          'No quote on record. Ask what they need and if they have a website.',
        ],
      }),
    })
    render(<CallSheetView companyId="co-1" onBack={vi.fn()} />)

    expect(
      await screen.findByRole('heading', { name: 'Willow & Stone Coffee' }),
    ).toBeInTheDocument()
    expect(screen.getAllByText('Ask for the number').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByText(/Ask for the number before you call/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Call Willow/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Copy number/ })).not.toBeInTheDocument()
  })
})
