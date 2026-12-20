import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
  type RefObject,
} from 'react'
import ChatCore from '../components/ChatCore'

type Point = { x: number; y: number }

type Props = {
  heroRef: RefObject<HTMLElement | null>
}

const EDGE_PAD = 14

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), Math.max(min, max))
}

/**
 * The original HoloCore orb on the landing hero. HoloCore itself spins, tilts
 * with the pointer and pulses on press. This wrapper lets a visitor drag the
 * orb, or move it with the arrow keys, anywhere inside the hero.
 */
export default function LandingOrb({ heroRef }: Props) {
  const orbRef = useRef<HTMLDivElement | null>(null)
  const [position, setPosition] = useState<Point>({ x: 0, y: 0 })
  const posRef = useRef<Point>({ x: 0, y: 0 })
  const customRef = useRef(false)
  const [dragging, setDragging] = useState(false)
  const dragCleanupRef = useRef<(() => void) | null>(null)

  const applyDom = useCallback((point: Point) => {
    posRef.current = point
    if (orbRef.current) {
      orbRef.current.style.transform = `translate3d(${point.x}px, ${point.y}px, 0)`
    }
  }, [])

  const clampPoint = useCallback(
    (point: Point): Point => {
      const hero = heroRef.current
      const orb = orbRef.current
      if (!hero || !orb) return point
      const width = orb.offsetWidth || 320
      const height = orb.offsetHeight || width
      const maxX = Math.max(0, hero.clientWidth - width)
      const maxY = Math.max(0, hero.clientHeight - height)
      return {
        x: clamp(point.x, Math.min(EDGE_PAD, maxX), Math.max(0, maxX - EDGE_PAD)),
        y: clamp(point.y, Math.min(EDGE_PAD, maxY), Math.max(0, maxY - EDGE_PAD)),
      }
    },
    [heroRef],
  )

  // Wide screens: right of the headline. Phones: below the copy and buttons.
  const defaultPoint = useCallback((): Point => {
    const hero = heroRef.current
    const orb = orbRef.current
    if (!hero || !orb) return { x: 0, y: 0 }
    const width = orb.offsetWidth || 320
    const height = orb.offsetHeight || width
    if (hero.clientWidth <= 900) {
      const copy = hero.querySelector<HTMLElement>('.nx-landing-hero-copy')
      const top = copy ? copy.offsetTop + copy.offsetHeight + 12 : 0
      return clampPoint({ x: (hero.clientWidth - width) / 2, y: top })
    }
    return clampPoint({
      x: hero.clientWidth * 0.7 - width / 2,
      y: (hero.clientHeight - height) / 2,
    })
  }, [clampPoint, heroRef])

  useLayoutEffect(() => {
    const next = defaultPoint()
    applyDom(next)
    setPosition(next)
  }, [applyDom, defaultPoint])

  // Keep the orb inside the hero when the window, fonts or copy change size.
  useEffect(() => {
    const hero = heroRef.current
    if (!hero) return
    const sync = () => {
      const next = customRef.current ? clampPoint(posRef.current) : defaultPoint()
      applyDom(next)
      setPosition((previous) =>
        previous.x === next.x && previous.y === next.y ? previous : next,
      )
    }
    let cancelled = false
    window.addEventListener('resize', sync)
    const fonts = typeof document !== 'undefined' ? document.fonts : undefined
    void fonts?.ready.then(() => {
      if (!cancelled) sync()
    })
    const frame =
      typeof requestAnimationFrame === 'function' ? requestAnimationFrame(sync) : 0
    let observer: ResizeObserver | null = null
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(sync)
      observer.observe(hero)
    }
    return () => {
      cancelled = true
      if (frame && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(frame)
      window.removeEventListener('resize', sync)
      observer?.disconnect()
    }
  }, [applyDom, clampPoint, defaultPoint, heroRef])

  useEffect(() => () => dragCleanupRef.current?.(), [])

  const moveBy = useCallback(
    (dx: number, dy: number) => {
      const next = clampPoint({ x: posRef.current.x + dx, y: posRef.current.y + dy })
      customRef.current = true
      applyDom(next)
      setPosition(next)
    },
    [applyDom, clampPoint],
  )

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.shiftKey ? 48 : 16
    if (event.key === 'ArrowLeft') {
      event.preventDefault()
      moveBy(-step, 0)
    } else if (event.key === 'ArrowRight') {
      event.preventDefault()
      moveBy(step, 0)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      moveBy(0, -step)
    } else if (event.key === 'ArrowDown') {
      event.preventDefault()
      moveBy(0, step)
    }
  }

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.pointerType === 'mouse' && event.button !== 0) return
    const orb = orbRef.current
    if (!orb) return
    event.preventDefault()
    orb.focus({ preventScroll: true })
    const startX = event.clientX
    const startY = event.clientY
    const startPos = { ...posRef.current }
    let moved = false
    let frame = 0
    let pending = startPos

    const onMove = (moveEvent: globalThis.PointerEvent) => {
      const dx = moveEvent.clientX - startX
      const dy = moveEvent.clientY - startY
      if (!moved && Math.hypot(dx, dy) < 4) return
      if (!moved) {
        moved = true
        setDragging(true)
        orb.classList.add('is-dragging')
      }
      pending = clampPoint({ x: startPos.x + dx, y: startPos.y + dy })
      if (typeof requestAnimationFrame === 'function') {
        if (!frame) {
          frame = requestAnimationFrame(() => {
            frame = 0
            applyDom(pending)
          })
        }
      } else {
        applyDom(pending)
      }
    }

    const finish = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', finish)
      window.removeEventListener('pointercancel', finish)
      dragCleanupRef.current = null
      if (frame && typeof cancelAnimationFrame === 'function') {
        cancelAnimationFrame(frame)
      }
      orb.classList.remove('is-dragging')
      setDragging(false)
      if (moved) {
        applyDom(pending)
        setPosition(pending)
        customRef.current = true
      }
    }

    dragCleanupRef.current = finish
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', finish)
    window.addEventListener('pointercancel', finish)
  }

  return (
    <div
      aria-label="Nexus core orb. Drag it, or use the arrow keys, to move it."
      className={`nx-landing-orb${dragging ? ' is-dragging' : ''}`}
      data-testid="landing-orb"
      onKeyDown={onKeyDown}
      onPointerDown={onPointerDown}
      ref={orbRef}
      role="group"
      style={{ transform: `translate3d(${position.x}px, ${position.y}px, 0)` }}
      tabIndex={0}
    >
      <ChatCore className="nx-landing-orb-core" testId="landing-orb-core" />
    </div>
  )
}
