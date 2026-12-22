import { useEffect, useState } from 'react'
import { isLiteModeEffective } from '../lib/liteMode'

type Props = {
  value: number
  format: (value: number) => string
  duration?: number
  className?: string
}

function canAnimate(): boolean {
  if (import.meta.env.MODE === 'test') return false
  if (isLiteModeEffective()) return false
  if (typeof window === 'undefined') return false
  if (typeof window.requestAnimationFrame !== 'function') return false
  if (
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  ) {
    return false
  }
  return true
}

/**
 * Counts a real number up on first paint. Tests and reduced-motion visitors
 * get the final value immediately, so the number is never wrong or delayed.
 */
export default function AnimatedNumber({
  value,
  format,
  duration = 720,
  className,
}: Props) {
  const [display, setDisplay] = useState(() => (canAnimate() ? 0 : value))

  useEffect(() => {
    if (!canAnimate()) {
      setDisplay(value)
      return
    }
    const first = performance.now()
    let frame = 0
    const tick = (now: number) => {
      const progress = Math.min(1, (now - first) / duration)
      const eased = 1 - Math.pow(1 - progress, 3)
      setDisplay(value * eased)
      if (progress < 1) frame = window.requestAnimationFrame(tick)
    }
    frame = window.requestAnimationFrame(tick)
    return () => window.cancelAnimationFrame(frame)
  }, [value, duration])

  return <span className={className}>{format(display)}</span>
}
