import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PartnersPage from './PartnersPage'
import type { Partner, PartnerInteraction } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function partner(overrides: Partial<Partner> = {}): Partner {
  return {
    id: 'partner-1',
    name: 'North Star Studio',
    role: 'Design partner',
    contact: 'hello@northstar.example',
    status: 'active',
    interaction_count: 0,
    last_interaction_on: null,
    created_at: '2026-12-14T10:00:00+00:00',
    updated_at: '2026-12-14T10:00:00+00:00',
    ...overrides,
  }
}

function interaction(overrides: Partial<PartnerInteraction> = {}): PartnerInteraction {
  return {
    id: 'interaction-1',
    partner_id: 'partner-1',
    occurred_on: '2026-12-10',
    summary: 'Agreed on the home page.',
    created_at: '2026-12-10T10:00:00+00:00',
    ...overrides,
  }
}

function installFetch(initialPartners: Partner[], initialInteractions: PartnerInteraction[] = []) {
  const state = {
    partners: [...initialPartners],
    interactions: [...initialInteractions],
  }
  const requests: { url: string; method: string; body?: Record<string, unknown> }[] = []

  function detail(id: string) {
    const found = state.partners.find((item) => item.id === id)
    if (!found) return null
    const rows = state.interactions.filter((item) => item.partner_id === id)
    return {
      ...found,
      interaction_count: rows.length,
      last_interaction_on: rows[0]?.occurred_on ?? null,
      interactions: rows,
    }
  }

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : undefined
    requests.push({ url, method, body })

    if (url === '/api/partners' && method === 'GET') {
      return jsonResponse(
        state.partners.map((item) => {
          const rows = state.interactions.filter((log) => log.partner_id === item.id)
          return {
            ...item,
            interaction_count: rows.length,
            last_interaction_on: rows[0]?.occurred_on ?? null,
          }
        }),
      )
    }
    if (url === '/api/partners' && method === 'POST') {
      const created = partner({
        id: `partner-${state.partners.length + 1}`,
        name: String(body?.name),
        role: String(body?.role),
        contact: String(body?.contact),
        status: body?.status as Partner['status'],
      })
      state.partners = [created, ...state.partners]
      return jsonResponse(created, 201)
    }
    if (url.endsWith('/interactions') && method === 'POST') {
      const partnerId = url.split('/')[3]
      const created = interaction({
        id: `interaction-${state.interactions.length + 1}`,
        partner_id: partnerId,
        occurred_on: String(body?.occurred_on),
        summary: String(body?.summary),
      })
      state.interactions = [created, ...state.interactions]
      return jsonResponse(created, 201)
    }
    if (url.startsWith('/api/partners/') && method === 'PATCH') {
      const id = url.split('/').pop()
      const current = state.partners.find((item) => item.id === id)
      if (!current) return jsonResponse({ detail: 'Missing' }, 404)
      const updated = { ...current, ...body } as Partner
      state.partners = state.partners.map((item) => (item.id === id ? updated : item))
      return jsonResponse(updated)
    }
    if (url.startsWith('/api/partners/') && method === 'DELETE') {
      const id = url.split('/').pop()
      state.partners = state.partners.filter((item) => item.id !== id)
      state.interactions = state.interactions.filter((item) => item.partner_id !== id)
      return jsonResponse({}, 204)
    }
    if (url.startsWith('/api/partners/') && method === 'GET') {
      const id = url.split('/').pop()
      const found = detail(String(id))
      return found ? jsonResponse(found) : jsonResponse({ detail: 'Missing' }, 404)
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { requests, state }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Partners page', () => {
  it('shows an honest empty state and the action that fills it', async () => {
    installFetch([])
    render(<PartnersPage />)

    expect(await screen.findByText(/No partners yet/i)).toBeInTheDocument()
    expect(screen.getByText(/interaction log will appear here/i)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Partners' })).toBeInTheDocument()
  })

  it('shows a stored partner and its interaction log', async () => {
    installFetch([partner()], [interaction()])
    render(<PartnersPage />)

    expect(await screen.findByText('North Star Studio')).toBeInTheDocument()
    expect(await screen.findByText('Agreed on the home page.')).toBeInTheDocument()
    expect(screen.getByText('Design partner · hello@northstar.example · Active')).toBeInTheDocument()
    const summary = screen.getByRole('region', { name: 'Partner summary' })
    expect(within(summary).getByText('Partners').parentElement).toHaveTextContent('1')
    expect(within(summary).getByText('Interactions').parentElement).toHaveTextContent('1')
  })

  it('adds a partner and logs an interaction', async () => {
    const { requests } = installFetch([])
    render(<PartnersPage />)
    await screen.findByText(/No partners yet/i)

    fireEvent.change(screen.getByLabelText('Partner name'), {
      target: { value: 'Cedar Contracting' },
    })
    fireEvent.change(screen.getByLabelText('Partner role'), {
      target: { value: 'Build partner' },
    })
    fireEvent.change(screen.getByLabelText('Partner contact'), {
      target: { value: 'sam@cedar.example' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add partner' }))

    expect(await screen.findByText('Added Cedar Contracting.')).toBeInTheDocument()
    const list = screen.getByRole('region', { name: 'Partner list' })
    expect(await within(list).findByText('Cedar Contracting')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Interaction summary'), {
      target: { value: 'They sent the quote.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Log interaction' }))
    expect(await screen.findByText('Interaction saved to the log.')).toBeInTheDocument()
    expect(screen.getByText('They sent the quote.')).toBeInTheDocument()

    const partnerPost = requests.find(
      (item) => item.method === 'POST' && item.url === '/api/partners',
    )
    expect(partnerPost?.body).toEqual({
      name: 'Cedar Contracting',
      role: 'Build partner',
      contact: 'sam@cedar.example',
      status: 'active',
    })
  })

  it('edits and removes a partner', async () => {
    const { requests } = installFetch([partner()])
    render(<PartnersPage />)
    await screen.findByText('North Star Studio')

    fireEvent.click(screen.getByRole('button', { name: 'Edit partner North Star Studio' }))
    fireEvent.change(screen.getByLabelText('Partner role'), {
      target: { value: 'Build partner' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save partner' }))
    expect(await screen.findByText('Saved North Star Studio.')).toBeInTheDocument()

    const patch = requests.find(
      (item) => item.method === 'PATCH' && item.url === '/api/partners/partner-1',
    )
    expect(patch?.body).toMatchObject({ role: 'Build partner' })

    fireEvent.click(screen.getByRole('button', { name: 'Remove partner North Star Studio' }))
    await waitFor(() =>
      expect(screen.queryByText('North Star Studio')).not.toBeInTheDocument(),
    )
    expect(screen.getByText(/No partners yet/i)).toBeInTheDocument()
  })
})
