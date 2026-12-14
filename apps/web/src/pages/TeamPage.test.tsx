import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import TeamPage from './TeamPage'
import type { ThreadDetail, ThreadSummary } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const members = [
  {
    id: 'local-owner',
    display_name: 'Hilal',
    email: null,
    role: 'owner' as const,
    joined_at: '2026-12-01T09:00:00+00:00',
  },
  {
    id: 'person-2',
    display_name: 'Jane Doe',
    email: 'jane@example.com',
    role: 'member' as const,
    joined_at: '2026-12-02T09:00:00+00:00',
  },
]

const thread: ThreadSummary = {
  id: 't1',
  name: 'Launch room',
  kind: 'shared',
  created_by: 'local-owner',
  created_at: '2026-12-01T09:00:00+00:00',
  updated_at: '2026-12-03T09:00:00+00:00',
  members,
  message_count: 4,
  unread_count: 0,
  is_member: true,
  last_message: null,
}

const detail: ThreadDetail = { ...thread, messages: [] }

function installFetch(threads: ThreadSummary[], options: { failRemove?: boolean } = {}) {
  const requests: { url: string; method: string }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    requests.push({ url, method })
    if (url.endsWith('/api/threads?kind=shared') && method === 'GET') {
      return jsonResponse(threads)
    }
    if (url.endsWith('/api/threads/t1') && method === 'GET') {
      return jsonResponse(detail)
    }
    if (url.endsWith('/api/threads/t1/members/person-2') && method === 'DELETE') {
      if (options.failRemove) {
        return jsonResponse({ detail: 'You are not a member of this thread.' }, 403)
      }
      return jsonResponse({}, 204)
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { requests }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Team', () => {
  it('shows an honest empty state that points to Team Chat', async () => {
    installFetch([])
    render(
      <MemoryRouter>
        <TeamPage />
      </MemoryRouter>,
    )

    expect(await screen.findByText('No shared threads yet')).toBeInTheDocument()
    expect(screen.getByText(/A shared thread holds its members here/i)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Team Chat' })).toHaveAttribute(
      'href',
      '/team-chat',
    )
  })

  it('shows stored members and removes a non-creator member', async () => {
    const { requests } = installFetch([thread])
    render(
      <MemoryRouter>
        <TeamPage />
      </MemoryRouter>,
    )

    expect(await screen.findByText('Launch room')).toBeInTheDocument()
    expect(await screen.findByText('Jane Doe')).toBeInTheDocument()
    expect(await screen.findByText('jane@example.com')).toBeInTheDocument()
    expect(screen.getByText('Owner')).toBeInTheDocument()
    expect(screen.getByText('Creator')).toBeInTheDocument()
    expect(screen.getByText('Dec 2, 2026')).toBeInTheDocument()

    const removeButtons = screen.getAllByRole('button', { name: 'Remove' })
    expect(removeButtons).toHaveLength(1)
    fireEvent.click(removeButtons[0])

    await waitFor(() =>
      expect(requests).toContainEqual({
        url: '/api/threads/t1/members/person-2',
        method: 'DELETE',
      }),
    )
    expect(
      await screen.findByText('Jane Doe was removed from Launch room.'),
    ).toBeInTheDocument()
  })

  it('shows the server error when a removal is refused', async () => {
    installFetch([thread], { failRemove: true })
    render(
      <MemoryRouter>
        <TeamPage />
      </MemoryRouter>,
    )

    const remove = await screen.findByRole('button', { name: 'Remove' })
    fireEvent.click(remove)

    expect(
      await screen.findByText('You are not a member of this thread.'),
    ).toBeInTheDocument()
  })
})
