import { Component, lazy, Suspense, useEffect, useState, type ReactNode } from 'react'
import { useReducedMotion } from '../lib/motion'
import { useOrbState, type OrbState } from '../lib/orbState'
import CoreOrb from './CoreOrb'
import LiteOrb from './LiteOrb'
import { useLiteMode } from '../lib/liteMode'

// Three.js stays in its own chunk. The CSS core paints first on chat home,
// then the original HoloCore loads after the first paint.
const HoloCore = lazy(() => import('./HoloCore'))

class CoreFallbackBoundary extends Component<
  { children: ReactNode; state: OrbState },
  { failed: boolean }
> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    return this.state.failed ? <CoreOrb state={this.props.state} /> : this.props.children
  }
}

/**
 * The original Nexus orb on the chat home. The static core is visible on the
 * first paint; the 3D plasma scene arrives in a later chunk. Reduced motion
 * still gets the same orb as one calm canvas frame, with no animation loop.
 * Lite mode keeps the static SVG orb and only tints it by state.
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
  const orb = useOrbState()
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
      aria-label={`Nexus orb: ${orb.label}. ${orb.detail}`}
      className={`nx-chat-core${className ? ` ${className}` : ''}`}
      data-lite={lite.effective ? 'true' : undefined}
      data-orb-state={orb.state}
      data-reduced-motion={reduced ? 'true' : undefined}
      data-testid={testId}
      role="img"
      title={orb.title}
    >
      {lite.effective ? (
        <LiteOrb state={orb.state} />
      ) : !afterPaint ? (
        <CoreOrb state={orb.state} />
      ) : (
        <Suspense fallback={<CoreOrb state={orb.state} />}>
          <CoreFallbackBoundary state={orb.state}>
            <HoloCore
              key={reduced ? 'still' : 'live'}
              state={orb.state}
              still={reduced}
            />
          </CoreFallbackBoundary>
        </Suspense>
      )}
      <span className="nx-orb-state-label" data-testid="orb-state-label">
        {orb.label}
      </span>
    </div>
  )
}
