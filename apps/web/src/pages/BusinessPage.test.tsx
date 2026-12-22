import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import BusinessPage from './BusinessPage'
import { formatCents } from '../lib/money'
import type {
  BusinessCall,
  BusinessCompany,
  BusinessDashboard,
  BusinessPayment,
  BusinessQuote,
  BusinessTeamMember,
} from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function localToday(): string {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(
    now.getDate(),
  ).padStart(2, '0')}`
}

function offsetDay(days: number): string {
  const now = new Date()
  const next = new Date(now.getFullYear(), now.getMonth(), now.getDate() + days)
  return `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}-${String(
    next.getDate(),
  ).padStart(2, '0')}`
}

function emptyDashboard(today: string): BusinessDashboard {
  return {
    today,
    month: today.slice(0, 7),
    due_follow_ups: [],
    overdue_follow_up_count: 0,
    new_leads_no_call: [],
    unpaid_payments: [],
    pipeline: { new: 0, interested: 0, call_booked: 0, sold: 0, lost: 0, total: 0 },
    revenue: {
      month: today.slice(0, 7),
      last_month: '2026-11',
      this_month_cents: 0,
      last_month_cents: 0,
      unpaid_cents: 0,
      expected_cents: 0,
      invoiced_cents: 0,
    },
    team: [],
  }
}

function sampleCompany(overrides: Partial<BusinessCompany> = {}): BusinessCompany {
  const stamp = '2026-12-10T10:00:00+00:00'
  return {
    id: 'co-1',
    company_name: 'Northwind Bakery',
    location: 'Halifax, NS',
    services: 'Bread, pastries, custom cakes',
    website_status: 'old',
    social_google: 'https://maps.google.com/northwind',
    social_instagram: '@northwind',
    social_facebook: 'northwindbakery',
    phone: '+1 902 555 0100',
    email: 'hello@northwind.example',
    source: 'Walk-in',
    status: 'interested',
    assigned_to: 'tm-1',
    assigned_to_name: 'Sam Rivera',
    notes: 'Call before noon.',
    research_profile: {},
    created_at: stamp,
    last_touched_at: stamp,
    call_count: 1,
    last_called_at: '2026-12-12T09:30',
    next_follow_up: offsetDay(-2),
    follow_up_overdue: true,
    ...overrides,
  }
}

function sampleTeam(overrides: Partial<BusinessTeamMember> = {}): BusinessTeamMember {
  return {
    id: 'tm-1',
    name: 'Sam Rivera',
    email: 'sam@example.com',
    created_at: '2026-12-01T10:00:00+00:00',
    updated_at: '2026-12-01T10:00:00+00:00',
    open_follow_up_count: 2,
    open_follow_ups: [
      {
        company_id: 'co-1',
        company_name: 'Northwind Bakery',
        due_date: offsetDay(-2),
        overdue: true,
        outcome: 'interested',
      },
      {
        company_id: 'co-2',
        company_name: 'Harbour Dental',
        due_date: localToday(),
        overdue: false,
        outcome: 'follow_up',
      },
    ],
    ...overrides,
  }
}

function sampleQuote(overrides: Partial<BusinessQuote> = {}): BusinessQuote {
  const stamp = '2026-12-17T14:30:00+00:00'
  return {
    id: 'quote-1',
    company_id: 'co-1',
    company_name: 'Willow & Stone Coffee',
    name: 'Hana Sato',
    email: 'hana@willowandstone.example',
    business_name: 'Willow & Stone Coffee',
    need: 'A wholesale ordering page with a simple checkout for cafés.',
    budget: '$2,500–$5,000',
    phone: '+1 503-555-0187',
    status: 'draft_started',
    notification_status: 'sent',
    notification_error: '',
    notification_message_id: 'msg-1',
    reply_status: 'sent',
    reply_error: '',
    reply_body: 'Hi Hana, thanks for reaching out.',
    reply_message_id: 'msg-2',
    draft_status: 'started',
    draft_error: '',
    built_site_id: 'site-1',
    built_site_draft: true,
    source: 'tzhhmsites quote form',
    price_status: 'ready',
    price_recommended_cents: 340000,
    price_low_cents: 280000,
    price_high_cents: 420000,
    price_currency: 'CAD',
    price_reasons: [
      'The ordering page needs product listings and order details.',
      'A simple checkout adds payment setup.',
    ],
    price_confidence: 'medium',
    price_confidence_note: 'Confirm the number of products before a firm quote.',
    price_scope: { kind: 'site', pages: null, features: ['Payments'], vague: false },
    price_error: '',
    price_source: 'test-model',
    price_suggested_at: stamp,
    accepted_price_cents: null,
    accepted_price_note: '',
    accepted_price_at: null,
    activity: [
      {
        at: stamp,
        action: 'Sent quote notification',
        detail: 'Email sent to tzhhmsites@agentmail.to (message msg-1).',
        status: 'ok',
      },
      {
        at: stamp,
        action: 'Replied to customer',
        detail: 'Reply sent to hana@willowandstone.example (message msg-2).',
        status: 'ok',
      },
      {
        at: stamp,
        action: 'Started built-site draft',
        detail: 'Created draft “Willow & Stone Coffee — website draft” in Websites (site site-1).',
        status: 'ok',
      },
    ],
    created_at: stamp,
    updated_at: stamp,
    ...overrides,
  }
}

function sampleDashboard(today: string, team: BusinessTeamMember[]): BusinessDashboard {
  return {
    today,
    month: '2026-12',
    due_follow_ups: [
      {
        company_id: 'co-1',
        company_name: 'Northwind Bakery',
        company_status: 'interested',
        caller_id: 'tm-1',
        caller_name: 'Sam Rivera',
        last_caller_name: 'Sam Rivera',
        outcome: 'interested',
        due_date: offsetDay(-2),
        overdue: true,
        days_overdue: 2,
      },
      {
        company_id: 'co-2',
        company_name: 'Harbour Dental',
        company_status: 'call_booked',
        caller_id: 'tm-1',
        caller_name: 'Sam Rivera',
        last_caller_name: 'Sam Rivera',
        outcome: 'follow_up',
        due_date: today,
        overdue: false,
        days_overdue: 0,
      },
    ],
    overdue_follow_up_count: 1,
    new_leads_no_call: [
      {
        id: 'co-3',
        company_name: 'Fresh Lead Co',
        location: 'Moncton, NB',
        status: 'new',
        assigned_to: null,
        assigned_to_name: null,
        created_at: '2026-12-14T10:00:00+00:00',
        last_touched_at: '2026-12-14T10:00:00+00:00',
      },
    ],
    unpaid_payments: [
      {
        id: 'pay-2',
        company_id: 'co-2',
        company_name: 'Harbour Dental',
        project_name: 'Booking page',
        amount_cents: 120000,
        status: 'expected',
        payment_date: today,
        note: 'Waiting on deposit',
        created_at: '2026-12-14T10:00:00+00:00',
        updated_at: '2026-12-14T10:00:00+00:00',
      },
    ],
    pipeline: { new: 1, interested: 1, call_booked: 1, sold: 0, lost: 0, total: 3 },
    revenue: {
      month: '2026-12',
      last_month: '2026-11',
      this_month_cents: 200000,
      last_month_cents: 50000,
      unpaid_cents: 170000,
      expected_cents: 120000,
      invoiced_cents: 50000,
    },
    team,
  }
}

type ServerOptions = {
  companies?: BusinessCompany[]
  calls?: BusinessCall[]
  payments?: BusinessPayment[]
  quotes?: BusinessQuote[]
  team?: BusinessTeamMember[]
  dashboard?: BusinessDashboard
}

function installServer(options: ServerOptions = {}) {
  const today = localToday()
  const state = {
    companies: [...(options.companies ?? [])],
    calls: [...(options.calls ?? [])],
    payments: [...(options.payments ?? [])],
    quotes: [...(options.quotes ?? [])],
    team: [...(options.team ?? [])],
    dashboard: options.dashboard ?? emptyDashboard(today),
  }
  const requests: { url: string; method: string; body?: Record<string, unknown> }[] = []
  let counter = 20
  const nextId = (prefix: string) => `${prefix}-${counter++}`

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const parsed = new URL(String(input), 'http://test.local')
    const path = parsed.pathname
    const method = (init?.method ?? 'GET').toUpperCase()
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : undefined
    requests.push({ url: path + parsed.search, method, body })

    if (path === '/api/business/companies' && method === 'GET') {
      return jsonResponse(state.companies)
    }
    if (path === '/api/business/companies' && method === 'POST' && body) {
      const assigned = (body.assigned_to as string | null) ?? null
      const created: BusinessCompany = {
        id: nextId('co'),
        company_name: String(body.company_name),
        location: String(body.location ?? ''),
        services: String(body.services ?? ''),
        website_status: (body.website_status as BusinessCompany['website_status']) ?? 'none',
        social_google: String(body.social_google ?? ''),
        social_instagram: String(body.social_instagram ?? ''),
        social_facebook: String(body.social_facebook ?? ''),
        phone: String(body.phone ?? ''),
        email: String(body.email ?? ''),
        source: String(body.source ?? ''),
        status: (body.status as BusinessCompany['status']) ?? 'new',
        assigned_to: assigned,
        assigned_to_name: state.team.find((member) => member.id === assigned)?.name ?? null,
        notes: String(body.notes ?? ''),
        research_profile: {},
        created_at: '2026-12-15T10:00:00+00:00',
        last_touched_at: '2026-12-15T10:00:00+00:00',
        call_count: 0,
        last_called_at: null,
        next_follow_up: null,
        follow_up_overdue: false,
      }
      state.companies.unshift(created)
      return jsonResponse(created, 201)
    }
    const companyMatch = path.match(/^\/api\/business\/companies\/([^/]+)$/)
    if (companyMatch && method === 'PATCH' && body) {
      const index = state.companies.findIndex((company) => company.id === companyMatch[1])
      const updated = { ...state.companies[index], ...body } as BusinessCompany
      state.companies[index] = updated
      return jsonResponse(updated)
    }
    if (path === '/api/business/team' && method === 'GET') {
      return jsonResponse(state.team)
    }
    if (path === '/api/business/team' && method === 'POST' && body) {
      const created: BusinessTeamMember = {
        id: nextId('tm'),
        name: String(body.name),
        email: String(body.email ?? ''),
        created_at: '2026-12-15T10:00:00+00:00',
        updated_at: '2026-12-15T10:00:00+00:00',
        open_follow_up_count: 0,
        open_follow_ups: [],
      }
      state.team.push(created)
      return jsonResponse(created, 201)
    }
    if (path === '/api/business/calls' && method === 'GET') {
      return jsonResponse(state.calls)
    }
    if (path === '/api/business/calls' && method === 'POST' && body) {
      const company = state.companies.find((item) => item.id === body.company_id)
      if (!company) return jsonResponse({ detail: 'Company not found.' }, 404)
      const callerId = (body.caller_id as string | null) ?? null
      const member = callerId ? state.team.find((item) => item.id === callerId) : undefined
      const created: BusinessCall = {
        id: nextId('call'),
        company_id: company.id,
        company_name: company.company_name,
        company_status: company.status,
        caller_id: callerId,
        caller_name: member?.name ?? String(body.caller_name ?? 'Unassigned'),
        called_at: String(body.called_at ?? '2026-12-15T10:30'),
        outcome: body.outcome as BusinessCall['outcome'],
        notes: String(body.notes ?? ''),
        next_follow_up: (body.next_follow_up as string | null) ?? null,
        checklist: body.checklist as BusinessCall['checklist'],
        created_at: '2026-12-15T10:35:00+00:00',
      }
      state.calls.unshift(created)
      return jsonResponse(created, 201)
    }
    if (path === '/api/business/payments' && method === 'GET') {
      return jsonResponse(state.payments)
    }
    if (path === '/api/business/quotes' && method === 'GET') {
      return jsonResponse(state.quotes)
    }
    const quoteRetryMatch = path.match(/^\/api\/business\/quotes\/([^/]+)\/retry$/)
    if (quoteRetryMatch && method === 'POST') {
      const quote = state.quotes.find((item) => item.id === quoteRetryMatch[1])
      if (!quote) return jsonResponse({ detail: 'Quote not found.' }, 404)
      return jsonResponse(quote)
    }
    const quotePriceMatch = path.match(/^\/api\/business\/quotes\/([^/]+)\/price$/)
    if (quotePriceMatch && method === 'POST') {
      const quote = state.quotes.find((item) => item.id === quotePriceMatch[1])
      if (!quote) return jsonResponse({ detail: 'Quote not found.' }, 404)
      quote.price_status = 'ready'
      quote.price_recommended_cents = 320000
      quote.price_low_cents = 260000
      quote.price_high_cents = 400000
      quote.price_reasons = ['Nexus read the scope again.']
      quote.price_confidence = 'medium'
      quote.price_confidence_note = ''
      quote.price_error = ''
      return jsonResponse(quote)
    }
    if (quotePriceMatch && method === 'PATCH' && body) {
      const quote = state.quotes.find((item) => item.id === quotePriceMatch[1])
      if (!quote) return jsonResponse({ detail: 'Quote not found.' }, 404)
      quote.accepted_price_cents = Number(body.amount_cents)
      quote.accepted_price_note = String(body.note ?? '')
      quote.accepted_price_at = '2026-12-18T12:00:00+00:00'
      quote.updated_at = '2026-12-18T12:00:00+00:00'
      quote.activity = [
        ...quote.activity,
        {
          at: '2026-12-18T12:00:00+00:00',
          action: 'Accepted quote price',
          detail: 'Saved by the owner.',
          status: 'ok',
        },
      ]
      const company = state.companies.find((item) => item.id === quote.company_id)
      if (company) {
        company.accepted_price_cents = quote.accepted_price_cents
        company.accepted_price_note = quote.accepted_price_note
        company.accepted_price_currency = 'CAD'
        company.accepted_price_at = quote.accepted_price_at
      }
      return jsonResponse(quote)
    }
    if (path === '/api/business/payments' && method === 'POST' && body) {
      const company = state.companies.find((item) => item.id === body.company_id)
      if (!company) return jsonResponse({ detail: 'Company not found.' }, 404)
      const created: BusinessPayment = {
        id: nextId('pay'),
        company_id: company.id,
        company_name: company.company_name,
        project_name: String(body.project_name),
        amount_cents: Number(body.amount_cents),
        status: body.status as BusinessPayment['status'],
        payment_date: String(body.payment_date),
        note: String(body.note ?? ''),
        created_at: '2026-12-15T10:40:00+00:00',
        updated_at: '2026-12-15T10:40:00+00:00',
      }
      state.payments.unshift(created)
      return jsonResponse(created, 201)
    }
    const paymentMatch = path.match(/^\/api\/business\/payments\/([^/]+)$/)
    if (paymentMatch && method === 'PATCH' && body) {
      const index = state.payments.findIndex((payment) => payment.id === paymentMatch[1])
      const updated = { ...state.payments[index], ...body } as BusinessPayment
      state.payments[index] = updated
      return jsonResponse(updated)
    }
    if (path === '/api/business/dashboard' && method === 'GET') {
      return jsonResponse(state.dashboard)
    }
    if (path === '/api/business/follow-ups' && method === 'GET') {
      return jsonResponse(state.dashboard.due_follow_ups)
    }
    if (path === '/api/business/researcher/leads' && method === 'GET') {
      return jsonResponse({
        leads: [],
        alerts: [],
        counts: { total: 0 },
        quota: {
          limits: { first_hour: 3, first_day: 5, first_week: 10, per_day: 100 },
          window: 'first_hour',
          limit: 3,
          used: 0,
          remaining: 3,
          limit_reached: false,
          next_available_at: null,
          note: 'AgentMail limits: 3 different recipients in the first hour, 5 in the first day, 10 in the first week, then 100 a day.',
          queued: 0,
        },
      })
    }
    if (path === '/api/business/call-sheets' && method === 'GET') {
      return jsonResponse({ items: [], hidden: [] })
    }
    if (path === '/api/jobs' && method === 'GET') {
      return jsonResponse({ items: [], count: 0, total: 0, all: false })
    }
    return jsonResponse({ detail: `Unhandled ${method} ${path}` }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { state, requests }
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/business']}>
      <BusinessPage />
    </MemoryRouter>,
  )
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Business page', () => {
  it('shows honest empty states, zero totals and the next step', async () => {
    const { requests } = installServer()
    renderPage()

    expect(await screen.findByText(/Start with one company/i)).toBeInTheDocument()
    expect(screen.queryByText('Demo — sample data')).not.toBeInTheDocument()
    expect(screen.getByText(/No companies yet/i)).toBeInTheDocument()
    expect(screen.getByText(/No calls logged yet/i)).toBeInTheDocument()
    expect(screen.getByText(/No payments recorded yet/i)).toBeInTheDocument()
    expect(screen.getByText(/No team members yet/i)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'business ledger' })).toHaveAttribute(
      'href',
      '/business/ledger',
    )
    expect(screen.getByRole('link', { name: 'Add your first company' })).toHaveAttribute(
      'href',
      '#business-company-form',
    )

    const revenue = screen.getByRole('region', { name: 'Revenue' })
    expect(within(revenue).getAllByText(formatCents(0)).length).toBeGreaterThanOrEqual(3)
    const pipeline = screen.getByRole('region', { name: 'Pipeline' })
    expect(within(pipeline).getByRole('button', { name: /New/ })).toHaveTextContent('0')
    expect(requests.some((request) => request.url.startsWith('/api/business/dashboard'))).toBe(true)
    expect(requests.some((request) => request.url.startsWith('/api/business/companies'))).toBe(true)
  })

  it('shows overdue and due follow-ups, new leads, unpaid payments, pipeline and revenue', async () => {
    const today = localToday()
    const team = [sampleTeam()]
    const companies = [
      sampleCompany(),
      sampleCompany({
        id: 'co-2',
        company_name: 'Harbour Dental',
        status: 'call_booked',
        location: 'Dartmouth, NS',
        next_follow_up: today,
        follow_up_overdue: false,
        call_count: 1,
        notes: '',
      }),
      sampleCompany({
        id: 'co-3',
        company_name: 'Fresh Lead Co',
        status: 'new',
        assigned_to: null,
        assigned_to_name: null,
        call_count: 0,
        last_called_at: null,
        next_follow_up: null,
        follow_up_overdue: false,
      }),
    ]
    const payments: BusinessPayment[] = [
      {
        id: 'pay-1',
        company_id: 'co-1',
        company_name: 'Northwind Bakery',
        project_name: 'Site refresh',
        amount_cents: 200000,
        status: 'paid',
        payment_date: '2026-12-08',
        note: 'Final invoice paid',
        created_at: '2026-12-08T10:00:00+00:00',
        updated_at: '2026-12-08T10:00:00+00:00',
      },
      {
        id: 'pay-2',
        company_id: 'co-2',
        company_name: 'Harbour Dental',
        project_name: 'Booking page',
        amount_cents: 120000,
        status: 'expected',
        payment_date: today,
        note: 'Waiting on deposit',
        created_at: '2026-12-14T10:00:00+00:00',
        updated_at: '2026-12-14T10:00:00+00:00',
      },
    ]
    const calls: BusinessCall[] = [
      {
        id: 'call-1',
        company_id: 'co-1',
        company_name: 'Northwind Bakery',
        company_status: 'interested',
        caller_id: 'tm-1',
        caller_name: 'Sam Rivera',
        called_at: '2026-12-12T09:30',
        outcome: 'interested',
        notes: 'Maya wants a site refresh before spring.',
        next_follow_up: offsetDay(-2),
        checklist: {
          contacted: true,
          decision_maker_reached: true,
          interested: true,
          price_discussed: false,
          follow_up_required: true,
          sold: false,
        },
        created_at: '2026-12-12T09:35:00+00:00',
      },
    ]
    installServer({
      companies,
      calls,
      payments,
      team,
      dashboard: sampleDashboard(today, team),
    })
    renderPage()

    const attention = await screen.findByRole('region', { name: 'Needs attention' })
    expect(within(attention).getByText('Northwind Bakery')).toBeInTheDocument()
    expect(within(attention).getAllByText('Caller: Sam Rivera')).toHaveLength(2)
    expect(within(attention).getByText('Overdue by 2 days')).toBeInTheDocument()
    expect(within(attention).getByText('Due today')).toBeInTheDocument()
    expect(within(attention).getByText('Harbour Dental')).toBeInTheDocument()
    expect(within(attention).getByText('Fresh Lead Co')).toBeInTheDocument()
    expect(within(attention).getByText(/Booking page/)).toBeInTheDocument()

    const pipeline = screen.getByRole('region', { name: 'Pipeline' })
    expect(within(pipeline).getByText('3 companies')).toBeInTheDocument()
    expect(within(pipeline).getByRole('button', { name: /New/ })).toHaveTextContent('1')
    expect(within(pipeline).getByRole('button', { name: /Interested/ })).toHaveTextContent('1')
    expect(within(pipeline).getByRole('button', { name: /Call booked/ })).toHaveTextContent('1')
    expect(within(pipeline).getByRole('button', { name: /Sold/ })).toHaveTextContent('0')

    const revenue = screen.getByRole('region', { name: 'Revenue' })
    expect(within(revenue).getByText('This month').parentElement).toHaveTextContent(
      formatCents(200000),
    )
    expect(within(revenue).getByText(/November 2026/).parentElement).toHaveTextContent(
      formatCents(50000),
    )
    expect(within(revenue).getByText('Unpaid total').parentElement).toHaveTextContent(
      formatCents(170000),
    )

    const companiesRegion = screen.getByRole('region', { name: 'Companies' })
    const northwind = within(companiesRegion).getByRole('article', { name: 'Northwind Bakery' })
    expect(within(northwind).getByText(/Halifax, NS/)).toBeInTheDocument()
    expect(within(northwind).getByText('Old website')).toBeInTheDocument()
    expect(within(northwind).getByText('Call before noon.')).toBeInTheDocument()
    expect(within(northwind).getByText('+1 902 555 0100 · hello@northwind.example')).toBeInTheDocument()
    expect(within(northwind).getByText(/overdue/)).toBeInTheDocument()

    const callsRegion = screen.getByRole('region', { name: 'Calls' })
    expect(within(callsRegion).getByText('Maya wants a site refresh before spring.')).toBeInTheDocument()
    expect(within(callsRegion).getByText(/Checked: Contacted · Decision maker reached · Interested · Follow-up required/)).toBeInTheDocument()

    const paymentsRegion = screen.getByRole('region', { name: 'Payments' })
    expect(within(paymentsRegion).getByText('Site refresh')).toBeInTheDocument()
    expect(within(paymentsRegion).getAllByText(/Booking page/).length).toBeGreaterThan(0)

    const teamRegion = screen.getByRole('region', { name: 'Team' })
    expect(within(teamRegion).getByText('sam@example.com')).toBeInTheDocument()
    expect(within(teamRegion).getByText('2 open follow-ups')).toBeInTheDocument()
    const samFollowUps = within(teamRegion).getByRole('list', {
      name: 'Open follow-ups for Sam Rivera',
    })
    expect(within(samFollowUps).getByText('Northwind Bakery')).toBeInTheDocument()
    expect(within(samFollowUps).getByText('Harbour Dental')).toBeInTheDocument()
    expect(within(samFollowUps).getByText('Due today')).toBeInTheDocument()

    // Pipeline stage filters the company list.
    fireEvent.click(within(pipeline).getByRole('button', { name: /New/ }))
    expect(within(companiesRegion).getByRole('article', { name: 'Fresh Lead Co' })).toBeInTheDocument()
    expect(
      within(companiesRegion).queryByRole('article', { name: 'Northwind Bakery' }),
    ).not.toBeInTheDocument()
    expect(within(pipeline).getByRole('button', { name: /New/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
  })

  it('shows quote requests with contact details, status and what Nexus did', async () => {
    const quote = sampleQuote()
    const freshQuote = sampleQuote({
      id: 'quote-2',
      name: 'Maya Chen',
      email: 'maya@cedarcafe.example',
      business_name: 'Cedar Cafe',
      need: 'A booking page for weekend brunch.',
      budget: '',
      status: 'new',
      notification_status: 'pending',
      reply_status: 'pending',
      draft_status: 'pending',
      built_site_id: null,
      activity: [],
    })
    installServer({ quotes: [quote, freshQuote] })
    renderPage()

    const attention = await screen.findByRole('region', { name: 'Needs attention' })
    expect(within(attention).getByText('New quote requests')).toBeInTheDocument()
    expect(within(attention).getByText('Cedar Cafe')).toBeInTheDocument()
    expect(within(attention).getByRole('link', { name: 'View quote' })).toHaveAttribute(
      'href',
      '#business-quotes',
    )

    const region = screen.getByRole('region', { name: 'Quote requests' })
    const article = within(region).getByRole('article', {
      name: 'Quote from Hana Sato at Willow & Stone Coffee',
    })
    expect(within(article).getByText('Draft started')).toBeInTheDocument()
    expect(within(article).getAllByText(/hana@willowandstone.example/).length).toBeGreaterThan(0)
    expect(within(article).getByText('+1 503-555-0187', { exact: false })).toBeInTheDocument()
    expect(within(article).getByText('A wholesale ordering page with a simple checkout for cafés.')).toBeInTheDocument()
    expect(within(article).getByText('$2,500–$5,000')).toBeInTheDocument()
    expect(within(article).getByText('Sent to tzhhmsites@agentmail.to')).toBeInTheDocument()
    expect(within(article).getByText('What Nexus did')).toBeInTheDocument()
    expect(within(article).getByText('Sent quote notification')).toBeInTheDocument()
    expect(within(article).getByText('Replied to customer')).toBeInTheDocument()
    expect(within(article).getByText('Started built-site draft')).toBeInTheDocument()
    expect(within(article).getByRole('link', { name: 'Open draft' })).toHaveAttribute(
      'href',
      '/websites?site=site-1',
    )
    expect(within(article).getByText('View reply sent')).toBeInTheDocument()
    expect(within(article).getByText('Hi Hana, thanks for reaching out.')).toBeInTheDocument()

    const freshArticle = within(region).getByRole('article', {
      name: 'Quote from Maya Chen at Cedar Cafe',
    })
    expect(within(freshArticle).getByText('New')).toBeInTheDocument()
    expect(within(freshArticle).getByText('Not provided')).toBeInTheDocument()
    expect(within(freshArticle).getAllByText('Pending')).toHaveLength(3)
  })

  it('retries failed quote steps and links a finished site', async () => {
    const failedQuote = sampleQuote({
      id: 'quote-3',
      reply_status: 'failed',
      reply_error: 'Mailbox unavailable',
      built_site_draft: false,
    })
    const { requests } = installServer({ quotes: [failedQuote] })
    renderPage()

    const region = await screen.findByRole('region', { name: 'Quote requests' })
    const article = within(region).getByRole('article', {
      name: 'Quote from Hana Sato at Willow & Stone Coffee',
    })
    expect(within(article).getByRole('link', { name: 'Open site' })).toHaveAttribute(
      'href',
      '/websites?site=site-1',
    )
    fireEvent.click(within(article).getByRole('button', { name: 'Retry Nexus steps' }))
    await waitFor(() =>
      expect(
        requests.some(
          (item) =>
            item.method === 'POST' && item.url === '/api/business/quotes/quote-3/retry',
        ),
      ).toBe(true),
    )
    expect(
      await screen.findByText('Nexus is retrying the remaining quote steps.'),
    ).toBeInTheDocument()
  })

  it('adds a company with its fields and refreshes the company list', async () => {
    const { requests } = installServer()
    renderPage()
    await screen.findByText(/Start with one company/i)

    const form = screen.getByRole('form', { name: 'Add a company' })
    fireEvent.change(within(form).getByLabelText('Company name'), {
      target: { value: 'Northwind Bakery' },
    })
    fireEvent.change(within(form).getByLabelText('Location'), {
      target: { value: 'Halifax, NS' },
    })
    fireEvent.change(within(form).getByLabelText('Services'), {
      target: { value: 'Bread, pastries' },
    })
    fireEvent.change(within(form).getByLabelText('Website status'), {
      target: { value: 'old' },
    })
    fireEvent.change(within(form).getByLabelText('Phone'), {
      target: { value: '+1 902 555 0100' },
    })
    fireEvent.change(within(form).getByLabelText('Email'), {
      target: { value: 'hello@northwind.example' },
    })
    fireEvent.change(within(form).getByLabelText('Source'), {
      target: { value: 'Walk-in' },
    })
    fireEvent.change(within(form).getByLabelText('Notes'), {
      target: { value: 'Call before noon.' },
    })
    fireEvent.click(within(form).getByRole('button', { name: 'Add company' }))

    await waitFor(() =>
      expect(
        requests.some(
          (request) => request.method === 'POST' && request.url === '/api/business/companies',
        ),
      ).toBe(true),
    )
    const post = requests.find(
      (request) => request.method === 'POST' && request.url === '/api/business/companies',
    )
    expect(post?.body).toMatchObject({
      company_name: 'Northwind Bakery',
      location: 'Halifax, NS',
      services: 'Bread, pastries',
      website_status: 'old',
      phone: '+1 902 555 0100',
      email: 'hello@northwind.example',
      source: 'Walk-in',
      notes: 'Call before noon.',
      status: 'new',
      assigned_to: null,
    })
    expect(await screen.findByText('Added Northwind Bakery.')).toBeInTheDocument()
    const companiesRegion = screen.getByRole('region', { name: 'Companies' })
    expect(
      await within(companiesRegion).findByRole('article', { name: 'Northwind Bakery' }),
    ).toBeInTheDocument()
  })

  it('logs a call assigned to a team member with an outcome, follow-up date and checklist', async () => {
    const today = localToday()
    const team = [sampleTeam({ open_follow_up_count: 0, open_follow_ups: [] })]
    const companies = [sampleCompany({ next_follow_up: null, follow_up_overdue: false })]
    const server = installServer({
      companies,
      team,
      dashboard: {
        ...emptyDashboard(today),
        pipeline: { new: 0, interested: 1, call_booked: 0, sold: 0, lost: 0, total: 1 },
        team,
      },
    })
    renderPage()
    await screen.findByRole('region', { name: 'Calls' })

    const form = screen.getByRole('form', { name: 'Log a call' })
    fireEvent.change(within(form).getByLabelText('Company'), {
      target: { value: 'co-1' },
    })
    fireEvent.change(within(form).getByLabelText('Caller'), {
      target: { value: 'tm-1' },
    })
    fireEvent.change(within(form).getByLabelText('Date and time'), {
      target: { value: '2026-12-15T10:30' },
    })
    fireEvent.change(within(form).getByLabelText('Outcome'), {
      target: { value: 'follow_up' },
    })
    fireEvent.change(within(form).getByLabelText('Next follow-up date'), {
      target: { value: '2026-12-20' },
    })
    fireEvent.change(within(form).getByLabelText('Short notes'), {
      target: { value: 'Maya wants a quote for the ordering page.' },
    })
    fireEvent.click(within(form).getByLabelText('Contacted'))
    fireEvent.click(within(form).getByLabelText('Decision maker reached'))
    fireEvent.click(within(form).getByLabelText('Follow-up required'))
    fireEvent.click(within(form).getByRole('button', { name: 'Log call' }))

    await waitFor(() =>
      expect(
        server.requests.some(
          (request) => request.method === 'POST' && request.url === '/api/business/calls',
        ),
      ).toBe(true),
    )
    const post = server.requests.find(
      (request) => request.method === 'POST' && request.url === '/api/business/calls',
    )
    expect(post?.body).toMatchObject({
      company_id: 'co-1',
      caller_id: 'tm-1',
      called_at: '2026-12-15T10:30',
      outcome: 'follow_up',
      next_follow_up: '2026-12-20',
      notes: 'Maya wants a quote for the ordering page.',
      checklist: {
        contacted: true,
        decision_maker_reached: true,
        interested: false,
        price_discussed: false,
        follow_up_required: true,
        sold: false,
      },
    })
    expect(await screen.findByText('Call logged for Northwind Bakery.')).toBeInTheDocument()
    const callsRegion = screen.getByRole('region', { name: 'Calls' })
    expect(
      within(callsRegion).getByText('Maya wants a quote for the ordering page.'),
    ).toBeInTheDocument()
    expect(within(callsRegion).getAllByText(/Sam Rivera/).length).toBeGreaterThan(0)
  })

  it('requires a follow-up date when a call needs a follow-up', async () => {
    const today = localToday()
    const team = [sampleTeam({ open_follow_up_count: 0, open_follow_ups: [] })]
    const companies = [sampleCompany({ next_follow_up: null, follow_up_overdue: false })]
    const server = installServer({
      companies,
      team,
      dashboard: {
        ...emptyDashboard(today),
        pipeline: { new: 0, interested: 1, call_booked: 0, sold: 0, lost: 0, total: 1 },
        team,
      },
    })
    renderPage()
    await screen.findByRole('region', { name: 'Calls' })

    const form = screen.getByRole('form', { name: 'Log a call' })
    fireEvent.change(within(form).getByLabelText('Company'), {
      target: { value: 'co-1' },
    })
    fireEvent.change(within(form).getByLabelText('Outcome'), {
      target: { value: 'follow_up' },
    })
    fireEvent.click(within(form).getByRole('button', { name: 'Log call' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Add a next follow-up date for this call.',
    )
    expect(
      server.requests.some(
        (request) => request.method === 'POST' && request.url === '/api/business/calls',
      ),
    ).toBe(false)
  })

  it('records a payment and marks an expected payment as paid', async () => {
    const today = localToday()
    const team = [sampleTeam({ open_follow_up_count: 0, open_follow_ups: [] })]
    const companies = [sampleCompany({ next_follow_up: null, follow_up_overdue: false })]
    const expectedPayment: BusinessPayment = {
      id: 'pay-2',
      company_id: 'co-1',
      company_name: 'Northwind Bakery',
      project_name: 'Booking page',
      amount_cents: 120000,
      status: 'expected',
      payment_date: '2027-01-15',
      note: 'Waiting on deposit',
      created_at: '2026-12-14T10:00:00+00:00',
      updated_at: '2026-12-14T10:00:00+00:00',
    }
    const server = installServer({
      companies,
      team,
      payments: [expectedPayment],
      dashboard: {
        ...emptyDashboard(today),
        pipeline: { new: 0, interested: 1, call_booked: 0, sold: 0, lost: 0, total: 1 },
        unpaid_payments: [expectedPayment],
        team,
      },
    })
    renderPage()
    const paymentsRegion = await screen.findByRole('region', { name: 'Payments' })

    const form = screen.getByRole('form', { name: 'Record a payment' })
    fireEvent.change(within(form).getByLabelText('Company'), {
      target: { value: 'co-1' },
    })
    fireEvent.change(within(form).getByLabelText('Project'), {
      target: { value: 'Site refresh' },
    })
    fireEvent.change(within(form).getByLabelText('Amount'), {
      target: { value: '1500.50' },
    })
    fireEvent.change(within(form).getByLabelText('Status'), {
      target: { value: 'paid' },
    })
    fireEvent.change(within(form).getByLabelText('Note (optional)'), {
      target: { value: 'Paid in full' },
    })
    fireEvent.click(within(form).getByRole('button', { name: 'Record payment' }))

    await waitFor(() =>
      expect(
        server.requests.some(
          (request) => request.method === 'POST' && request.url === '/api/business/payments',
        ),
      ).toBe(true),
    )
    const post = server.requests.find(
      (request) => request.method === 'POST' && request.url === '/api/business/payments',
    )
    expect(post?.body).toMatchObject({
      company_id: 'co-1',
      project_name: 'Site refresh',
      amount_cents: 150050,
      status: 'paid',
      note: 'Paid in full',
    })
    expect(await screen.findByText('Recorded payment for Northwind Bakery.')).toBeInTheDocument()
    expect(await within(paymentsRegion).findByText('Site refresh')).toBeInTheDocument()
    expect(within(paymentsRegion).getByText('Paid in full')).toBeInTheDocument()

    // Marking a planned payment as paid records today's date so this month's revenue counts it.
    const markButtons = within(paymentsRegion).getAllByRole('button', {
      name: 'Mark Booking page as paid',
    })
    fireEvent.click(markButtons[markButtons.length - 1])
    await waitFor(() =>
      expect(
        server.requests.some(
          (request) =>
            request.method === 'PATCH' && request.url === '/api/business/payments/pay-2',
        ),
      ).toBe(true),
    )
    const patch = server.requests.find(
      (request) => request.method === 'PATCH' && request.url === '/api/business/payments/pay-2',
    )
    expect(patch?.body).toEqual({ status: 'paid', payment_date: today })
    await waitFor(() =>
      expect(
        (within(paymentsRegion).getByLabelText('Payment date for Booking page') as HTMLInputElement)
          .value,
      ).toBe(today),
    )
  })

  it('edits a payment date from the payment list', async () => {
    const today = localToday()
    const team = [sampleTeam({ open_follow_up_count: 0, open_follow_ups: [] })]
    const companies = [sampleCompany({ next_follow_up: null, follow_up_overdue: false })]
    const payment: BusinessPayment = {
      id: 'pay-2',
      company_id: 'co-1',
      company_name: 'Northwind Bakery',
      project_name: 'Booking page',
      amount_cents: 120000,
      status: 'invoiced',
      payment_date: today,
      note: 'Invoice sent',
      created_at: '2026-12-14T10:00:00+00:00',
      updated_at: '2026-12-14T10:00:00+00:00',
    }
    const server = installServer({
      companies,
      team,
      payments: [payment],
      dashboard: {
        ...emptyDashboard(today),
        pipeline: { new: 0, interested: 1, call_booked: 0, sold: 0, lost: 0, total: 1 },
        unpaid_payments: [payment],
        team,
      },
    })
    renderPage()
    const paymentsRegion = await screen.findByRole('region', { name: 'Payments' })

    fireEvent.change(within(paymentsRegion).getByLabelText('Payment date for Booking page'), {
      target: { value: '2026-12-20' },
    })
    await waitFor(() =>
      expect(
        server.requests.some(
          (request) =>
            request.method === 'PATCH' && request.url === '/api/business/payments/pay-2',
        ),
      ).toBe(true),
    )
    const patch = server.requests.find(
      (request) => request.method === 'PATCH' && request.url === '/api/business/payments/pay-2',
    )
    expect(patch?.body).toEqual({ payment_date: '2026-12-20' })
    expect(await screen.findByText('Updated the date for Booking page.')).toBeInTheDocument()
  })

  it('adds a team member and shows their open follow-ups', async () => {
    const today = localToday()
    const server = installServer({
      dashboard: {
        ...emptyDashboard(today),
        pipeline: { new: 0, interested: 1, call_booked: 0, sold: 0, lost: 0, total: 1 },
      },
      companies: [sampleCompany()],
    })
    renderPage()
    await screen.findByRole('region', { name: 'Team' })

    const form = screen.getByRole('form', { name: 'Add a team member' })
    fireEvent.change(within(form).getByLabelText('Name'), {
      target: { value: 'Avery Stone' },
    })
    fireEvent.change(within(form).getByLabelText('Email'), {
      target: { value: 'avery@example.com' },
    })
    fireEvent.click(within(form).getByRole('button', { name: 'Add team member' }))

    await waitFor(() =>
      expect(
        server.requests.some(
          (request) => request.method === 'POST' && request.url === '/api/business/team',
        ),
      ).toBe(true),
    )
    const post = server.requests.find(
      (request) => request.method === 'POST' && request.url === '/api/business/team',
    )
    expect(post?.body).toEqual({ name: 'Avery Stone', email: 'avery@example.com' })
    expect(await screen.findByText('Added Avery Stone to the team.')).toBeInTheDocument()
    const teamRegion = screen.getByRole('region', { name: 'Team' })
    expect(within(teamRegion).getByText('Avery Stone')).toBeInTheDocument()
    expect(within(teamRegion).getByText('avery@example.com')).toBeInTheDocument()
    expect(within(teamRegion).getByText('No open follow-ups')).toBeInTheDocument()
  })

  it('shows the dynamic price suggestion, reasons and confidence, then saves an edited price', async () => {
    const quote = sampleQuote()
    const server = installServer({ quotes: [quote] })
    renderPage()

    const region = await screen.findByRole('region', { name: 'Quote requests' })
    const article = within(region).getByRole('article', {
      name: 'Quote from Hana Sato at Willow & Stone Coffee',
    })
    const price = within(article).getByRole('region', {
      name: 'Price for Willow & Stone Coffee',
    })
    expect(within(price).getByText(/3,400\.00/)).toBeInTheDocument()
    expect(within(price).getByText(/2,800\.00/)).toBeInTheDocument()
    expect(within(price).getByText('Why this range')).toBeInTheDocument()
    expect(
      within(price).getByText('The ordering page needs product listings and order details.'),
    ).toBeInTheDocument()
    expect(
      within(price).getByText('Confirm the number of products before a firm quote.'),
    ).toBeInTheDocument()
    expect(within(price).getByText('Medium')).toBeInTheDocument()

    const amount = within(price).getByLabelText('Accept or edit price (CAD)')
    expect(amount).toHaveValue('3400.00')
    fireEvent.change(amount, { target: { value: '3600' } })
    fireEvent.change(within(price).getByLabelText('Price note'), {
      target: { value: 'Includes online ordering.' },
    })
    fireEvent.click(within(price).getByRole('button', { name: 'Accept price' }))

    await waitFor(() =>
      expect(
        server.requests.some(
          (item) =>
            item.method === 'PATCH' && item.url === '/api/business/quotes/quote-1/price',
        ),
      ).toBe(true),
    )
    const patch = server.requests.find(
      (item) => item.method === 'PATCH' && item.url === '/api/business/quotes/quote-1/price',
    )
    expect(patch?.body).toEqual({
      amount_cents: 360000,
      note: 'Includes online ordering.',
    })
    expect(await screen.findByText('Saved the price for Willow & Stone Coffee.')).toBeInTheDocument()
    expect(
      within(price).getByText(/Accepted price:.*3,600\.00.*Includes online ordering\./),
    ).toBeInTheDocument()
    expect(within(price).getByRole('button', { name: 'Save price' })).toBeInTheDocument()
  })

  it('shows a plain failed price state with a manual price input and retry', async () => {
    const failedQuote = sampleQuote({
      id: 'quote-4',
      price_status: 'failed',
      price_recommended_cents: null,
      price_low_cents: null,
      price_high_cents: null,
      price_reasons: [],
      price_confidence: '',
      price_confidence_note: '',
      price_error: 'Nexus could not suggest a price right now. Add a price by hand.',
    })
    const server = installServer({ quotes: [failedQuote] })
    renderPage()

    const region = await screen.findByRole('region', { name: 'Quote requests' })
    const article = within(region).getByRole('article', {
      name: 'Quote from Hana Sato at Willow & Stone Coffee',
    })
    const price = within(article).getByRole('region', {
      name: 'Price for Willow & Stone Coffee',
    })
    expect(
      within(price).getByText(/Nexus could not suggest a price right now/),
    ).toBeInTheDocument()
    const amount = within(price).getByLabelText('Accept or edit price (CAD)')
    expect(amount).toHaveValue('')
    fireEvent.change(amount, { target: { value: '2500' } })
    fireEvent.click(within(price).getByRole('button', { name: 'Accept price' }))
    await waitFor(() =>
      expect(
        server.requests.some(
          (item) =>
            item.method === 'PATCH' && item.url === '/api/business/quotes/quote-4/price',
        ),
      ).toBe(true),
    )
    fireEvent.click(within(price).getByRole('button', { name: 'Try price again' }))
    await waitFor(() =>
      expect(
        server.requests.some(
          (item) =>
            item.method === 'POST' && item.url === '/api/business/quotes/quote-4/price',
        ),
      ).toBe(true),
    )
  })
})
