import { toggleTheme, useTheme } from '../lib/theme'

/** One tap flips dark and light. The choice is saved for next visit. */
export default function ThemeToggle({ className = '' }: { className?: string }) {
  const { theme } = useTheme()
  const next = theme === 'dark' ? 'light' : 'dark'
  const label = `Switch to ${next} theme`
  return (
    <button
      aria-label={label}
      className={`nx-icon-tile nx-theme-toggle${className ? ` ${className}` : ''}`}
      data-theme-current={theme}
      onClick={() => toggleTheme()}
      title={label}
      type="button"
    >
      {theme === 'dark' ? (
        <svg
          aria-hidden="true"
          fill="none"
          focusable="false"
          height={17}
          stroke="currentColor"
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth={1.7}
          viewBox="0 0 24 24"
          width={17}
        >
          <circle cx="12" cy="12" r="4.2" />
          <path d="M12 2.6v2.1M12 19.3v2.1M4.4 4.4l1.5 1.5M18.1 18.1l1.5 1.5M2.6 12h2.1M19.3 12h2.1M4.4 19.6l1.5-1.5M18.1 5.9l1.5-1.5" />
        </svg>
      ) : (
        <svg
          aria-hidden="true"
          fill="none"
          focusable="false"
          height={17}
          stroke="currentColor"
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth={1.7}
          viewBox="0 0 24 24"
          width={17}
        >
          <path d="M20.4 14.4A8.4 8.4 0 0 1 9.6 3.6a8.4 8.4 0 1 0 10.8 10.8Z" />
        </svg>
      )}
    </button>
  )
}
