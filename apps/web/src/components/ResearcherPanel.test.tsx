import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ResearcherPanel from './ResearcherPanel'
import type {
  ResearcherLead,
  ResearcherOverview,
  ResearcherQuota,
} from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const quota: ResearcherQuota = {
  limits: { first_hour: 3, first_day: 5, first_week: 10, per_day: 100 },
  window: 'first_hour',
  limit: 3,
  used: 0,
  remaining: 3,
  limit_reached: false,
  next_available_at: null,
  note: 'AgentMail limits: 3 different recipients in the first hour, 5 in the first day, 10 in the first week, then 100 a day. 3 of 3 left in this window.',
  queued: 0,
}

function sampleLead(overrides: Partial<ResearcherLead> = {}): ResearcherLead {
  const stamp = '2026-12-17T12:00:00+00:00'
  return {
    id: 'lead-1',
    company_id: 'co-1',
    query: 'bakeries in Toronto',
    niche: 'bakeries',
    place: 'Toronto',
    name: 'Northwind Bakery',
    category: 'Bakery',
    address: '12 Main St, Toronto',
    phone: '+1 416 555 0100',
    phones: ['+1 416 555 0100'],
    email: '',
    emails: [],
    website: '',
    discovered_websites: [],
    website_status: 'none',
    socials: { facebook: 'https://facebook.com/northwind' },
    contact_form_url: '',
    contact_page_url: '',
    contact_links: [],
    owner_name: '',
    best_contact_method: 'phone',
    offerings: ['Cakes', 'Bread'],
    missing_online: ['No website listed', 'No public email listed'],
    sources: [
      { label: 'OpenStreetMap listing', url: 'https://www.openstreetmap.org/node/42' },
      { label: 'Facebook', url: 'https://facebook.com/northwind' },
    ],
    profile: { name: 'Northwind Bakery' },
    source: 'node/42',
    source_url: 'https://www.openstreetmap.org/node/42',
    score: 90,
    status: 'review',
    suggested_email: '',
    suggested_email_subject: 'Quick question about Northwind Bakery in Toronto',
    suggested_email_body:
      "Hi there,\n\nI came across Northwind Bakery. I couldn't find a website for you online.\n\nHilal Shahid\nTZHHMsites",
    email_thread_id: null,
    sent_message_id: null,
    sent_at: null,
    outreach_error: '',
    replied_at: null,
    reply_body: '',
    reply_classification: '',
    reply_alert: '',
    built_site_id: null,
    draft_status: 'none',
    draft_error: '',
    created_at: stamp,
    updated_at: stamp,
    ...overrides,
  }
}

function overviewOf(leads: ResearcherLead[], quotaValue = quota): ResearcherOverview {
  return {
    leads,
    alerts: leads.filter((lead) => lead.reply_alert),
    counts: { total: leads.length },
    quota: quotaValue,
  }
}

