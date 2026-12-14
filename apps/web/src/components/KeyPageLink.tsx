import type { ReactNode } from 'react'

type Props = {
  href: string
  children: ReactNode
  className?: string
}

/** A read-only link to a real provider page. It opens in a new tab. */
export default function KeyPageLink({ href, children, className }: Props) {
  return (
    <a
      className={`text-teal underline decoration-teal/40 underline-offset-2 transition hover:decoration-teal ${className ?? 'font-medium'}`}
      href={href}
      rel="noopener noreferrer"
      target="_blank"
    >
      {children}
    </a>
  )
}
