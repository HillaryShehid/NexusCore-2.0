import { describe, expect, it } from 'vitest'
import {
  deriveReviewIssues,
  injectReviewProbe,
  parseReviewMessage,
  runSiteReview,
  type ReviewViewportAudit,
} from './siteReview'

function auditOf(overrides: Partial<ReviewViewportAudit> = {}): ReviewViewportAudit {
  return {
    label: 'Desktop 1440px',
    width: 1440,
    height: 900,
    scrollHeight: 4200,
    scrollY: 0,
    hiddenCopy: 0,
    hiddenSamples: [],
    loaded: true,
    errors: [],
    overflow: false,
    scrollWidth: 1440,
    overflowElements: [],
    title: 'Harbor Coffee Roasters',
    viewportMeta: true,
    sections: 5,
    sectionList: ['Hero', 'Menu'],
    emptySections: [],
    headings: ['Good coffee, with tide and time.'],
    textLength: 1200,
    h1Count: 1,
    h1Size: 96,
    h1Text: 'Good coffee, with tide and time.',
    bodySize: 16,
    displayFont: '"Playfair Display", Georgia, serif',
    bodyFont: '"DM Sans", Arial, sans-serif',
    customFonts: true,
    hasPurpleWash: false,
    purpleSamples: [],
    emoji: [],
    filler: false,
    hasReducedMotion: true,
    hasRevealMotion: true,
    hasThree: false,
    hasCanvas: false,
    hasCssMotion: true,
    roundedElements: 14,
    largeRoundedElements: 6,
    artworkElements: 4,
    repeatedSectionLayouts: 0,
    cardGrids: 0,
    missingAlt: 0,
    missingLabels: 0,
    lowContrast: [],
    deadAnchors: [],
    hasFocusStyles: true,
    ...overrides,
  }
}

describe('siteReview probe helpers', () => {
  it('injects the probe into the head without losing page markup', () => {
    const out = injectReviewProbe(
      '<!DOCTYPE html><html><head><title>Cafe</title></head><body><h1>Cafe</h1></body></html>',
      'tok-123',
    )
    expect(out).toContain('<title>Cafe</title>')
    expect(out).toContain('<h1>Cafe</h1>')
    expect(out).toContain('data-nexus-review')
    expect(out).toContain('__nexusReviewFlushIO')
    expect(out.indexOf('data-nexus-review')).toBeLessThan(out.indexOf('<title>Cafe</title>'))
    expect(out).toContain('tok-123')
  })

  it('parses a valid review message and ignores bad tokens or payloads', () => {
    const message = {
      type: 'nexus-site-review',
      token: 'tok-1',
      audit: { sections: 5, title: 'Harbor Coffee', customFonts: true, h1Size: 92 },
      shots: {
        hero: 'data:image/jpeg;base64,AAAA',
        mid: 'data:image/jpeg;base64,BBBB',
      },
      shotError: '',
    }
    const parsed = parseReviewMessage(message, 'tok-1', 'Phone 390px', 390, 844)
    expect(parsed).not.toBeNull()
    expect(parsed?.audit.label).toBe('Phone 390px')
    expect(parsed?.audit.width).toBe(390)
    expect(parsed?.audit.sections).toBe(5)
    expect(parsed?.audit.customFonts).toBe(true)
    expect(parsed?.shots?.mid).toBe('data:image/jpeg;base64,BBBB')
    expect(parseReviewMessage(message, 'other-token', 'Phone 390px', 390, 844)).toBeNull()
    expect(parseReviewMessage({ ...message, type: 'something-else' }, 'tok-1', 'Phone 390px', 390, 844)).toBeNull()
    expect(parseReviewMessage(null, 'tok-1', 'Phone 390px', 390, 844)).toBeNull()
  })

  it('reports audit issues only for real problems', () => {
    const clean = auditOf({ label: 'Phone 390px', width: 390 })
    expect(deriveReviewIssues(auditOf(), clean)).toEqual([])

    const problems = auditOf({
      errors: ['ReferenceError: x is not defined'],
      overflow: true,
      scrollWidth: 520,
      overflowElements: ['div.wide'],
      customFonts: false,
      displayFont: 'Times New Roman, serif',
      lowContrast: ['p 2.4:1 "Muted note"'],
      hiddenCopy: 8,
      hiddenSamples: ['div.menu.reveal'],
      emoji: ['✓'],
      cardGrids: 1,
      roundedElements: 1,
      largeRoundedElements: 0,
      artworkElements: 0,
      hasCssMotion: false,
      hasRevealMotion: false,
      repeatedSectionLayouts: 4,
      deadAnchors: ['#'],
      hasFocusStyles: false,
      hasReducedMotion: false,
    })
    const issues = deriveReviewIssues(auditOf(), problems).join('\n')
    expect(issues).toContain('console error')
    expect(issues).toContain('sideways scroll')
    expect(issues).toContain('no custom web font')
    expect(issues).toContain('low text contrast')
    expect(issues).toContain('stayed at opacity 0')
    expect(issues).toContain('emoji in copy')
    expect(issues).toContain('equal-card grid')
    expect(issues).toContain('almost no rounded corners')
    expect(issues).toContain('no real visual artwork')
    expect(issues).toContain('no motion or interaction')
    expect(issues).toContain('repeat the same layout skeleton')
    expect(issues).toContain('dead anchor links')
    expect(issues).toContain('prefers-reduced-motion')
    expect(issues).toContain(':focus-visible')
  })

  it('returns a safe fallback when there is nothing to render', async () => {
    const empty = await runSiteReview('   ')
    expect(empty.screenshot).toBeNull()
    expect(empty.audit.screenshot).toBe(false)
    expect(empty.audit.desktop.loaded).toBe(false)
    expect(empty.audit.phone.loaded).toBe(false)
    expect(empty.audit.issues.length).toBeGreaterThan(0)

    const controller = new AbortController()
    controller.abort()
    const aborted = await runSiteReview('<html><head></head><body><h1>Hi</h1></body></html>', {
      signal: controller.signal,
    })
    expect(aborted.screenshot).toBeNull()
  })
})

