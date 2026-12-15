/**
 * Small helpers for the site text editor.
 *
 * The generated site is one HTML document. The editor lists its headings,
 * paragraphs and quotes, and replaces one element's text in that document.
 * Nothing here turns on contenteditable inside the preview iframe.
 */

export type EditableTextBlock = {
  id: string
  tag: string
  label: string
  text: string
}

export type SiteSectionChoice = {
  key: string
  label: string
}

const TEXT_SELECTOR = 'h1,h2,h3,h4,h5,h6,p,blockquote'
const SKIP_ANCESTOR = 'script,style,noscript,template'

const TAG_LABELS: Record<string, string> = {
  h1: 'Heading 1',
  h2: 'Heading 2',
  h3: 'Heading 3',
  h4: 'Heading 4',
  h5: 'Heading 5',
  h6: 'Heading 6',
  p: 'Paragraph',
  blockquote: 'Quote',
}

function cleanText(value: string | null | undefined): string {
  return (value ?? '').replace(/\s+/g, ' ').trim()
}

function parseDocument(html: string): Document | null {
  if (typeof DOMParser === 'undefined') return null
  try {
    return new DOMParser().parseFromString(html, 'text/html')
  } catch {
    return null
  }
}

function blockId(element: Element, index: number): string {
  return `${element.tagName.toLowerCase()}-${index}`
}

export function extractEditableText(html: string): EditableTextBlock[] {
  const doc = parseDocument(html)
  if (!doc) return []
  const blocks: EditableTextBlock[] = []
  const elements = Array.from(doc.querySelectorAll(TEXT_SELECTOR))
  elements.forEach((element, index) => {
    if (element.closest(SKIP_ANCESTOR)) return
    const text = cleanText(element.textContent)
    const tag = element.tagName.toLowerCase()
    blocks.push({
      id: blockId(element, index),
      tag,
      label: TAG_LABELS[tag] ?? 'Text',
      text,
    })
  })
  return blocks
}

export function replaceEditableText(
  html: string,
  blockIdValue: string,
  nextText: string,
): string {
  const doc = parseDocument(html)
  if (!doc) return html
  const match = /^([a-z0-9]+)-(\d+)$/i.exec(blockIdValue)
  if (!match) return html
  const tag = match[1].toLowerCase()
  const index = Number(match[2])
  const elements = Array.from(doc.querySelectorAll(TEXT_SELECTOR))
  const element = elements[index]
  if (!element || element.tagName.toLowerCase() !== tag) return html
  if (element.closest(SKIP_ANCESTOR)) return html
  element.textContent = nextText
  const doctype =
    /^\s*<!doctype/i.test(html)
      ? (html.match(/<!doctype[^>]*>/i)?.[0] ?? '<!DOCTYPE html>')
      : '<!DOCTYPE html>'
  return `${doctype}\n${doc.documentElement.outerHTML}`
}

export function extractSections(html: string): SiteSectionChoice[] {
  const doc = parseDocument(html)
  if (!doc) return []
  const choices: SiteSectionChoice[] = []
  const seen = new Map<string, number>()
  Array.from(doc.querySelectorAll('section')).forEach((section, index) => {
    const heading = section.querySelector('h1,h2,h3,h4,h5,h6')
    const raw =
      cleanText(section.getAttribute('aria-label')) ||
      cleanText(heading?.textContent) ||
      cleanText(section.id) ||
      `Section ${index + 1}`
    const label = raw.slice(0, 80)
    const count = (seen.get(label) ?? 0) + 1
    seen.set(label, count)
    choices.push({
      key: count === 1 ? label : `${label} (${count})`,
      label,
    })
  })
  return choices
}
