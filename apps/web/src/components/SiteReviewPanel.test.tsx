import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SiteReviewPanel from './SiteReviewPanel'
import type { BuiltSite, DesignTasteResult, SiteReview } from '../lib/api'

type Call = { path: string; method: string; body?: unknown }

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

const baseSite: BuiltSite = {
  id: 'site-1',
  title: 'Willow & Stone Coffee',
  prompt: 'A coffee site for Willow & Stone',
  html: '<!DOCTYPE html><html><body><h1>Willow & Stone Coffee</h1></body></html>',
  status: 'ready',
  error: null,
  model: 'test-model',
  provider: 'test-provider',
  kind: 'site',
  published: false,
  slug: null,
  published_at: null,
  owner_approved: false,
  owner_approved_at: null,
  created_at: '2026-12-22T10:00:00+00:00',
  updated_at: '2026-12-22T10:00:00+00:00',
}

const missing = [
  'Add a real 3D scene built in code with three.js or WebGL on a <canvas>.',
  'Put one full-screen canvas at position: fixed and z-index: 0 behind the page content.',
]

function mockApi(
  options: {
    passed?: boolean
    ownerApproved?: boolean
    designTaste?: DesignTasteResult
  } = {},
): Call[] {
  const calls: Call[] = []
  const passed = options.passed ?? false
  let approved = options.ownerApproved ?? false
  const review = (): SiteReview => ({
    site_id: baseSite.id,
    title: baseSite.title,
    kind: 'site',
    customer: 'Willow & Stone Coffee',
    site_type: 'Restaurant',
    guide_passed: passed,
    guide_applicable: true,
    guide_missing: passed ? [] : missing,
    design_taste: options.designTaste,
    owner_approved: approved,
    owner_approved_at: approved ? '2026-12-22T11:00:00+00:00' : null,
    published: approved,
    publish_status: approved ? 'live' : '',
    updated_at: baseSite.updated_at,
  })
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ path, method, body })
    if (path === '/api/admin/site-reviews/site-1' && method === 'GET') {
      return Promise.resolve(jsonResponse(review()))
    }
    if (path === '/api/admin/site-reviews/site-1/approve' && method === 'POST') {
      approved = true
      return Promise.resolve(
        jsonResponse({
          ...baseSite,
          owner_approved: true,
          owner_approved_at: '2026-12-22T11:00:00+00:00',
          published: true,
          slug: 'site-demo-1',
          publish_status: 'live',
          publish_provider: 'cloudflare_worker',
          worker_url: 'https://willow.hilalinventions.workers.dev',
        }),
      )
    }
    if (path === '/api/admin/site-reviews/site-1/reject' && method === 'POST') {
      approved = false
      return Promise.resolve(
        jsonResponse({
          site: { ...baseSite, owner_approved: false },
          lesson: {
            id: 7,
            site_id: baseSite.id,
            site_name: baseSite.title,
            customer: 'Willow & Stone Coffee',
            site_type: 'Restaurant',
            guide_passed: passed,
            guide_missing: passed ? [] : missing,
            lesson: (body as { lesson: string }).lesson,
            day: '2026-12-22',
            created_at: '2026-12-22T11:05:00+00:00',
          },
        }),
      )
    }
    return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return calls
}

function stubObjectUrl() {
  const create = vi.fn(() => 'blob:live-preview')
  const revoke = vi.fn()
  vi.stubGlobal('URL', {
    ...URL,
    createObjectURL: create,
    revokeObjectURL: revoke,
  })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('site review step', () => {
  it('shows the site, customer, live preview link and missing guide items, then rejects with prefilled text', async () => {
    stubObjectUrl()
    const calls = mockApi({ passed: false })
    const onRejected = vi.fn()
    render(
      <SiteReviewPanel owner site={baseSite} onRejected={onRejected} />,
    )

    expect(await screen.findByText('Willow & Stone Coffee')).toBeInTheDocument()
    const preview = screen.getByRole('link', { name: 'Open live preview' })
    expect(preview).toHaveAttribute('href', 'blob:live-preview')
    expect(screen.getByText('Missing 2 items:')).toBeInTheDocument()
    expect(screen.getByText(missing[0])).toBeInTheDocument()
    expect(screen.getByText(missing[1])).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Reject' })).toBeEnabled()

    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    const box = screen.getByLabelText('What was wrong?')
    expect(box).toHaveValue(`${missing[0]}\n${missing[1]}`)

    fireEvent.change(box, {
      target: { value: `${missing[0]}\nUse the real product in the hero.` },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save rejection' }))

    await waitFor(() => expect(onRejected).toHaveBeenCalledTimes(1))
    expect(screen.getByRole('status')).toHaveTextContent('Rejected. Lesson saved.')
    const post = calls.find((call) => call.method === 'POST' && call.path.endsWith('/reject'))
    expect(post?.body).toEqual({
      lesson: `${missing[0]}\nUse the real product in the hero.`,
    })
    expect(onRejected.mock.calls[0][0].lesson.site_name).toBe('Willow & Stone Coffee')
    expect(screen.queryByLabelText('What was wrong?')).not.toBeInTheDocument()
  })

  it('approves a passing site and calls the approve endpoint', async () => {
    stubObjectUrl()
    const calls = mockApi({ passed: true })
    const onApproved = vi.fn()
    render(<SiteReviewPanel owner site={baseSite} onApproved={onApproved} />)

    expect(await screen.findByText('Pass')).toBeInTheDocument()
    expect(screen.queryByText('Missing 2 items:')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))

    await waitFor(() => expect(onApproved).toHaveBeenCalledTimes(1))
    expect(screen.getByRole('status')).toHaveTextContent('Approved and published.')
    const post = calls.find((call) => call.method === 'POST')
    expect(post?.path).toBe('/api/admin/site-reviews/site-1/approve')
    expect(onApproved.mock.calls[0][0].published).toBe(true)
    expect(onApproved.mock.calls[0][0].owner_approved).toBe(true)
  })

  it('shows the design taste violations when the check needs work', async () => {
    stubObjectUrl()
    mockApi({
      passed: true,
      designTaste: {
        passed: false,
        needs_work: true,
        browser_available: false,
        browser_reason: 'The Python package playwright is not installed on this server.',
        violations: [
          {
            rule: 'skip_font',
            location: '.brand (line 14)',
            message: "Font 'Inter' is on the skip list.",
          },
        ],
      },
    })
    render(<SiteReviewPanel owner site={baseSite} />)

    expect(await screen.findByText('Needs work: 1 violation:')).toBeInTheDocument()
    expect(
      screen.getByText(/skip_font at \.brand \(line 14\): Font 'Inter' is on the skip list\./),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/playwright is not installed/i),
    ).toBeInTheDocument()
  })

  it('shows Waiting for your OK to a non-owner and hides Approve and Reject', () => {
    const calls = mockApi({ passed: true })
    render(<SiteReviewPanel owner={false} site={baseSite} />)

    expect(
      screen.getByText(/The owner reviews every site before it can publish/),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Reject' })).not.toBeInTheDocument()
    expect(calls).toHaveLength(0)
  })
})
