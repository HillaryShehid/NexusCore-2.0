import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SiteLessonsList from './SiteLessonsList'
import type { SiteLesson } from '../lib/api'

type Call = { path: string; method: string }

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

const lessons: SiteLesson[] = [
  {
    id: 2,
    site_id: 'site-2',
    site_name: 'Harbor draft',
    customer: 'Willow & Stone Coffee',
    site_type: 'Restaurant',
    guide_passed: false,
    guide_missing: ['Add a real 3D scene built in code.'],
    lesson:
      'Do not use stock photos of empty offices. The hero must show the real product in 3D.',
    day: '2026-12-22',
    created_at: '2026-12-22T11:05:00+00:00',
  },
  {
    id: 1,
    site_id: 'site-1',
    site_name: 'Old bakery',
    customer: '',
    site_type: 'Site',
    guide_passed: false,
    guide_missing: [],
    lesson: 'Keep the contact details real and easy to find.',
    day: '2026-12-21',
    created_at: '2026-12-21T10:00:00+00:00',
  },
]

function mockApi(initial: SiteLesson[]): Call[] {
  const calls: Call[] = []
  const rows = [...initial]
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    const method = init?.method ?? 'GET'
    calls.push({ path, method })
    if (path === '/api/admin/site-lessons' && method === 'GET') {
      return Promise.resolve(jsonResponse([...rows]))
    }
    const match = path.match(/^\/api\/admin\/site-lessons\/(\d+)$/)
    if (match && method === 'DELETE') {
      const index = rows.findIndex((item) => item.id === Number(match[1]))
      if (index >= 0) rows.splice(index, 1)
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

describe('builder lessons list', () => {
  it('shows one line per rejection with day, site name and words behind a tap', async () => {
    mockApi(lessons)
    render(<SiteLessonsList />)

    expect(await screen.findByText('Harbor draft')).toBeInTheDocument()
    expect(screen.getByText('2026-12-22')).toBeInTheDocument()
    expect(screen.getByText('Old bakery')).toBeInTheDocument()
    expect(screen.getByText('2026-12-21')).toBeInTheDocument()
    const details = document.querySelectorAll('details.wb-lesson')
    expect(details).toHaveLength(2)
    expect(details[0]).not.toHaveAttribute('open')
    expect(details[0]).toHaveTextContent(lessons[0].lesson)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('opens the detail and deletes one lesson', async () => {
    const calls = mockApi(lessons)
    render(<SiteLessonsList />)
    expect(await screen.findByText('Harbor draft')).toBeInTheDocument()

    const summary = screen.getByText('Harbor draft').closest('summary')
    expect(summary).not.toBeNull()
    fireEvent.click(summary as HTMLElement)
    expect(summary?.closest('details')).toHaveAttribute('open')

    fireEvent.click(
      screen.getByRole('button', { name: 'Delete lesson for Harbor draft' }),
    )
    await waitFor(() => expect(screen.queryByText('Harbor draft')).not.toBeInTheDocument())
    expect(screen.getByText('Old bakery')).toBeInTheDocument()
    expect(calls.some((call) => call.method === 'DELETE' && call.path === '/api/admin/site-lessons/2')).toBe(true)
  })

  it('shows the quiet empty state when there are no rejections', async () => {
    mockApi([])
    render(<SiteLessonsList />)
    expect(
      await screen.findByText(/No rejected sites yet/),
    ).toBeInTheDocument()
  })
})
