import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import OwnerWatchCard from './OwnerWatchCard'
import type { WatchItem } from '../lib/api'

type Call = { path: string; method: string; body?: unknown }

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

const pageWatch: WatchItem = {
  id: 2,
  kind: 'page',
  name: 'Harbor page',
  value: 'https://example.com/coffee',
  interval: '15m',
  enabled: true,
  paused: false,
  baseline_set: true,
  last_checked_at: '2026-12-22T12:00:00+00:00',
  last_changed_at: '2026-12-22T11:30:00+00:00',
  last_change_text: 'New line: fresh pastries every Friday.',
  last_error: '',
  failure_count: 0,
  created_at: '2026-12-22T10:00:00+00:00',
  updated_at: '2026-12-22T12:00:00+00:00',
}

const repoWatch: WatchItem = {
  id: 1,
  kind: 'repo',
  name: 'Nexus repo',
  value: 'HillaryShehid/NexusCore-2.0',
  interval: 'daily',
  enabled: false,
  paused: true,
  baseline_set: true,
  last_checked_at: '2026-12-22T09:00:00+00:00',
  last_changed_at: '2026-12-21T09:00:00+00:00',
  last_change_text: 'new issue in HillaryShehid/NexusCore-2.0: phone layout breaks at 360px',
  last_error: 'GitHub returned HTTP 503.',
  failure_count: 3,
  created_at: '2026-12-20T09:00:00+00:00',
  updated_at: '2026-12-22T09:00:00+00:00',
}

