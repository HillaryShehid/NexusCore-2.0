import { readFileSync } from 'node:fs'
import postcss from 'postcss'
import { describe, expect, it } from 'vitest'

function readStyle(name: string) {
  return postcss.parse(readFileSync(new URL(name, import.meta.url), 'utf8'))
}

function declarationsInMedia(name: string, query: string, selector: string) {
  const root = readStyle(name)
  const values = new Map<string, string>()
  root.walkAtRules('media', (atRule) => {
    if (atRule.params !== query) return
    atRule.walkRules((rule) => {
      if (!rule.selectors.includes(selector)) return
      rule.walkDecls((decl) => {
        values.set(decl.prop, decl.value)
      })
    })
  })
  return values
}

function declarationsFor(name: string, selector: string) {
  const root = readStyle(name)
  const values = new Map<string, string>()
  root.walkRules((rule) => {
    if (!rule.selectors.includes(selector)) return
    if (rule.parent?.type === 'atrule' && rule.parent.name === 'media') return
    rule.walkDecls((decl) => {
        values.set(decl.prop, decl.value)
      })
  })
  return values
}

describe('responsive layout contracts', () => {
  it('turns the palette into a bottom sheet that leaves the top of the page visible on phones', () => {
    const backdrop = declarationsInMedia(
      './15-redesign-responsive.css',
      '(max-width: 760px)',
      '.nx-palette-backdrop',
    )
    const palette = declarationsInMedia(
      './15-redesign-responsive.css',
      '(max-width: 760px)',
      '.nx-palette',
    )

    expect(backdrop.get('align-items')).toBe('flex-end')
    expect(backdrop.get('padding')).toBe('0')
    expect(palette.get('width')).toBe('min(100%, 620px)')
    expect(palette.get('max-height')).toBe('min(78dvh, 640px)')
    expect(palette.get('border-radius')).toBe('28px 28px 0 0')
    expect(palette.get('border-bottom')).toBe('0')
    expect(palette.get('animation-name')).toBe('nx-sheet-up')
  })

  it('keeps a two-column bento rhythm on narrow phones', () => {
    const bento = declarationsInMedia(
      './15-redesign-responsive.css',
      '(max-width: 540px)',
      '.nx-bento',
    )
    const smallTiles = declarationsInMedia(
      './15-redesign-responsive.css',
      '(max-width: 540px)',
      '.nx-tile-span-3',
    )
    const wideTiles = declarationsInMedia(
      './15-redesign-responsive.css',
      '(max-width: 540px)',
      '.nx-tile-span-6',
    )

    expect(bento.get('grid-template-columns')).toBe('repeat(2, minmax(0, 1fr))')
    expect(smallTiles.get('grid-column')).toBe('span 1')
    expect(wideTiles.get('grid-column')).toBe('span 2')
  })

  it('uses the same chart frame geometry for the lazy skeleton and loaded chart', () => {
    const placeholder = declarationsFor('./17-deferred-chart.css', '.chart-slot-placeholder')
    const frame = declarationsFor('./05-legacy-dashboard.css', '.chart-frame')
    const tileFrame = declarationsFor('./12-redesign-bento.css', '.nx-tile-activity .chart-frame')

    expect(placeholder.get('height')).toBe('100%')
    expect(frame.get('height')).toBe('260px')
    expect(tileFrame.get('height')).toBe('230px')
  })

  it('fits the newest phone pieces at 390px and 360px widths', () => {
    const scoreRow = declarationsInMedia('./20-router.css', '(max-width: 640px)', '.router-score-row')
    const scoreMeta = declarationsInMedia('./20-router.css', '(max-width: 640px)', '.router-score-meta')
    const scoreHistory = declarationsInMedia('./20-router.css', '(max-width: 640px)', '.router-score-history')
    const scoreSort = declarationsInMedia('./20-router.css', '(max-width: 640px)', '.router-score-sort')
    const pasteActions = declarationsInMedia('./32-paste-bin.css', '(max-width: 640px)', '.paste-actions')
    const pasteAction = declarationsInMedia('./32-paste-bin.css', '(max-width: 640px)', '.paste-action')
    const pasteOpen = declarationsInMedia('./32-paste-bin.css', '(max-width: 640px)', '.nx-paste-open')
    const undoButton = declarationsInMedia('./27-autonomy-activity.css', '(max-width: 640px)', '.nx-undo-button')
    const undoConfirm = declarationsInMedia('./27-autonomy-activity.css', '(max-width: 640px)', '.nx-undo-confirm')
    const notice = declarationsInMedia('./33-backend-version.css', '(max-width: 640px)', '.nx-backend-older')
    const noticeRetry = declarationsInMedia('./33-backend-version.css', '(max-width: 640px)', '.nx-backend-older-retry')

    expect(scoreRow.get('display')).toBe('grid')
    expect(scoreMeta.get('display')).toBe('contents')
    expect(scoreHistory.get('grid-row')).toBe('2')
    expect(scoreSort.get('overflow-x')).toBe('auto')
    expect(pasteActions.get('display')).toBe('grid')
    expect(pasteAction.get('min-height')).toBe('44px')
    expect(pasteOpen.get('min-height')).toBe('44px')
    expect(undoButton.get('min-height')).toBe('44px')
    expect(undoConfirm.get('flex-wrap')).toBe('wrap')
    expect(notice.get('flex-direction')).toBe('column')
    expect(noticeRetry.get('min-height')).toBe('44px')
  })

  it('gives the lazy route fallback shell-matched surfaces and height', () => {
    const loading = declarationsFor('./16-route-fallback.css', '.nx-route-loading')
    const hero = declarationsFor('./16-route-fallback.css', '.nx-route-loading-hero')

    expect(loading.get('min-height')).toBe('max(790px, calc(100dvh - 80px))')
    expect(hero.get('border-radius')).toBe('26px')
    expect(hero.get('background')).toBe('var(--nx-surface)')
  })
})
