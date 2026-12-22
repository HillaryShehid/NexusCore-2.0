import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ChatMessage } from '../../lib/api'
import { resetLiteModeForTests, setLitePreference } from '../../lib/liteMode'
import { resetNairCombosCacheForTests } from '../NairReplyLine'
import MessageBubble from './MessageBubble'

vi.mock('../../lib/api', async () => {
  const actual = await vi.importActual<typeof import('../../lib/api')>('../../lib/api')
  return { ...actual, getRouterCombos: vi.fn().mockRejectedValue(new Error('offline')) }
})

function message(overrides: Partial<ChatMessage> = {}): ChatMessage {
  return {
    id: 1,
    role: 'assistant',
    content: '',
    source: 'model',
    created_at: '2026-12-22T00:00:00Z',
    ...overrides,
  }
}

const routing = {
  task: 'quick_chat',
  task_label: 'Quick chat',
  provider: 'groq',
  provider_name: 'Groq',
  model: 'llama-3.1-8b-instant',
  attempts: 1,
  fallback_used: false,
}

afterEach(() => {
  vi.restoreAllMocks()
  resetLiteModeForTests()
  resetNairCombosCacheForTests()
})

describe('chat answer formatting', () => {
  it('keeps plain text with single line breaks as separate paragraphs', () => {
    const { container } = render(
      <MessageBubble
        message={message({
          content:
            'Coffee starts with clean water.\nUse about 60 grams per litre.\nServe it warm.',
        })}
      />,
    )
    const paragraphs = container.querySelectorAll('.nx-message-body > p')
    expect(paragraphs).toHaveLength(3)
    expect(paragraphs[0]).toHaveTextContent('Coffee starts with clean water.')
    expect(paragraphs[1]).toHaveTextContent('Use about 60 grams per litre.')
    expect(paragraphs[2]).toHaveTextContent('Serve it warm.')
  })

  it('renders markdown headings, lists and fenced code as real blocks', () => {
    const content = [
      '# Coffee plan',
      '',
      'Start with these steps:',
      '',
      '- Grind the beans',
      '- Heat the water',
      '',
      '```js',
      'const ratio = 60 / 1000',
      'console.log(ratio)',
      '```',
      '',
      '**Serve** it `warm` and [read more](https://example.com/guide).',
    ].join('\n')
    const { container } = render(<MessageBubble message={message({ content })} />)
    const body = container.querySelector('.nx-message-body')!

    expect(body.querySelector('h1')).toHaveTextContent('Coffee plan')
    expect(body.querySelectorAll('ul > li')).toHaveLength(2)
    expect(body.querySelectorAll('ul > li')[0]).toHaveTextContent('Grind the beans')
    expect(body.querySelectorAll('ul > li')[1]).toHaveTextContent('Heat the water')
    expect(body.querySelector('pre > code')).toHaveTextContent('const ratio = 60 / 1000')
    expect(body.querySelector('strong')).toHaveTextContent('Serve')
    expect(body.querySelector('p code')).toHaveTextContent('warm')
    expect(body.querySelector('a')).toHaveAttribute('href', 'https://example.com/guide')

    const shown = body.textContent ?? ''
    expect(shown).not.toContain('# Coffee plan')
    expect(shown).not.toContain('```')
    expect(shown).not.toContain('**Serve**')
  })

  it('keeps a sloppy reply with no blank lines readable', () => {
    const content = [
      'Here is the plan:',
      '1. Buy beans',
      '2. Grind them',
      '3. Pour water',
      '## Notes',
      'Keep the water hot.',
      'Serve it right away.',
    ].join('\n')
    const { container } = render(<MessageBubble message={message({ content })} />)
    const body = container.querySelector('.nx-message-body')!

    expect(body.querySelectorAll(':scope > p')).toHaveLength(3)
    expect(body.querySelectorAll('ol > li')).toHaveLength(3)
    expect(body.querySelectorAll('ol > li')[0]).toHaveTextContent('Buy beans')
    expect(body.querySelector('h2')).toHaveTextContent('Notes')
    const shown = body.textContent ?? ''
    expect(shown).not.toContain('1. Buy beans')
    expect(shown).not.toContain('## Notes')
  })

  it('places the NAIR line on its own row under the answer', () => {
    const { container } = render(
      <MessageBubble
        message={message({ content: 'First line.\nSecond line.', nair: routing })}
      />,
    )
    const stack = container.querySelector('.nx-message-stack')!
    const bubble = stack.querySelector('.nx-bubble')!
    const nair = stack.querySelector('.nx-message-nair')!
    expect(nair).toBeInTheDocument()
    expect(nair.querySelector('[data-testid="nair-reply"]')).toBeInTheDocument()
    expect(bubble.contains(nair)).toBe(false)
    expect(bubble.nextElementSibling).toBe(nair)
  })

  it('keeps the same blocks in Lite mode', () => {
    setLitePreference('on', null)
    const content = '- One\n- Two\n\n```\ncode\n```'
    const { container } = render(<MessageBubble message={message({ content })} />)
    const body = container.querySelector('.nx-message-body')!
    expect(body.querySelectorAll('ul > li')).toHaveLength(2)
    expect(body.querySelector('pre')).toHaveTextContent('code')
    const nair = render(
      <MessageBubble message={message({ content: 'Answer', nair: routing })} />,
    )
    expect(screen.getAllByTestId('nair-reply').length).toBeGreaterThan(0)
    expect(nair.container.querySelector('.nx-message-body > p')).toHaveTextContent('Answer')
  })
})
