import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import WebsitesPage from './WebsitesPage'
import type { Website } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const site: Website = {
  id: 'site-1',
  name: 'Nexus',
  url: 'https://example.com',
  status: 'not_checked',
  status_code: null,
  last_checked_at: null,
  last_error: null,
  created_at: '2026-12-14T10:00:00+00:00',
  updated_at: '2026-12-14T10:00:00+00:00',
}

function installFetch(sites: Website[]) {
  const requests: { url: string; method: string; body?: unknown }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })
    if (url === '/api/websites' && method === 'GET') {
      return jsonResponse(sites)
    }
    if (url === '/api/websites' && method === 'POST') {
      const created = {
        ...site,
        id: 'site-2',
        name: body.name,
        url: body.url,
      }
      sites.unshift(created)
      return jsonResponse(created, 201)
    }
    if (url === '/api/websites/site-1' && method === 'PATCH') {
      const updated = { ...sites[0], ...body, status: 'not_checked' as const }
      sites[0] = updated
      return jsonResponse(updated)
    }
    if (url === '/api/websites/site-1/check' && method === 'POST') {
      const checked: Website = {
        ...sites[0],
        status: 'up',
        status_code: 200,
        last_checked_at: '2026-12-14T10:05:00+00:00',
      }
      sites[0] = checked
      return jsonResponse(checked)
    }
    if (url === '/api/websites/site-1' && method === 'DELETE') {
      sites.splice(0, 1)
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

describe('Websites page', () => {
  it('shows an honest empty state before a site is added', async () => {
    installFetch([])
    render(<WebsitesPage />)

    expect(await screen.findByText(/No websites yet/i)).toBeInTheDocument()
    expect(screen.getByText('Sites').parentElement).toHaveTextContent('0')
    expect(screen.queryByText('Not checked yet')).not.toBeInTheDocument()
  })

  it('adds a site and shows its not-checked status', async () => {
    const requests = installFetch([])
    render(<WebsitesPage />)
    await screen.findByText(/No websites yet/i)

    fireEvent.change(screen.getByLabelText('Name'), {
      target: { value: 'Example Studio' },
    })
    fireEvent.change(screen.getByLabelText('URL'), {
      target: { value: 'https://example.com' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add website' }))

    expect(await screen.findByText('Example Studio')).toBeInTheDocument()
    expect(screen.getByText('Not checked yet')).toBeInTheDocument()
    expect(
      requests.find((item) => item.method === 'POST')?.body,
    ).toEqual({ name: 'Example Studio', url: 'https://example.com' })
  })

  it('runs a check and shows the real result and time', async () => {
    installFetch([site])
    render(<WebsitesPage />)
    expect(await screen.findByText('Nexus')).toBeInTheDocument()
    expect(screen.getByText('Not checked yet')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Check now' }))

    expect(await screen.findByText('Up · HTTP 200')).toBeInTheDocument()
    expect(screen.getByText(/answered\./)).toBeInTheDocument()
    expect(screen.getByText(/Dec 14, 10:05/i)).toBeInTheDocument()
  })

  it('edits a site and resets the stale result when the URL changes', async () => {
    const requests = installFetch([{ ...site, status: 'up', status_code: 200 }])
    render(<WebsitesPage />)
    await screen.findByText('Nexus')

    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    fireEvent.change(screen.getByLabelText('URL'), {
      target: { value: 'https://example.org' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))

    await waitFor(() =>
      expect(screen.getByText('Not checked yet')).toBeInTheDocument(),
    )
    expect(
      requests.find((item) => item.method === 'PATCH')?.body,
    ).toEqual({ name: 'Nexus', url: 'https://example.org' })
  })
})
