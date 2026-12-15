import { useEffect, useState } from 'react'
import { useReducedMotion } from '../lib/motion'

/**
 * The small Nexus orb on the chat home. It is pure CSS and DOM: no canvas,
 * no three.js, and no work when the tab is hidden or motion is reduced.
 */
export default function ChatOrb() {
  const reduced = useReducedMotion()
  const [paused, setPaused] = useState(
    () => typeof document !== 'undefined' && document.visibilityState === 'hidden',
  )

  useEffect(() => {
    const update = () => setPaused(document.visibilityState === 'hidden')
    document.addEventListener('visibilitychange', update)
    update()
    return () => document.removeEventListener('visibilitychange', update)
  }, [])

  return (
    <div
      aria-hidden="true"
      className="nx-chat-orb"
      data-paused={paused ? 'true' : undefined}
      data-reduced-motion={reduced ? 'true' : undefined}
      data-testid="nexus-orb"
    >
      <div className="nx-chat-orb-body">
        <span className="nx-chat-orb-halo" />
        <span className="nx-chat-orb-ring nx-chat-orb-ring-a" />
        <span className="nx-chat-orb-ring nx-chat-orb-ring-b" />
        <span className="nx-chat-orb-ring nx-chat-orb-ring-c" />
        <span className="nx-chat-orb-nucleus" />
        <span className="nx-chat-orb-particle nx-chat-orb-particle-a" />
        <span className="nx-chat-orb-particle nx-chat-orb-particle-b" />
        <span className="nx-chat-orb-particle nx-chat-orb-particle-c" />
      </div>
    </div>
  )
}
