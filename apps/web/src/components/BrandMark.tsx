import type { ReactNode } from 'react'

/**
 * Monochrome brand marks for providers and sending tools. Each mark is a
 * bundled inline SVG drawn in the current tone. An unknown name gets a quiet
 * letter tile instead of a glyph or an emoji.
 */
export type BrandKey =
  | 'groq'
  | 'cerebras'
  | 'gemini'
  | 'mistral'
  | 'openrouter'
  | 'deepseek'
  | 'ollama'
  | 'lm-studio'
  | 'resend'
  | 'gmail'

/** Longest prefixes first, so Google AI Studio wins over the generic Google rule. */
const BRAND_RULES: [string, BrandKey][] = [
  ['googlegemini', 'gemini'],
  ['googleaistudio', 'gemini'],
  ['googlemail', 'gmail'],
  ['lmstudio', 'lm-studio'],
  ['openrouter', 'openrouter'],
  ['cerebras', 'cerebras'],
  ['deepseek', 'deepseek'],
  ['mistral', 'mistral'],
  ['ollama', 'ollama'],
  ['resend', 'resend'],
  ['gemini', 'gemini'],
  ['google', 'gemini'],
  ['groq', 'groq'],
  ['gmail', 'gmail'],
]

const MARKS: Record<BrandKey, ReactNode> = {
  groq: (
    <>
      <circle cx="11.6" cy="10.9" r="5.3" />
      <path d="M16.9 10.9v5.4a3.6 3.6 0 0 1-3.6 3.6h-2.4" />
    </>
  ),
  cerebras: (
    <>
      <path d="M12 3.2 19.7 7.6v8.8L12 20.8 4.3 16.4V7.6L12 3.2Z" />
      <path d="M12 8.2 15.3 10v4L12 16.2 8.7 14v-4L12 8.2Z" />
    </>
  ),
  gemini: (
    <path
      d="M12 2.8c.8 5 3.7 8.4 9.2 9.2-5.5.8-8.4 4.2-9.2 9.2-.8-5-3.7-8.4-9.2-9.2 5.5-.8 8.4-4.2 9.2-9.2Z"
      fill="currentColor"
      stroke="none"
    />
  ),
  mistral: (
    <path
      d="M3.5 19.5V4.5h3.4v3h2.2v-3h3.8v3h2.2v-3h3.4v15h-3.2v-7.2L12 16.1l-3.1-3.8v7.2H3.5Z"
      fill="currentColor"
      stroke="none"
    />
  ),
  openrouter: (
    <>
      <circle cx="4.8" cy="12" r="1.6" fill="currentColor" stroke="none" />
      <path d="M6.4 12h2.2c2.8 0 3.6-5 7.4-5h3.5M16.5 4l3 3-3 3" />
      <path d="M6.4 12h2.2c2.8 0 3.6 5 7.4 5h3.5M16.5 14l3 3-3 3" />
    </>
  ),
  deepseek: (
    <>
      <path d="M4 15.2c1.3-4.5 4.9-7.3 9.7-7.3 3.3 0 5.9 1.5 7.4 4-1.8.2-2.9 1.2-3.4 2.7-1.3 3-4.2 5-8 5-2.3 0-4.3-.8-5.7-2.1" />
      <path d="M4 15.2c-1-.6-1.7-1.6-2-3 1.2-.1 2.2-.5 3-1.2M9.6 16.7c1.1.3 2 .8 2.7 1.5" />
      <circle cx="15.9" cy="11.4" r=".9" fill="currentColor" stroke="none" />
    </>
  ),
  ollama: (
    <>
      <path d="M8 3.5v4.3M16 3.5v4.3" />
      <path d="M8 7.8c-2 .8-3.3 2.6-3.3 5.1v2.8c0 2.6 2 4.8 4.6 4.8h5.4c2.6 0 4.6-2.2 4.6-4.8v-2.8c0-2.5-1.3-4.3-3.3-5.1" />
      <circle cx="9.2" cy="13.8" r=".85" fill="currentColor" stroke="none" />
      <circle cx="14.8" cy="13.8" r=".85" fill="currentColor" stroke="none" />
      <path d="M10.7 17h2.6" />
    </>
  ),
  'lm-studio': (
    <>
      <rect x="3.25" y="4" width="17.5" height="16" rx="4" />
      <path d="M7.5 8v7.5h3.2M12.6 15.5V8l2.4 3.9L17.4 8v7.5" />
    </>
  ),
  resend: (
    <>
      <rect x="3.25" y="3.25" width="17.5" height="17.5" rx="4.5" />
      <path d="M8.8 17V7.5h4.1a3 3 0 0 1 0 6H8.8M12.9 13.5l3.2 3.5" />
    </>
  ),
  gmail: (
    <path
      d="M3.2 7.4v10.3h3.3v-6.4l5.5 4.1 5.5-4.1v6.4h3.3V7.4c0-1.7-2-2.6-3.3-1.5L12 9.9 6.5 5.9c-1.3-1.1-3.3-.2-3.3 1.5Z"
      fill="currentColor"
      stroke="none"
    />
  ),
}

function normalize(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, '')
}

export function brandKeyFor(name: string, slug?: string): BrandKey | null {
  for (const value of [slug ?? '', name]) {
    const normalized = normalize(value)
    if (!normalized) continue
    const rule = BRAND_RULES.find(([match]) => normalized.startsWith(match))
    if (rule) return rule[1]
  }
  return null
}

type Props = {
  name: string
  slug?: string
  size?: number
  className?: string
}

/** Decorative mark shown beside the provider or tool name. */
export default function BrandMark({ name, slug, size = 16, className }: Props) {
  const key = brandKeyFor(name, slug)
  if (key) {
    return (
      <svg
        aria-hidden="true"
        className={className ? `brand-svg ${className}` : 'brand-svg'}
        fill="none"
        focusable="false"
        height={size}
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth={1.7}
        viewBox="0 0 24 24"
        width={size}
      >
        {MARKS[key]}
      </svg>
    )
  }

  const letter = name.trim().match(/[\p{L}\p{N}]/u)?.[0]?.toUpperCase() ?? '?'
  return (
    <span
      aria-hidden="true"
      className={className ? `brand-tile ${className}` : 'brand-tile'}
      style={{ fontSize: `${Math.max(9, Math.round(size * 0.58))}px`, height: size, width: size }}
    >
      {letter}
    </span>
  )
}
