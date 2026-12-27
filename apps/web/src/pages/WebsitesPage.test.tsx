import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import WebsitesPage from './WebsitesPage'
import type { BuiltSite, BuiltSiteSummary } from '../lib/api'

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

function appHtml(): string {
  return `<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Harbor Quote Calculator</title></head>
<body>
  <main>
    <h1>Instant quote calculator</h1>
    <form id="quote-form"><label for="distance">Distance</label><input id="distance" type="number" value="12"><button type="submit">Save request</button></form>
    <p id="total">$540</p>
  </main>
  <script>document.getElementById('quote-form').addEventListener('submit', function (event) { event.preventDefault(); document.getElementById('total').textContent = '$600'; });</script>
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
    model: site.model,
    provider: site.provider,
    kind: site.kind ?? 'site',
    owner_approved: site.owner_approved ?? true,
    owner_approved_at: site.owner_approved_at ?? null,
    published: site.published,
    slug: site.slug,
    published_at: site.published_at,
    publish_provider: site.publish_provider,
    worker_name: site.worker_name,
    worker_url: site.worker_url,
    publish_status: site.publish_status,
    publish_error: site.publish_error,
    last_published_at: site.last_published_at,
    custom_domain: site.custom_domain,
    domain_status: site.domain_status,
    domain_zone_id: site.domain_zone_id,
    domain_zone_name: site.domain_zone_name,
    domain_worker_domain_id: site.domain_worker_domain_id,
    domain_error: site.domain_error,
    domain_checked_at: site.domain_checked_at,
    domain_connected_at: site.domain_connected_at,
    domain_dns_records: site.domain_dns_records,
    watch_count: site.watch_count ?? site.watches?.length ?? 0,
    sale_watch_last_checked_at: site.sale_watch_last_checked_at,
    sale_watch_error: site.sale_watch_error,
    sale_watch_last_note: site.sale_watch_last_note,
    sale_watch_last_changed_at: site.sale_watch_last_changed_at,
    draft: site.draft ?? false,
    source_quote_id: site.source_quote_id ?? null,
    source_lead_id: site.source_lead_id ?? null,
    source_thread_id: site.source_thread_id ?? null,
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
  publish?: (id: string, body: Record<string, unknown>) => Response | Promise<Response>
  workerName?: (id: string, body: Record<string, unknown>) => Response | Promise<Response>
  domain?: (
    id: string,
    action: 'connect' | 'status' | 'remove',
    body: Record<string, unknown>,
  ) => Response | Promise<Response>
  watch?: (
    id: string,
    action: 'add' | 'edit' | 'remove' | 'check',
    watchId: string,
    body: Record<string, unknown>,
  ) => Response | Promise<Response>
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
      const isApp = body?.kind === 'app'
      const created = makeSite({
        id: 'built-new',
        title: isApp ? 'Harbor Quote Calculator' : 'Harbor Coffee',
        prompt: String(body?.prompt ?? ''),
        kind: isApp ? 'app' : 'site',
        html: isApp ? appHtml() : browserHtml(),
        created_at: stamp,
        updated_at: stamp,
      })
      sites.unshift(created)
      return jsonResponse(created, 201)
    }

    const parts = url.split('/').filter(Boolean)
    const id = parts[2]
    const action = parts[3]
    const watchId = parts[4]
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
      if (options.publish) return options.publish(id, body ?? {})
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
      const next = {
        ...site,
        published: false,
        published_at: null,
        publish_status: 'unpublished',
        domain_status: site.custom_domain ? 'unpublished' : '',
      }
      sites = sites.map((item) => (item.id === id ? next : item))
      return jsonResponse(next)
    }
    if (id && action === 'worker-name' && method === 'PATCH') {
      const site = sites.find((item) => item.id === id)
      if (!site) return jsonResponse({ detail: 'Missing site.' }, 404)
      if (options.workerName) return options.workerName(id, body ?? {})
      const name = String(body?.worker_name ?? '').toLowerCase()
      const next = {
        ...site,
        worker_name: name,
        worker_url: `https://${name}.hilalinventions.workers.dev`,
      }
      sites = sites.map((item) => (item.id === id ? next : item))
      return jsonResponse(next)
    }
    if (id && action === 'domain') {
      const site = sites.find((item) => item.id === id)
      if (!site) return jsonResponse({ detail: 'Missing site.' }, 404)
      if (method === 'POST' && options.domain) {
        return options.domain(id, 'connect', body ?? {})
      }
      if (method === 'GET' && options.domain) {
        return options.domain(id, 'status', body ?? {})
      }
      if (method === 'DELETE' && options.domain) {
        return options.domain(id, 'remove', body ?? {})
      }
      if (method === 'POST') {
        const domain = String(body?.domain ?? '').toLowerCase()
        const next = {
          ...site,
          custom_domain: domain,
          domain_status: 'pending_dns',
          domain_dns_records: [
            {
              type: 'CNAME',
              name: domain,
              target: `${site.worker_name}.hilalinventions.workers.dev`,
              proxied: null,
              note: "Add this at the customer's domain registrar.",
            },
          ],
        }
        sites = sites.map((item) => (item.id === id ? next : item))
        return jsonResponse({
          site_id: id,
          domain,
          status: 'pending_dns',
          connected: false,
          live_url: null,
          worker_url: site.worker_url ?? null,
          zone_in_account: false,
          dns_records: next.domain_dns_records,
          nameservers: [],
          instructions: `At the domain registrar, add a CNAME record: name ${domain}, target ${next.domain_dns_records[0].target}.`,
          customer_message: `To connect ${domain} to your website, add this CNAME record at your domain registrar: ${domain} -> ${next.domain_dns_records[0].target}. Tell me when it is saved.`,
          message: 'Add the DNS record below at the customer\'s registrar, then press Check again.',
          error: null,
          checked_at: '2026-12-15T12:40:00+00:00',
        })
      }
      if (method === 'GET') {
        const next = {
          ...site,
          domain_status: 'live',
          domain_dns_records: [],
          domain_connected_at: '2026-12-15T12:45:00+00:00',
          domain_checked_at: '2026-12-15T12:45:00+00:00',
        }
        sites = sites.map((item) => (item.id === id ? next : item))
        return jsonResponse({
          site_id: id,
          domain: site.custom_domain ?? null,
          status: 'live',
          connected: true,
          live_url: `https://${site.custom_domain}`,
          worker_url: site.worker_url ?? null,
          zone_in_account: false,
          dns_records: [],
          nameservers: [],
          instructions: null,
          customer_message: null,
          message: 'Domain is connected. DNS now points to your Worker.',
          error: null,
          checked_at: '2026-12-15T12:45:00+00:00',
        })
      }
      if (method === 'DELETE') {
        const next = {
          ...site,
          custom_domain: '',
          domain_status: '',
          domain_dns_records: [],
          domain_error: null,
          domain_checked_at: null,
          domain_connected_at: null,
        }
        sites = sites.map((item) => (item.id === id ? next : item))
        return jsonResponse({
          site_id: id,
          domain: null,
          status: 'none',
          connected: false,
          live_url: null,
          worker_url: site.worker_url ?? null,
          zone_in_account: false,
          dns_records: [],
          nameservers: [],
          instructions: null,
          customer_message: null,
          message: 'Custom domain removed.',
          error: null,
          checked_at: null,
        })
      }
    }
    if (id && action === 'watches') {
      const site = sites.find((item) => item.id === id)
      if (!site) return jsonResponse({ detail: 'Missing site.' }, 404)
      if (method === 'POST' && !watchId) {
        if (options.watch) return options.watch(id, 'add', '', body ?? {})
        const stamp = '2026-12-15T12:50:00+00:00'
        const watch = {
          id: `watch-${(site.watches?.length ?? 0) + 1}`,
          site_id: id,
          name: String(body?.name ?? 'Holiday Bundle'),
          url: String(body?.url ?? ''),
          price_cents: null,
          currency: '',
          price_text: '',
          on_sale: false,
          source: '',
          last_checked_at: null,
          last_error: null,
          created_at: stamp,
          updated_at: stamp,
        }
        const next = { ...site, watches: [...(site.watches ?? []), watch] }
        sites = sites.map((item) => (item.id === id ? next : item))
        return jsonResponse(next, 201)
      }
      if (method === 'POST' && watchId === 'check') {
        if (options.watch) return options.watch(id, 'check', '', body ?? {})
        const stamp = '2026-12-15T13:00:00+00:00'
        const watches = (site.watches ?? []).map((watch) => {
          if (watch.price_cents === null) {
            return {
              ...watch,
              price_cents: 3000,
              currency: 'USD',
              price_text: '$30.00',
              on_sale: false,
              last_checked_at: stamp,
              last_error: null,
            }
          }
          if (watch.price_cents === 3000) {
            return {
              ...watch,
              price_cents: 2400,
              currency: 'USD',
              price_text: '$24.00',
              on_sale: true,
              last_checked_at: stamp,
              last_error: null,
            }
          }
          return { ...watch, last_checked_at: stamp, last_error: null }
        })
        const changed = (site.watches ?? []).some((watch) => watch.price_cents === 3000)
        const changes = changed
          ? [
              {
                id: 1,
                site_id: id,
                watch_id: watches[0]?.id ?? 'watch-1',
                product_name: watches[0]?.name ?? 'Holiday Bundle',
                url: watches[0]?.url ?? '',
                change_type: 'went_on_sale',
                old_price_cents: 3000,
                new_price_cents: 2400,
                old_price_text: '$30.00',
                new_price_text: '$24.00',
                old_on_sale: false,
                new_on_sale: true,
                note: 'Holiday Bundle is now on sale at $24.00 (was $30.00).',
                status: 'applied',
                error: null,
                created_at: stamp,
              },
              ...(site.watch_changes ?? []),
            ]
          : site.watch_changes ?? []
        const next = {
          ...site,
          watches,
          watch_changes: changes,
          sale_watch_last_checked_at: stamp,
          sale_watch_error: null,
          updated_at: stamp,
        }
        sites = sites.map((item) => (item.id === id ? next : item))
        return jsonResponse({
          site: next,
          checked: watches.length,
          changed: changed ? 1 : 0,
          applied: changed ? 1 : 0,
          failed: 0,
          errors: [],
          message: changed
            ? 'Checked 1 product(s). Updated 1 change(s) and republished.'
            : 'Checked 1 product(s). No price changes.',
        })
      }
      if (method === 'PATCH' && watchId) {
        if (options.watch) return options.watch(id, 'edit', watchId, body ?? {})
        const watches = (site.watches ?? []).map((watch) =>
          watch.id === watchId
            ? {
                ...watch,
                name: String(body?.name ?? watch.name),
                url: String(body?.url ?? watch.url),
              }
            : watch,
        )
        const next = { ...site, watches }
        sites = sites.map((item) => (item.id === id ? next : item))
        return jsonResponse(next)
      }
      if (method === 'DELETE' && watchId) {
        if (options.watch) return options.watch(id, 'remove', watchId, body ?? {})
        const next = {
          ...site,
          watches: (site.watches ?? []).filter((watch) => watch.id !== watchId),
        }
        sites = sites.map((item) => (item.id === id ? next : item))
        return jsonResponse(next)
      }
    }
    if (id && action === 'checklist' && watchId === 'fix' && method === 'POST') {
      const site = sites.find((item) => item.id === id)
      if (!site) return jsonResponse({ detail: 'Missing site.' }, 404)
      const stamp = '2026-12-15T12:15:00+00:00'
      const fixedChecklist = {
        ...(site.checklist ?? {
          points: [],
          total: 20,
          passed: false,
          launch_ready: false,
          required_failed: [],
          recommended_failed: [],
          required_total: 16,
          recommended_total: 4,
          auto_fixable_ids: [],
        }),
        points: (site.checklist?.points ?? []).map((point) =>
          point.id === 1
            ? {
                ...point,
                passed: true,
                auto_fixable: false,
                reason: 'Privacy page covers what is collected, why, storage, sharing, deletion and contact.',
              }
            : point,
        ),
        required_failed: [14],
        auto_fixable_ids: [],
        passed: false,
        launch_ready: false,
        checked_at: stamp,
      }
      const next = {
        ...site,
        html: `${site.html}\n<section id="privacy"><h2>Privacy Policy</h2></section>`,
        checklist: fixedChecklist,
        launch_ready: false,
        checklist_checked_at: stamp,
        updated_at: stamp,
      }
      sites = sites.map((item) => (item.id === id ? next : item))
      return jsonResponse({
        site: next,
        checklist: fixedChecklist,
        fixed_ids: [1],
        remaining_required: [14],
        remaining_recommended: [],
        risky_gaps: [14],
      })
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
      kind: 'site',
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

  it('opens a quote draft and builds it into a finished site', async () => {
    const draft = makeSite({
      id: 'draft-1',
      title: 'Willow & Stone Coffee — website draft',
      status: 'failed',
      html: '',
      error: 'Draft from quote — open in Builder to finish.',
      draft: true,
      source_quote_id: 'quote-1',
      prompt: 'Build a complete website for Willow & Stone Coffee with a wholesale ordering page.',
      provider: '',
      model: '',
    })
    const { requests } = installApi({ initial: [draft] })
    render(<WebsitesPage />)

    expect(
      await screen.findByRole('heading', { level: 2, name: draft.title }),
    ).toBeInTheDocument()
    expect(screen.getAllByText('Draft from quote').length).toBeGreaterThan(0)
    expect(screen.getByText(/Nexus started this draft from a quote request/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Build this site' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Build this site' }))
    await waitFor(() =>
      expect(
        requests.some((item) => item.method === 'POST' && item.url === '/api/built-sites'),
      ).toBe(true),
    )
    expect(
      requests.find((item) => item.method === 'POST' && item.url === '/api/built-sites')?.body,
    ).toMatchObject({ prompt: draft.prompt, source_quote_id: 'quote-1' })
    expect(
      await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' }),
    ).toBeInTheDocument()
    await waitFor(() =>
      expect(
        requests.some(
          (item) => item.method === 'DELETE' && item.url === '/api/built-sites/draft-1',
        ),
      ).toBe(true),
    )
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
        model: null,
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
      ).toEqual({ mode: 'different', model: null }),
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

  it('shows the Worker URL on the card and preview, republishes and renames the Worker', async () => {
    const writeText = vi.fn(async (_value: string) => undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    })
    const published = makeSite({
      published: true,
      slug: 'site-abc123',
      published_at: '2026-12-15T12:20:00+00:00',
      publish_provider: 'cloudflare_worker',
      worker_name: 'harbor-coffee',
      worker_url: 'https://harbor-coffee.hilalinventions.workers.dev',
      publish_status: 'live',
      last_published_at: '2026-12-15T12:20:00+00:00',
    })
    const { requests } = installApi({
      initial: [published],
      publish: () =>
        jsonResponse({
          ...published,
          last_published_at: '2026-12-15T12:25:00+00:00',
        }),
      workerName: (_id, body) => {
        const name = String(body.worker_name ?? '')
        return jsonResponse({
          ...published,
          worker_name: name,
          worker_url: `https://${name}.hilalinventions.workers.dev`,
        })
      },
    })
    render(<WebsitesPage />)
    await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' })

    const previewWorkerLink = screen.getByRole('link', {
      name: 'https://harbor-coffee.hilalinventions.workers.dev',
    })
    expect(previewWorkerLink).toHaveAttribute(
      'href',
      'https://harbor-coffee.hilalinventions.workers.dev',
    )
    expect(screen.getByRole('link', { name: /\/s\/site-abc123$/ })).toHaveAttribute(
      'href',
      expect.stringMatching(/\/s\/site-abc123$/),
    )
    expect(
      screen.getByRole('link', { name: 'Open live Worker site for Harbor Coffee' }),
    ).toHaveAttribute('href', 'https://harbor-coffee.hilalinventions.workers.dev')

    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }))
    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith(
        'https://harbor-coffee.hilalinventions.workers.dev',
      ),
    )
    expect(await screen.findByText('Public link copied.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Republish' }))
    expect(
      await screen.findByText('Site republished. The Worker now serves the latest version.'),
    ).toBeInTheDocument()
    expect(
      requests.filter(
        (item) => item.method === 'POST' && item.url === '/api/built-sites/site-1/publish',
      ),
    ).toHaveLength(1)

    // Unsaved text must be saved before the Worker is redeployed with a new name.
    fireEvent.click(
      screen.getByRole('button', { name: /Slow-roasted coffee from the harbor/ }),
    )
    fireEvent.change(screen.getByLabelText(/Edit heading 1/i), {
      target: { value: 'Roasted before rename' },
    })
    const nameInput = screen.getByLabelText(/Worker name/)
    expect(nameInput).toHaveValue('harbor-coffee')
    fireEvent.change(nameInput, { target: { value: 'harbor-coffee-new' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save name' }))
    expect(
      await screen.findByText(
        'Worker name saved. The live Worker and custom domain were updated.',
      ),
    ).toBeInTheDocument()
    const saveHtmlIndex = requests.findIndex(
      (item) =>
        item.method === 'PATCH' &&
        item.url === '/api/built-sites/site-1' &&
        JSON.stringify(item.body).includes('Roasted before rename'),
    )
    const renameIndex = requests.findIndex(
      (item) =>
        item.method === 'PATCH' && item.url === '/api/built-sites/site-1/worker-name',
    )
    expect(saveHtmlIndex).toBeGreaterThanOrEqual(0)
    expect(renameIndex).toBeGreaterThan(saveHtmlIndex)
    expect(requests[renameIndex]?.body).toEqual({ worker_name: 'harbor-coffee-new' })
    expect(
      screen.getByRole('link', { name: 'https://harbor-coffee-new.hilalinventions.workers.dev' }),
    ).toHaveAttribute('href', 'https://harbor-coffee-new.hilalinventions.workers.dev')
  })

  it('connects a domain, shows DNS records and customer text, checks again and removes it', async () => {
    const writeText = vi.fn(async (_value: string) => undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const published = makeSite({
      published: true,
      slug: 'site-abc123',
      published_at: '2026-12-15T12:20:00+00:00',
      publish_provider: 'cloudflare_worker',
      worker_name: 'harbor-coffee',
      worker_url: 'https://harbor-coffee.hilalinventions.workers.dev',
      publish_status: 'live',
      last_published_at: '2026-12-15T12:20:00+00:00',
    })
    const { requests } = installApi({ initial: [published] })
    render(<WebsitesPage />)
    await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' })

    fireEvent.click(screen.getByRole('button', { name: 'Connect domain' }))
    fireEvent.change(screen.getByLabelText('Customer domain'), {
      target: { value: 'shopname.ca' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Connect domain' }))

    expect(await screen.findByText('Waiting for DNS')).toBeInTheDocument()
    expect(screen.getByText('harbor-coffee.hilalinventions.workers.dev')).toBeInTheDocument()
    expect(screen.getByText(/To connect shopname\.ca to your website/)).toBeInTheDocument()
    expect(screen.getByText(/At the domain registrar, add a CNAME record/)).toBeInTheDocument()
    expect(
      requests.some(
        (item) => item.method === 'POST' && item.url === '/api/built-sites/site-1/domain',
      ),
    ).toBe(true)

    const copyButtons = screen.getAllByRole('button', { name: 'Copy' })
    fireEvent.click(copyButtons[2])
    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith('harbor-coffee.hilalinventions.workers.dev'),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Copy message' }))
    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith(
        expect.stringContaining('To connect shopname.ca to your website'),
      ),
    )
    expect(await screen.findByText('Customer message copied.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Check again' }))
    expect(await screen.findByText('Live')).toBeInTheDocument()
    expect(await screen.findByText('Domain shopname.ca is live.')).toBeInTheDocument()
    expect(
      requests.some(
        (item) =>
          item.method === 'GET' && item.url === '/api/built-sites/site-1/domain/status',
      ),
    ).toBe(true)
    expect(
      screen.getAllByRole('link', { name: 'https://shopname.ca' }).length,
    ).toBeGreaterThan(0)

    fireEvent.click(screen.getByRole('button', { name: 'Remove domain' }))
    expect(await screen.findByText('Custom domain removed.')).toBeInTheDocument()
    expect(
      requests.some(
        (item) => item.method === 'DELETE' && item.url === '/api/built-sites/site-1/domain',
      ),
    ).toBe(true)
    expect(screen.getByRole('button', { name: 'Connect domain' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'https://shopname.ca' })).not.toBeInTheDocument()
  })

  it('shows a Cloudflare publish failure with the Render fallback still live', async () => {
    const failed = makeSite({
      published: true,
      slug: 'site-abc123',
      published_at: '2026-12-15T12:20:00+00:00',
      publish_provider: 'cloudflare_worker',
      worker_name: 'harbor-coffee',
      worker_url: 'https://harbor-coffee.hilalinventions.workers.dev',
      publish_status: 'failed',
      publish_error: 'Cloudflare rejected the Worker upload: 10000: bad token',
    })
    installApi({
      initial: [makeSite()],
      publish: () => jsonResponse(failed),
    })
    render(<WebsitesPage />)
    await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' })

    fireEvent.click(screen.getByRole('button', { name: 'Publish' }))
    expect(
      (await screen.findAllByText('Cloudflare rejected the Worker upload: 10000: bad token'))
        .length,
    ).toBeGreaterThan(0)
    expect(screen.getByRole('link', { name: /\/s\/site-abc123$/ })).toHaveAttribute(
      'href',
      expect.stringMatching(/\/s\/site-abc123$/),
    )
    expect(screen.getByText('Fallback live')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Connect domain' })).not.toBeInTheDocument()
  })

  it('shows a plain error when a domain is already bound to another site', async () => {
    const published = makeSite({
      published: true,
      slug: 'site-abc123',
      published_at: '2026-12-15T12:20:00+00:00',
      publish_provider: 'cloudflare_worker',
      worker_name: 'harbor-coffee',
      worker_url: 'https://harbor-coffee.hilalinventions.workers.dev',
      publish_status: 'live',
    })
    installApi({
      initial: [published],
      domain: () =>
        jsonResponse(
          { detail: 'That domain is already connected to another site. Remove it there first.' },
          409,
        ),
    })
    render(<WebsitesPage />)
    await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' })

    fireEvent.click(screen.getByRole('button', { name: 'Connect domain' }))
    fireEvent.change(screen.getByLabelText('Customer domain'), {
      target: { value: 'shopname.ca' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Connect domain' }))
    expect(
      await screen.findByText(
        'That domain is already connected to another site. Remove it there first.',
      ),
    ).toBeInTheDocument()
  })

  it('adds, edits, checks and removes watched products', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const site = makeSite({
      watches: [
        {
          id: 'watch-1',
          site_id: 'site-1',
          name: 'Holiday Bundle',
          url: 'https://example.com/bundle',
          price_cents: 3000,
          currency: 'USD',
          price_text: '$30.00',
          on_sale: false,
          source: 'json-ld',
          last_checked_at: '2026-12-15T09:00:00+00:00',
          last_error: null,
          created_at: '2026-12-15T08:00:00+00:00',
          updated_at: '2026-12-15T09:00:00+00:00',
        },
      ],
      watch_changes: [],
    })
    const { requests } = installApi({ initial: [site] })
    render(<WebsitesPage />)
    await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' })

    expect(screen.getByText('Sale watch')).toBeInTheDocument()
    expect(screen.getByText('Holiday Bundle')).toBeInTheDocument()
    expect(screen.getByText('$30.00')).toBeInTheDocument()
    expect(screen.getByText(/Checked/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Check now' }))
    expect(await screen.findByText('$24.00')).toBeInTheDocument()
    expect(screen.getByText('On sale')).toBeInTheDocument()
    expect(
      screen.getByText('Holiday Bundle is now on sale at $24.00 (was $30.00).'),
    ).toBeInTheDocument()
    expect(
      requests.some(
        (item) =>
          item.method === 'POST' && item.url === '/api/built-sites/site-1/watches/check',
      ),
    ).toBe(true)

    fireEvent.change(screen.getByLabelText('Product name'), {
      target: { value: 'Winter Mug' },
    })
    fireEvent.change(screen.getByLabelText('Product URL'), {
      target: { value: 'https://example.com/mug' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add watch' }))
    expect(await screen.findByText('Product added to sale watch.')).toBeInTheDocument()
    expect(screen.getByText('Winter Mug')).toBeInTheDocument()
    expect(
      requests.some(
        (item) =>
          item.method === 'POST' && item.url === '/api/built-sites/site-1/watches',
      ),
    ).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: 'Edit Holiday Bundle' }))
    fireEvent.change(screen.getByLabelText('Edit product name'), {
      target: { value: 'Holiday Coffee Bundle' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save watch' }))
    expect(await screen.findByText('Watched product updated.')).toBeInTheDocument()
    expect(screen.getByText('Holiday Coffee Bundle')).toBeInTheDocument()
    expect(
      requests.some(
        (item) =>
          item.method === 'PATCH' &&
          item.url === '/api/built-sites/site-1/watches/watch-1',
      ),
    ).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: 'Remove Holiday Coffee Bundle' }))
    expect(await screen.findByText('Watched product removed.')).toBeInTheDocument()
    expect(screen.queryByText('Holiday Coffee Bundle')).not.toBeInTheDocument()
    expect(
      requests.some(
        (item) =>
          item.method === 'DELETE' &&
          item.url === '/api/built-sites/site-1/watches/watch-1',
      ),
    ).toBe(true)
  })

  it('detects an app prompt, builds an app with an App badge and hides sale watch', async () => {
    const { requests } = installApi({ initial: [] })
    render(<WebsitesPage />)
    await screen.findByText(/No sites yet/i)

    fireEvent.change(screen.getByLabelText('Describe the website'), {
      target: { value: 'A quote calculator for a moving company with itemised pricing.' },
    })
    expect(screen.getByRole('button', { name: 'App' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByLabelText('Describe the app')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Quote calculator' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Build app' }))
    expect(
      await screen.findByRole('heading', { level: 2, name: 'Harbor Quote Calculator' }),
    ).toBeInTheDocument()
    const buildRequest = requests.find(
      (item) => item.method === 'POST' && item.url === '/api/built-sites',
    )
    expect(buildRequest?.body).toMatchObject({
      prompt: 'A quote calculator for a moving company with itemised pricing.',
      kind: 'app',
    })
    expect(reviewCaptureMock.mock.calls.at(-1)?.[1]).toMatchObject({ kind: 'app' })
    expect(screen.getByRole('button', { name: 'Check app' })).toBeInTheDocument()
    expect(screen.queryByText('Sale watch')).not.toBeInTheDocument()
    expect(screen.getAllByText('App').length).toBeGreaterThan(0)
    const card = screen.getByRole('article', { name: 'Harbor Quote Calculator' })
    expect(within(card).getByText('App')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Publish' }))
    expect(
      await screen.findByText('App published. The public link is ready to share.'),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Unpublish' }))
    expect(
      await screen.findByText('App unpublished. The public link no longer works.'),
    ).toBeInTheDocument()
  })

  it('opens a quote app draft with an App badge and builds it as an app', async () => {
    const draft = makeSite({
      id: 'app-draft-1',
      title: 'Willow & Stone Salon — app draft',
      prompt: 'Build a complete working web app for Willow & Stone Salon with a booking form.',
      html: '',
      status: 'failed',
      error: 'Draft from quote — open in Builder to finish.',
      draft: true,
      kind: 'app',
      source_quote_id: 'quote-app-1',
      provider: '',
      model: '',
    })
    const { requests } = installApi({ initial: [draft] })
    render(<WebsitesPage />)

    expect(
      await screen.findByRole('heading', { level: 2, name: draft.title }),
    ).toBeInTheDocument()
    expect(screen.getAllByText('App').length).toBeGreaterThan(0)
    expect(screen.getByText(/Nexus started this app draft from a quote request/)).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'Open quote' })[0]).toHaveAttribute(
      'href',
      '/business#quote-quote-app-1',
    )
    expect(screen.getByRole('button', { name: 'Build this app' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Build this app' }))
    await waitFor(() =>
      expect(
        requests.some((item) => item.method === 'POST' && item.url === '/api/built-sites'),
      ).toBe(true),
    )
    expect(
      requests.find((item) => item.method === 'POST' && item.url === '/api/built-sites')?.body,
    ).toMatchObject({ prompt: draft.prompt, kind: 'app', source_quote_id: 'quote-app-1' })
    expect(
      await screen.findByRole('heading', { level: 2, name: 'Harbor Quote Calculator' }),
    ).toBeInTheDocument()
  })

  it('shows a Researcher draft with lead and thread links and keeps them on build', async () => {
    const draft = makeSite({
      id: 'draft-1',
      title: 'Northwind Bakery — website draft',
      prompt: 'Build a site for Northwind Bakery from its public profile.',
      html: '',
      status: 'failed',
      error: 'Draft from Researcher — open in Builder to finish.',
      draft: true,
      source_lead_id: 'lead-1',
      source_thread_id: 'thread-1',
    })
    const { requests } = installApi({ initial: [draft] })
    render(<WebsitesPage />)

    expect((await screen.findAllByText('Draft from Researcher')).length).toBeGreaterThan(0)
    expect(screen.getAllByRole('link', { name: 'Open Researcher lead' })[0]).toHaveAttribute(
      'href',
      '/business#lead-lead-1',
    )
    expect(screen.getAllByRole('link', { name: 'Open email thread' })[0]).toHaveAttribute(
      'href',
      '/email?thread=thread-1',
    )

    // Switching the picker must not turn a Researcher site draft into an app.
    fireEvent.click(screen.getByRole('button', { name: 'App' }))
    fireEvent.click(screen.getByRole('button', { name: 'Build this site' }))
    await waitFor(() =>
      expect(
        requests.some(
          (item) => item.method === 'POST' && item.url === '/api/built-sites',
        ),
      ).toBe(true),
    )
    const buildRequest = requests.find(
      (item) => item.method === 'POST' && item.url === '/api/built-sites',
    )
    expect(buildRequest?.body).toMatchObject({
      kind: 'site',
      source_lead_id: 'lead-1',
      source_thread_id: 'thread-1',
    })
  })

  it('shows the legal launch checklist with pass/fail and fixes only safe gaps', async () => {
    const stamp = '2026-12-15T12:00:00+00:00'
    const checklist = {
      points: [
        {
          id: 1,
          title: 'Privacy policy',
          why: 'People must know what personal data the site collects.',
          must_contain: 'A Privacy page that explains what is collected and why.',
          severity: 'required' as const,
          passed: false,
          reason: 'No Privacy page or section was found.',
          auto_fixable: true,
        },
        {
          id: 14,
          title: 'No claims you cannot prove',
          why: 'Claims must be provable.',
          must_contain: 'No unproveable claims such as best in the world.',
          severity: 'required' as const,
          passed: false,
          reason: 'Unprovable claim found: “best in the world”.',
          auto_fixable: false,
        },
      ],
      total: 20,
      passed: false,
      launch_ready: false,
      required_failed: [1, 14],
      recommended_failed: [],
      required_total: 16,
      recommended_total: 4,
      auto_fixable_ids: [1],
      checked_at: stamp,
    }
    const site = makeSite({
      launch_ready: false,
      checklist,
      checklist_checked_at: stamp,
    })
    const { requests } = installApi({ initial: [site] })
    render(<WebsitesPage />)

    expect(
      await screen.findByRole('heading', { level: 2, name: 'Harbor Coffee' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { level: 3, name: '2 required gaps' }),
    ).toBeInTheDocument()
    expect(screen.getByText('No Privacy page or section was found.')).toBeInTheDocument()
    expect(
      screen.getByText('Unprovable claim found: “best in the world”.'),
    ).toBeInTheDocument()
    expect(screen.getByText('Needs your OK · What must be present')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Fix safe gaps' }))
    await waitFor(() =>
      expect(
        requests.some(
          (item) =>
            item.method === 'POST' && item.url === '/api/built-sites/site-1/checklist/fix',
        ),
      ).toBe(true),
    )
    expect(await screen.findByText(/Fixed 1 safe checklist gap\./)).toBeInTheDocument()
    expect(
      screen.getByText(/1 gap still need your OK\./),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', { level: 3, name: '1 required gap' }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Fix safe gaps' })).not.toBeInTheDocument()
  })
})
