import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import BuilderPage from './BuilderPage'
import type { AppSpec } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const filledSpec: AppSpec = {
  id: 'spec-1',
  title: 'Barber bookings',
  prompt: 'Build a booking app for a barber shop',
  plan: {
    pages: ['Overview', 'Booking list', 'Record detail', 'Settings'],
    data: ['Booking record', 'Account'],
    steps: ['Define the fields', 'Build the views'],
  },
  status: 'draft',
  created_at: '2026-12-14T10:00:00+00:00',
  updated_at: '2026-12-14T10:00:00+00:00',
}

function installFetch(initial: AppSpec[]) {
  let specs = [...initial]
  const requests: { url: string; method: string; body?: unknown }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })

    if (url === '/api/builder/specs' && method === 'GET') {
      return jsonResponse(specs)
    }
    if (url === '/api/builder/specs' && method === 'POST') {
      const created: AppSpec = {
        ...filledSpec,
        id: `spec-${specs.length + 1}`,
        title: String(body.prompt),
        prompt: String(body.prompt),
        status: 'draft',
      }
      specs = [created, ...specs]
      return jsonResponse(created, 201)
    }
    if (url.startsWith('/api/builder/specs/') && method === 'PATCH') {
      const id = url.split('/').pop()
      specs = specs.map((spec) =>
        spec.id === id ? { ...spec, ...(body as Partial<AppSpec>) } : spec,
      )
      return jsonResponse(specs.find((spec) => spec.id === id))
    }
    if (url.startsWith('/api/builder/specs/') && method === 'DELETE') {
      const id = url.split('/').pop()
      specs = specs.filter((spec) => spec.id !== id)
      return jsonResponse({}, 204)
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return requests
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Builder', () => {
  it('shows an honest empty state and saves the first prompt as a spec', async () => {
    const requests = installFetch([])
    render(<BuilderPage />)

    expect(await screen.findByText(/No app specs yet/i)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('What should the app do?'), {
      target: { value: 'A booking app for a barber shop' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Generate spec' }))

    expect(await screen.findByText(/Saved “A booking app for a barber shop”/)).toBeInTheDocument()
    expect(screen.getAllByText('A booking app for a barber shop').length).toBeGreaterThan(0)
    const post = requests.find(
      (item) => item.method === 'POST' && item.url === '/api/builder/specs',
    )
    expect(post?.body).toEqual({ prompt: 'A booking app for a barber shop' })
  })

  it('shows a saved spec with its plan and changes its status', async () => {
    const requests = installFetch([filledSpec])
    render(<BuilderPage />)

    expect(await screen.findByText('Barber bookings')).toBeInTheDocument()
    expect(screen.getByText('Build a booking app for a barber shop')).toBeInTheDocument()
    expect(screen.getByText('Booking list')).toBeInTheDocument()
    expect(screen.getByText('Define the fields')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Status for Barber bookings'), {
      target: { value: 'ready' },
    })
    await waitFor(() =>
      expect(
        requests.some(
          (item) =>
            item.method === 'PATCH' &&
            item.url === '/api/builder/specs/spec-1' &&
            (item.body as { status?: string }).status === 'ready',
        ),
      ).toBe(true),
    )
  })
})
