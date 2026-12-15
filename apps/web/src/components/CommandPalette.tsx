import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useLocation, useNavigate } from 'react-router-dom'
import Icon, { type IconName } from './Icon'
import { useTour } from './AppTour'
import { chatPage, livePages } from '../pages/destinations'
import { askNexus, requestNewChat } from '../lib/nexusBus'
import { supportsViewTransition, withBase } from '../lib/paths'
import { useAuth } from '../lib/auth'

type CommandItem = {
  id: string
  section: string
  label: string
  hint: string
  icon: IconName
  run: () => void
}

type Props = {
  open: boolean
  onClose: () => void
  basePath?: string
}

/** One palette for page jumps, quick actions and asking Nexus. */
export default function CommandPalette({ open, onClose, basePath = '' }: Props) {
  const navigate = useNavigate()
  const location = useLocation()
  const { startTour } = useTour()
  const { session } = useAuth()
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const returnFocusRef = useRef<HTMLElement | null>(null)
  const displayName = session.user?.display_name?.trim() || 'there'
  const firstName = displayName.split(' ')[0]

  const go = (path: string) => {
    onClose()
    const target = withBase(path, basePath)
    if (supportsViewTransition()) {
      navigate(target, { viewTransition: true })
    } else {
      navigate(target)
    }
  }

  const commands = useMemo<CommandItem[]>(() => {
    const pages: CommandItem[] = [chatPage, ...livePages].map((page) => ({
      id: `page-${page.path}`,
      section: 'Pages',
      label: page.label,
      hint: page.description,
      icon: page.icon,
      run: () => go(page.path),
    }))
    const actions: CommandItem[] = [
      {
        id: 'action-new-chat',
        section: 'Quick actions',
        label: 'New chat',
        hint: 'Clear the talk and start a fresh conversation',
        icon: 'nexus',
        run: () => {
          onClose()
          requestNewChat()
          go('/')
        },
      },
      {
        id: 'action-find',
        section: 'Quick actions',
        label: 'Search saved records',
        hint: 'Open Finder across chats, notes, goals and payments',
        icon: 'search',
        run: () => go('/finder'),
      },
      {
        id: 'action-email',
        section: 'Quick actions',
        label: 'Write an email',
        hint: 'Open Email and draft with Nexus',
        icon: 'mail',
        run: () => go('/email'),
      },
      {
        id: 'action-call',
        section: 'Quick actions',
        label: 'Log a call',
        hint: 'Open Calls and record a business call',
        icon: 'phone',
        run: () => go('/calls'),
      },
      {
        id: 'action-websites',
        section: 'Quick actions',
        label: 'Build a website',
        hint: 'Open Websites and describe the site you want',
        icon: 'globe',
        run: () => go('/websites'),
      },
      {
        id: 'action-tour',
        section: 'Quick actions',
        label: 'Take the tour',
        hint: 'Walk through the new layout in 8 quick stops',
        icon: 'help',
        run: () => {
          onClose()
          startTour()
        },
      },
    ]
    return [...pages, ...actions]
  }, [basePath, onClose, startTour]) // eslint-disable-line react-hooks/exhaustive-deps

  const needle = query.trim().toLowerCase()
  const filtered = commands.filter((item) => {
    if (!needle) return true
    return (
      item.label.toLowerCase().includes(needle) ||
      item.hint.toLowerCase().includes(needle)
    )
  })
  const askItem: CommandItem | null = needle
    ? {
        id: 'ask-nexus',
        section: 'Ask Nexus',
        label: `Ask Nexus: “${query.trim()}”`,
        hint: `Send this to Nexus as ${firstName}`,
        icon: 'nexus',
        run: () => {
          onClose()
          askNexus(query)
          const localPath =
            basePath &&
            (location.pathname === basePath || location.pathname.startsWith(`${basePath}/`))
              ? location.pathname.slice(basePath.length) || '/'
              : location.pathname
          if (localPath !== '/') go('/')
        },
      }
    : null
  // Pages and actions come first so Enter on an exact page name jumps there;
  // Ask Nexus sits at the end as the fallback for a free-form question.
  const items = askItem ? [...filtered, askItem] : filtered

  useEffect(() => {
    if (!open) {
      return
    }
    returnFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    document.body.classList.add('nx-modal-open')
    setQuery('')
    setActive(0)
    const timer = window.setTimeout(() => inputRef.current?.focus(), 0)
    return () => {
      window.clearTimeout(timer)
      document.body.classList.remove('nx-modal-open')
      const target = returnFocusRef.current
      returnFocusRef.current = null
      if (target && document.contains(target)) target.focus()
    }
  }, [open])

  useEffect(() => {
    setActive(0)
  }, [query])

  useEffect(() => {
    if (!open) {
      return
    }
    const node = listRef.current?.querySelector<HTMLElement>('[aria-selected="true"]')
    node?.scrollIntoView?.({ block: 'nearest' })
  }, [active, open])

  if (!open) {
    return null
  }

  const sections: string[] = []
  for (const item of items) {
    if (!sections.includes(item.section)) sections.push(item.section)
  }

  const run = (item: CommandItem | undefined) => {
    if (!item) return
    item.run()
  }

  const onInputKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      onClose()
      return
    }
    if (event.key === 'Tab') {
      const focusable = Array.from(
        event.currentTarget.querySelectorAll<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
        ),
      )
      if (focusable.length === 0) return
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
      return
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActive((index) => (items.length === 0 ? 0 : (index + 1) % items.length))
      return
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActive((index) =>
        items.length === 0 ? 0 : (index - 1 + items.length) % items.length,
      )
      return
    }
    if (event.key === 'Enter') {
      const target = event.target as HTMLElement | null
      if (target?.tagName === 'INPUT') {
        event.preventDefault()
        run(items[active])
      }
    }
  }

  const panel = (
    <div
      className="nx-palette-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <section
        aria-label="Command palette"
        aria-modal="true"
        className="nx-palette"
        onKeyDown={onInputKeyDown}
        role="dialog"
      >
        <div className="nx-palette-input-row">
          <span aria-hidden="true" className="nx-palette-search-icon">
            <Icon name="search" size={19} />
          </span>
          <input
            aria-activedescendant={items[active] ? `nx-command-${items[active].id}` : undefined}
            aria-autocomplete="list"
            aria-controls="nx-command-list"
            aria-label="Search pages, actions or ask Nexus"
            className="nx-palette-input"
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Jump to a page, run an action, or ask Nexus…"
            ref={inputRef}
            role="combobox"
            aria-expanded="true"
            value={query}
          />
          <kbd className="nx-kbd">Esc</kbd>
        </div>

        <div
          aria-label="Commands"
          className="nx-palette-list"
          id="nx-command-list"
          ref={listRef}
          role="listbox"
        >
          {items.length === 0 ? (
            <p className="nx-palette-empty">
              No page or action matches “{query.trim()}”. Press Enter to ask Nexus
              instead.
            </p>
          ) : (
            sections.map((section) => (
              <div key={section} className="nx-palette-section">
                <p className="nx-palette-section-label">{section}</p>
                {items
                  .filter((item) => item.section === section)
                  .map((item) => {
                    const index = items.indexOf(item)
                    const selected = index === active
                    return (
                      <button
                        aria-selected={selected}
                        className={`nx-palette-item${selected ? ' is-active' : ''}`}
                        id={`nx-command-${item.id}`}
                        key={item.id}
                        onClick={() => run(item)}
                        onMouseEnter={() => setActive(index)}
                        role="option"
                        type="button"
                      >
                        <span aria-hidden="true" className="nx-palette-item-icon">
                          <Icon name={item.icon} size={18} />
                        </span>
                        <span className="nx-palette-item-copy">
                          <span className="nx-palette-item-label">{item.label}</span>
                          <span className="nx-palette-item-hint">{item.hint}</span>
                        </span>
                        <span aria-hidden="true" className="nx-palette-item-arrow">
                          <Icon name="arrow-right" size={15} />
                        </span>
                      </button>
                    )
                  })}
              </div>
            ))
          )}
        </div>

        <footer className="nx-palette-foot">
          <span>
            <kbd className="nx-kbd">↑</kbd>
            <kbd className="nx-kbd">↓</kbd> move
          </span>
          <span>
            <kbd className="nx-kbd">↵</kbd> open
          </span>
          <span>
            <kbd className="nx-kbd">Esc</kbd> close
          </span>
        </footer>
      </section>
    </div>
  )

  return createPortal(panel, document.body)
}