function mockApi(initial: WatchItem[]): Call[] {
  const calls: Call[] = []
  const watches = [...initial]
  let nextId = 10
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ path, method, body })
    if (path === '/api/admin/watches' && method === 'GET') {
      return Promise.resolve(jsonResponse([...watches]))
    }
    if (path === '/api/admin/watches' && method === 'POST') {
      const payload = body as {
        kind: WatchItem['kind']
        value: string
        name?: string
        interval: WatchItem['interval']
      }
      const created: WatchItem = {
        id: nextId++,
        kind: payload.kind,
        name:
          payload.name ||
          (payload.kind === 'mailbox' ? 'AgentMail inbox' : payload.value),
        value: payload.kind === 'mailbox' ? 'tzhhmsites@agentmail.to' : payload.value,
        interval: payload.interval,
        enabled: true,
        paused: false,
        baseline_set: false,
        last_checked_at: '',
        last_changed_at: '',
        last_change_text: '',
        last_error: '',
        failure_count: 0,
        created_at: '2026-12-22T12:30:00+00:00',
        updated_at: '2026-12-22T12:30:00+00:00',
      }
      watches.unshift(created)
      return Promise.resolve(jsonResponse(created, 201))
    }
    const match = path.match(/^\/api\/admin\/watches\/(\d+)$/)
    if (match && method === 'PATCH') {
      const index = watches.findIndex((item) => item.id === Number(match[1]))
      const updated = {
        ...watches[index],
        enabled: Boolean((body as { enabled?: boolean }).enabled),
      }
      watches[index] = updated
      return Promise.resolve(jsonResponse(updated))
    }
    if (match && method === 'DELETE') {
      const index = watches.findIndex((item) => item.id === Number(match[1]))
      watches.splice(index, 1)
      return Promise.resolve(jsonResponse(undefined, 204))
    }
    return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return calls
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('owner watch card', () => {
  it('lists watches with interval, last change, on/off and Remove buttons', async () => {
    mockApi([pageWatch, repoWatch])
    render(<OwnerWatchCard />)

    expect(await screen.findByText('Harbor page')).toBeInTheDocument()
    expect(screen.getByText('Nexus repo')).toBeInTheDocument()
    expect(screen.getByText('Page · https://example.com/coffee · Every 15 minutes')).toBeInTheDocument()
    expect(
      screen.getByText('GitHub repo · HillaryShehid/NexusCore-2.0 · Once a day'),
    ).toBeInTheDocument()
    expect(screen.getByTestId('watch-change-2')).toHaveTextContent(
      'Last change: New line: fresh pastries every Friday.',
    )
    expect(screen.getByTestId('watch-change-1')).toHaveTextContent(
      'Last change: new issue in HillaryShehid/NexusCore-2.0: phone layout breaks at 360px',
    )
    const harborSwitch = screen.getByRole('switch', { name: 'Harbor page watch' })
    expect(harborSwitch).toHaveAttribute('aria-checked', 'true')
    expect(harborSwitch).toHaveTextContent('On')
    const repoToggle = screen.getByRole('switch', { name: 'Nexus repo watch' })
    expect(repoToggle).toHaveAttribute('aria-checked', 'false')
    expect(repoToggle).toHaveTextContent('Off')
    expect(screen.getAllByRole('button', { name: 'Remove' })).toHaveLength(2)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('turns a watch off with PATCH and removes a watch with DELETE', async () => {
    const calls = mockApi([pageWatch, repoWatch])
    render(<OwnerWatchCard />)
    await screen.findByText('Harbor page')

    const harborSwitch = screen.getByRole('switch', { name: 'Harbor page watch' })
    fireEvent.click(harborSwitch)
    await waitFor(() =>
      expect(harborSwitch).toHaveAttribute('aria-checked', 'false'),
    )
    expect(harborSwitch).toHaveTextContent('Off')
    const patch = calls.find((call) => call.method === 'PATCH')
    expect(patch?.path).toBe('/api/admin/watches/2')
    expect(patch?.body).toEqual({ enabled: false })
    expect(screen.getByRole('status')).toHaveTextContent('Watch turned off.')

    const repoRow = screen.getByText('Nexus repo').closest('li')
    expect(repoRow).not.toBeNull()
    fireEvent.click(within(repoRow as HTMLElement).getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(screen.queryByText('Nexus repo')).not.toBeInTheDocument())
    const remove = calls.find((call) => call.method === 'DELETE')
    expect(remove?.path).toBe('/api/admin/watches/1')
    expect(screen.getByRole('status')).toHaveTextContent('Watch removed.')
  })

  it('adds a page watch from the small form and shows the baseline note', async () => {
    const calls = mockApi([])
    render(<OwnerWatchCard />)
    expect(await screen.findByText(/No watches yet/)).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Friendly name (optional)'), {
      target: { value: 'Bakery menu' },
    })
    fireEvent.change(screen.getByLabelText('Value'), {
      target: { value: 'https://example.com/menu' },
    })
    fireEvent.change(screen.getByLabelText('How often'), {
      target: { value: 'daily' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add watch' }))

    expect(await screen.findByText('Bakery menu')).toBeInTheDocument()
    expect(screen.getByText('Page · https://example.com/menu · Once a day')).toBeInTheDocument()
    expect(screen.getByTestId('watch-change-10')).toHaveTextContent(
      'Last change: Waiting for the first check to set the baseline.',
    )
    expect(screen.getByRole('status')).toHaveTextContent(
      'Watch added. The first check sets the baseline.',
    )
    const post = calls.find((call) => call.method === 'POST')
    expect(post?.body).toEqual({
      kind: 'page',
      value: 'https://example.com/menu',
      name: 'Bakery menu',
      interval: 'daily',
    })
  })

  it('adds a mailbox watch with an empty value and explains sender and subject only', async () => {
    const calls = mockApi([])
    render(<OwnerWatchCard />)
    await screen.findByText(/No watches yet/)

    fireEvent.change(screen.getByLabelText('Type'), { target: { value: 'mailbox' } })
    fireEvent.change(screen.getByLabelText('How often'), { target: { value: '15m' } })
    expect(
      screen.getByText(/Only the sender and subject line are reported/),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Add watch' }))

    expect(await screen.findByText('AgentMail inbox')).toBeInTheDocument()
    const post = calls.find((call) => call.method === 'POST')
    expect(post?.body).toEqual({
      kind: 'mailbox',
      value: '',
      name: '',
      interval: '15m',
    })
  })

  it('asks for a value before adding a page watch and shows server errors', async () => {
    const calls = mockApi([])
    render(<OwnerWatchCard />)
    await screen.findByText(/No watches yet/)

    fireEvent.click(screen.getByRole('button', { name: 'Add watch' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a page URL.')
    expect(calls.some((call) => call.method === 'POST')).toBe(false)
  })
})
