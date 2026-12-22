import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ChatMessage, Paste } from '../lib/api'
import MessageBubble from '../components/nexus/MessageBubble'
import PasteBinPage from './PasteBinPage'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function paste(overrides: Partial<Paste> = {}): Paste {
  const body = overrides.body ?? 'Harbor launch spec\nKeep the shelves near the window.'
  return {
    id: 'paste-1',
    title: 'Harbor launch spec',
    note: 'First note',
    body,
    source: 'manual',
    character_count: body.length,
    created_at: '2026-12-22T10:00:00+00:00',
    updated_at: '2026-12-22T10:00:00+00:00',
    ...overrides,
  }
}

function installFetch(initial: Paste[]) {
  const state = { pastes: [...initial] }
  const requests: { url: string; method: string; body?: Record<string, unknown> }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : undefined
    requests.push({ url, method, body })

    if (url.startsWith('/api/pastes?') && method === 'GET') {
      const query = new URL(url, 'http://test').searchParams.get('q')?.toLowerCase() ?? ''
      const words = query.split(/\s+/).filter(Boolean)
      const found = state.pastes.filter((item) => {
        const haystack = `${item.title}\n${item.note}\n${item.body}`.toLowerCase()
        return words.every((word) => haystack.includes(word))
      })
      return jsonResponse(found)
    }
    if (url === '/api/pastes' && method === 'GET') return jsonResponse(state.pastes)
    if (url === '/api/pastes' && method === 'POST') {
      const text = String(body?.body ?? '')
      if (/sk-[a-z0-9]{20,}/i.test(text) || /password\s*=/i.test(text)) {
        return jsonResponse(
          {
            detail:
              'This paste looks like it holds a key or password. Nexus did not save it and did not send it to a model.',
          },
          422,
        )
      }
      const title = text.split(/\r?\n/).map((line) => line.trim()).find(Boolean)?.slice(0, 80) ?? 'Untitled paste'
      const created = paste({
        id: `paste-${state.pastes.length + 1}`,
        title,
        body: text,
        note: String(body?.note ?? ''),
        character_count: text.length,
      })
      state.pastes = [created, ...state.pastes]
      return jsonResponse(created, 201)
    }
    if (url.startsWith('/api/pastes/') && method === 'PATCH') {
      const id = url.split('/').pop()
      const current = state.pastes.find((item) => item.id === id)
      if (!current) return jsonResponse({ detail: 'Missing' }, 404)
      const updated = { ...current, ...body } as Paste
      state.pastes = state.pastes.map((item) => (item.id === id ? updated : item))
      return jsonResponse(updated)
    }
    if (url.startsWith('/api/pastes/') && method === 'DELETE') {
      const id = url.split('/').pop()
      state.pastes = state.pastes.filter((item) => item.id !== id)
      return jsonResponse({}, 204)
    }
    if (url.startsWith('/api/pastes/') && method === 'GET') {
      const id = url.split('/').pop()
      const found = state.pastes.find((item) => item.id === id)
      return found ? jsonResponse(found) : jsonResponse({ detail: 'Missing' }, 404)
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { requests, state }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Paste bin page', () => {
  it('shows a plain empty state and saves a paste with a first-line title', async () => {
    const { requests } = installFetch([])
    render(<PasteBinPage />)

    expect(await screen.findByText(/No pastes yet/i)).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Pasted text'), {
      target: { value: 'Harbor launch spec\nKeep the lemon shelf near the window.' },
    })
    fireEvent.change(screen.getByLabelText('Note (optional)'), {
      target: { value: 'Shop notes' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save paste' }))

    expect(await screen.findByText('Saved “Harbor launch spec”.')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Harbor launch spec' })).toBeInTheDocument()
    expect(screen.getByText('Shop notes')).toBeInTheDocument()
    const post = requests.find((item) => item.method === 'POST' && item.url === '/api/pastes')
    expect(post?.body).toEqual({
      body: 'Harbor launch spec\nKeep the lemon shelf near the window.',
      note: 'Shop notes',
    })
  })

  it('searches by a word inside the text and shows a plain empty state', async () => {
    const { requests } = installFetch([
      paste(),
      paste({
        id: 'paste-2',
        title: 'Tuesday checklist',
        body: 'Tuesday checklist\nCall the printer.',
      }),
    ])
    render(<PasteBinPage />)
    expect(await screen.findByText('Harbor launch spec')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Search pastes'), {
      target: { value: 'shelves' },
    })
    await waitFor(() => {
      expect(screen.queryByText('Tuesday checklist')).not.toBeInTheDocument()
    })
    expect(screen.getByText('Harbor launch spec')).toBeInTheDocument()
    expect(
      requests.some((item) => item.url === '/api/pastes?q=shelves' && item.method === 'GET'),
    ).toBe(true)

    fireEvent.change(screen.getByLabelText('Search pastes'), {
      target: { value: 'not-in-any-paste' },
    })
    expect(await screen.findByText(/No pastes match “not-in-any-paste”/i)).toBeInTheDocument()
  })

  it('renames a paste, copies its text and asks once before deleting', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    })
    const { requests } = installFetch([paste()])
    render(<PasteBinPage />)
    expect(await screen.findByText('Harbor launch spec')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Rename Harbor launch spec' }))
    fireEvent.change(screen.getByLabelText('Paste title'), {
      target: { value: 'Harbor final spec' },
    })
    fireEvent.change(screen.getByLabelText('Paste note'), {
      target: { value: 'Renamed note' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('Renamed to “Harbor final spec”.')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Harbor final spec' })).toBeInTheDocument()
    const patch = requests.find((item) => item.method === 'PATCH')
    expect(patch?.body).toEqual({ title: 'Harbor final spec', note: 'Renamed note' })

    fireEvent.click(screen.getByRole('button', { name: 'Copy Harbor final spec' }))
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(paste().body)
    })
    expect(await screen.findByText('Copied the paste text.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Delete Harbor final spec' }))
    expect(screen.getByText(/Delete “Harbor final spec”\? This cannot be undone\./)).toBeInTheDocument()
    expect(requests.some((item) => item.method === 'DELETE')).toBe(false)

    fireEvent.click(screen.getByRole('button', { name: 'Keep it' }))
    expect(screen.queryByRole('button', { name: 'Delete paste' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Delete Harbor final spec' }))
    fireEvent.click(screen.getByRole('button', { name: 'Delete paste' }))
    expect(await screen.findByText('Deleted “Harbor final spec”.')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.queryByText('Harbor final spec')).not.toBeInTheDocument()
    })
    expect(requests.some((item) => item.method === 'DELETE' && item.url === '/api/pastes/paste-1')).toBe(true)
  })

  it('shows a quiet warning when a paste looks like a key and does not save it', async () => {
    const { requests } = installFetch([])
    render(<PasteBinPage />)
    await screen.findByText(/No pastes yet/i)

    fireEvent.change(screen.getByLabelText('Pasted text'), {
      target: { value: 'API key: sk-abcdefghijklmnopqrstuvwxyz123456' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save paste' }))

    expect(await screen.findByText(/looks like it holds a key or password/i)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /API key/ })).not.toBeInTheDocument()
    expect(requests.some((item) => item.method === 'POST')).toBe(true)
  })

  it('opens a paste from a chat link and shows the full text', async () => {
    const longBody = `Harbor launch spec\n${'Section details about shelves. '.repeat(30)}END MARKER`
    installFetch([paste({ body: longBody, character_count: longBody.length })])
    window.history.replaceState({}, '', '/paste-bin?paste=paste-1')
    render(<PasteBinPage />)

    expect(await screen.findByText('Harbor launch spec')).toBeInTheDocument()
    expect(await screen.findByText(/END MARKER/)).toBeInTheDocument()
    window.history.replaceState({}, '', '/')
  })
})

describe('collapsed chat paste message', () => {
  it('shows the short line and a real link to the full paste instead of the whole text', () => {
    const message: ChatMessage = {
      id: 5,
      role: 'user',
      content: 'Pasted text (4,120 characters) · open in Paste bin',
      source: null,
      paste_id: 'paste-1',
      created_at: '2026-12-22T10:00:00+00:00',
    }
    const { container } = render(
      <MemoryRouter>
        <MessageBubble message={message} />
      </MemoryRouter>,
    )
    const line = container.querySelector('.nx-paste-line')
    expect(line).toHaveTextContent('Pasted text (4,120 characters) · open in Paste bin')
    const link = screen.getByRole('link', { name: 'open in Paste bin' })
    expect(link).toHaveAttribute('href', '/paste-bin?paste=paste-1')
    expect(container.textContent).not.toContain('Section details about shelves.')
  })
})
