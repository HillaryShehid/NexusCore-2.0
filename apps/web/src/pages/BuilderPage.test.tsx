import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import BuilderPage from './BuilderPage'
import type { BuiltSite, BuiltSiteSummary } from '../lib/api'
import type { SiteCheckResult } from '../lib/siteCheck'

const checkMock = vi.fn()
const reviewCaptureMock = vi.fn()

vi.mock('../lib/auth', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/auth')>()
  return {
    ...actual,
    useAuth: () => ({
      session: {
        auth_required: false,
        local: true,
        setup_required: false,
        user: { id: 'owner', display_name: 'Hilal', local: true, is_admin: true },
      },
    }),
  }
})

vi.mock('../lib/siteCheck', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/siteCheck')>()
  return {
    ...actual,
    runSiteCheck: (...args: Parameters<typeof actual.runSiteCheck>) => checkMock(...args),
  }
})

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

function siteHtml(heading = 'Slow-roasted coffee from the harbor'): string {
  return `<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Harbor Coffee</title></head>
<body>
  <section id="hero"><h1>${heading}</h1><p>Small batches roasted every Tuesday.</p></section>
  <section id="menu"><h2>This week's menu</h2><p>House filter and oat cortado.</p></section>
</body>
</html>`
}

function makeSite(overrides: Partial<BuiltSite> = {}): BuiltSite {
  const stamp = '2026-12-16T10:00:00+00:00'
  return {
    id: 'site-1',
    title: 'Harbor Coffee',
    prompt: 'A warm landing page for Harbor Coffee Roasters.',
    html: siteHtml(),
    model: 'test-model',
    provider: 'groq',
    status: 'ready',
    error: null,
    owner_approved: true,
    owner_approved_at: stamp,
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
    owner_approved: site.owner_approved ?? true,
    owner_approved_at: site.owner_approved_at ?? null,
    model: site.model,
    provider: site.provider,
    published: site.published,
    slug: site.slug,
    published_at: site.published_at,
    created_at: site.created_at,
    updated_at: site.updated_at,
  }
}

function passingCheck(): SiteCheckResult {
  const viewport = (label: string, width: number) => ({
    label,
    width,
    passed: true,
    loaded: true,
    errors: [],
    overflow: false,
    scrollWidth: width,
    innerWidth: width,
    title: 'Harbor Coffee',
    sections: 2,
    textLength: 80,
    viewportMeta: true,
    detail: 'Renders cleanly.',
  })
  return {
    passed: true,
    checkedAt: '2026-12-16T10:05:00+00:00',
    desktop: viewport('Desktop 1440px', 1440),
    phone: viewport('Phone 390px', 390),
    checks: [
      { id: 'desktop', label: 'Desktop 1440px', passed: true, detail: 'Renders cleanly.' },
      { id: 'phone', label: 'Phone 390px', passed: true, detail: 'Renders cleanly.' },
      { id: 'console', label: 'No console errors', passed: true, detail: 'No errors in either width.' },
      { id: 'overflow', label: 'No sideways scroll', passed: true, detail: 'Fits both widths.' },
    ],
  }
}

function installApi(initial: BuiltSite[] = []) {
  let sites = initial.map((site) => ({ ...site }))
  const requests: { url: string; method: string; body?: unknown }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = (init?.method ?? 'GET').toUpperCase()
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : undefined
    requests.push({ url, method, body })

    if (url === '/api/router/picker' && method === 'GET') {
      const models = [
        { id: 'auto', provider: 'freellmapi', provider_name: 'FreeLLMAPI', label: 'FreeLLMAPI · auto', free: true, keyless: false },
        { id: 'gpt-6.2-astra', provider: 'freellmapi', provider_name: 'FreeLLMAPI', label: 'FreeLLMAPI · gpt-6.2-astra', free: true, keyless: false },
        { id: 'gpt astra 6.2', provider: 'freellmapi', provider_name: 'FreeLLMAPI', label: 'FreeLLMAPI · gpt astra 6.2', free: true, keyless: false },
      ]
      return jsonResponse({
        providers: [
          {
            id: 'freellmapi',
            name: 'FreeLLMAPI',
            keyless: false,
            connected: true,
            model_count: models.length,
            models,
          },
        ],
        models,
        total_models: models.length,
      })
    }
    if (url === '/api/built-sites' && method === 'GET') {
      return jsonResponse(sites.map(summaryOf))
    }
    if (url === '/api/built-sites' && method === 'POST') {
      const stamp = '2026-12-16T11:00:00+00:00'
      const created = makeSite({
        id: 'built-new',
        prompt: String(body?.prompt ?? ''),
        created_at: stamp,
        updated_at: stamp,
      })
      sites = [created, ...sites]
      return jsonResponse(created, 201)
    }
    const parts = url.split('/').filter(Boolean)
    const id = parts[2]
    const action = parts[3]
    if (parts[0] !== 'api' || parts[1] !== 'built-sites') {
      return jsonResponse({ detail: 'Not found' }, 404)
    }
    const site = sites.find((item) => item.id === id)
    if (!site) return jsonResponse({ detail: 'Missing site.' }, 404)
    if (id && !action && method === 'GET') return jsonResponse(site)
    if (id && action === 'review' && method === 'POST') {
      const next: BuiltSite = {
        ...site,
        html: site.html.replace('<body>', '<body data-reviewed="true">'),
        updated_at: '2026-12-16T11:05:00+00:00',
      }
      sites = sites.map((item) => (item.id === id ? next : item))
      return jsonResponse({
        site: next,
        reviewed: true,
        changed: true,
        notes: ['Looked at the 1440px and 390px screenshots and polished the site.'],
        issues: ['Phone 390px: sideways scroll (520px wide vs 390px).'],
        used_vision: true,
      })
    }
    if (id && action === 'revise' && method === 'POST') {
      const next: BuiltSite = {
        ...site,
        html: siteHtml(
          body?.mode === 'followup'
            ? 'Bigger hero, fresh colors'
            : 'Your neighborhood coffee bar',
        ),
        updated_at: '2026-12-16T12:10:00+00:00',
      }
      sites = sites.map((item) => (item.id === id ? next : item))
      return jsonResponse(next)
    }
    if (id && action === 'publish' && method === 'POST') {
      const next: BuiltSite = {
        ...site,
        published: true,
        slug: 'builder-site-1',
        published_at: '2026-12-16T12:20:00+00:00',
      }
      sites = sites.map((item) => (item.id === id ? next : item))
      return jsonResponse(next)
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return requests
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
  vi.clearAllMocks()
})

