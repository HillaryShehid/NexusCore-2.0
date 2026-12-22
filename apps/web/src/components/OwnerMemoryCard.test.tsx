import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import OwnerMemoryCard from './OwnerMemoryCard'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function noContent(): Response {
  return {
    ok: true,
    status: 204,
    statusText: 'No Content',
    json: async () => {
      throw new Error('204 responses have no body')
    },
  } as unknown as Response
}

type FakeState = {
  enabled: boolean
  own: Array<{ id: number; fact: string; created_at: string; updated_at: string }>
  otherCount: number
}

function mockApi(initial: FakeState) {
  const state: FakeState = {
    enabled: initial.enabled,
    own: [...initial.own],
    otherCount: initial.otherCount,
  }
  const calls: Array<{ path: string; method: string; body?: string }> = []
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    const method = init?.method ?? 'GET'
    calls.push({ path, method, body: init?.body ? String(init.body) : undefined })
    if (path === '/api/admin/memory' && method === 'GET') {
      return Promise.resolve(
        jsonResponse({
          enabled: state.enabled,
          people: [
            { id: 'owner-1', label: 'Hilal', memories: state.own.length },
            { id: 'jane-1', label: 'Jane Doe', memories: state.otherCount },
          ],
        }),
      )
    }
    if (path === '/api/admin/memory' && method === 'PUT') {
      state.enabled = JSON.parse(String(init?.body)).enabled === true
      return Promise.resolve(
        jsonResponse({
          enabled: state.enabled,
          people: [
            { id: 'owner-1', label: 'Hilal', memories: state.own.length },
            { id: 'jane-1', label: 'Jane Doe', memories: state.otherCount },
          ],
        }),
      )
    }
    if (path === '/api/memories' && method === 'GET') {
      return Promise.resolve(jsonResponse([...state.own]))
    }
    if (path === '/api/memories' && method === 'DELETE') {
      state.own = []
      return Promise.resolve(noContent())
    }
    if (path.startsWith('/api/memories/') && method === 'DELETE') {
      const id = Number(path.split('/').pop())
      state.own = state.own.filter((memory) => memory.id !== id)
      return Promise.resolve(noContent())
    }
    return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return { state, calls }
}

const own = [
  {
    id: 7,
    fact: 'My bakery is in Toronto.',
    created_at: '2026-12-20T10:00:00Z',
    updated_at: '2026-12-20T10:00:00Z',
  },
  {
    id: 8,
    fact: 'Call me Hilal.',
    created_at: '2026-12-21T10:00:00Z',
    updated_at: '2026-12-21T10:00:00Z',
  },
]

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('owner memory card', () => {
  it('shows the switch, own facts, and counts by label only', async () => {
    mockApi({ enabled: true, own, otherCount: 4 })
    render(<OwnerMemoryCard />)

    expect(await screen.findByText('My bakery is in Toronto.')).toBeInTheDocument()
    expect(screen.getByText('Call me Hilal.')).toBeInTheDocument()
    expect(screen.getByRole('switch', { name: 'Memory for everyone' })).toHaveAttribute(
      'aria-checked',
      'true',
    )
    expect(screen.getByText('Jane Doe')).toBeInTheDocument()
    expect(screen.getByText('4 memories')).toBeInTheDocument()
    expect(screen.queryByText(/Jane private/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Delete memory: Call me Hilal.' })).toBeInTheDocument()
  })

  it('turns the whole feature off and on through the owner route', async () => {
    const { calls } = mockApi({ enabled: true, own, otherCount: 0 })
    render(<OwnerMemoryCard />)

    const toggle = await screen.findByRole('switch', { name: 'Memory for everyone' })
    fireEvent.click(toggle)

    await waitFor(() => expect(toggle).toHaveAttribute('aria-checked', 'false'))
    expect(calls.some((call) => call.path === '/api/admin/memory' && call.method === 'PUT')).toBe(true)
    expect(calls.find((call) => call.method === 'PUT')?.body).toBe('{"enabled":false}')
    expect(screen.getByText(/Off\. Nexus will not save or use memories/)).toBeInTheDocument()
  })

  it('deletes one owner fact and refreshes the counts', async () => {
    const { calls, state } = mockApi({ enabled: true, own, otherCount: 2 })
    render(<OwnerMemoryCard />)

    fireEvent.click(
      await screen.findByRole('button', { name: 'Delete memory: Call me Hilal.' }),
    )
    await waitFor(() =>
      expect(screen.queryByText('Call me Hilal.')).not.toBeInTheDocument(),
    )
    expect(calls.some((call) => call.path === '/api/memories/8' && call.method === 'DELETE')).toBe(true)
    expect(state.own).toHaveLength(1)
    expect(screen.getByText('1 memory')).toBeInTheDocument()
  })

  it('asks once before clearing all owner memories', async () => {
    const { calls, state } = mockApi({ enabled: true, own, otherCount: 3 })
    render(<OwnerMemoryCard />)

    fireEvent.click(await screen.findByRole('button', { name: 'Clear all' }))
    expect(screen.getByText('Clear all your memories? This cannot be undone.')).toBeInTheDocument()
    expect(calls.some((call) => call.path === '/api/memories' && call.method === 'DELETE')).toBe(false)

    fireEvent.click(screen.getByRole('button', { name: 'Keep them' }))
    expect(screen.queryByText('Clear all your memories? This cannot be undone.')).not.toBeInTheDocument()
    expect(state.own).toHaveLength(2)

    fireEvent.click(screen.getByRole('button', { name: 'Clear all' }))
    fireEvent.click(screen.getByRole('button', { name: 'Yes, clear all' }))
    await waitFor(() =>
      expect(screen.queryByText('My bakery is in Toronto.')).not.toBeInTheDocument(),
    )
    expect(calls.some((call) => call.path === '/api/memories' && call.method === 'DELETE')).toBe(true)
    expect(screen.getByText('0 memories')).toBeInTheDocument()
    expect(screen.getByText('3 memories')).toBeInTheDocument()
  })
})
