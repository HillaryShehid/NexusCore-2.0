import { describe, expect, it } from 'vitest'
import { buildCheckResult, injectCheckProbe, parseCheckMessage } from './siteCheck'

describe('site check helpers', () => {
  it('injects the probe at the top of head, before page scripts', () => {
    const html =
      '<!DOCTYPE html><html><head><script>console.error("early")</script></head><body><h1>Hi</h1></body></html>'
    const output = injectCheckProbe(html, 'token-1')
    expect(output).toContain('data-nexus-check')
    expect(output.indexOf('data-nexus-check')).toBeLessThan(
      output.indexOf('<script>console.error'),
    )
    expect(output.indexOf('data-nexus-check')).toBeGreaterThan(output.indexOf('<head>'))
    expect(output).toContain('"token-1"')
  })

  it('injects before the first script when there is no head element', () => {
    const html = '<div>Hi</div><script>console.error("early")</script>'
    const output = injectCheckProbe(html, 'token-2')
    expect(output.indexOf('data-nexus-check')).toBeLessThan(output.indexOf('<script>'))
  })

  it('parses a clean probe message as passed', () => {
    const parsed = parseCheckMessage(
      {
        type: 'nexus-site-check',
        token: 'abc',
        width: 390,
        scrollWidth: 390,
        title: 'Harbor Coffee',
        sections: 3,
        textLength: 120,
        viewportMeta: true,
        errors: [],
      },
      'abc',
      'Phone 390px',
      390,
    )
    expect(parsed).not.toBeNull()
    expect(parsed?.passed).toBe(true)
    expect(parsed?.detail).toBe('Renders cleanly.')
  })

  it('reports console errors, overflow and missing content', () => {
    const parsed = parseCheckMessage(
      {
        type: 'nexus-site-check',
        token: 'abc',
        width: 390,
        scrollWidth: 520,
        title: '',
        sections: 0,
        textLength: 0,
        viewportMeta: false,
        errors: ['ReferenceError: x is not defined'],
      },
      'abc',
      'Phone 390px',
      390,
    )
    expect(parsed?.passed).toBe(false)
    expect(parsed?.overflow).toBe(true)
    expect(parsed?.detail).toContain('1 console error')
    expect(parsed?.detail).toContain('wider than 390px')
    expect(parsed?.detail).toContain('missing page title')
    expect(parsed?.detail).toContain('missing viewport meta tag')
  })

  it('reports failed resources and an unfinished page load', () => {
    const parsed = parseCheckMessage(
      {
        type: 'nexus-site-check',
        token: 'abc',
        width: 1440,
        scrollWidth: 1440,
        title: 'Harbor Coffee',
        sections: 2,
        textLength: 80,
        viewportMeta: true,
        errors: ['Failed to load script: http://127.0.0.1:9/missing.js'],
        loaded: false,
      },
      'abc',
      'Desktop 1440px',
      1440,
    )
    expect(parsed?.passed).toBe(false)
    expect(parsed?.loaded).toBe(false)
    expect(parsed?.detail).toContain('page did not finish loading')
    expect(parsed?.detail).toContain('1 console error')
  })

  it('ignores messages with another token or type', () => {
    expect(parseCheckMessage({ type: 'other', token: 'abc' }, 'abc', 'Phone', 390)).toBeNull()
    expect(parseCheckMessage({ type: 'nexus-site-check', token: 'nope' }, 'abc', 'Phone', 390)).toBeNull()
    expect(parseCheckMessage(null, 'abc', 'Phone', 390)).toBeNull()
  })

  it('builds a combined result that fails when either width fails', () => {
    const base = {
      label: 'Desktop 1440px',
      width: 1440,
      passed: true,
      loaded: true,
      errors: [],
      overflow: false,
      scrollWidth: 1440,
      innerWidth: 1440,
      title: 'Harbor Coffee',
      sections: 2,
      textLength: 80,
      viewportMeta: true,
      detail: 'Renders cleanly.',
    }
    const result = buildCheckResult(base, {
      ...base,
      label: 'Phone 390px',
      width: 390,
      passed: false,
      overflow: true,
      scrollWidth: 480,
      innerWidth: 390,
      detail: 'page is wider than 390px (480px)',
    })
    expect(result.passed).toBe(false)
    expect(result.checks.find((item) => item.id === 'overflow')?.passed).toBe(false)
    expect(result.checks.find((item) => item.id === 'desktop')?.passed).toBe(true)
  })

  it('does not pass console or overflow checks when a viewport failed to load', () => {
    const failed = {
      label: 'Phone 390px',
      width: 390,
      passed: false,
      loaded: false,
      errors: [],
      overflow: false,
      scrollWidth: 0,
      innerWidth: 390,
      title: '',
      sections: 0,
      textLength: 0,
      viewportMeta: false,
      detail: 'The page did not finish loading.',
    }
    const result = buildCheckResult({ ...failed, label: 'Desktop 1440px', width: 1440 }, failed)
    expect(result.passed).toBe(false)
    expect(result.checks.find((item) => item.id === 'console')?.passed).toBe(false)
    expect(result.checks.find((item) => item.id === 'overflow')?.passed).toBe(false)
  })
})
