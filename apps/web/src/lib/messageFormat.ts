/**
 * Small, dependency-free formatter for chat answers.
 *
 * Model replies arrive as markdown or as sloppy plain text. This turns them
 * into simple blocks so paragraphs, lists, headings and code never run into
 * each other and raw markdown markers are not shown. It is a single linear
 * pass over lines and inline tokens, so long replies stay cheap on slow
 * computers.
 */

export type MessageBlock =
  | { type: 'paragraph'; text: string }
  | { type: 'heading'; level: number; text: string }
  | { type: 'list'; ordered: boolean; items: string[] }
  | { type: 'code'; lang: string; text: string }
  | { type: 'image'; alt: string; src: string }
  | { type: 'rule' }

export type InlineToken =
  | { type: 'text'; text: string }
  | { type: 'code'; text: string }
  | { type: 'strong'; text: string }
  | { type: 'em'; text: string }
  | { type: 'del'; text: string }
  | { type: 'link'; text: string; href: string }
  | { type: 'image'; alt: string; src: string }

const LIST_ITEM = /^\s{0,3}([-*+]|\d+[.)])\s+(.+)$/
const FENCE = /^\s*(```+|~~~+)\s*([\w+-]*)\s*$/
const HEADING = /^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/
const RULE = /^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$/
const IMAGE_ONLY = /^!\[([^\]]*)\]\(([^)\s]+)\)$/
const INLINE_PATTERN =
  /`([^`\n]+)`|!\[([^\]]*)\]\(([^)\s]+)\)|\[([^\]]+)\]\(([^)\s]+)\)|\*\*([^*\n]+)\*\*|__([^_\n]+)__|~~([^~\n]+)~~|\*([^*\n]+)\*|_([^_\n]+)_/g

function matchListItem(line: string): { ordered: boolean; text: string } | null {
  const match = line.match(LIST_ITEM)
  if (!match) return null
  return {
    ordered: /\d/.test(match[1]),
    text: match[2].trim(),
  }
}

/** Remove raw HTML tags and stray markdown markers from plain text. */
export function cleanInlineText(raw: string): string {
  return raw
    .replace(/<br\s*\/?>/gi, ' ')
    .replace(/<\/?[A-Za-z][^>]*>/g, '')
    .replace(/&nbsp;/gi, ' ')
    .replace(/\\([*_`#])/g, '$1')
    .replace(/\*\*|__|~~|`/g, '')
}

function safeImageSrc(src: string): boolean {
  return /^(https?:\/\/|\/)/i.test(src)
}

function safeLinkHref(href: string): boolean {
  return /^(https?:\/\/|mailto:|tel:|#|\/)/i.test(href)
}

/** Parse inline markdown into tokens. Never uses raw HTML. */
export function parseInline(input: string): InlineToken[] {
  const text = String(input ?? '')
  const tokens: InlineToken[] = []
  let last = 0
  let match: RegExpExecArray | null
  INLINE_PATTERN.lastIndex = 0
  while ((match = INLINE_PATTERN.exec(text)) !== null) {
    if (match.index > last) {
      const plain = cleanInlineText(text.slice(last, match.index))
      if (plain) tokens.push({ type: 'text', text: plain })
    }
    if (match[1] !== undefined) {
      tokens.push({ type: 'code', text: match[1] })
    } else if (match[2] !== undefined) {
      const alt = cleanInlineText(match[2]).trim() || 'Generated image'
      if (safeImageSrc(match[3])) {
        tokens.push({ type: 'image', alt, src: match[3] })
      } else {
        tokens.push({ type: 'text', text: alt })
      }
    } else if (match[4] !== undefined) {
      if (safeLinkHref(match[5])) {
        tokens.push({ type: 'link', text: match[4], href: match[5] })
      } else {
        tokens.push({ type: 'text', text: cleanInlineText(match[4]) })
      }
    } else if (match[6] !== undefined || match[7] !== undefined) {
      tokens.push({ type: 'strong', text: match[6] ?? match[7] })
    } else if (match[8] !== undefined) {
      tokens.push({ type: 'del', text: match[8] })
    } else if (match[9] !== undefined || match[10] !== undefined) {
      tokens.push({ type: 'em', text: match[9] ?? match[10] })
    }
    last = match.index + match[0].length
  }
  if (last < text.length) {
    const plain = cleanInlineText(text.slice(last))
    if (plain) tokens.push({ type: 'text', text: plain })
  }
  return tokens
}

function isFence(line: string): boolean {
  return FENCE.test(line)
}

/**
 * Parse an assistant reply into blocks. Each plain line becomes its own
 * paragraph so sloppy text with single line breaks still reads as separate
 * blocks. Fenced code is kept verbatim. Markdown markers become real blocks.
 */
export function parseMessage(input: string): MessageBlock[] {
  const normalized = String(input ?? '').replace(/\r\n?/g, '\n')
  if (!normalized.trim()) return []
  const lines = normalized.split('\n')
  const blocks: MessageBlock[] = []
  let i = 0

  while (i < lines.length) {
    const raw = lines[i]
    const line = raw.replace(/\s+$/, '')
    if (!line.trim()) {
      i += 1
      continue
    }

    const fence = line.match(FENCE)
    if (fence) {
      const marker = fence[1][0]
      const minLength = fence[1].length
      const lang = fence[2] || ''
      const closePattern = new RegExp(`^\\s*${marker}{${minLength},}\\s*$`)
      i += 1
      const codeLines: string[] = []
      while (i < lines.length) {
        if (closePattern.test(lines[i])) {
          i += 1
          break
        }
        codeLines.push(lines[i])
        i += 1
      }
      blocks.push({ type: 'code', lang, text: codeLines.join('\n').replace(/\s+$/, '') })
      continue
    }

    const heading = line.match(HEADING)
    if (heading) {
      blocks.push({
        type: 'heading',
        level: heading[1].length,
        text: heading[2].trim(),
      })
      i += 1
      continue
    }

    if (RULE.test(line)) {
      blocks.push({ type: 'rule' })
      i += 1
      continue
    }

    const listStart = matchListItem(line)
    if (listStart) {
      const ordered = listStart.ordered
      const items: string[] = []
      while (i < lines.length) {
        const item = matchListItem(lines[i])
        if (!item || item.ordered !== ordered) break
        let itemText = item.text
        i += 1
        while (
          i < lines.length &&
          /^\s{2,}\S/.test(lines[i]) &&
          !matchListItem(lines[i]) &&
          !isFence(lines[i])
        ) {
          itemText += ` ${lines[i].trim()}`
          i += 1
        }
        items.push(itemText)
        let next = i
        while (next < lines.length && !lines[next].trim()) next += 1
        const following = next < lines.length ? matchListItem(lines[next]) : null
        if (following && following.ordered === ordered) {
          i = next
        } else {
          break
        }
      }
      blocks.push({ type: 'list', ordered, items })
      continue
    }

    const image = line.trim().match(IMAGE_ONLY)
    if (image && safeImageSrc(image[2])) {
      blocks.push({
        type: 'image',
        alt: cleanInlineText(image[1]).trim() || 'Generated image',
        src: image[2],
      })
      i += 1
      continue
    }

    blocks.push({ type: 'paragraph', text: line.trim() })
    i += 1
  }

  return blocks
}
