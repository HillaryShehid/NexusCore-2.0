import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ClientAddonsPage from './ClientAddonsPage'
import type { ClientAddonsOverview, VoiceReceptionistOverview } from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    statusText: '',
    json: async () => body,
  } as unknown as Response
}

function emptyOverview(): ClientAddonsOverview {
  return {
    provider: {
      connected: false,
      provider: 'none',
      message: 'SMS is not connected yet. New texts stay queued.',
      missing: ['TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'TWILIO_FROM_NUMBER'],
    },
    clients: [],
    bookings: [],
    missed_calls: [],
    review_requests: [],
    social_posts: [],
  }
}

function emptyVoice(): VoiceReceptionistOverview {
  return {
    telephony: {
      connected: false,
      provider: '',
      label: 'Not connected yet',
      message:
        'Voice calls are not connected yet. Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER and NEXUS_PUBLIC_BACKEND_URL on the server to connect Twilio Voice.',
      required_env: [
        'TWILIO_ACCOUNT_SID',
        'TWILIO_AUTH_TOKEN',
        'TWILIO_FROM_NUMBER',
        'NEXUS_PUBLIC_BACKEND_URL',
      ],
      missing: [
        'TWILIO_ACCOUNT_SID',
        'TWILIO_AUTH_TOKEN',
        'TWILIO_FROM_NUMBER',
        'NEXUS_PUBLIC_BACKEND_URL',
      ],
      alternate: {
        provider: 'telnyx',
        required_env: [
          'TELNYX_API_KEY',
          'TELNYX_CONNECTION_ID',
          'TELNYX_FROM_NUMBER',
          'NEXUS_PUBLIC_BACKEND_URL',
        ],
      },
    },
    voice: {
      provider: 'edge',
      label: 'edge-tts (free)',
      available: false,
      env: [],
      message: 'The free edge-tts voice is the default, but the edge-tts package is not installed on this server yet.',
      fallback: "The phone provider's built-in voice speaks replies on a call.",
    },
    public_backend_url: '',
    settings: [],
    calls: [],
  }
}

function installFetch(initial: ClientAddonsOverview, initialVoice = emptyVoice()) {
  const state = {
    overview: JSON.parse(JSON.stringify(initial)) as ClientAddonsOverview,
    voice: JSON.parse(JSON.stringify(initialVoice)) as VoiceReceptionistOverview,
  }
  const requests: { url: string; method: string; body?: Record<string, unknown> }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : undefined
    requests.push({ url, method, body })

    if (url === '/api/client-addons/overview' && method === 'GET') {
      return jsonResponse(JSON.parse(JSON.stringify(state.overview)))
    }
    if (url === '/api/client-addons/voice' && method === 'GET') {
      return jsonResponse(JSON.parse(JSON.stringify(state.voice)))
    }
    if (url.startsWith('/api/client-addons/voice/clients/') && method === 'PUT') {
      const id = url.split('/')[5]
      const client = state.overview.clients.find((item) => item.id === id)
      let setting = state.voice.settings.find((item) => item.client_id === id)
      if (!setting) {
        setting = {
          client_id: id,
          client_name: client?.name ?? '',
          enabled: false,
          greeting: '',
          booking_rules: '',
          voice_provider: '',
          updated_at: null,
        }
        state.voice.settings.push(setting)
      }
      setting.enabled = Boolean(body?.enabled)
      if (Object.prototype.hasOwnProperty.call(body ?? {}, 'greeting')) {
        setting.greeting = String(body?.greeting ?? '')
      }
      if (Object.prototype.hasOwnProperty.call(body ?? {}, 'booking_rules')) {
        setting.booking_rules = String(body?.booking_rules ?? '')
      }
      setting.updated_at = '2026-12-26T10:05:00+00:00'
      return jsonResponse(setting)
    }
    if (url === '/api/client-addons/clients' && method === 'POST') {
      const created = {
        id: `client-${state.overview.clients.length + 1}`,
        user_id: 'local-owner',
        name: String(body?.name),
        site_id: null,
        phone: String(body?.phone ?? ''),
        google_review_url: String(body?.google_review_url ?? ''),
        missed_call_template: 'Hi, this is {business}. Sorry we missed your call.',
        booking_slots: ['Mon 10:00'],
        site_info: String(body?.site_info ?? ''),
        widget_key: 'cx_test_key',
        created_at: '2026-12-26T10:00:00+00:00',
        updated_at: '2026-12-26T10:00:00+00:00',
      }
      state.overview.clients = [created, ...state.overview.clients]
      state.voice.settings.push({
        client_id: created.id,
        client_name: created.name,
        enabled: false,
        greeting: `Thank you for calling ${created.name}. How can I help you today?`,
        booking_rules: 'Hand off urgent calls to a person.',
        voice_provider: '',
        updated_at: null,
      })
      return jsonResponse(created, 201)
    }
    if (url.startsWith('/api/client-addons/clients/') && url.endsWith('/jobs-done')) {
      const row = {
        id: 'review-1',
        client_id: 'client-1',
        user_id: 'local-owner',
        customer_name: String(body?.customer_name ?? ''),
        customer_phone: String(body?.customer_phone ?? ''),
        job_note: String(body?.job_note ?? ''),
        message: 'Hi Sam, thanks for choosing Willow Cafe! Would you leave us a quick Google review? https://g.page/r/x/review',
        google_review_url: 'https://g.page/r/x/review',
        status: 'queued' as const,
        error: 'SMS is not connected yet.',
        provider_message_id: '',
        created_at: '2026-12-26T10:00:00+00:00',
        updated_at: '2026-12-26T10:00:00+00:00',
        sent_at: null,
      }
      state.overview.review_requests = [row, ...state.overview.review_requests]
      return jsonResponse(row, 201)
    }
    if (url.includes('/social-posts/generate') && method === 'POST') {
      const post = {
        id: 'post-1',
        client_id: 'client-1',
        user_id: 'local-owner',
        batch_id: 'batch-1',
        post_date: '2026-12-28',
        platform: 'Instagram',
        caption: 'Fresh roast is ready.',
        image_prompt: 'Warm photo of coffee beans',
        image_asset_id: '',
        image_url: '',
        image_error: '',
        status: 'draft' as const,
        created_at: '2026-12-26T10:00:00+00:00',
        updated_at: '2026-12-26T10:00:00+00:00',
      }
      state.overview.social_posts = [post, ...state.overview.social_posts]
      return jsonResponse({ batch_id: 'batch-1', posts: [post] }, 201)
    }
    if (url.startsWith('/api/client-addons/social-posts/') && url.endsWith('/approve')) {
      const id = url.split('/')[4]
      state.overview.social_posts = state.overview.social_posts.map((post) =>
        post.id === id ? { ...post, status: 'scheduled' } : post,
      )
      return jsonResponse(state.overview.social_posts.find((post) => post.id === id))
    }
    if (url.startsWith('/api/client-addons/clients/') && method === 'PATCH') {
      const id = url.split('/')[4]
      state.overview.clients = state.overview.clients.map((client) =>
        client.id === id ? { ...client, ...(body as object) } : client,
      )
      return jsonResponse(state.overview.clients.find((client) => client.id === id))
    }
    return jsonResponse({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { state, requests }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Client add-ons page', () => {
  it('shows the plain provider state and honest empty states', async () => {
    installFetch(emptyOverview())
    render(<ClientAddonsPage />)

    expect(await screen.findByText(/New texts stay queued/)).toBeInTheDocument()
    expect(screen.getAllByText('SMS not connected yet').length).toBeGreaterThan(0)
    expect(screen.getByText(/No clients yet/i)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Client add-ons' })).toBeInTheDocument()
  })

  it('adds a client, shows widget embed and queues a review text honestly', async () => {
    installFetch(emptyOverview())
    render(<ClientAddonsPage />)
    await screen.findByText(/No clients yet/i)

    fireEvent.change(screen.getByLabelText('Business name'), {
      target: { value: 'Willow Cafe' },
    })
    fireEvent.change(screen.getByLabelText('Business phone'), {
      target: { value: '902-555-0100' },
    })
    fireEvent.change(screen.getByLabelText('Google review link'), {
      target: { value: 'https://g.page/r/x/review' },
    })
    fireEvent.change(screen.getByLabelText('Booking slots (one per line)'), {
      target: { value: 'Mon 10:00' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Add client' }))

    expect(await screen.findByText('Added Willow Cafe.')).toBeInTheDocument()
    expect(await screen.findByText(/addons\/widget\.js\?key=cx_test_key/)).toBeInTheDocument()
    expect(screen.getByText(/addons\/webhooks\/missed-call\/cx_test_key/)).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Customer name'), {
      target: { value: 'Sam Rivera' },
    })
    fireEvent.change(screen.getByLabelText('Customer phone'), {
      target: { value: '+1 902 555 0111' },
    })
    fireEvent.click(
      screen.getByRole('button', { name: 'Mark job done and send review text' }),
    )
    expect(
      await screen.findByText(/Review request queued\. SMS is not connected yet\./),
    ).toBeInTheDocument()
    const table = screen.getByRole('table', { name: 'Review request texts' })
    expect(within(table).getByText('Queued')).toBeInTheDocument()
    expect(within(table).getByText(/google review/i)).toBeInTheDocument()
  })

  it('generates drafts and moves an approved post into the scheduled list', async () => {
    const overview = emptyOverview()
    overview.clients = [
      {
        id: 'client-1',
        user_id: 'local-owner',
        name: 'Willow Cafe',
        site_id: null,
        phone: '',
        google_review_url: '',
        missed_call_template: 'Hi, this is {business}.',
        booking_slots: [],
        site_info: '',
        widget_key: 'cx_test_key',
        created_at: '2026-12-26T10:00:00+00:00',
        updated_at: '2026-12-26T10:00:00+00:00',
      },
    ]
    installFetch(overview)
    render(<ClientAddonsPage />)
    expect(await screen.findByRole('heading', { name: 'Willow Cafe settings' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Generate month plan' }))
    expect(
      await screen.findByText('Nexus wrote 1 draft post. Review each one below.'),
    ).toBeInTheDocument()
    expect(screen.getByText('No approved posts yet. Approve a draft to add it to the scheduled list.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Approve and schedule' }))
    expect(await screen.findByText('Post added to the scheduled list.')).toBeInTheDocument()
    expect(screen.getByText('Fresh roast is ready.')).toBeInTheDocument()
    expect(
      screen.getByText(/No calls yet\. Calls appear here only after the phone provider/),
    ).toBeInTheDocument()
  })

  it('shows the fifth card with not-connected voice state, saves the receptionist and shows the call log', async () => {
    const overview = emptyOverview()
    overview.clients = [
      {
        id: 'client-1',
        user_id: 'local-owner',
        name: 'Willow Cafe',
        site_id: null,
        phone: '+1 902 555 0100',
        google_review_url: '',
        missed_call_template: 'Hi, this is {business}.',
        booking_slots: ['Mon 10:00'],
        site_info: 'Willow Cafe serves coffee.',
        widget_key: 'cx_test_key',
        created_at: '2026-12-26T10:00:00+00:00',
        updated_at: '2026-12-26T10:00:00+00:00',
      },
    ]
    const voice = emptyVoice()
    voice.settings = [
      {
        client_id: 'client-1',
        client_name: 'Willow Cafe',
        enabled: false,
        greeting: 'Thank you for calling Willow Cafe.',
        booking_rules: 'Hand off urgent calls to a person.',
        voice_provider: '',
        updated_at: null,
      },
    ]
    voice.calls = [
      {
        id: 'call-1',
        client_id: 'client-1',
        client_name: 'Willow Cafe',
        user_id: 'local-owner',
        provider: 'twilio',
        call_sid: 'CA-1',
        caller_number: '+1 902 555 0111',
        to_number: '+1 902 555 0100',
        started_at: '2026-12-26T09:00:00+00:00',
        ended_at: '2026-12-26T09:02:00+00:00',
        outcome: 'booked',
        status: 'completed',
        action_text: 'Booked Mon 10:00 for Sam Rivera at +1 902 555 0111.',
        transcript: [
          { role: 'receptionist', text: 'Thank you for calling Willow Cafe.' },
          { role: 'caller', text: 'I would like to book Monday at 10:00.' },
        ],
        error: '',
        created_at: '2026-12-26T09:00:00+00:00',
        updated_at: '2026-12-26T09:02:00+00:00',
      },
    ]
    const { requests } = installFetch(overview, voice)
    render(<ClientAddonsPage />)

    expect(await screen.findByRole('heading', { name: '5. AI voice receptionist' })).toBeInTheDocument()
    expect(screen.getByText('Voice receptionist line')).toBeInTheDocument()
    expect(screen.getAllByText(/Voice calls are not connected yet/).length).toBeGreaterThan(0)
    expect(screen.getByText(/TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER, NEXUS_PUBLIC_BACKEND_URL/)).toBeInTheDocument()
    expect(screen.getByText(/addons\/voice\/cx_test_key\/incoming/)).toBeInTheDocument()
    expect(screen.getAllByText(/edge-tts \(free\)/).length).toBeGreaterThan(0)
    expect(screen.getByText('Business phone: +1 902 555 0100')).toBeInTheDocument()

    const table = screen.getByRole('table', { name: 'Voice receptionist call log' })
    expect(within(table).getByText('+1 902 555 0111')).toBeInTheDocument()
    expect(within(table).getByText('Saved')).toBeInTheDocument()
    expect(within(table).getByText(/Booked Mon 10:00 for Sam Rivera/)).toBeInTheDocument()
    expect(within(table).getByText('I would like to book Monday at 10:00.')).toBeInTheDocument()

    fireEvent.click(screen.getByLabelText("Answer this client's calls with the receptionist"))
    fireEvent.change(screen.getByLabelText('Greeting script'), {
      target: { value: 'Thank you for calling Willow Cafe. How can I help?' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save receptionist' }))

    expect(
      await screen.findByText('Receptionist saved and on for Willow Cafe.'),
    ).toBeInTheDocument()
    const save = requests.find((item) => item.url === '/api/client-addons/voice/clients/client-1')
    expect(save?.method).toBe('PUT')
    expect(save?.body).toMatchObject({
      enabled: true,
      greeting: 'Thank you for calling Willow Cafe. How can I help?',
      booking_rules: 'Hand off urgent calls to a person.',
    })
  })
})
