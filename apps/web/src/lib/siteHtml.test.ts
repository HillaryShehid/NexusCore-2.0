import { describe, expect, it } from 'vitest'
import {
  extractEditableText,
  extractSections,
  replaceEditableText,
} from './siteHtml'

const HTML = `<!DOCTYPE html>
<html lang="en">
<head><title>Harbor Coffee</title><style>body { color: #123; }</style></head>
<body>
  <section id="hero">
    <h1>Slow coffee, roasted here</h1>
    <p>Small batches every Tuesday.</p>
  </section>
  <section id="menu">
    <h2>This week's menu</h2>
    <p>House filter and oat cortado.</p>
    <blockquote>Best beans on the block.</blockquote>
  </section>
  <script>const label = "not editable";</script>
</body>
</html>`

describe('siteHtml helpers', () => {
  it('lists headings, paragraphs and quotes with stable ids', () => {
    const blocks = extractEditableText(HTML)
    expect(blocks.map((block) => block.label)).toEqual([
      'Heading 1',
      'Paragraph',
      'Heading 2',
      'Paragraph',
      'Quote',
    ])
    expect(blocks[0]).toMatchObject({
      id: 'h1-0',
      tag: 'h1',
      text: 'Slow coffee, roasted here',
    })
    expect(blocks.some((block) => block.text.includes('not editable'))).toBe(false)
  })

  it('updates one text block and preserves styles, scripts and other copy', () => {
    const updated = replaceEditableText(HTML, 'h1-0', 'Roasted by hand in Harbor')
    expect(updated).toContain('<h1>Roasted by hand in Harbor</h1>')
    expect(updated).toContain('Small batches every Tuesday.')
    expect(updated).toContain('body { color: #123; }')
    expect(updated).toContain('const label = "not editable";')
    expect(updated.startsWith('<!DOCTYPE html>')).toBe(true)

    const unchanged = replaceEditableText(HTML, 'h1-9', 'Nothing')
    expect(unchanged).toBe(HTML)
  })

  it('extracts sections from their heading labels', () => {
    expect(extractSections(HTML)).toEqual([
      { key: 'Slow coffee, roasted here', label: 'Slow coffee, roasted here' },
      { key: "This week's menu", label: "This week's menu" },
    ])
  })
})
