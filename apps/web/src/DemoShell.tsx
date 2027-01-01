import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { AppLayout } from './Workspace'
import { AuthContext, type AuthContextValue } from './lib/auth'
import {
  DEMO_PATH,
  dismissRolePrompt as dismissRolePromptRequest,
  signOut as signOutRequest,
  updateAccountName,
  updateAccountPersonality,
  updateAccountRole,
  updateAccountTimezone,
  type AccountRole,
  type AuthSession,
  type AuthUser,
} from './lib/api'
import { activateDemo, getDemoUser } from './lib/demoClient'
import { initTheme } from './lib/theme'

const DEMO_BASE = DEMO_PATH

/**
 * Lazy entry for the public /demo route. It turns on the in-memory API,
 * provides a local session without asks of AuthGate, and keeps every internal
 * link inside /demo. Shared pages keep their real paths in React Router props,
 * so the DOM href is rewritten for copy/open-in-new-tab and clicks are routed
 * here before React Router can follow the original path.
 */
export default function DemoShell() {
  const navigate = useNavigate()
  const [user, setUser] = useState<AuthUser>(() => {
    activateDemo()
    // The demo keeps its own saved theme, so re-read it now the scope is set.
    initTheme()
    return getDemoUser()
  })

  const signOut = useCallback(async () => {
    try {
      await signOutRequest()
    } catch {
      // A demo sign-out is a local no-op.
    }
  }, [])

  const updateName = useCallback(async (name: string) => {
    setUser(await updateAccountName(name))
  }, [])

  const updatePersonality = useCallback(async (personality: string) => {
    setUser(await updateAccountPersonality(personality))
  }, [])

  const updateTimezone = useCallback(async (timezone: string) => {
    setUser(await updateAccountTimezone(timezone))
  }, [])

  const updateRole = useCallback(async (role: AccountRole) => {
    setUser(await updateAccountRole(role))
  }, [])

  const dismissRolePrompt = useCallback(async () => {
    setUser(await dismissRolePromptRequest())
  }, [])

  const session = useMemo<AuthSession>(
    () => ({
      auth_required: false,
      local: true,
      setup_required: false,
      user,
      token: null,
    }),
    [user],
  )

  const value = useMemo<AuthContextValue>(
    () => ({
      session,
      signOut,
      updateName,
      updatePersonality,
      updateTimezone,
      updateRole,
      dismissRolePrompt,
    }),
    [
      session,
      signOut,
      updateName,
      updatePersonality,
      updateTimezone,
      updateRole,
      dismissRolePrompt,
    ],
  )

  useEffect(() => {
    const demoPath = (pathname: string) =>
      pathname === '/'
        ? DEMO_BASE
        : `${DEMO_BASE}${pathname.startsWith('/') ? '' : '/'}${pathname}`

    const rewriteLink = (anchor: HTMLAnchorElement) => {
      if (anchor.hasAttribute('download')) {
        return
      }
      const raw = anchor.getAttribute('href')
      if (
        !raw ||
        raw.startsWith('#') ||
        raw.startsWith('mailto:') ||
        raw.startsWith('tel:') ||
        raw.startsWith('javascript:')
      ) {
        return
      }
      let url: URL
      try {
        url = new URL(raw, window.location.origin)
      } catch {
        return
      }
      if (url.origin !== window.location.origin) {
        return
      }
      if (url.pathname === DEMO_BASE || url.pathname.startsWith(`${DEMO_BASE}/`)) {
        // Already rewritten by us, or built with the demo base path.
        return
      }
      if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/s/')) {
        return
      }
      const next = `${demoPath(url.pathname)}${url.search}${url.hash}`
      // Remember the original target for the click handler. React Router's
      // <Link> still holds the real path in its props.
      anchor.dataset.demoHref = `${url.pathname}${url.search}${url.hash}`
      anchor.setAttribute('href', next)
    }

    const rewriteLinks = (root: ParentNode) => {
      if (root instanceof HTMLAnchorElement && root.hasAttribute('href')) {
        rewriteLink(root)
      }
      root.querySelectorAll?.('a[href]').forEach((anchor) => {
        if (anchor instanceof HTMLAnchorElement) {
          rewriteLink(anchor)
        }
      })
    }

    rewriteLinks(document.body)
    const observer = new MutationObserver((records) => {
      for (const record of records) {
        if (record.type === 'attributes') {
          if (record.target instanceof HTMLAnchorElement) {
            rewriteLink(record.target)
          }
          continue
        }
        record.addedNodes.forEach((node) => {
          if (node instanceof Element) {
            rewriteLinks(node)
          }
        })
      }
    })
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['href'],
    })

    const onClick = (event: MouseEvent) => {
      if (
        event.defaultPrevented ||
        event.button !== 0 ||
        event.metaKey ||
        event.ctrlKey ||
        event.shiftKey ||
        event.altKey
      ) {
        return
      }
      const target = event.target
      if (!(target instanceof Element)) {
        return
      }
      const anchor = target.closest('a')
      if (!(anchor instanceof HTMLAnchorElement)) {
        return
      }
      if (anchor.hasAttribute('download')) {
        return
      }
      const targetAttr = anchor.getAttribute('target')
      if (targetAttr && targetAttr !== '_self') {
        return
      }
      const href = anchor.dataset.demoHref ?? anchor.getAttribute('href')
      if (
        !href ||
        href.startsWith('#') ||
        href.startsWith('mailto:') ||
        href.startsWith('tel:') ||
        href.startsWith('javascript:')
      ) {
        return
      }
      let url: URL
      try {
        url = new URL(href, window.location.origin)
      } catch {
        return
      }
      if (url.origin !== window.location.origin) {
        return
      }
      if (url.pathname === DEMO_BASE || url.pathname.startsWith(`${DEMO_BASE}/`)) {
        return
      }
      if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/s/')) {
        return
      }
      // Keep the whole visit under /demo even for links inside shared pages
      // that still point at /calls, /conversations/conv-1 and the like.
      event.preventDefault()
      event.stopPropagation()
      navigate(`${demoPath(url.pathname)}${url.search}${url.hash}`)
    }
    document.addEventListener('click', onClick, true)
    return () => {
      observer.disconnect()
      document.removeEventListener('click', onClick, true)
    }
  }, [navigate])

  return (
    <AuthContext.Provider value={value}>
      <AppLayout basePath={DEMO_BASE} demo />
    </AuthContext.Provider>
  )
}
