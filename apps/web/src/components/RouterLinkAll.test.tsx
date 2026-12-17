import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RouterLinkAll from './RouterLinkAll'
import type { LinkAllStatus, LinkAllStep } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function step(overrides: Partial<LinkAllStep> & Pick<LinkAllStep, 'id' | 'name'>): LinkAllStep {
  return {
    method: 'key_page',
    status: 'needs_key',
    key_url: 'https://example.test/keys',
    description: 'Open the provider page, create a key, then paste it here.',
    message: 'Open the provider page, create a key, then paste it here.',
    masked_key: null,
    connected_keys: 0,
    last_error: null,
    ...overrides,
  }
}

function makeStatus(overrides: Partial<Record<string, Partial<LinkAllStep>>> = {}): LinkAllStatus {
  const steps: LinkAllStep[] = [
    step({
      id: 'openrouter',
      name: 'OpenRouter',
      method: 'oauth',
      key_url: 'https://openrouter.ai/keys',
      description: 'Sign in with OpenRouter consent. Nexus creates a free API key and tests it.',
      message: 'Sign in with OpenRouter consent. Nexus creates a free API key and tests it.',
      ...overrides.openrouter,
    }),
    step({
      id: 'gemini',
      name: 'Google Gemini',
      key_url: 'https://aistudio.google.com/apikey',
      ...overrides.gemini,
    }),
    step({
      id: 'groq',
      name: 'Groq',
      key_url: 'https://console.groq.com/keys',
      ...overrides.groq,
    }),
  ]
  const counts = { linked: 0, needs_key: 0, skipped: 0, error: 0 }
  for (const item of steps) counts[item.status] += 1
  return {
    steps,
    counts,
    total: steps.length,
    oauth: {
      openrouter: {
        ready: true,
        callback_path: '/api/router/link-all/oauth/openrouter/callback',
        callback_url: 'https://nexus-backend.example/api/router/link-all/oauth/openrouter/callback',
        note: 'OpenRouter OAuth PKCE needs no client id or secret.',
      },
    },
  }
}

let status: LinkAllStatus
let requests: { url: string; method: string; body?: unknown }[]

