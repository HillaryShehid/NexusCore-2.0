import { Component, lazy, Suspense, useEffect, useState, type ReactNode } from 'react'
import { useReducedMotion } from '../lib/motion'
import CoreOrb from './CoreOrb'
import LiteOrb from './LiteOrb'
import { useLiteMode } from '../lib/liteMode'

// Three.js stays in its own chunk. The CSS core paints first on chat home,
// then the original HoloCore loads after the first paint.
const HoloCore = lazy(() => import('./HoloCore'))

class CoreFallbackBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    return this.state.failed ? <CoreOrb /> : this.props.children
  }
}

/**
 * The original Nexus orb on the chat home. The static core is visible on the
 * first paint; the 3D plasma scene arrives in a later chunk. Reduced motion
 * still gets the same orb as one calm canvas frame, with no animation loop.
 */
export default function ChatCore({
  className = '',
  testId = 'nexus-orb',
}: {
  className?: string
  testId?: string
} = {}) {
  const reduced = useReducedMotion()
  const lite = useLiteMode()
  const [afterPaint, setAfterPaint] = useState(false)

  useEffect(() => {
    if (lite.effective) return
    if (typeof requestAnimationFrame !== 'function') {
      setAfterPaint(true)
      return
    }
    let secondFrame = 0
    const firstFrame = requestAnimationFrame(() => {
      secondFrame = requestAnimationFrame(() => setAfterPaint(true))
    })
    return () => {
      cancelAnimationFrame(firstFrame)
      cancelAnimationFrame(secondFrame)
    }
  }, [lite.effective])

  return (
    <div
      aria-hidden="true"
      className={`nx-chat-core${className ? ` ${className}` : ''}`}
      data-lite={lite.effective ? 'true' : undefined}
      data-reduced-motion={reduced ? 'true' : undefined}
      data-testid={testId}
    >
      {lite.effective ? (
        <LiteOrb />
      ) : !afterPaint ? (
        <CoreOrb />
      ) : (
        <Suspense fallback={<CoreOrb />}>
          <CoreFallbackBoundary>
            <HoloCore key={reduced ? 'still' : 'live'} still={reduced} />
          </CoreFallbackBoundary>
        </Suspense>
      )}
    </div>
  )
}
