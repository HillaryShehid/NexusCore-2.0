import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RouterProviderCatalog from '../components/RouterProviderCatalog'
import type {
  CatalogProviderState,
  RouterCatalogProvider,
  RouterProviderUsage,
} from '../lib/api'

type Seed = {
  id: string
  name: string
  tier: 'keyless' | 'free' | 'paid'
  tier_label: string
  keyless: boolean
  key_url: string | null
  good_for: string
  models: string[]
  free_note: string
  source: string
}

const SEEDS: Seed[] = [
  {
    id: 'pollinations',
    name: 'Pollinations',
    tier: 'keyless',
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'Instant free chat and image generation with no account.',
    models: ['openai'],
    free_note: 'Free, no key. One reply every 45 seconds per IP.',
    source: 'curated',
  },
  {
    id: 'aihorde',
    name: 'AI Horde',
    tier: 'keyless',
    tier_label: 'Keyless',
    keyless: true,
    key_url: null,
    good_for: 'Crowdsourced open models on a shared volunteer queue.',
    models: ['koboldcpp/Apertus-v1.5-8B', 'Qwen/Qwen3.8-Flash-Next'],
    free_note: 'Free, no key. Shared queue.',
    source: 'curated',
  },
  {
    id: 'groq',
    name: 'Groq',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://console.groq.com/keys',
    good_for: 'Very fast open models and Whisper speech-to-text.',
    models: ['llama-3.3-70b-versatile', 'llama-3.1-8b-instant'],
    free_note: 'Free plan with per-model daily token limits.',
    source: 'curated',
  },
  {
    id: 'gemini',
    name: 'Google Gemini',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://aistudio.google.com/apikey',
    good_for: 'Large-context chat, vision and video.',
    models: ['gemini-2.5-flash', 'gemini-2.5-pro'],
    free_note: 'Free tier through Google AI Studio.',
    source: 'curated',
  },
  {
    id: 'openrouter',
    name: 'OpenRouter',
    tier: 'free',
    tier_label: 'Free tier',
    keyless: false,
    key_url: 'https://openrouter.ai/keys',
    good_for: 'One key for many free community models.',
    models: ['qwen/qwen3-coder:free', 'meta-llama/llama-3.3-70b-instruct:free'],
    free_note: 'Free models with a shared daily request limit.',
    source: 'curated',
  },
  {
    id: 'openai',
    name: 'OpenAI',
    tier: 'paid',
    tier_label: 'Paid',
    keyless: false,
    key_url: 'https://platform.openai.com/api-keys',
    good_for: "OpenAI's GPT models through the official API.",
    models: ['gpt-5.4-mini', 'gpt-5.4'],
    free_note: 'Paid API usage; prepaid credits or billing required.',
    source: 'curated',
  },
]

type Fixture = {
  states: Record<
    string,
    {
      state: CatalogProviderState
      masked_key?: string | null
      last_error?: string | null
      healthState?: string
      healthLabel?: string
    }
  >
  usage: Record<string, RouterProviderUsage>
}

function usage(overrides: Partial<RouterProviderUsage> = {}): RouterProviderUsage {
  return {
    day: '2026-12-15',
    requests: 0,
    requests_last_minute: 0,
    tokens_in: 0,
    tokens_out: 0,
    tokens_total: 0,
    limits: {
      requests_per_minute: null,
      requests_per_day: null,
      tokens_per_day: null,
    },
    published: false,
    limit_lines: [],
    limit_percent: 0,
    near_limit: false,
    headline: 'No published limit',
    ...overrides,
  }
}

let fixture: Fixture

beforeEach(() => {
  fixture = {
    states: {
      pollinations: { state: 'connected' },
      aihorde: { state: 'not_connected' },
      groq: { state: 'not_connected' },
      gemini: { state: 'connected', masked_key: 'AIza…9x2a' },
      openrouter: { state: 'connected', masked_key: 'sk-or…1234' },
      openai: { state: 'error', masked_key: 'sk-o…4321', last_error: 'That key was rejected.' },
    },
    usage: {
      openrouter: usage({
        requests: 42,
        requests_last_minute: 2,
        tokens_in: 900,
        tokens_out: 300,
        tokens_total: 1200,
        limits: { requests_per_minute: 20, requests_per_day: 50, tokens_per_day: null },
        published: true,
        limit_lines: [
          { kind: 'requests_per_minute', label: 'Requests per minute', used: 2, limit: 20, percent: 10 },
          { kind: 'requests_per_day', label: 'Requests per day', used: 42, limit: 50, percent: 84 },
        ],
        limit_percent: 84,
        near_limit: false,
        headline: '42 / 50 today',
      }),
      groq: usage({
        requests: 5,
        tokens_in: 1000,
        tokens_out: 500,
        tokens_total: 1500,
      }),
    },
  }
})