function installFetch(initial: ResearcherLead[], quotaValue = quota) {
  let leads = initial.map((lead) => ({ ...lead }))
  const requests: { url: string; method: string; body?: unknown }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })
    if (url === '/api/business/researcher/leads' && method === 'GET') {
      return jsonResponse(overviewOf(leads, quotaValue))
    }
    if (url === '/api/business/researcher/leads/approve-all' && method === 'POST') {
      leads = leads.map((lead) =>
        lead.status === 'review' ? { ...lead, status: 'approved' } : lead,
      )
      return jsonResponse({ ...overviewOf(leads, quotaValue), approved: 1 })
    }
    if (url === '/api/business/researcher/outreach' && method === 'POST') {
      leads = leads.map((lead) =>
        lead.status === 'approved'
          ? {
              ...lead,
              status: 'sent',
              email: 'owner-test@example.test',
              email_thread_id: 'thread-1',
              sent_at: '2026-12-17T12:05:00+00:00',
            }
          : lead,
      )
      return jsonResponse({
        sent: 1,
        queued: 0,
        failed: 0,
        skipped: 0,
        note: 'Sent 1 outreach email.',
        quota: { ...quotaValue, used: 1, remaining: 2 },
        leads,
      })
    }
    const buildMatch = url.match(/^\/api\/business\/researcher\/leads\/([^/]+)\/build$/)
    if (buildMatch && method === 'POST') {
      const lead = leads.find((item) => item.id === buildMatch[1])
      if (!lead) return jsonResponse({ detail: 'Lead not found.' }, 404)
      const updated = {
        ...lead,
        built_site_id: 'site-1',
        draft_status: 'started' as const,
        status: 'draft_started' as const,
      }
      leads = leads.map((item) => (item.id === updated.id ? updated : item))
      return jsonResponse({
        lead: updated,
        site: {
          id: 'site-1',
          title: 'Northwind Bakery — website draft',
          prompt: 'Build a site',
          html: '',
          status: 'failed',
          error: 'Draft from Researcher — open in Builder to finish.',
          model: '',
          provider: '',
          published: false,
          slug: null,
          published_at: null,
          draft: true,
          source_lead_id: lead.id,
          source_thread_id: lead.email_thread_id,
          created_at: '2026-12-17T12:06:00+00:00',
          updated_at: '2026-12-17T12:06:00+00:00',
        },
        created: true,
      })
    }
    const ackMatch = url.match(/^\/api\/business\/researcher\/leads\/([^/]+)\/ack$/)
    if (ackMatch && method === 'POST') {
      const lead = leads.find((item) => item.id === ackMatch[1])
      if (!lead) return jsonResponse({ detail: 'Lead not found.' }, 404)
      const updated = { ...lead, reply_alert: '' }
      leads = leads.map((item) => (item.id === updated.id ? updated : item))
      return jsonResponse(updated)
    }
    const contactsMatch = url.match(
      /^\/api\/business\/researcher\/leads\/([^/]+)\/contacts$/,
    )
    if (contactsMatch && method === 'POST') {
      const lead = leads.find((item) => item.id === contactsMatch[1])
      if (!lead) return jsonResponse({ detail: 'Lead not found.' }, 404)
      const updated = {
        ...lead,
        email: 'hello@northwind.example',
        emails: ['hello@northwind.example'],
        best_contact_method: 'email' as const,
        status: 'review' as const,
      }
      leads = leads.map((item) => (item.id === updated.id ? updated : item))
      return jsonResponse(updated)
    }
    const emailMatch = url.match(/^\/api\/business\/researcher\/leads\/([^/]+)$/)
    if (emailMatch && method === 'PATCH') {
      const lead = leads.find((item) => item.id === emailMatch[1])
      if (!lead) return jsonResponse({ detail: 'Lead not found.' }, 404)
      const updated = { ...lead, email: String(body?.email ?? '') }
      leads = leads.map((item) => (item.id === updated.id ? updated : item))
      return jsonResponse(updated)
    }
    const approveMatch = url.match(/^\/api\/business\/researcher\/leads\/([^/]+)\/approve$/)
    if (approveMatch && method === 'POST') {
      const lead = leads.find((item) => item.id === approveMatch[1])
      if (!lead) return jsonResponse({ detail: 'Lead not found.' }, 404)
      const updated = { ...lead, status: 'approved' as const }
      leads = leads.map((item) => (item.id === updated.id ? updated : item))
      return jsonResponse(updated)
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return requests
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('ResearcherPanel', () => {
  it('shows the public profile, source links, suggested email and quota note', async () => {
    installFetch([sampleLead()])
    render(<ResearcherPanel basePath="" />)

    const region = await screen.findByRole('region', { name: 'Researcher' })
    expect(within(region).getByText('Northwind Bakery')).toBeInTheDocument()
    expect(within(region).getAllByText(/12 Main St, Toronto/).length).toBeGreaterThan(0)
    expect(within(region).getByText('Cakes · Bread')).toBeInTheDocument()
    expect(within(region).getByText(/No website listed · No public email listed/)).toBeInTheDocument()
    expect(within(region).getByRole('link', { name: 'OpenStreetMap listing' })).toHaveAttribute(
      'href',
      'https://www.openstreetmap.org/node/42',
    )
    expect(within(region).getByText(/Quick question about Northwind Bakery in Toronto/)).toBeInTheDocument()
    expect(within(region).getByText(/I couldn't find a website for you online/)).toBeInTheDocument()
    expect(within(region).getByText(/3 different recipients in the first hour/)).toBeInTheDocument()
  })

  it('approves all, starts outreach and builds a draft from the profile', async () => {
    const requests = installFetch([sampleLead({ email: 'owner-test@example.test' })])
    render(<ResearcherPanel basePath="" />)

    const region = await screen.findByRole('region', { name: 'Researcher' })
    fireEvent.click(within(region).getByRole('button', { name: /Approve all/ }))
    await waitFor(() =>
      expect(requests.some((item) => item.url.endsWith('/approve-all'))).toBe(true),
    )
    expect(await within(region).findByText(/Approved 1 lead/)).toBeInTheDocument()

    fireEvent.click(within(region).getByRole('button', { name: /Start outreach/ }))
    await waitFor(() =>
      expect(requests.some((item) => item.url === '/api/business/researcher/outreach')).toBe(true),
    )
    expect(await within(region).findByText('Sent 1 outreach email.')).toBeInTheDocument()
    expect(within(region).getByRole('link', { name: 'Open email thread' })).toHaveAttribute(
      'href',
      '/email?thread=thread-1',
    )

    fireEvent.click(within(region).getByRole('button', { name: 'Build it' }))
    await waitFor(() =>
      expect(
        requests.some((item) => item.url === '/api/business/researcher/leads/lead-1/build'),
      ).toBe(true),
    )
    expect(await within(region).findByRole('link', { name: 'Open draft' })).toHaveAttribute(
      'href',
      '/websites?site=site-1',
    )
  })

  it('shows a reply alert with Build it and Dismiss actions', async () => {
    const requests = installFetch([
      sampleLead({
        id: 'lead-2',
        name: 'Harbour Dental',
        status: 'interested',
        email: 'hello@harbour.example',
        email_thread_id: 'thread-9',
        reply_body: 'Yes, I am interested. Tell me more.',
        reply_classification: 'interested',
        reply_alert: 'interested',
        replied_at: '2026-12-17T12:10:00+00:00',
      }),
    ])
    render(<ResearcherPanel basePath="" />)

    const alert = await screen.findByRole('article', { name: 'Reply alert for Harbour Dental' })
    expect(within(alert).getByText('Interested reply')).toBeInTheDocument()
    expect(within(alert).getByText('Yes, I am interested. Tell me more.')).toBeInTheDocument()
    expect(within(alert).getByRole('link', { name: 'Open email thread' })).toHaveAttribute(
      'href',
      '/email?thread=thread-9',
    )
    fireEvent.click(within(alert).getByRole('button', { name: 'Dismiss' }))
    await waitFor(() =>
      expect(
        requests.some((item) => item.url === '/api/business/researcher/leads/lead-2/ack'),
      ).toBe(true),
    )
  })

  it('shows every contact detail and offers contact, copy and lookup actions', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    })
    const requests = installFetch([
      sampleLead({
        id: 'lead-contact',
        name: 'Maple Bakery',
        status: 'contact_ready',
        email: '',
        emails: [],
        phone: '',
        phones: ['+1 416 555 0111'],
        website: 'https://maplebakery.example',
        discovered_websites: ['https://www.instagram.com/maplebakery'],
        website_status: 'found',
        socials: { instagram: 'https://www.instagram.com/maplebakery' },
        contact_form_url: 'https://maplebakery.example/contact',
        contact_page_url: 'https://maplebakery.example/contact',
        owner_name: 'Jane Doe',
        best_contact_method: 'contact_form',
      }),
    ])
    render(<ResearcherPanel basePath="" />)

    const region = await screen.findByRole('region', { name: 'Researcher' })
    expect(within(region).getByText('Ready to contact')).toBeInTheDocument()
    expect(within(region).getByText('Jane Doe')).toBeInTheDocument()
    expect(within(region).getAllByRole('link', { name: 'Open contact form' })[0]).toHaveAttribute(
      'href',
      'https://maplebakery.example/contact',
    )
    expect(within(region).getByRole('link', { name: 'Call +1 416 555 0111' })).toHaveAttribute(
      'href',
      'tel:+14165550111',
    )
    expect(within(region).getByRole('link', { name: 'https://www.instagram.com/maplebakery' })).toHaveAttribute(
      'href',
      'https://www.instagram.com/maplebakery',
    )

    fireEvent.click(within(region).getByRole('button', { name: 'Copy message' }))
    await waitFor(() => expect(writeText).toHaveBeenCalled())
    expect(String(writeText.mock.calls[0][0])).toContain('Northwind Bakery')
    expect(await within(region).findByText(/Message for Maple Bakery copied/)).toBeInTheDocument()

    fireEvent.click(within(region).getByRole('button', { name: 'Find contact info' }))
    await waitFor(() =>
      expect(
        requests.some(
          (item) => item.url === '/api/business/researcher/leads/lead-contact/contacts',
        ),
      ).toBe(true),
    )
    expect(await within(region).findByText(/Found 1 email address for Maple Bakery/)).toBeInTheDocument()
    expect(within(region).getByRole('link', { name: 'hello@northwind.example' })).toHaveAttribute(
      'href',
      'mailto:hello@northwind.example',
    )
  })

  it('shows the plain limit note when the daily limit is reached', async () => {
    installFetch(
      [sampleLead({ status: 'queued', email: 'queued@example.test' })],
      {
        ...quota,
        window: 'per_day',
        limit: 100,
        used: 100,
        remaining: 0,
        limit_reached: true,
        queued: 2,
        note: "AgentMail's daily limit is reached: 100 different recipients in 24 hours. The rest are queued and will send automatically.",
      },
    )
    render(<ResearcherPanel basePath="" />)

    expect(
      await screen.findByText(/AgentMail's daily limit is reached: 100 different recipients/),
    ).toBeInTheDocument()
    expect(screen.getByText(/2 queued for later/)).toBeInTheDocument()
  })
})
