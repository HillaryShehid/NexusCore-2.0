import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import WebsitesPage from './WebsitesPage'
import type { BuiltSite, BuiltSiteSummary } from '../lib/api'

const reviewCaptureMock = vi.fn()

vi.mock('../lib/siteReview', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/siteReview')>()
  return {
    ...actual,
    runSiteReview: (...args: Parameters<typeof actual.runSiteReview>) =>
      reviewCaptureMock(...args),
  }
})

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function browserHtml(heading = 'Slow-roasted coffee from the harbor'): string {
  return `<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Harbor Coffee</title><style>body { color: #123; }</style></head>
<body>
  <section id="hero">
    <h1>${heading}</h1>
    <p>Small batches roasted every Tuesday.</p>
  </section>
  <section id="menu">
    <h2>This week's menu</h2>
    <p>House filter and oat cortado.</p>
  </section>
</body>
</html>`
}

function makeSite(overrides: Partial<BuiltSite> = {}): BuiltSite {
  const stamp = '2026-12-15T10:00:00+00:00'
  return {
    id: 'site-1',
    title: 'Harbor Coffee',
    prompt: 'A warm landing page for Harbor Coffee Roasters.',
    html: browserHtml(),
    model: 'test-model',
    provider: 'groq',
    status: 'ready',
    error: null,
    published: false,
    slug: null,
    published_at: null,
    created_at: stamp,
    updated_at: stamp,
    ...overrides,
  }
}

function summaryOf(site: BuiltSite): BuiltSiteSummary {
  return {
    id: site.id,
    title: site.title,
    prompt: site.prompt,
    status: site.status,
    error: site.error,
    model: site.model,
    provider: site.provider,
    published: site.published,
    slug: site.slug,
    published_at: site.published_at,
    created_at: site.created_at,
    updated_at: site.updated_at,
  }
}

type RequestRecord = {
  url: string
  method: string
  body?: unknown
  signal?: AbortSignal | null
}

type MockOptions = {
  initial?: BuiltSite[]
  build?: (body: Record<string, unknown>, init?: RequestInit) => Response | Promise<Response>
  revise?: (id: string, body: Record<string, unknown>) => Response | Promise<Response>
  publish?: Response
}