function catalogPayload() {
  const providers: RouterCatalogProvider[] = SEEDS.map((seed) => {
    const state = fixture.states[seed.id] ?? { state: 'not_connected' as const }
    const connected = state.state === 'connected'
    return {
      ...seed,
      state: state.state,
      working: connected,
      masked_key: state.masked_key ?? null,
      connected_keys: connected && !seed.keyless ? 1 : 0,
      last_error: state.last_error ?? null,
      limits: (fixture.usage[seed.id] ?? usage()).limits,
      usage: fixture.usage[seed.id] ?? usage(),
      health: {
        state: state.healthState ?? (connected ? 'healthy' : 'not_connected'),
        label: state.healthLabel ?? (connected ? 'Healthy' : 'Not connected'),
        detail: connected ? 'Ready for requests.' : null,
        cooldown_remaining: 0,
        successes: connected ? 4 : 0,
        failures: 0,
        timeouts: 0,
        rate_limits: 0,
        consecutive_failures: 0,
        last_success_at: null,
        last_failure_at: null,
        last_timeout_at: null,
        last_rate_limit_at: null,
        last_error: null,
        last_latency_ms: 0,
      },
    }
  })
  const groupTitle = {
    keyless: 'Ready with one click (no key)',
    free: 'Free tier — add a key',
    paid: 'Paid — add a key',
  } as const
  return {
    groups: (['keyless', 'free', 'paid'] as const).map((tier) => ({
      id: tier,
      title: groupTitle[tier],
      providers: providers.filter((provider) => provider.tier === tier),
    })),
    providers,
    counts: {
      keyless: 2,
      free: 3,
      paid: 1,
      total: providers.length,
    },
    routing: {
      strategy: 'task',
      strategy_label: 'Task-aware',
      strategies: [
        { id: 'task', label: 'Task-aware', detail: 'Picks the best connected model for the task.' },
        { id: 'priority', label: 'Priority', detail: 'Uses the provider priority order first.' },
      ],
      tasks: [],
      provider_health: {},
    },
    usage_day: '2026-12-15',
    sync: {
      last_checked_at: null,
      source_commit: null,
      source_tag: null,
      source_release_name: null,
      source_repo: 'cheaper-inference/OmniRoute',
      source_repo_url: 'https://github.com/cheaper-inference/OmniRoute',
      pending: [],
      pending_count: 0,
      applyable_count: 0,
      applied: [],
      applied_count: 0,
      errors: [],
      files: [],
      docs: {},
    },
    notice: 'Provider metadata derived from OmniRoute under the MIT License.',
    rule: 'Only hosted providers with a key or no key are listed.',
    source: {
      repo: 'cheaper-inference/OmniRoute',
      repo_url: 'https://github.com/cheaper-inference/OmniRoute',
      license: 'MIT',
    },
    can_manage: true,
  }
}

