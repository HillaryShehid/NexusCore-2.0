import { useLayoutEffect, useRef, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { animatePageIn, useReducedMotion } from '../lib/motion'

/** A short page fade. It never animates the chat message loop. */
export default function PageTransition({
  children,
  disabled = false,
}: {
  children: ReactNode
  /** Chat home stays on CSS only so its first load never fetches GSAP. */
  disabled?: boolean
}) {
  const { pathname } = useLocation()
  const reduced = useReducedMotion()
  const ref = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const node = ref.current
    if (!node || reduced || disabled) {
      return
    }
    // Start partly visible, not blank, while the fade runs.
    node.style.opacity = '0.7'
    let active = true

    void animatePageIn(node)
      .catch(() => undefined)
      .finally(() => {
        if (active) {
          node.style.opacity = ''
        }
      })

    return () => {
      active = false
      node.style.opacity = ''
    }
  }, [pathname, reduced, disabled])

  return (
    <div className="page-transition" ref={ref}>
      {children}
    </div>
  )
}
