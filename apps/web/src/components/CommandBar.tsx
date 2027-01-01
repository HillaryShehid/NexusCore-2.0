import { useEffect, useRef, useState } from 'react'
import { Link, NavLink } from 'react-router-dom'
import Icon from './Icon'
import ThemeToggle from './ThemeToggle'
import type { AuthSession } from '../lib/api'
import type { ModelSummary } from '../lib/useModelStatus'
import { supportsViewTransition, withBase } from '../lib/paths'
import { useOrbState } from '../lib/orbState'

type Props = {
  basePath: string
  demo: boolean
  model: ModelSummary
  session: AuthSession
  signOut: () => Promise<void>
  onOpenPalette: () => void
  onOrb: () => void
  chatHome: boolean
  pageLabel: string
}

/** The one top bar: orb, command input, status/demo pill, avatar. */
export default function CommandBar({
  basePath,
  demo,
  model,
  session,
  signOut,
  onOpenPalette,
  onOrb,
  chatHome,
  pageLabel,
}: Props) {
  const orb = useOrbState()
  const [menuOpen, setMenuOpen] = useState(false)
  const [noticesOpen, setNoticesOpen] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)
  const noticeRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const displayName = session.user?.display_name?.trim() || 'Local owner'
  const initial = displayName.charAt(0).toUpperCase() || 'N'
  const hasAccount = Boolean(session.auth_required && session.user)

  useEffect(() => {
    if (!menuOpen && !noticesOpen) {
      return
    }
    const onPointer = (event: MouseEvent) => {
      if (!(event.target instanceof Node)) return
      if (menuOpen && !menuRef.current?.contains(event.target)) {
        setMenuOpen(false)
      }
      if (noticesOpen && !noticeRef.current?.contains(event.target)) {
        setNoticesOpen(false)
      }
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMenuOpen(false)
        setNoticesOpen(false)
        buttonRef.current?.focus()
      }
    }
    document.addEventListener('mousedown', onPointer)
    window.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onPointer)
      window.removeEventListener('keydown', onKey)
    }
  }, [menuOpen, noticesOpen])

  return (
    <header className="nx-command" data-tour="command">
      <NavLink
        aria-label="NexusCore home"
        className="brand nx-top-brand"
        end
        to={withBase('/', basePath)}
        viewTransition={supportsViewTransition()}
      >
        <span aria-hidden="true" className="brand-mark">
          <span />
        </span>
        <span className="brand-text">
          <span className="brand-name">NexusCore</span>
          <span className="brand-sub">Your private workspace</span>
        </span>
      </NavLink>

      <button
        aria-label="Nexus assistant"
        className="nx-orb"
        data-state={orb.state}
        data-tour="nexus"
        onClick={onOrb}
        title={`${orb.title} ${chatHome ? 'Focus the chat box' : 'Open Nexus assistant'}`}
        type="button"
      >
        <span aria-hidden="true" className="nx-orb-rings">
          <span />
          <span />
          <span />
        </span>
        <span aria-hidden="true" className="nx-orb-core" />
      </button>

      <nav aria-label="Breadcrumb" className="nx-breadcrumb">
        <span className="nx-breadcrumb-root">NexusCore</span>
        <span aria-hidden="true" className="nx-breadcrumb-sep">
          /
        </span>
        <span className="nx-breadcrumb-current">{pageLabel}</span>
      </nav>

      <button
        aria-label="Open command palette"
        className="nx-command-trigger"
        onClick={onOpenPalette}
        type="button"
      >
        <span aria-hidden="true" className="nx-command-icon">
          <Icon name="search" size={17} />
        </span>
        <span className="nx-command-text">Search…</span>
        <kbd className="nx-kbd">⌘K</kbd>
      </button>

      <div
        className="nx-command-right"
        onKeyDown={(event) => {
          if (!menuOpen) return
          if (event.key === 'Escape') {
            event.preventDefault()
            setMenuOpen(false)
            buttonRef.current?.focus()
            return
          }
          if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
          const items = Array.from(
            menuRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [],
          )
          if (items.length === 0) return
          event.preventDefault()
          const current = items.indexOf(document.activeElement as HTMLElement)
          const step = event.key === 'ArrowDown' ? 1 : -1
          const next = (current + step + items.length) % items.length
          items[current === -1 && step === -1 ? items.length - 1 : next]?.focus()
        }}
      >
        {demo && (
          <span className="demo-pill" title="Demo — sample data">
            <span className="demo-pill-long">Demo — sample data</span>
            <span aria-hidden="true" className="demo-pill-short">
              Demo
            </span>
          </span>
        )}
        <ThemeToggle />
        <div className="nx-notice-wrap" ref={noticeRef}>
          <button
            aria-expanded={noticesOpen}
            aria-haspopup="dialog"
            aria-label="Notices"
            className="nx-icon-tile nx-notice-trigger"
            onClick={() => setNoticesOpen((value) => !value)}
            title="Notices"
            type="button"
          >
            <Icon name="bell" size={17} />
            {!model.live && <span aria-hidden="true" className="nx-notice-dot" />}
          </button>
          {noticesOpen && (
            <div aria-label="Notices" className="nx-notice-pop" role="dialog">
              <p className="nx-notice-title">Notices</p>
              <p className="nx-notice-line">
                <span className={`dot ${model.live ? 'dot-live' : 'dot-idle'}`} />
                {model.label}
              </p>
              <p className="nx-notice-detail">{model.detail}</p>
              <Link
                className="nx-account-item"
                onClick={() => setNoticesOpen(false)}
                to={withBase('/help', basePath)}
              >
                System status in Help
              </Link>
            </div>
          )}
        </div>

        <span
          className="nx-status-pill"
          title={model.detail}
        >
          <span className={`dot ${model.live ? 'dot-live' : 'dot-idle'}`} />
          <span className="nx-status-text">{model.label}</span>
        </span>

        {hasAccount ? (
          <div className="nx-account" ref={menuRef}>
            <button
              aria-expanded={menuOpen}
              aria-haspopup="menu"
              aria-label="Account menu"
              className="nx-avatar-button"
              onClick={() => setMenuOpen((value) => !value)}
              ref={buttonRef}
              title={`${displayName}${session.user?.email ? ` · ${session.user.email}` : ''}`}
              type="button"
            >
              <span className="avatar">{initial}</span>
            </button>
            {menuOpen && (
              <div aria-label="Account menu" className="nx-account-menu" role="menu">
                <div className="nx-account-head">
                  <strong>{displayName}</strong>
                  {session.user?.email && <span>{session.user.email}</span>}
                </div>
                <Link
                  className="nx-account-item"
                  onClick={() => setMenuOpen(false)}
                  role="menuitem"
                  to={withBase('/settings', basePath)}
                >
                  Settings
                </Link>
                <Link
                  className="nx-account-item"
                  onClick={() => setMenuOpen(false)}
                  role="menuitem"
                  to={withBase('/help', basePath)}
                >
                  Help
                </Link>
                <button
                  className="nx-account-item nx-account-signout"
                  onClick={() => {
                    setMenuOpen(false)
                    void signOut()
                  }}
                  role="menuitem"
                  type="button"
                >
                  Sign out
                </button>
              </div>
            )}
          </div>
        ) : (
          <div
            aria-label={`NexusCore workspace: ${displayName}`}
            className="avatar"
            title={session.user?.email ? `${displayName} · ${session.user.email}` : displayName}
          >
            {initial}
          </div>
        )}
      </div>
    </header>
  )
}
