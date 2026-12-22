import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CallSheetsPanel from './CallSheetsPanel'
import type { BusinessCallSheet, BusinessCallSheetList } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

const list: BusinessCallSheetList = {
  items: [
    {
      company_id: 'co-1',
      company_name: 'Willow & Stone Coffee',
      last_contact_day: '2026-12-20',
      next_step: 'They are interested. Call and confirm the next step.',
      source: 'Replied interested',
      status: 'interested',
      priority: 0,
      next_call_date: '',
    },
    {
      company_id: 'co-2',
      company_name: 'Aster Yoga',
      last_contact_day: '',
      next_step: 'First call. Ask what they need.',
      source: 'Google Maps',
      status: 'new',
      priority: 1,
      next_call_date: '',
    },
  ],
  hidden: [
    {
      company_id: 'co-9',
      company_name: 'No Calls Ltd',
      reason: 'Asked to stop calling.',
      marked_at: '2026-12-21T10:00:00+00:00',
    },
  ],
}

const sheet: BusinessCallSheet = {
  company_id: 'co-1',
  company_name: 'Willow & Stone Coffee',
  contact_name: 'Hana Sato',
  phone: '+1 503-555-0187',
  source: 'Replied interested',
  status: 'interested',
  site_built: false,
  site_status: 'Not built yet',
  site_title: '',
  site_url: '',
  price_quoted: 'Not quoted yet',
  price_quoted_cents: null,
  last_message: 'They replied: Yes, we want online ordering.',
  last_message_day: '2026-12-20',
  last_contact_day: '2026-12-20',
  next_step: 'They are interested. Call and confirm the next step.',
  next_call_date: '',
  call_sheet_outcome: '',
  call_sheet_note: '',
  talking_points: [
    'They replied interested. Mention their reply and ask what matters most.',
    'Ask for Hana Sato and confirm they handle the website.',
    'No quote on record. Ask what they need and if they have a website.',
  ],
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('call sheets list', () => {
  it('shows one compact row per company in order, with the hidden reason line', async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input)
      if (path === '/api/business/call-sheets') return Promise.resolve(jsonResponse(list))
      if (path === '/api/business/call-sheets/co-1') return Promise.resolve(jsonResponse(sheet))
      return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
    })
    vi.stubGlobal('fetch', fetchMock)
    render(<CallSheetsPanel />)

    expect(await screen.findByText('Willow & Stone Coffee')).toBeInTheDocument()
    expect(screen.getByText('Aster Yoga')).toBeInTheDocument()
    expect(screen.getByText('2026-12-20')).toBeInTheDocument()
    expect(screen.getByText('No contact yet')).toBeInTheDocument()
    expect(
      screen.getByText('They are interested. Call and confirm the next step.'),
    ).toBeInTheDocument()
    expect(screen.getByText('First call. Ask what they need.')).toBeInTheDocument()
    expect(screen.getByText(/Hidden from call sheets:/)).toHaveTextContent(
      'No Calls Ltd — Asked to stop calling.',
    )

    const rows = screen.getAllByRole('button', { name: /^Open call sheet for/ })
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveAccessibleName(/Willow & Stone Coffee/)
  })

  it('opens a sheet from the list and returns to the list', async () => {
    let listCalls = 0
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input)
      if (path === '/api/business/call-sheets') {
        listCalls += 1
        return Promise.resolve(jsonResponse(list))
      }
      if (path === '/api/business/call-sheets/co-1') return Promise.resolve(jsonResponse(sheet))
      return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
    })
    vi.stubGlobal('fetch', fetchMock)
    const onChanged = vi.fn()
    render(<CallSheetsPanel onChanged={onChanged} />)
    await screen.findByText('Willow & Stone Coffee')

    fireEvent.click(
      screen.getByRole('button', { name: /^Open call sheet for Willow & Stone Coffee/ }),
    )
    expect(
      await screen.findByRole('heading', { name: 'Willow & Stone Coffee' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Call Willow & Stone Coffee/ })).toHaveAttribute(
      'href',
      'tel:+15035550187',
    )
    expect(screen.queryByText(/Hidden from call sheets:/)).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Call sheets/ }))
    await waitFor(() => expect(listCalls).toBe(2))
    expect(await screen.findByText('Aster Yoga')).toBeInTheDocument()
  })

  it('shows the quiet empty state when there are no companies', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(jsonResponse({ items: [], hidden: [] }))),
    )
    render(<CallSheetsPanel />)
    expect(await screen.findByText(/No companies need a call sheet yet/)).toBeInTheDocument()
  })
})
