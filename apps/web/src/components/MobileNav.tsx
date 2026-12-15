import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { NavLink } from 'react-router-dom'
import Icon from './Icon'
import { moreGroups, mobilePages, type PageDef } from '../pages/destinations'
import { supportsViewTransition, withBase } from '../lib/paths'

type Props = {
  basePath?: string
}

function tabClass(isActive: boolean): string {
  return `nx-tab${isActive ? ' nx-tab-active' : ''}`
}

/** Phone navigation: five everyday tabs plus a sheet with every other page. */
export default function MobileNav({ basePath = '' }: Props) {
  const [moreOpen, setMoreOpen] = useState(false)
  const sheetRef = useRef<HTMLElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const returnFocusRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    if (!moreOpen) {
      return
    }
    returnFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    document.body.classList.add('nx-modal-open')
    closeRef.current?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        setMoreOpen(false)
        return
      }
      if (event.key === 'Tab') {
        const focusable = Array.from(
          sheetRef.current?.querySelectorAll<HTMLElement>(
            'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
          ) ?? [],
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
      }
    }
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.classList.remove('nx-modal-open')
      const target = returnFocusRef.current
      returnFocusRef.current = null
      if (target && document.contains(target)) target.focus()
    }
  }, [moreOpen])

  const link = (page: PageDef) => (
    <NavLink
      aria-label={page.label}
      className={({ isActive }) => tabClass(isActive)}
      end={page.path === '/'}
      key={page.path}
      onClick={() => setMoreOpen(false)}
      to={withBase(page.path, basePath)}
      viewTransition={supportsViewTransition()}
    >
      <span aria-hidden="true" className="nav-icon">
        <Icon name={page.icon} size={21} />
      </span>
      <span className="nx-tab-label">{page.label}</span>
    </NavLink>
  )

  return (
    <>
      <nav aria-label="Mobile navigation" className="nx-tabbar" data-tour="rail">
        {mobilePages.map(link)}
        <button
          aria-expanded={moreOpen}
          aria-haspopup="dialog"
          aria-label="More pages"
          className="nx-tab nx-tab-more"
          onClick={() => setMoreOpen(true)}
          type="button"
        >
          <span aria-hidden="true" className="nav-icon">
            <Icon name="blocks" size={21} />
          </span>
          <span className="nx-tab-label">More</span>
        </button>
      </nav>

      {moreOpen &&
        createPortal(
          <div
            className="nx-sheet-backdrop"
            onMouseDown={(event) => {
              if (event.target === event.currentTarget) setMoreOpen(false)
            }}
          >
            <section
              aria-labelledby="nx-more-title"
              aria-modal="true"
              className="nx-sheet"
              ref={sheetRef}
              role="dialog"
              tabIndex={-1}
            >
              <header className="nx-sheet-head">
                <div>
                  <p className="eyebrow">Navigate</p>
                  <h2 id="nx-more-title">All pages</h2>
                </div>
                <button
                  aria-label="Close more pages"
                  className="nx-icon-button"
                  onClick={() => setMoreOpen(false)}
                  ref={closeRef}
                  type="button"
                >
                  Close
                </button>
              </header>
              <div className="nx-sheet-groups">
                {moreGroups.map((group) => (
                  <div className="nx-sheet-group" key={group.label}>
                    <p className="nx-sheet-label">{group.label}</p>
                    <div className="nx-sheet-grid">
                      {group.items.map((page) => (
                        <NavLink
                          aria-label={page.label}
                          className={({ isActive }) =>
                            `nx-sheet-link${isActive ? ' is-active' : ''}`
                          }
                          key={page.path}
                          onClick={() => setMoreOpen(false)}
                          to={withBase(page.path, basePath)}
                        >
                          <span aria-hidden="true" className="nx-sheet-icon">
                            <Icon name={page.icon} size={18} />
                          </span>
                          <span>
                            <span className="nx-sheet-link-label">{page.label}</span>
                            <span className="nx-sheet-link-desc">{page.description}</span>
                          </span>
                        </NavLink>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>,
          document.body,
        )}
    </>
  )
}