function jsonResponse(body: unknown, status = 200) {
  return {
    ok: status < 400,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function installFetch() {
  const requests: { url: string; method: string; body?: unknown }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    requests.push({ url, method, body })

    if (url.endsWith('/api/router/catalog') && method === 'GET') {
      return jsonResponse(catalogPayload())
    }
    if (url.includes('/api/router/usage/') && url.endsWith('/reset') && method === 'POST') {
      const providerId = url.split('/').at(-2) as string
      const current = fixture.usage[providerId] ?? usage()
      const reset = usage({
        ...current,
        requests: 0,
        requests_last_minute: 0,
        tokens_in: 0,
        tokens_out: 0,
        tokens_total: 0,
        limit_percent: 0,
        near_limit: false,
        limit_lines: current.limit_lines.map((line) => ({ ...line, used: 0, percent: 0 })),
        headline: current.limits.requests_per_day
          ? `0 / ${current.limits.requests_per_day} today`
          : current.limits.tokens_per_day
            ? `0 / ${current.limits.tokens_per_day} tokens today`
            : current.limits.requests_per_minute
              ? `0 / ${current.limits.requests_per_minute} requests per minute`
              : 'No published limit',
      })
      fixture.usage[providerId] = reset
      return jsonResponse(reset)
    }
    if (url.includes('/api/router/catalog/providers/') && url.endsWith('/test') && method === 'POST') {
      const providerId = url.split('/').at(-2) as string
      const seed = SEEDS.find((item) => item.id === providerId)
      fixture.states[providerId] = {
        ...fixture.states[providerId],
        state: 'connected',
      }
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload().providers.find((item) => item.id === providerId),
        worked: true,
        error: null,
        reply: 'OK',
        model: seed?.models[0] ?? null,
        latency_ms: 110,
        tokens: 2,
        message: `${seed?.name} works. The key is in your pool.`,
      })
    }
    if (url.includes('/api/router/catalog/providers/') && url.endsWith('/connect')) {
      const providerId = url.split('/').at(-2) as string
      const seed = SEEDS.find((item) => item.id === providerId)
      const key = String(body.api_key ?? '')
      if (key.includes('bad')) {
        fixture.states[providerId] = {
          state: 'error',
          masked_key: 'sk-b…9999',
          last_error: 'That key was rejected.',
        }
        return jsonResponse({
          provider_id: providerId,
          provider: catalogPayload().providers.find((item) => item.id === providerId),
          worked: false,
          error: 'That key was rejected.',
          reply: null,
          model: seed?.models[0] ?? null,
          latency_ms: 25,
          tokens: 0,
          message: `${seed?.name} failed the test: That key was rejected.`,
        })
      }
      fixture.states[providerId] = { state: 'connected', masked_key: 'gsk_…9999' }
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload().providers.find((item) => item.id === providerId),
        worked: true,
        error: null,
        reply: 'OK',
        model: seed?.models[0] ?? null,
        latency_ms: 120,
        tokens: 2,
        message: `Connected ${seed?.name}. Test worked.`,
      })
    }
    if (url.includes('/api/router/catalog/providers/') && url.endsWith('/enable')) {
      const providerId = url.split('/').at(-2) as string
      const seed = SEEDS.find((item) => item.id === providerId)
      fixture.states[providerId] = { state: 'connected' }
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload().providers.find((item) => item.id === providerId),
        worked: true,
        error: null,
        reply: null,
        model: null,
        latency_ms: 0,
        tokens: 0,
        message: `${seed?.name} is enabled. It needs no key and is ready for auto-routing.`,
      })
    }
    if (url.includes('/api/router/catalog/providers/') && method === 'DELETE') {
      const providerId = url.split('/').at(-1) as string
      const seed = SEEDS.find((item) => item.id === providerId)
      fixture.states[providerId] = { state: 'not_connected' }
      return jsonResponse({
        provider_id: providerId,
        provider: catalogPayload().providers.find((item) => item.id === providerId),
        removed_keys: seed?.keyless ? 0 : 1,
        disabled_keyless: Boolean(seed?.keyless),
        message: `Removed ${seed?.name} from this account.`,
      })
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return requests
}

function catalogPanel(): HTMLElement {
  const heading = screen.getByRole('heading', { name: 'Pick a provider' })
  const panel = heading.closest('section')
  if (!panel) throw new Error('Provider catalog panel not found')
  return panel
}

function providerButton(name: string): HTMLElement {
  const buttons = within(catalogPanel()).getAllByRole('button', {
    name: new RegExp(name, 'i'),
  })
  const header = buttons.find((button) => button.hasAttribute('aria-pressed'))
  if (!header) throw new Error(`Provider button for ${name} not found`)
  return header
}

