import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PersonalPage from './PersonalPage'
import type { Goal, PersonalNote } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function note(overrides: Partial<PersonalNote> = {}): PersonalNote {
  return {
    id: 'note-1',
    title: 'Launch notes',
    body: 'Call the printer.',
    created_at: '2026-12-14T10:00:00+00:00',
    updated_at: '2026-12-14T10:00:00+00:00',
    ...overrides,
  }
}

function goal(overrides: Partial<Goal> = {}): Goal {
  return {
    id: 'goal-1',
    title: 'Ship the site',
    target_date: '2027-01-15',
    done: false,
    created_at: '2026-12-14T10:00:00+00:00',
    updated_at: '2026-12-14T10:00:00+00:00',
    ...overrides,
  }
}

function installFetch(initialNotes: PersonalNote[], initialGoals: Goal[]) {
  const state = { notes: [...initialNotes], goals: [...initialGoals] }
  const requests: { url: string; method: string; body?: Record<string, unknown> }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : undefined
    requests.push({ url, method, body })

    if (url === '/api/personal/notes' && method === 'GET') return jsonResponse(state.notes)
    if (url === '/api/personal/goals' && method === 'GET') return jsonResponse(state.goals)
    if (url === '/api/personal/notes' && method === 'POST') {
      const created = note({
        id: `note-${state.notes.length + 1}`,
        title: String(body?.title),
        body: String(body?.body ?? ''),
      })
      state.notes = [created, ...state.notes]
      return jsonResponse(created, 201)
    }
    if (url === '/api/personal/goals' && method === 'POST') {
      const created = goal({
        id: `goal-${state.goals.length + 1}`,
        title: String(body?.title),
        target_date: (body?.target_date as string) ?? null,
      })
      state.goals = [created, ...state.goals]
      return jsonResponse(created, 201)
    }
    if (url.startsWith('/api/personal/notes/') && method === 'PATCH') {
      const id = url.split('/').pop()
      const current = state.notes.find((item) => item.id === id)
      if (!current) return jsonResponse({ detail: 'Missing' }, 404)
      const updated = { ...current, ...body } as PersonalNote
      state.notes = state.notes.map((item) => (item.id === id ? updated : item))
      return jsonResponse(updated)
    }
    if (url.startsWith('/api/personal/goals/') && method === 'PATCH') {
      const id = url.split('/').pop()
      const current = state.goals.find((item) => item.id === id)
      if (!current) return jsonResponse({ detail: 'Missing' }, 404)
      const updated = { ...current, ...body } as Goal
      state.goals = state.goals.map((item) => (item.id === id ? updated : item))
      return jsonResponse(updated)
    }
    if (url.startsWith('/api/personal/notes/') && method === 'DELETE') {
      const id = url.split('/').pop()
      state.notes = state.notes.filter((item) => item.id !== id)
      return jsonResponse({}, 204)
    }
    if (url.startsWith('/api/personal/goals/') && method === 'DELETE') {
      const id = url.split('/').pop()
      state.goals = state.goals.filter((item) => item.id !== id)
      return jsonResponse({}, 204)
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { requests, state }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Personal page', () => {
  it('shows honest empty states when nothing is saved', async () => {
    installFetch([], [])
    render(<PersonalPage />)

    expect(await screen.findByText(/No notes yet/i)).toBeInTheDocument()
    expect(screen.getByText(/No goals yet/i)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Personal' })).toBeInTheDocument()
  })

  it('shows saved notes and goals with real counts', async () => {
    installFetch([note()], [goal(), goal({ id: 'goal-2', title: 'Old goal', done: true })])
    render(<PersonalPage />)

    expect(await screen.findByText('Call the printer.')).toBeInTheDocument()
    expect(screen.getByText('Ship the site')).toBeInTheDocument()
    expect(screen.getByText('Old goal')).toBeInTheDocument()
    const summary = screen.getByRole('region', { name: 'Personal summary' })
    expect(within(summary).getByText('Notes').parentElement).toHaveTextContent('1')
    expect(within(summary).getByText('Goals').parentElement).toHaveTextContent('2')
    expect(within(summary).getByText('Done').parentElement).toHaveTextContent('1')
  })

  it('adds a note and a goal through the forms', async () => {
    const { requests } = installFetch([], [])
    render(<PersonalPage />)
    await screen.findByText(/No notes yet/i)

    fireEvent.change(screen.getByLabelText('New note title'), {
      target: { value: 'Printer details' },
    })
    fireEvent.change(screen.getByLabelText('New note body'), {
      target: { value: 'Ask for matte paper.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add note' }))
    expect(await screen.findByText('Saved Printer details.')).toBeInTheDocument()
    expect(screen.getByText('Ask for matte paper.')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('New goal title'), {
      target: { value: 'Book the venue' },
    })
    fireEvent.change(screen.getByLabelText('Goal target date'), {
      target: { value: '2027-03-01' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add goal' }))
    expect(await screen.findByText('Added Book the venue.')).toBeInTheDocument()
    expect(screen.getByText('Book the venue')).toBeInTheDocument()

    const notePost = requests.find(
      (item) => item.method === 'POST' && item.url === '/api/personal/notes',
    )
    expect(notePost?.body).toEqual({
      title: 'Printer details',
      body: 'Ask for matte paper.',
    })
    const goalPost = requests.find(
      (item) => item.method === 'POST' && item.url === '/api/personal/goals',
    )
    expect(goalPost?.body).toEqual({
      title: 'Book the venue',
      target_date: '2027-03-01',
    })
  })

  it('edits a note and toggles a goal done', async () => {
    const { requests } = installFetch([note()], [goal()])
    render(<PersonalPage />)
    await screen.findByText('Call the printer.')

    fireEvent.click(screen.getByRole('button', { name: 'Edit Launch notes' }))
    fireEvent.change(screen.getByLabelText('Edit note body'), {
      target: { value: 'Call the printer on Monday.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save note' }))
    expect(await screen.findByText('Updated Launch notes.')).toBeInTheDocument()
    expect(screen.getByText('Call the printer on Monday.')).toBeInTheDocument()

    const notePatch = requests.find(
      (item) => item.method === 'PATCH' && item.url === '/api/personal/notes/note-1',
    )
    expect(notePatch?.body).toMatchObject({ body: 'Call the printer on Monday.' })

    fireEvent.click(screen.getByRole('checkbox', { name: 'Mark Ship the site done' }))
    await waitFor(() => {
      const goalPatch = requests.find(
        (item) => item.method === 'PATCH' && item.url === '/api/personal/goals/goal-1',
      )
      expect(goalPatch?.body).toEqual({ done: true })
    })
    expect(
      await screen.findByRole('checkbox', { name: 'Mark Ship the site not done' }),
    ).toBeChecked()
  })

  it('removes a note and a goal', async () => {
    const { requests } = installFetch([note()], [goal()])
    render(<PersonalPage />)
    await screen.findByText('Call the printer.')

    fireEvent.click(screen.getByRole('button', { name: 'Remove note Launch notes' }))
    expect(await screen.findByText('Removed Launch notes.')).toBeInTheDocument()
    expect(screen.queryByText('Call the printer.')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Remove goal Ship the site' }))
    expect(await screen.findByText('Removed Ship the site.')).toBeInTheDocument()
    expect(
      requests.filter((item) => item.method === 'DELETE').length,
    ).toBeGreaterThanOrEqual(2)
  })
})
