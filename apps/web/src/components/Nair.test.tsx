import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { getRouterCombos } from '../lib/api'
import { resetLiteModeForTests, setLitePreference } from '../lib/liteMode'
import { writeStored } from '../lib/storage'
import NairReplyLine, { resetNairCombosCacheForTests } from './NairReplyLine'

vi.mock('../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../lib/api')>('../lib/api')
  return {
    ...actual,
    getRouterCombos: vi.fn(),
  }
})

const mockCombos = vi.mocked(getRouterCombos)

afterEach(() => {
  vi.restoreAllMocks()
  writeStored('nexuscore.lite_mode_v1', null)
  resetLiteModeForTests()
  resetNairCombosCacheForTests()
})

const routing = {
  task: 'quick_chat',
  task_label: 'Quick chat',
  provider: 'groq',
  provider_name: 'Groq',
  model: 'llama-3.1-8b-instant',
  attempts: 1,
  fallback_used: false,
}

const combos = {
  tasks: [
    {
      id: 'quick_chat',
      label: 'Quick chat',
      detail: 'Short everyday messages that need a fast reply.',
      customized: false,
      default_chain: [],
      chain: [
        { provider: 'groq', provider_name: 'Groq', model: 'llama-3.1-8b-instant', connected: true, available: true },
        { provider: 'gemini', provider_name: 'Google Gemini', model: 'gemini-3.5-flash-lite', connected: true, available: true },
        { provider: 'freellmapi', provider_name: 'FreeLLMAPI', model: 'auto', connected: true, available: true },
        { provider: 'zai', provider_name: 'ZAI', model: 'glm-4.5-flash', connected: true, available: true },
      ],
    },
  ],
  options: [],
}

describe('NAIR answer line', () => {
  it('shows the chosen model, reason and next three backups', async () => {
    mockCombos.mockResolvedValue(combos)
    render(<NairReplyLine routing={routing} />)

    expect(screen.getByTestId('nair-reply')).toHaveTextContent(
      'NAIR picked llama-3.1-8b-instant because it is fast and free for this request.',
    )
    const next = await screen.findByTestId('nair-next')
    expect(next).toHaveTextContent('Next in line')
    const items = next.querySelectorAll('li')
    expect(items).toHaveLength(3)
    expect(items[0]).toHaveTextContent('Google Gemini')
    expect(items[0]).toHaveTextContent('gemini-3.5-flash-lite')
    expect(items[1]).toHaveTextContent('FreeLLMAPI')
    expect(items[2]).toHaveTextContent('ZAI')
    expect(next).not.toHaveTextContent('llama-3.1-8b-instant')
  })

  it('shows the compression level in plain words in the NAIR line', () => {
    mockCombos.mockResolvedValue(combos)
    render(
      <NairReplyLine
        routing={{ ...routing, compression_level: 'very_high' }}
      />,
    )

    expect(screen.getByTestId('nair-compression')).toHaveTextContent(
      'NAIR compacted this a lot to save room.',
    )
  })

  it('shows the short money guard cost line only when a paid job ran', () => {
    mockCombos.mockResolvedValue(combos)
    const { unmount } = render(<NairReplyLine routing={routing} />)
    expect(screen.queryByTestId('nair-cost')).not.toBeInTheDocument()
    unmount()

    render(
      <NairReplyLine
        routing={{ ...routing, cost_line: 'This job may cost about $0.04' }}
      />,
    )
    expect(screen.getByTestId('nair-cost')).toHaveTextContent(
      'This job may cost about $0.04',
    )
  })

  it('adds a short memory tag only when a memory was used in the answer', () => {
    mockCombos.mockResolvedValue(combos)
    const { unmount } = render(<NairReplyLine routing={routing} />)
    expect(screen.queryByTestId('nair-memory-tag')).not.toBeInTheDocument()
    unmount()

    render(<NairReplyLine routing={{ ...routing, memory_used: true }} />)
    const tag = screen.getByTestId('nair-memory-tag')
    expect(tag).toHaveTextContent('memory')
  })

  it('shows only the chosen model and reason in lite mode, with no fetch', () => {
    mockCombos.mockClear()
    setLitePreference('on', null)
    render(<NairReplyLine routing={routing} />)

    expect(screen.getByTestId('nair-reply')).toHaveTextContent(
      'NAIR picked llama-3.1-8b-instant because it is fast and free for this request.',
    )
    expect(screen.queryByTestId('nair-next')).not.toBeInTheDocument()
    expect(mockCombos).not.toHaveBeenCalled()
  })
})