describe('app review audit', () => {
  it('injects the app control probe and reports dead controls', () => {
    const html = '<!DOCTYPE html><html><head><title>App</title></head><body><button>Go</button></body></html>'
    expect(injectReviewProbe(html, 'tok', true)).toContain('var isApp = true;')
    expect(injectReviewProbe(html, 'tok', true)).toContain('__nexusProbeAppControls')

    const app = {
      buttonsTested: 2,
      buttonsWorking: 1,
      deadButtons: ['Save request'],
      formsTested: 1,
      formsWorking: 0,
      deadForms: ['quote-form'],
      tabsTested: 1,
      tabsWorking: 0,
      deadLinks: ['#'],
      stateChanges: 1,
    }
    const desktop = auditOf({ app, artworkElements: 0, cardGrids: 2, sections: 0, h1Size: 24 })
    const phone = auditOf({ label: 'Phone 390px', width: 390, app, artworkElements: 0, cardGrids: 2, sections: 0, h1Size: 24 })
    const issues = deriveReviewIssues(desktop, phone, 'app').join('\n')
    expect(issues).toContain('dead button(s) did not change state')
    expect(issues).toContain('form(s) did not change state on submit')
    expect(issues).toContain('tabs did not switch panels')
    expect(issues).toContain('dead links')
    expect(issues).not.toContain('no real visual artwork')
    expect(issues).not.toContain('equal-card grid')
    expect(issues).not.toContain('no sections found')
  })

  it('reports an app review issue when the control audit is missing', () => {
    const desktop = auditOf({ artworkElements: 0, cardGrids: 2, sections: 0, h1Size: 24 })
    const phone = auditOf({ label: 'Phone 390px', width: 390, artworkElements: 0, cardGrids: 2, sections: 0, h1Size: 24 })
    const issues = deriveReviewIssues(desktop, phone, 'app').join('\n')
    expect(issues).toContain('app control audit did not run')
  })

  it('passes a clean app audit with working controls', () => {
    const app = {
      buttonsTested: 3,
      buttonsWorking: 3,
      deadButtons: [],
      formsTested: 1,
      formsWorking: 1,
      deadForms: [],
      tabsTested: 2,
      tabsWorking: 2,
      deadLinks: [],
      stateChanges: 6,
    }
    const desktop = auditOf({ app, artworkElements: 0, cardGrids: 2, sections: 0, h1Size: 24 })
    const phone = auditOf({ label: 'Phone 390px', width: 390, app, artworkElements: 0, cardGrids: 2, sections: 0, h1Size: 24 })
    expect(deriveReviewIssues(desktop, phone, 'app')).toEqual([])
  })
})