function installApi(options: MockOptions = {}) {
  let sites = (options.initial ?? []).map((site) => ({ ...site }))
  const requests: RequestRecord[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    const body =
      init?.body !== undefined && init?.body !== null
        ? (JSON.parse(String(init.body)) as Record<string, unknown>)
        : undefined
    requests.push({ url, method, body, signal: init?.signal ?? null })

    if (url === '/api/built-sites' && method === 'GET') {
      return jsonResponse(sites.map(summaryOf))
    }
    if (url === '/api/built-sites' && method === 'POST') {
      if (options.build) return options.build(body ?? {}, init)
      const stamp = '2026-12-15T11:00:00+00:00'
      const created = makeSite({
        id: 'built-new',
        title: 'Harbor Coffee',
        prompt: String(body?.prompt ?? ''),
        created_at: stamp,
        updated_at: stamp,
      })
      sites.unshift(created)
      return jsonResponse(created, 201)
    }

    const parts = url.split('/').filter(Boolean)
    const id = parts[2]
    const action = parts[3]
    if (parts[0] !== 'api' || parts[1] !== 'built-sites') {
      return jsonResponse({ detail: 'Not found' }, 404)
    }
    if (id && !action && method === 'GET') {
      const site = sites.find((item) => item.id === id)
      return site
        ? jsonResponse(site)
        : jsonResponse({ detail: 'That site is not in your account.' }, 404)
    }
    if (id && !action && method === 'PATCH') {
      const site = sites.find((item) => item.id === id)
      if (!site) return jsonResponse({ detail: 'Missing site.' }, 404)
      site.html = String(body?.html ?? '')
      site.updated_at = '2026-12-15T12:00:00+00:00'
      return jsonResponse(site)
    }
    if (id && action === 'review' && method === 'POST') {
      const site = sites.find((item) => item.id === id)
      if (!site) return jsonResponse({ detail: 'Missing site.' }, 404)
      return jsonResponse({
        site,
        reviewed: true,
        changed: false,
        notes: ['Reviewed the 1440px and 390px screenshots; no layout fixes were needed.'],
        issues: [],
        used_vision: true,
      })
    }
    if (id && action === 'revise' && method === 'POST') {
      const site = sites.find((item) => item.id === id)
      if (!site) return jsonResponse({ detail: 'Missing site.' }, 404)
      if (options.revise) return options.revise(id, body ?? {})
      const next = {
        ...site,
        html: browserHtml(
          body?.mode === 'section'
            ? 'Fresh from the roaster'
            : 'Your neighborhood coffee bar',
        ),
        updated_at: '2026-12-15T12:10:00+00:00',
      }
      sites = sites.map((item) => (item.id === id ? next : item))
      return jsonResponse(next)
    }
    if (id && action === 'publish' && method === 'POST') {
      const site = sites.find((item) => item.id === id)
      if (!site) return jsonResponse({ detail: 'Missing site.' }, 404)
      if (options.publish) return options.publish
      const next = {
        ...site,
        published: true,
        slug: 'site-abc123',
        published_at: '2026-12-15T12:20:00+00:00',
      }
      sites = sites.map((item) => (item.id === id ? next : item))
      return jsonResponse(next)
    }
    if (id && action === 'unpublish' && method === 'POST') {
      const site = sites.find((item) => item.id === id)
      if (!site) return jsonResponse({ detail: 'Missing site.' }, 404)
      const next = { ...site, published: false, published_at: null }
      sites = sites.map((item) => (item.id === id ? next : item))
      return jsonResponse(next)
    }
    if (id && action === 'duplicate' && method === 'POST') {
      const site = sites.find((item) => item.id === id)
      if (!site) return jsonResponse({ detail: 'Missing site.' }, 404)
      const stamp = '2026-12-15T12:30:00+00:00'
      const copy: BuiltSite = {
        ...site,
        id: 'site-copy',
        title: `${site.title} copy`,
        published: false,
        slug: null,
        published_at: null,
        created_at: stamp,
        updated_at: stamp,
      }
      sites.unshift(copy)
      return jsonResponse(copy, 201)
    }
    if (id && !action && method === 'DELETE') {
      const before = sites.length
      sites = sites.filter((item) => item.id !== id)
      return sites.length === before
        ? jsonResponse({ detail: 'Missing site.' }, 404)
        : jsonResponse(undefined, 204)
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { requests, fetchMock }
}

beforeEach(() => {
  reviewCaptureMock.mockResolvedValue({
    audit: {
      issues: [],
      desktop: { label: 'Desktop 1440px', width: 1440 },
      phone: { label: 'Phone 390px', width: 390 },
      screenshot: true,
    },
    screenshot: 'data:image/jpeg;base64,review-contact-sheet',
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  // @ts-expect-error clipboard is optional in jsdom
  delete navigator.clipboard
})

describe('Websites builder page', () => {
  it('builds from a prompt and preset, previews in a sandbox and edits text', async () => {
    const { requests } = installApi({ initial: [] })
    const { container } = render(<WebsitesPage />)

    expect(await screen.findByText(/No sites yet/i)).toBeInTheDocument()
    const restaurant = screen.getByRole('button', { name: 'Restaurant' })
    fireEvent.click(restaurant)
    expect(restaurant).toHaveAttribute('aria-pressed', 'true')

    fireEvent.change(screen.getByLabelText('Describe the website'), {
      target: { value: 'A warm landing page for Harbor Coffee Roasters.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Build site' }))

    expect(
      await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' }),
    ).toBeInTheDocument()
    const buildRequest = requests.find(
      (item) => item.method === 'POST' && item.url === '/api/built-sites',
    )
    expect(buildRequest?.body).toEqual({
      prompt: 'A warm landing page for Harbor Coffee Roasters.',
      preset: 'restaurant',
      vibe: 'editorial',
    })

    const frame = screen.getByTitle('Preview of Harbor Coffee')
    expect(frame.tagName).toBe('IFRAME')
    expect(frame).toHaveAttribute('sandbox', 'allow-scripts')
    expect(frame.getAttribute('sandbox')).not.toContain('allow-same-origin')
    expect(frame.getAttribute('srcdoc')).toContain(
      '<h1>Slow-roasted coffee from the harbor</h1>',
    )

    fireEvent.click(screen.getByRole('button', { name: 'Phone' }))
    expect(container.querySelector('.wb-frame')).toHaveAttribute('data-device', 'phone')
    expect(screen.getByRole('button', { name: 'Phone' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )

    fireEvent.click(
      screen.getByRole('button', { name: /Slow-roasted coffee from the harbor/ }),
    )
    const editor = screen.getByLabelText(/Edit heading 1/i)
    fireEvent.change(editor, { target: { value: 'Roasted by hand in Harbor' } })
    expect(screen.getByTitle('Preview of Harbor Coffee').getAttribute('srcdoc')).toContain(
      '<h1>Roasted by hand in Harbor</h1>',
    )
    expect(screen.getByText('Unsaved text changes')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() =>
      expect(
        requests.find((item) => item.method === 'PATCH')?.body,
      ).toEqual({
        html: expect.stringContaining('<h1>Roasted by hand in Harbor</h1>'),
      }),
    )
    expect(await screen.findByText(/Saved\. The preview and published page/)).toBeInTheDocument()
  })

  it('shows a failed build as an error card with no broken preview', async () => {
    const failed = makeSite({
      id: 'failed-1',
      title: 'A portfolio for a ceramic artist',
      status: 'failed',
      html: '',
      error: 'Nexus has no model configured yet. Add a provider key on NexusRoute, then try again.',
      provider: '',
      model: '',
    })
    installApi({
      build: () => jsonResponse(failed, 201),
    })
    const { container } = render(<WebsitesPage />)
    await screen.findByText(/No sites yet/i)

    fireEvent.change(screen.getByLabelText('Describe the website'), {
      target: { value: 'A portfolio for a ceramic artist' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Build site' }))

    expect(await screen.findByRole('heading', { level: 2, name: failed.title })).toBeInTheDocument()
    expect(container.querySelector('.wb-error-panel')).toHaveTextContent(
      /no model configured/i,
    )
    expect(container.querySelector('.wb-site-card.is-failed')).toHaveTextContent(
      /Build failed/i,
    )
    expect(container.querySelector('iframe')).toBeNull()
    expect(screen.getAllByText(/no model configured/i).length).toBeGreaterThan(0)
  })

  it('opens a saved site, regenerates only a section and makes a different version', async () => {
    const site = makeSite()
    const second = makeSite({ id: 'site-2', title: 'Cedar House Studio' })
    const { requests } = installApi({ initial: [site, second] })
    render(<WebsitesPage />)

    expect(
      await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Regenerate section' })).toBeEnabled()
    expect(screen.getByLabelText('Section')).toHaveValue(
      'Slow-roasted coffee from the harbor',
    )

    fireEvent.click(screen.getByRole('button', { name: 'Regenerate section' }))
    await waitFor(() =>
      expect(
        requests.find((item) => item.url.endsWith('/revise'))?.body,
      ).toEqual({
        mode: 'section',
        section: 'Slow-roasted coffee from the harbor',
      }),
    )
    expect(await screen.findByText(/Regenerated “Slow-roasted coffee from the harbor”/)).toBeInTheDocument()
    expect(screen.getByTitle('Preview of Harbor Coffee').getAttribute('srcdoc')).toContain(
      'Fresh from the roaster',
    )

    fireEvent.click(screen.getByRole('button', { name: 'Make it different' }))
    await waitFor(() =>
      expect(
        requests.filter((item) => item.url.endsWith('/revise')).at(-1)?.body,
      ).toEqual({ mode: 'different' }),
    )
    expect(await screen.findByText(/A fresh version is ready/)).toBeInTheDocument()
    expect(screen.getByTitle('Preview of Harbor Coffee').getAttribute('srcdoc')).toContain(
      'Your neighborhood coffee bar',
    )

    fireEvent.click(screen.getByRole('button', { name: /Open Cedar House Studio/ }))
    expect(
      await screen.findByRole('heading', { level: 2, name: 'Cedar House Studio' }),
    ).toBeInTheDocument()
  })

  it('publishes, copies and unpublishes a public link, then duplicates and deletes', async () => {
    const writeText = vi.fn(async (_value: string) => undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const { requests } = installApi({ initial: [makeSite()] })
    render(<WebsitesPage />)
    await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' })

    fireEvent.click(screen.getByRole('button', { name: 'Publish' }))
    const link = await screen.findByRole('link', { name: /\/s\/site-abc123$/ })
    expect(link).toHaveAttribute('href', expect.stringMatching(/\/s\/site-abc123$/))
    expect(
      requests.some(
        (item) => item.method === 'POST' && item.url === '/api/built-sites/site-1/publish',
      ),
    ).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }))
    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1))
    expect(String(writeText.mock.calls[0][0])).toMatch(/\/s\/site-abc123$/)
    expect(await screen.findByText('Public link copied.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Unpublish' }))
    await waitFor(() =>
      expect(screen.queryByRole('link', { name: /\/s\/site-abc123$/ })).not.toBeInTheDocument(),
    )
    expect(
      requests.some(
        (item) =>
          item.method === 'POST' && item.url === '/api/built-sites/site-1/unpublish',
      ),
    ).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: 'Duplicate Harbor Coffee' }))
    expect(
      await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee copy' }),
    ).toBeInTheDocument()
    expect(
      requests.some(
        (item) =>
          item.method === 'POST' && item.url === '/api/built-sites/site-1/duplicate',
      ),
    ).toBe(true)

    const copyCard = screen.getByRole('article', { name: 'Harbor Coffee copy' })
    fireEvent.click(within(copyCard).getByRole('button', { name: 'Delete Harbor Coffee copy' }))
    await waitFor(() =>
      expect(
        screen.queryByRole('article', { name: 'Harbor Coffee copy' }),
      ).not.toBeInTheDocument(),
    )
    expect(requests.some((item) => item.method === 'DELETE')).toBe(true)
    expect(window.confirm).toHaveBeenCalled()
  })

  it('saves unsaved text edits before duplicating another card or starting a build', async () => {
    const { requests } = installApi({
      initial: [makeSite(), makeSite({ id: 'site-2', title: 'Cedar House Studio' })],
    })
    render(<WebsitesPage />)
    await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' })

    fireEvent.click(
      screen.getByRole('button', { name: /Slow-roasted coffee from the harbor/ }),
    )
    fireEvent.change(screen.getByLabelText(/Edit heading 1/i), {
      target: { value: 'Roasted by hand in Harbor' },
    })

    fireEvent.click(screen.getByRole('button', { name: 'Duplicate Cedar House Studio' }))
    expect(
      await screen.findByRole('heading', { level: 2, name: 'Cedar House Studio copy' }),
    ).toBeInTheDocument()
    const duplicateIndex = requests.findIndex(
      (item) => item.url === '/api/built-sites/site-2/duplicate',
    )
    const firstSaveIndex = requests.findIndex(
      (item) =>
        item.method === 'PATCH' &&
        item.url === '/api/built-sites/site-1' &&
        JSON.stringify(item.body).includes('Roasted by hand in Harbor'),
    )
    expect(firstSaveIndex).toBeGreaterThanOrEqual(0)
    expect(firstSaveIndex).toBeLessThan(duplicateIndex)

    fireEvent.click(
      screen.getByRole('button', { name: /Slow-roasted coffee from the harbor/ }),
    )
    fireEvent.change(screen.getByLabelText(/Edit heading 1/i), {
      target: { value: 'A fresh copy heading' },
    })
    fireEvent.change(screen.getByLabelText('Describe the website'), {
      target: { value: 'A site for a neighborhood bakery' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Build site' }))
    await waitFor(() =>
      expect(
        requests.some((item) => item.method === 'POST' && item.url === '/api/built-sites'),
      ).toBe(true),
    )
    const buildIndex = requests.findIndex(
      (item) => item.method === 'POST' && item.url === '/api/built-sites',
    )
    const secondSaveIndex = requests.findIndex(
      (item, index) =>
        index > duplicateIndex &&
        item.method === 'PATCH' &&
        item.url === '/api/built-sites/site-copy' &&
        JSON.stringify(item.body).includes('A fresh copy heading'),
    )
    expect(secondSaveIndex).toBeGreaterThan(duplicateIndex)
    expect(secondSaveIndex).toBeLessThan(buildIndex)
  })

  it('lets a person cancel a build that is still waiting on the provider', async () => {
    let aborted = false
    installApi({
      initial: [],
      build: (_body, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            aborted = true
            const error = new Error('The build was cancelled.')
            error.name = 'AbortError'
            reject(error)
          })
        }),
    })
    const { container } = render(<WebsitesPage />)
    await screen.findByText(/No sites yet/i)

    fireEvent.change(screen.getByLabelText('Describe the website'), {
      target: { value: 'A site for a neighborhood bakery' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Build site' }))
    expect(await screen.findByRole('heading', { name: 'Writing your site…' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(await screen.findByText('Build cancelled.')).toBeInTheDocument()
    expect(aborted).toBe(true)
    expect(screen.queryByRole('heading', { name: 'Writing your site…' })).not.toBeInTheDocument()
    expect(container.querySelector('iframe')).toBeNull()
    expect(screen.getByRole('button', { name: 'Build site' })).toBeEnabled()
  })
})
