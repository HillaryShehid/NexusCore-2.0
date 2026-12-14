import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import LeaderboardPage from './LeaderboardPage'
import type { LeaderboardData } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const allTime: LeaderboardData = {
  period: 'all',
  window_label: 'All time',
  window_start: null,
  window_end: '2026-12-14',
  totals: {
    chat_messages: 7,
    team_messages: 5,
    chats: 3,
    reminders: 2,
    total: 17,
    accounts: 2,
  },
  rows: [
    {
      user_id: 'local-owner',
      display_name: 'Hilal',
      chat_messages: 5,
      team_messages: 3,
      chats: 2,
      reminders: 1,
      total: 11,
    },
    {
      user_id: 'person-2',
      display_name: 'Jane Doe',
      chat_messages: 2,
      team_messages: 2,
      chats: 1,
      reminders: 1,
      total: 6,
    },
  ],
}

const weekly: LeaderboardData = {
  ...allTime,
  period: 'weekly',
  window_label: 'Last 7 days',
  window_start: '2026-12-08',
  window_end: '2026-12-14',
  totals: { ...allTime.totals, total: 9, chat_messages: 4 },
  rows: [
    { ...allTime.rows[0], total: 6, chat_messages: 3 },
    { ...allTime.rows[1], total: 3, chat_messages: 1 },
  ],
}

function installFetch() {
  const requests: string[] = []
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = String(input)
    requests.push(url)
    if (url.startsWith('/api/leaderboard?period=daily')) {
      return Promise.resolve(jsonResponse({ ...allTime, period: 'daily' }))
    }
    if (url.startsWith('/api/leaderboard?period=weekly')) {
      return Promise.resolve(jsonResponse(weekly))
    }
    if (url.startsWith('/api/leaderboard?period=monthly')) {
      return Promise.resolve(jsonResponse({ ...allTime, period: 'monthly' }))
    }
    if (url.startsWith('/api/leaderboard?period=all')) {
      return Promise.resolve(jsonResponse(allTime))
    }
    return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return requests
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Leaderboard', () => {
  it('shows real counts per account and explains every column', async () => {
    installFetch()
    render(<LeaderboardPage />)

    expect(await screen.findByText('Hilal')).toBeInTheDocument()
    expect(screen.getByText('Jane Doe')).toBeInTheDocument()
    expect(screen.getByText('17')).toBeInTheDocument()
    expect(screen.getByText('7')).toBeInTheDocument()
    expect(screen.getAllByText(/Chat messages/i).length).toBeGreaterThan(0)
    expect(screen.getByText(/messages you sent to Nexus/i)).toBeInTheDocument()
    expect(
      screen.getAllByText(/messages you posted in Messages or Team Chat/i).length,
    ).toBeGreaterThan(0)
    expect(screen.getByText(/No weights/i)).toBeInTheDocument()
    expect(screen.getByText(/All time · through 2026-12-14/i)).toBeInTheDocument()
  })

  it('loads a new window when the period changes', async () => {
    const requests = installFetch()
    render(<LeaderboardPage />)
    await screen.findByText('Hilal')

    fireEvent.click(screen.getByRole('button', { name: 'Weekly' }))

    await waitFor(() =>
      expect(requests.some((url) => url.startsWith('/api/leaderboard?period=weekly'))).toBe(
        true,
      ),
    )
    expect(await screen.findByText(/Last 7 days · 2026-12-08 to 2026-12-14/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Weekly' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(screen.getByText('9')).toBeInTheDocument()
    expect(screen.queryByText(/no data source/i)).not.toBeInTheDocument()
  })

  it('shows a real error and no invented rows when the request fails', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(jsonResponse({ detail: 'Leaderboard is down.' }, 500))),
    )
    render(<LeaderboardPage />)

    expect(await screen.findByText('Leaderboard is down.')).toBeInTheDocument()
    expect(screen.queryByText('Jane Doe')).not.toBeInTheDocument()
  })
})