describe('Builder page', () => {
  it('builds a real site, previews it, applies a follow-up, checks it and publishes', async () => {
    checkMock.mockResolvedValue(passingCheck())
    const requests = installApi()
    render(<BuilderPage />)

    expect(await screen.findByText(/No sites yet/i)).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1, name: 'Builder' })).toBeInTheDocument()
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
      kind: 'site',
      preset: null,
      vibe: 'editorial',
    })
    expect(screen.getByRole('button', { name: 'Editorial' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )

    const reviewRequest = requests.find(
      (item) => item.method === 'POST' && item.url === '/api/built-sites/built-new/review',
    )
    expect(reviewRequest?.body).toMatchObject({
      screenshot: 'data:image/jpeg;base64,review-contact-sheet',
      audit: expect.objectContaining({ screenshot: true }),
    })
    expect(await screen.findByText('Self-review polished this site')).toBeInTheDocument()
    expect(screen.getByText(/reviewed at 1440px and 390px, and polished/)).toBeInTheDocument()

    const frame = screen.getByTitle('Preview of Harbor Coffee')
    expect(frame.tagName).toBe('IFRAME')
    expect(frame).toHaveAttribute('sandbox', 'allow-scripts')
    expect(frame.getAttribute('srcdoc')).toContain('Slow-roasted coffee from the harbor')
    expect(frame.getAttribute('srcdoc')).toContain('data-reviewed="true"')

    expect(screen.getByText('Plan behind this build')).toBeInTheDocument()
    expect(screen.getByText('groq / test-model')).toBeInTheDocument()
    expect(document.querySelector('.wb-plan')?.textContent).toContain('Editorial')
    expect(screen.getByText('Polished after review')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Ask for a change'), {
      target: { value: 'Make the hero bigger and change colors' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Apply change' }))
    await waitFor(() =>
      expect(
        requests.find((item) => item.url.endsWith('/revise'))?.body,
      ).toEqual({
        mode: 'followup',
        instruction: 'Make the hero bigger and change colors',
        model: null,
      }),
    )
    expect(
      await screen.findByText(/Applied “Make the hero bigger and change colors”/),
    ).toBeInTheDocument()
    expect(screen.getByTitle('Preview of Harbor Coffee').getAttribute('srcdoc')).toContain(
      'Bigger hero, fresh colors',
    )
    expect(
      requests.filter(
        (item) => item.method === 'POST' && item.url === '/api/built-sites/built-new/review',
      ),
    ).toHaveLength(2)

    fireEvent.click(screen.getByRole('button', { name: 'Check site' }))
    expect(await screen.findByText('Check passed')).toBeInTheDocument()
    expect(checkMock).toHaveBeenCalledWith(expect.stringContaining('Bigger hero, fresh colors'))
    expect(screen.getByText('Passed at 1440px and 390px')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Publish' }))
    const link = await screen.findByRole('link', { name: /\/s\/builder-site-1$/ })
    expect(link).toHaveAttribute('href', expect.stringMatching(/\/s\/builder-site-1$/))
    expect(
      requests.some(
        (item) => item.method === 'POST' && item.url === '/api/built-sites/built-new/publish',
      ),
    ).toBe(true)
  })

  it('lists all models from a connected key and sends the chosen coding model', async () => {
    checkMock.mockResolvedValue(passingCheck())
    const requests = installApi()
    render(<BuilderPage />)
    await screen.findByText(/No sites yet/i)
    expect(await screen.findByRole('option', { name: 'gpt-6.2-astra' })).toBeInTheDocument()

    fireEvent.click(
      screen.getByRole('button', { name: 'Show all 3 models from FreeLLMAPI' }),
    )
    const allModels = screen.getByLabelText('All models from FreeLLMAPI')
    fireEvent.click(within(allModels).getByRole('button', { name: 'gpt astra 6.2' }))

    fireEvent.change(screen.getByLabelText('Describe the website'), {
      target: { value: 'A coffee site for a small roastery.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Build site' }))
    await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' })

    const buildRequest = requests.find(
      (item) => item.method === 'POST' && item.url === '/api/built-sites',
    )
    expect(buildRequest?.body).toMatchObject({ model: 'gpt astra 6.2' })
    const reviewRequest = requests.find(
      (item) => item.method === 'POST' && item.url === '/api/built-sites/built-new/review',
    )
    expect(reviewRequest?.body).toMatchObject({ model: 'gpt astra 6.2' })
  })

  it('runs a second review pass when browser audit issues remain', async () => {
    reviewCaptureMock.mockResolvedValue({
      audit: {
        issues: ['Phone 390px: sideways scroll (520px wide vs 390px).'],
        desktop: { label: 'Desktop 1440px', width: 1440 },
        phone: { label: 'Phone 390px', width: 390 },
        screenshot: true,
      },
      screenshot: 'data:image/jpeg;base64,review-contact-sheet',
    })
    checkMock.mockResolvedValue(passingCheck())
    const requests = installApi()
    render(<BuilderPage />)
    await screen.findByText(/No sites yet/i)
    fireEvent.change(screen.getByLabelText('Describe the website'), {
      target: { value: 'A warm landing page for Harbor Coffee Roasters.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Build site' }))
    await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' })
    await waitFor(() =>
      expect(
        requests.filter(
          (item) => item.method === 'POST' && item.url === '/api/built-sites/built-new/review',
        ),
      ).toHaveLength(2),
    )
    expect(reviewCaptureMock).toHaveBeenCalledTimes(2)
  })

  it('sends the chosen design vibe with the build', async () => {
    checkMock.mockResolvedValue(passingCheck())
    const requests = installApi()
    render(<BuilderPage />)
    await screen.findByText(/No sites yet/i)
    fireEvent.click(screen.getByRole('button', { name: '3D / award' }))
    expect(screen.getByRole('button', { name: '3D / award' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    fireEvent.change(screen.getByLabelText('Describe the website'), {
      target: { value: 'A launch page for a mechanical keyboard.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Build site' }))
    await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' })
    const buildRequest = requests.find(
      (item) => item.method === 'POST' && item.url === '/api/built-sites',
    )
    expect(buildRequest?.body).toMatchObject({ vibe: 'award' })
  })

  it('opens the latest saved site and shows its plan and check status', async () => {
    installApi([makeSite()])
    render(<BuilderPage />)

    expect(
      await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Plan behind this build')).toBeInTheDocument()
    expect(
      screen.getAllByText('A warm landing page for Harbor Coffee Roasters.').length,
    ).toBeGreaterThan(0)
    expect(screen.getByText('Not checked yet')).toBeInTheDocument()
    expect(screen.getByText('Not reviewed yet')).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2, name: 'Your built sites' })).toBeInTheDocument()
  })

  it('keeps the saved review status in the plan after reopening a site', async () => {
    installApi([makeSite({ reviewed: true, review_changed: true })])
    render(<BuilderPage />)

    expect(
      await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Polished after review')).toBeInTheDocument()
  })

  it('shows a true error and no blank preview when the build fails', async () => {
    const errorText =
      'The model stopped at its output limit before finishing the page. Try again.'
    const failed = makeSite({
      id: 'built-failed',
      title: 'Harbor Coffee',
      status: 'failed',
      html: '',
      error: errorText,
      provider: 'groq',
      model: 'openai/gpt-oss-120b',
    })
    let posted = false
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input)
        const method = (init?.method ?? 'GET').toUpperCase()
        if (url === '/api/built-sites' && method === 'GET') {
          return jsonResponse(posted ? [summaryOf(failed)] : [])
        }
        if (url === '/api/built-sites' && method === 'POST') {
          posted = true
          return jsonResponse(failed, 201)
        }
        return jsonResponse({ detail: 'Not found' }, 404)
      }),
    )
    render(<BuilderPage />)

    await screen.findByText(/No sites yet/i)
    fireEvent.change(screen.getByLabelText('Describe the website'), {
      target: { value: 'A landing page for Maple Bean in Toronto' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Build site' }))

    expect(await screen.findAllByText(errorText)).not.toHaveLength(0)
    expect(screen.getAllByText('Build failed').length).toBeGreaterThan(0)
    expect(screen.queryByTitle(/Preview of/)).not.toBeInTheDocument()
    expect(screen.queryByText('Your site opens here')).not.toBeInTheDocument()
    expect(reviewCaptureMock).not.toHaveBeenCalled()
  })
})
