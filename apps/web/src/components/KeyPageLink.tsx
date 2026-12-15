import type { ReactNode } from 'react'

type Props = {
  href: string
  children: ReactNode
  className?: string
  /** Quiet keeps the link in the secondary text tone instead of the accent. */
  tone?: 'accent' | 'quiet'
  ariaLabel?: string
}

/** A read-only link to a real provider page. It opens in a new tab. */
export default function KeyPageLink({
  href,
  children,
  className,
  tone = 'accent',
  ariaLabel,
}: Props) {
  const toneClass =
    tone === 'quiet'
      ? 'text-slate-400 underline decoration-white/25 underline-offset-2 transition hover:text-slate-200 hover:decoration-white/50'
      : 'text-teal underline decoration-teal/40 underline-offset-2 transition hover:decoration-teal'

  return (
    <a
      aria-label={ariaLabel}
      className={`${toneClass} ${className ?? 'font-medium'}`}
      href={href}
      rel="noopener noreferrer"
      target="_blank"
    >
      {children}
    </a>
  )
}
