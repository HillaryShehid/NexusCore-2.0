import { useId } from 'react'

/**
 * A light static orb for lite mode. It uses the same teal and violet palette
 * and the same box as the live orb, but it is one SVG with no animation loop
 * and no WebGL chunk.
 */
function LiteOrb({ className = '' }: { className?: string }) {
  const rawId = useId()
  const id = rawId.replace(/[^a-zA-Z0-9_-]/g, '')
  const halo = `${id}-halo`
  const core = `${id}-core`
  const violet = `${id}-violet`

  return (
    <div aria-hidden="true" className={`core-orb core-orb-lite ${className}`.trim()}>
      <div className="core-orb-body">
        <svg
          className="lite-orb-svg"
          data-testid="lite-orb"
          focusable="false"
          role="presentation"
          viewBox="0 0 200 200"
          xmlns="http://www.w3.org/2000/svg"
        >
          <defs>
            <radialGradient id={halo} cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#5ff0d3" stopOpacity="0.34" />
              <stop offset="55%" stopColor="#7ad4f4" stopOpacity="0.12" />
              <stop offset="100%" stopColor="#7ad4f4" stopOpacity="0" />
            </radialGradient>
            <radialGradient id={core} cx="36%" cy="32%" r="70%">
              <stop offset="0%" stopColor="#eafffa" />
              <stop offset="34%" stopColor="#5ff0d3" />
              <stop offset="68%" stopColor="#1b7a76" />
              <stop offset="100%" stopColor="#0a1a1e" />
            </radialGradient>
            <radialGradient id={violet} cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#c7bcff" />
              <stop offset="100%" stopColor="#8b7cf6" stopOpacity="0.2" />
            </radialGradient>
          </defs>
          <circle cx="100" cy="100" fill={`url(#${halo})`} r="96" />
          <g fill="none" strokeLinecap="round">
            <ellipse
              cx="100"
              cy="100"
              rx="80"
              ry="32"
              stroke="#5ff0d3"
              strokeOpacity="0.4"
              strokeWidth="1.2"
              transform="rotate(-18 100 100)"
            />
            <ellipse
              cx="100"
              cy="100"
              rx="86"
              ry="30"
              stroke="#7ad4f4"
              strokeOpacity="0.42"
              strokeWidth="1.2"
              transform="rotate(46 100 100)"
            />
            <ellipse
              cx="100"
              cy="100"
              rx="30"
              ry="82"
              stroke="#5ff0d3"
              strokeOpacity="0.26"
              strokeWidth="1.2"
              transform="rotate(24 100 100)"
            />
            <circle cx="100" cy="100" r="62" stroke="#8fe6ff" strokeOpacity="0.22" strokeWidth="1" />
            <circle cx="100" cy="100" r="48" stroke="#8fe6ff" strokeOpacity="0.16" strokeWidth="1" />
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
