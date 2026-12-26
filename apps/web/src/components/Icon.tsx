import type { ReactNode } from 'react'

/**
 * The app's drawn icon set. Every icon is a bundled inline SVG that uses the
 * current text colour, so icons stay crisp offline and on every device.
 */
export type IconName =
  | 'overview'
  | 'nexus'
  | 'route'
  | 'phone'
  | 'message-circle'
  | 'mail'
  | 'hash'
  | 'users'
  | 'trophy'
  | 'blocks'
  | 'book-open'
  | 'globe'
  | 'briefcase'
  | 'credit-card'
  | 'partners'
  | 'notebook'
  | 'paste'
  | 'search'
  | 'settings'
  | 'help'
  | 'arrow-right'
  | 'bell'
  | 'server'
  | 'trend-up'
  | 'trend-down'
  | 'trend-steady'
  | 'addons'
  | 'film'
  | 'check'
  | 'x'
  | 'upload'
  | 'download'
  | 'clock'
  | 'trash'
  | 'refresh'

const ICONS: Record<IconName, ReactNode> = {
  overview: (
    <>
      <rect x="4" y="4" width="6.5" height="6.5" rx="1.5" />
      <rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5" />
      <rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5" />
      <rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5" />
    </>
  ),
  nexus: (
    <>
      <circle cx="12" cy="12" r="8.25" />
      <circle cx="12" cy="12" r="3" fill="currentColor" stroke="none" />
    </>
  ),
  route: (
    <>
      <circle cx="6" cy="18.5" r="2.5" />
      <circle cx="18" cy="5.5" r="2.5" />
      <path d="M8.5 18.5h7.25a3.25 3.25 0 0 0 0-6.5H8.25a3.25 3.25 0 0 1 0-6.5h7.25" />
    </>
  ),
  phone: (
    <path d="M21.5 16.6v2.8a2 2 0 0 1-2.18 2 18.6 18.6 0 0 1-8.1-2.88 18.2 18.2 0 0 1-5.62-5.62A18.6 18.6 0 0 1 2.72 4.86 2 2 0 0 1 4.72 2.7h2.8a2 2 0 0 1 2 1.72c.14 1.02.4 2.01.78 2.96a2 2 0 0 1-.45 2.11L8.66 10.7a15 15 0 0 0 5.64 5.64l1.21-1.19a2 2 0 0 1 2.11-.45c.95.38 1.94.64 2.96.78a2 2 0 0 1 1.72 2.02Z" />
  ),
  'message-circle': (
    <path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z" />
  ),
  mail: (
    <>
      <rect x="3.5" y="5.5" width="17" height="13" rx="2.5" />
      <path d="M4.5 7.2l7.5 5.7 7.5-5.7" />
    </>
  ),
  hash: (
    <path d="M9.5 3.5 7.5 20.5M16.5 3.5l-2 17M4 9h16.5M3.5 15H20" />
  ),
  users: (
    <>
      <circle cx="9" cy="8" r="3.2" />
      <path d="M3.5 19.5c.4-3.3 2.7-5.3 5.5-5.3s5.1 2 5.5 5.3" />
      <path d="M15.5 5.3a3.2 3.2 0 0 1 0 6.2M17 14.6c2.1.5 3.5 2.3 3.8 4.9" />
    </>
  ),
  trophy: (
    <>
      <path d="M7 4h10v4.5a5 5 0 0 1-10 0V4Z" />
      <path d="M7 6H4v1.5A3 3 0 0 0 7 10.5M17 6h3v1.5a3 3 0 0 1-3 3" />
      <path d="M12 13.5V17M8.5 20h7M10 17h4v3h-4Z" />
    </>
  ),
  blocks: (
    <>
      <rect x="3.5" y="3.5" width="7.5" height="7.5" rx="1.8" />
      <rect x="13" y="3.5" width="7.5" height="7.5" rx="1.8" />
      <rect x="8.25" y="13" width="7.5" height="7.5" rx="1.8" />
    </>
  ),
  'book-open': (
    <>
      <path d="M12 6.5C10 5.2 7.5 4.8 4 5v12.5c3.5-.2 6-.2 8 1.5 2-1.7 4.5-1.7 8-1.5V5c-3.5-.2-6 .2-8 1.5Z" />
      <path d="M12 6.5V19" />
    </>
  ),
  globe: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M3.5 12h17M12 3.5c2.4 2.3 3.6 5.1 3.6 8.5s-1.2 6.2-3.6 8.5c-2.4-2.3-3.6-5.1-3.6-8.5S9.6 5.8 12 3.5Z" />
    </>
  ),
  briefcase: (
    <>
      <rect x="3.5" y="7.5" width="17" height="12" rx="2.5" />
      <path d="M9 7.5V6a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v1.5M3.5 12.5h17M12 12.5v2" />
    </>
  ),
  'credit-card': (
    <>
      <rect x="3" y="5.5" width="18" height="13" rx="2.5" />
      <path d="M3 9.75h18M6.5 14.75h3.5" />
    </>
  ),
  partners: (
    <>
      <circle cx="9" cy="12" r="5.5" />
      <circle cx="15" cy="12" r="5.5" />
    </>
  ),
  notebook: (
    <>
      <rect x="5" y="3.5" width="14" height="17" rx="2.5" />
      <path d="M9 3.5v17M12.5 8.5h3.5M12.5 12.5h3.5" />
    </>
  ),
  paste: (
    <>
      <rect x="6" y="4" width="12" height="16" rx="2.2" />
      <path d="M9 4.5V3.5h6v1M9.5 9.5h5M9.5 13h5M9.5 16.5h3" />
    </>
  ),
  search: (
    <>
      <circle cx="10.5" cy="10.5" r="6.25" />
      <path d="M15.1 15.1 20.5 20.5" />
    </>
  ),
  settings: (
    <>
      <path d="M4 7h8.5M17.5 7H20M4 17h2.5M11.5 17H20" />
      <circle cx="15" cy="7" r="2.2" />
      <circle cx="9" cy="17" r="2.2" />
    </>
  ),
  help: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M9.7 9.3a2.45 2.45 0 1 1 3.5 2.25c-.85.45-1.2 1-1.2 1.85" />
      <circle cx="12" cy="16.6" r=".95" fill="currentColor" stroke="none" />
    </>
  ),
  'arrow-right': (
    <path d="M4.5 12h15M13.5 6l6 6-6 6" />
  ),
  server: (
    <>
      <rect x="3.5" y="4" width="17" height="7" rx="2" />
      <rect x="3.5" y="13" width="17" height="7" rx="2" />
      <circle cx="7.5" cy="7.5" r=".8" fill="currentColor" stroke="none" />
      <circle cx="7.5" cy="16.5" r=".8" fill="currentColor" stroke="none" />
      <path d="M11 7.5h5.5M11 16.5h5.5" />
    </>
  ),
  'trend-up': (
    <>
      <path d="M4 16l5-5 3.5 3.5L20 7" />
      <path d="M15 7h5v5" />
    </>
  ),
  'trend-down': (
    <>
      <path d="M4 8l5 5 3.5-3.5L20 17" />
      <path d="M15 17h5v-5" />
    </>
  ),
  'trend-steady': <path d="M4 12h16" />,
  bell: (
    <>
      <path d="M18 8.5a6 6 0 0 0-12 0c0 4-1.5 5.2-2.2 6.2-.3.4 0 1 .5 1h15.4c.5 0 .8-.6.5-1-.7-1-2.2-2.2-2.2-6.2Z" />
      <path d="M9.8 19a2.4 2.4 0 0 0 4.4 0" />
    </>
  ),
  addons: (
    <>
      <rect x="4" y="4" width="16" height="6" rx="2" />
      <rect x="4" y="14" width="10" height="6" rx="2" />
      <path d="M17.5 14v6M14.5 17h6" />
    </>
  ),
  film: (
    <>
      <rect x="3" y="5" width="18" height="14" rx="3" />
      <path d="M10 9.5l5 2.5-5 2.5v-5Z" />
    </>
  ),
  check: <path d="M5 12.5l4.2 4L19 7" />,
  x: <path d="M6 6l12 12M18 6L6 18" />,
  upload: (
    <>
      <path d="M12 16V4" />
      <path d="M7 9l5-5 5 5" />
      <path d="M4 20h16" />
    </>
  ),
  download: (
    <>
      <path d="M12 4v12" />
      <path d="M7 11l5 5 5-5" />
      <path d="M4 20h16" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="8" />
      <path d="M12 7.5V12l3 2" />
    </>
  ),
  trash: (
    <>
      <path d="M4 7h16" />
      <path d="M9 7V5h6v2" />
      <path d="M6.5 7l.8 12h9.4l.8-12" />
      <path d="M10 11v5M14 11v5" />
    </>
  ),
  refresh: (
    <>
      <path d="M20 11a8 8 0 1 0-2.3 6.1" />
      <path d="M20 5v6h-6" />
    </>
  ),
}

type Props = {
  name: IconName
  size?: number
  className?: string
}

/** Decorative line icon. Any visible text beside it carries the label. */
export default function Icon({ name, size = 20, className }: Props) {
  return (
    <svg
      aria-hidden="true"
      className={className ? `icon ${className}` : 'icon'}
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
      {ICONS[name]}
    </svg>
  )
}