function installFetch() {
  requests = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })

    if (url.endsWith('/api/router/link-all') && method === 'GET') {
      return jsonResponse(status)
    }
    if (url.endsWith('/api/router/link-all/gemini/key') && method === 'POST') {
      status = makeStatus({
        gemini: {
          status: 'linked',
          masked_key: 'AIza…7890',
          connected_keys: 1,
          message: 'Linked and tested.',
        },
      })
      return jsonResponse({
        action: {
          provider_id: 'gemini',
          provider: {},
          worked: true,
          error: null,
          reply: 'ok',
          model: 'gemini-2.5-flash',
          model_count: 1,
          live_model_count: 1,
          latency_ms: 12,
          tokens: 4,
          message: 'Connected Google Gemini. Test worked.',
        },
        link_all: status,
      })
    }
    if (url.endsWith('/api/router/link-all/groq/skip') && method === 'POST') {
      status = makeStatus({
        groq: { status: 'skipped', message: 'Skipped. You can retry this step any time.' },
      })
      return jsonResponse(status)
    }
    if (url.endsWith('/api/router/link-all/groq/retry') && method === 'POST') {
      status = makeStatus({
        groq: { status: 'linked', masked_key: 'gsk_…3456', connected_keys: 1 },
      })
      return jsonResponse(status)
    }
    if (url.endsWith('/api/router/link-all/oauth/openrouter/complete') && method === 'POST') {
      status = makeStatus({
        openrouter: {
          status: 'linked',
          masked_key: 'sk-or-…1234',
          connected_keys: 1,
          message: 'Linked and tested.',
        },
      })
      return jsonResponse(status)
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

beforeEach(() => {
  status = makeStatus()
  window.history.replaceState({}, '', '/router')
})

afterEach(() => {
  vi.unstubAllGlobals()
  window.sessionStorage.clear()
  window.history.replaceState({}, '', '/')
})

describe('Router Link all', () => {
  it('shows one Link all button and opens the provider walk with progress', async () => {
    installFetch()
    render(<RouterLinkAll />)

    const button = await screen.findByRole('button', { name: 'Link all' })
    expect(button).toHaveAttribute('aria-expanded', 'false')
    expect(await screen.findByText('0 of 3 linked')).toBeInTheDocument()

    fireEvent.click(button)

    expect(await screen.findByRole('heading', { name: 'OpenRouter' })).toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: 'Link all progress' })).toHaveAttribute(
      'aria-valuenow',
      '0',
    )
    expect(screen.getByRole('button', { name: /Connect with OpenRouter/i })).toBeInTheDocument()
    const steps = screen.getByRole('list', { name: 'Link all providers' })
    expect(within(steps).getByRole('button', { name: /Google Gemini/i })).toBeInTheDocument()
    expect(within(steps).getByRole('button', { name: /Groq/i })).toBeInTheDocument()
    expect(within(steps).getAllByText('Needs key')).toHaveLength(3)
  })

  it('opens the key page, saves a pasted key, tests it and updates progress', async () => {
    installFetch()
    const onPoolChanged = vi.fn()
    render(<RouterLinkAll onPoolChanged={onPoolChanged} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Link all' }))

    const steps = await screen.findByRole('list', { name: 'Link all providers' })
    fireEvent.click(within(steps).getByRole('button', { name: /Google Gemini/i }))

    const link = screen.getByRole('link', { name: /Open Google Gemini key page/i })
    expect(link).toHaveAttribute('href', 'https://aistudio.google.com/apikey')
    expect(link).toHaveAttribute('target', '_blank')

    fireEvent.change(screen.getByLabelText('Paste the Google Gemini key'), {
      target: { value: 'AIza-test-key-1234567890' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save and test' }))

    expect(
      await screen.findByText('Google Gemini linked. The key test worked.'),
    ).toBeInTheDocument()
    const saved = requests.find((item) => item.url.endsWith('/api/router/link-all/gemini/key'))
    expect(saved?.method).toBe('POST')
    expect(saved?.body).toEqual({ api_key: 'AIza-test-key-1234567890', label: null })
    expect(screen.getByText('1 of 3 linked')).toBeInTheDocument()
    expect(onPoolChanged).toHaveBeenCalled()

    const list = screen.getByRole('list', { name: 'Link all providers' })
    fireEvent.click(within(list).getByRole('button', { name: /Google Gemini/i }))
    expect(screen.getByText('AIza…7890')).toBeInTheDocument()
    expect(screen.queryByLabelText('Paste the Google Gemini key')).not.toBeInTheDocument()
    expect(within(list).getByText('Linked')).toBeInTheDocument()
  })

  it('skips a provider and retries it later', async () => {
    installFetch()
    render(<RouterLinkAll />)
    fireEvent.click(await screen.findByRole('button', { name: 'Link all' }))

    const steps = await screen.findByRole('list', { name: 'Link all providers' })
    fireEvent.click(within(steps).getByRole('button', { name: /Groq/i }))
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }))

    expect(
      await screen.findByText('Groq skipped. You can retry it any time.'),
    ).toBeInTheDocument()
    expect(screen.getByText('0 of 3 linked · 2 need a key · 1 skipped')).toBeInTheDocument()

    fireEvent.click(within(steps).getByRole('button', { name: /Groq/i }))
    expect(screen.getByRole('button', { name: 'Retry step' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry step' }))
    expect(await screen.findByText('Groq linked. The key test worked.')).toBeInTheDocument()
    expect(screen.getByText('1 of 3 linked · 2 need a key')).toBeInTheDocument()
    expect(requests.some((item) => item.url.endsWith('/api/router/link-all/groq/skip'))).toBe(true)
    expect(requests.some((item) => item.url.endsWith('/api/router/link-all/groq/retry'))).toBe(true)
  })

  it('lets a failed step retry a saved key', async () => {
    status = makeStatus({
      groq: {
        status: 'error',
        masked_key: 'gsk_…3456',
        connected_keys: 1,
        message: 'The key failed the test.',
        last_error: 'The key failed the test.',
      },
    })
    installFetch()
    render(<RouterLinkAll />)
    fireEvent.click(await screen.findByRole('button', { name: 'Link all' }))

    const steps = await screen.findByRole('list', { name: 'Link all providers' })
    fireEvent.click(within(steps).getByRole('button', { name: /Groq/i }))
    expect(screen.getByText('The key failed the test.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Retry saved key' }))

    expect(await screen.findByText('Groq linked. The key test worked.')).toBeInTheDocument()
    expect(screen.getByText('gsk_…3456')).toBeInTheDocument()
    expect(screen.getByText('1 of 3 linked · 2 need a key')).toBeInTheDocument()
  })

  it('opens from an OAuth callback and shows the returned error with a retry', async () => {
    status = makeStatus({
      openrouter: {
        status: 'error',
        message: 'OpenRouter consent was cancelled.',
        last_error: 'OpenRouter consent was cancelled.',
      },
    })
    installFetch()
    window.history.replaceState(
      {},
      '',
      '/router?link_all=openrouter&link_status=error&link_error=OpenRouter+consent+was+cancelled.',
    )
    render(<RouterLinkAll />)

    expect(
      await screen.findByText('OpenRouter consent was cancelled.'),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'OpenRouter' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retry OAuth consent' })).toBeInTheDocument()
    expect(window.location.search).toBe('')
  })

  it('finishes an OAuth return in the app and checks the stored state', async () => {
    installFetch()
    const onPoolChanged = vi.fn()
    window.sessionStorage.setItem(
      'nexus_link_all_oauth',
      JSON.stringify({ provider: 'openrouter', state: 'state-123' }),
    )
    window.history.replaceState(
      {},
      '',
      '/router?link_all=openrouter&oauth_state=state-123&oauth_code=code-456',
    )
    render(<RouterLinkAll onPoolChanged={onPoolChanged} />)

    expect(await screen.findByText('That provider is linked and tested.')).toBeInTheDocument()
    const complete = requests.find((item) =>
      item.url.endsWith('/api/router/link-all/oauth/openrouter/complete'),
    )
    expect(complete?.method).toBe('POST')
    expect(complete?.body).toEqual({ state: 'state-123', code: 'code-456' })
    expect(window.location.search).toBe('')
    expect(window.sessionStorage.getItem('nexus_link_all_oauth')).toBeNull()
    await waitFor(() => expect(onPoolChanged).toHaveBeenCalled())
  })

  it('rejects an OAuth return that does not match this browser session', async () => {
    installFetch()
    window.history.replaceState(
      {},
      '',
      '/router?link_all=openrouter&oauth_state=other&oauth_code=code-456',
    )
    render(<RouterLinkAll />)

    expect(
      await screen.findByText(/OAuth sign-in expired or is not valid/i),
    ).toBeInTheDocument()
    expect(
      requests.some((item) => item.url.endsWith('/api/router/link-all/oauth/openrouter/complete')),
    ).toBe(false)
  })
})
