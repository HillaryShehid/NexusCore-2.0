import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ResearchPage from './ResearchPage'
import type { ResearchNote } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

const filledNote: ResearchNote = {
  id: 'note-1',
  question: 'When is the launch?',
  answer: 'The launch is on Friday according to the release note.',
  sources: [
    {
      title: 'docs.example.com',
      url: 'https://docs.example.com/releases/launch',
    },
  ],
  created_at: '2026-12-14T10:00:00+00:00',
  updated_at: '2026-12-14T10:00:00+00:00',
}

function installFetch(initial: ResearchNote[]) {
  let notes = [...initial]
  const requests: { url: string; method: string; body?: unknown }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })

    if (url.startsWith('/api/research/notes') && method === 'GET') {
      const query = new URL(url, 'http://test').searchParams.get('q')?.toLowerCase()
      return jsonResponse(
        query
          ? notes.filter(
              (note) =>
                note.question.toLowerCase().includes(query) ||
                note.answer.toLowerCase().includes(query),
            )
          : notes,
      )
    }
    if (url === '/api/research/notes' && method === 'POST') {
      const created: ResearchNote = {
        ...filledNote,
        id: `note-${notes.length + 1}`,
        question: String(body.question),
      }
      notes = [created, ...notes]
      return jsonResponse(created, 201)
    }
    if (url.startsWith('/api/research/notes/') && method === 'DELETE') {
      const id = url.split('/').pop()
      notes = notes.filter((note) => note.id !== id)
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

describe('Research', () => {
  it('shows an honest empty state and saves the first answer', async () => {
    const requests = installFetch([])
    render(<ResearchPage />)

    expect(await screen.findByText(/No research notes yet/i)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Question'), {
      target: { value: 'When is the launch?' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Ask and save' }))

    expect(await screen.findByText('When is the launch?')).toBeInTheDocument()
    expect(screen.getByText(/Friday according to the release note/)).toBeInTheDocument()
    const post = requests.find(
      (item) => item.method === 'POST' && item.url === '/api/research/notes',
    )
    expect(post?.body).toEqual({ question: 'When is the launch?' })
  })

  it('shows a saved note with only its returned source links and searches them', async () => {
    const requests = installFetch([filledNote])
    render(<ResearchPage />)

    expect(await screen.findByText('When is the launch?')).toBeInTheDocument()
    const link = screen.getByRole('link', { name: 'docs.example.com' })
    expect(link).toHaveAttribute('href', 'https://docs.example.com/releases/launch')
    expect(screen.getByText(/Friday according to the release note/)).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Search saved notes'), {
      target: { value: 'unrelated' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Search' }))
    expect(await screen.findByText(/No saved notes match/i)).toBeInTheDocument()
    await waitFor(() =>
      expect(requests.some((item) => item.url.endsWith('?q=unrelated'))).toBe(true),
    )
  })
})
