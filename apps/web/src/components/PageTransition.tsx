import { useLayoutEffect, useRef, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { animatePageIn, useReducedMotion } from '../lib/motion'

/** A short page fade. It never animates the chat message loop. */
export default function PageTransition({ children }: { children: ReactNode }) {
  const { pathname } = useLocation()
  const reduced = useReducedMotion()
  const ref = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const node = ref.current
    if (!node || reduced) {
      return
    }
    // Start partly visible, not blank, while the GSAP chunk loads.
    node.style.opacity = '0.7'
    let active = true

    void animatePageIn(node).catch(() => {
      if (active) {
        node.style.opacity = ''
      }
    })

    return () => {
      active = false
      node.style.opacity = ''
    }
  }, [pathname, reduced])

  return (
    <div className="page-transition" ref={ref}>
      {children}
    </div>
  )
}
