import { useLayoutEffect, useRef, type ReactNode } from 'react'
import { revealOnScroll, useReducedMotion } from '../lib/motion'

/**
 * Scroll-triggered reveal for a chart section. With reduced motion on, this is
 * a plain div: no opacity change, no transform and no animated wrapper.
 */
export default function Reveal({
  children,
  className,
}: {
  children: ReactNode
  className?: string
}) {
  const ref = useRef<HTMLDivElement>(null)
  const reduced = useReducedMotion()

  useLayoutEffect(() => {
    const node = ref.current
    if (!node || reduced) {
      return
    }
    node.style.opacity = '0'
    node.style.transform = 'translateY(16px)'
    let cancelled = false
    let stop: (() => void) | undefined

    void revealOnScroll(node)
      .then((cleanup) => {
        if (cancelled) {
          cleanup()
        } else {
          stop = cleanup
        }
      })
      .catch(() => {
        node.style.opacity = ''
        node.style.transform = ''
      })

    return () => {
      cancelled = true
      stop?.()
      node.style.opacity = ''
      node.style.transform = ''
    }
  }, [reduced])

  return (
    <div
      className={className}
      data-motion={reduced ? undefined : 'reveal'}
      ref={ref}
    >
      {children}
    </div>
  )
}