function providerRow(name: string): HTMLElement {
  const row = providerButton(name).closest('li')
  if (!row) throw new Error(`Provider row for ${name} not found`)
  return row
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Router provider catalog', () => {
  it('shows the three groups with connection states and test buttons', async () => {
    installFetch()
    render(<RouterProviderCatalog />)

    await screen.findByRole('heading', { name: 'Keyless (no key)' })
    expect(screen.getByRole('heading', { name: 'Free tier (add a key)' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Paid (add a key)' })).toBeInTheDocument()

    const groq = providerRow('Groq')
    expect(within(groq).getByText('Free tier')).toBeInTheDocument()
    expect(within(groq).getByText('Not connected')).toBeInTheDocument()
    expect(within(groq).getByRole('button', { name: 'Test' })).toBeInTheDocument()

    const gemini = providerRow('Google Gemini')
    expect(within(gemini).getByText('Connected')).toBeInTheDocument()
    const openai = providerRow('OpenAI')
    expect(within(openai).getByText('Paid')).toBeInTheDocument()
    expect(within(openai).getByText('Error')).toBeInTheDocument()
  })

  it('shows cooldown state from provider health', async () => {
    fixture.states.gemini = {
      state: 'connected',
      masked_key: 'AIza…9x2a',
      healthState: 'cooling_down',
      healthLabel: 'Cooling down',
    }
    installFetch()
    render(<RouterProviderCatalog />)

    await screen.findByRole('heading', { name: 'Keyless (no key)' })
    expect(within(providerRow('Google Gemini')).getByText('Cooldown')).toBeInTheDocument()
  })

  it('opens the provider panel, links the real key page and adds a key to the pool', async () => {
    const requests = installFetch()
    render(<RouterProviderCatalog />)

    await waitFor(() => expect(providerButton('Groq')).toBeInTheDocument())
    fireEvent.click(providerButton('Groq'))

    const panel = within(catalogPanel()).getByRole('complementary', {
      name: /Groq provider panel/i,
    })
    expect(
      within(panel).getByText('Very fast open models and Whisper speech-to-text.'),
    ).toBeInTheDocument()
    expect(within(panel).getByText('llama-3.3-70b-versatile')).toBeInTheDocument()
    expect(within(panel).getByText('No published limit.')).toBeInTheDocument()
    const link = within(panel).getByRole('link', { name: 'Get a key' })
    expect(link).toHaveAttribute('href', 'https://console.groq.com/keys')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')

    fireEvent.change(within(panel).getByLabelText(/owner \/ label/i), {
      target: { value: 'My Groq key' },
    })
    const field = within(panel).getByLabelText(/api key/i)
    fireEvent.change(field, { target: { value: 'gsk_new_secret_key_999999' } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Add to pool' }))

    await waitFor(() => expect(within(panel).getByText(/Worked\./)).toBeInTheDocument())
    expect(within(panel).getByText(/Reply “OK”/)).toBeInTheDocument()
    expect(within(panel).getByText('gsk_…9999')).toBeInTheDocument()
    expect(within(panel).getByText('Connected')).toBeInTheDocument()
    expect(within(panel).getByLabelText(/api key/i)).toHaveValue('')
    const post = requests.find((item) => item.url.endsWith('/providers/groq/connect'))
    expect(post?.method).toBe('POST')
    expect(post?.body).toEqual({
      api_key: 'gsk_new_secret_key_999999',
      label: 'My Groq key',
      model: null,
      base_url: null,
    })
  })

  it('shows test feedback on the card after Test', async () => {
    const requests = installFetch()
    render(<RouterProviderCatalog />)

    await screen.findByRole('heading', { name: 'Keyless (no key)' })
    fireEvent.click(within(providerRow('Pollinations')).getByRole('button', { name: 'Test' }))

    await waitFor(() =>
      expect(
        within(providerRow('Pollinations')).getByText(/works\. The key is in your pool\./),
      ).toBeInTheDocument(),
    )
    const post = requests.find(
      (item) => item.method === 'POST' && item.url.endsWith('/providers/pollinations/test'),
    )
    expect(post).toBeDefined()
  })

  it('closes the provider panel with Escape', async () => {
    installFetch()
    render(<RouterProviderCatalog />)

    await waitFor(() => expect(providerButton('Groq')).toBeInTheDocument())
    fireEvent.click(providerButton('Groq'))
    expect(
      within(catalogPanel()).getByRole('complementary', { name: /Groq provider panel/i }),
    ).toBeInTheDocument()

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(
      within(catalogPanel()).queryByRole('complementary', { name: /Groq provider panel/i }),
    ).not.toBeInTheDocument()
  })

  it('shows a failed test with its reason and marks the provider row as error', async () => {
    installFetch()
    render(<RouterProviderCatalog />)

    await waitFor(() => expect(providerButton('Groq')).toBeInTheDocument())
    fireEvent.click(providerButton('Groq'))
    const panel = within(catalogPanel()).getByRole('complementary', {
      name: /Groq provider panel/i,
    })
    fireEvent.change(within(panel).getByLabelText(/api key/i), {
      target: { value: 'gsk_bad_secret_key_999999' },
    })
    fireEvent.click(within(panel).getByRole('button', { name: 'Add to pool' }))

    await waitFor(() => expect(within(panel).getByText(/Failed\./)).toBeInTheDocument())
    expect(within(panel).getByText(/That key was rejected\./)).toBeInTheDocument()
    expect(within(panel).getByText('Error')).toBeInTheDocument()
    expect(providerRow('Groq')).toHaveTextContent('Error')
  })

  it('connects a keyless provider with one button and no key field', async () => {
    const requests = installFetch()
    render(<RouterProviderCatalog />)

    fireEvent.click(await screen.findByRole('button', { name: /AI Horde/ }))
    const panel = within(catalogPanel()).getByRole('complementary', {
      name: /AI Horde provider panel/i,
    })
    expect(within(panel).queryByLabelText(/api key/i)).not.toBeInTheDocument()
    expect(within(panel).queryByRole('link', { name: /get a key/i })).not.toBeInTheDocument()
    expect(within(panel).getByText('koboldcpp/Apertus-v1.5-8B')).toBeInTheDocument()

    fireEvent.click(within(panel).getByRole('button', { name: 'Connect' }))

    await waitFor(() => expect(within(panel).getByText(/Worked\./)).toBeInTheDocument())
    expect(within(panel).getByText('Connected')).toBeInTheDocument()
    const post = requests.find((item) => item.url.endsWith('/providers/aihorde/enable'))
    expect(post?.method).toBe('POST')
    expect(post?.body).toBeUndefined()
  })

  it('removes a connected provider in one click', async () => {
    const requests = installFetch()
    render(<RouterProviderCatalog />)

    await waitFor(() => expect(providerButton('Google Gemini')).toBeInTheDocument())
    fireEvent.click(providerButton('Google Gemini'))
    const panel = within(catalogPanel()).getByRole('complementary', {
      name: /Google Gemini provider panel/i,
    })
    expect(within(panel).getByText('AIza…9x2a')).toBeInTheDocument()
    fireEvent.click(within(panel).getByRole('button', { name: /remove provider/i }))

    await waitFor(() =>
      expect(within(panel).getByText(/Removed Google Gemini from this account\./)).toBeInTheDocument(),
    )
    expect(within(panel).getByText('Not connected')).toBeInTheDocument()
    const removed = requests.find(
      (item) => item.method === 'DELETE' && item.url.endsWith('/providers/gemini'),
    )
    expect(removed).toBeDefined()
  })

  it('shows used today and limits in the provider panel', async () => {
    installFetch()
    render(<RouterProviderCatalog />)

    await screen.findByRole('heading', { name: 'Keyless (no key)' })
    fireEvent.click(providerButton('OpenRouter'))
    let panel = within(catalogPanel()).getByRole('complementary', {
      name: /OpenRouter provider panel/i,
    })
    expect(within(panel).getByText('42 / 50 today')).toBeInTheDocument()
    expect(within(panel).getByText(/Requests per day: 42 \/ 50 \(84%\)/)).toBeInTheDocument()
    expect(within(panel).getByText(/Requests per minute: 2 \/ 20 \(10%\)/)).toBeInTheDocument()
    expect(within(panel).getByText(/42 requests today · 1,200 tokens/)).toBeInTheDocument()

    fireEvent.click(within(panel).getByRole('button', { name: /close provider panel/i }))
    fireEvent.click(providerButton('Groq'))
    panel = within(catalogPanel()).getByRole('complementary', {
      name: /Groq provider panel/i,
    })
    expect(within(panel).getAllByText('No published limit.').length).toBeGreaterThan(0)
    expect(within(panel).getByText(/5 requests today · 1,500 tokens/)).toBeInTheDocument()
    expect(within(panel).queryByText(/Requests per day:/)).not.toBeInTheDocument()
    expect(within(panel).queryByText(/Tokens per day:/)).not.toBeInTheDocument()
  })

  it('resets today\'s counter from the provider panel and updates the display', async () => {
    const requests = installFetch()
    render(<RouterProviderCatalog />)

    await screen.findByRole('heading', { name: 'Keyless (no key)' })
    fireEvent.click(providerButton('OpenRouter'))
    const panel = within(catalogPanel()).getByRole('complementary', {
      name: /OpenRouter provider panel/i,
    })
    fireEvent.click(
      within(panel).getByRole('button', { name: "Reset today's usage for OpenRouter" }),
    )

    expect(await within(panel).findByText('0 / 50 today')).toBeInTheDocument()
    expect(within(panel).getByText(/Requests per day: 0 \/ 50 \(0%\)/)).toBeInTheDocument()
    expect(within(panel).getByText(/0 requests today · 0 tokens/)).toBeInTheDocument()
    const reset = requests.find(
      (item) => item.method === 'POST' && item.url.endsWith('/usage/openrouter/reset'),
    )
    expect(reset).toBeDefined()

    fireEvent.click(within(panel).getByRole('button', { name: /close provider panel/i }))
    fireEvent.click(providerButton('AI Horde'))
    const hordePanel = within(catalogPanel()).getByRole('complementary', {
      name: /AI Horde provider panel/i,
    })
    expect(
      within(hordePanel).queryByRole('button', { name: /Reset today's usage/ }),
    ).not.toBeInTheDocument()
  })
})
