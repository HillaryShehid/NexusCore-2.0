import { useId } from 'react'
import type { OrbState } from '../lib/orbState'

/** Subtle static tints per state. Error is a soft amber, not a red alarm. */
export const LITE_ORB_TINTS: Record<
  OrbState,
  { core: string; edge: string; halo: string; violet: string; ring: string }
> = {
  idle: {
    core: '#ffb27a',
    edge: '#c96a2e',
    halo: '#ff9d5c',
    violet: '#d9f99d',
    ring: '#ff9d5c',
  },
  thinking: {
    core: '#ffd3a6',
    edge: '#d97330',
    halo: '#ffb27a',
    violet: '#ffcf9e',
    ring: '#ffb27a',
  },
  working: {
    core: '#d9f99d',
    edge: '#a7c76a',
    halo: '#d9f99d',
    violet: '#ffb27a',
    ring: '#d9f99d',
  },
  error: {
    core: '#f0d29a',
    edge: '#8c7040',
    halo: '#f2c97a',
    violet: '#c7a56a',
    ring: '#e7c98f',
  },
}

/**
 * A light static orb for lite mode. It uses the same palette family and the
 * same box as the live orb, hints at the shared state with a subtle tint, and
 * has no animation loop and no WebGL chunk.
 */
function LiteOrb({
  className = '',
  state = 'idle',
}: {
  className?: string
  state?: OrbState
}) {
  const rawId = useId()
  const id = rawId.replace(/[^a-zA-Z0-9_-]/g, '')
  const halo = `${id}-halo`
  const core = `${id}-core`
  const violet = `${id}-violet`
  const tint = LITE_ORB_TINTS[state]

  return (
    <div
      aria-hidden="true"
      className={`core-orb core-orb-lite${className ? ` ${className}` : ''}`}
      data-state={state}
    >
      <div className="core-orb-body">
        <svg
          className="lite-orb-svg"
          data-state={state}
          data-testid="lite-orb"
          focusable="false"
          role="presentation"
          viewBox="0 0 200 200"
          xmlns="http://www.w3.org/2000/svg"
        >
          <defs>
            <radialGradient id={halo} cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor={tint.halo} stopOpacity="0.34" />
              <stop offset="55%" stopColor={tint.violet} stopOpacity="0.12" />
              <stop offset="100%" stopColor={tint.violet} stopOpacity="0" />
            </radialGradient>
            <radialGradient id={core} cx="36%" cy="32%" r="70%">
              <stop offset="0%" stopColor="#eafffa" />
              <stop offset="34%" stopColor={tint.core} />
              <stop offset="68%" stopColor={tint.edge} />
              <stop offset="100%" stopColor="#0a1a1e" />
            </radialGradient>
            <radialGradient id={violet} cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor={tint.violet} />
              <stop offset="100%" stopColor={tint.violet} stopOpacity="0.2" />
            </radialGradient>
          </defs>
          <circle cx="100" cy="100" fill={`url(#${halo})`} r="96" />
          <g fill="none" strokeLinecap="round">
            <ellipse
              cx="100"
              cy="100"
              rx="80"
              ry="32"
              stroke={tint.ring}
              strokeOpacity="0.4"
              strokeWidth="1.2"
              transform="rotate(-18 100 100)"
            />
            <ellipse
              cx="100"
              cy="100"
              rx="86"
              ry="30"
              stroke={tint.violet}
              strokeOpacity="0.42"
              strokeWidth="1.2"
              transform="rotate(46 100 100)"
            />
            <ellipse
              cx="100"
              cy="100"
              rx="30"
              ry="82"
              stroke={tint.ring}
              strokeOpacity="0.26"
              strokeWidth="1.2"
              transform="rotate(24 100 100)"
            />
            <circle cx="100" cy="100" r="62" stroke="#ffb27a" strokeOpacity="0.22" strokeWidth="1" />
            <circle cx="100" cy="100" r="48" stroke="#ffb27a" strokeOpacity="0.16" strokeWidth="1" />
          </g>
          <circle cx="100" cy="100" fill={`url(#${core})`} r="28" />
          <circle cx="100" cy="100" fill="none" r="34" stroke="#9dfff0" strokeOpacity="0.35" strokeWidth="1.2" />
          <circle cx="62" cy="52" fill="#9dfff0" r="2.4" />
          <circle cx="156" cy="82" fill="#8bdcff" r="2.4" />
          <circle cx="120" cy="158" fill="#9dfff0" r="2" />
          <circle cx="166" cy="142" fill={`url(#${violet})`} r="4.2" />
        </svg>
      </div>
    </div>
  )
}

export default LiteOrb
