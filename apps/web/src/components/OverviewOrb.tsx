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
import ChatCore from './ChatCore'
import { useOrbState } from '../lib/orbState'
import { readStored, writeStored } from '../lib/storage'

const POSITION_KEY = 'nexuscore.overview_orb_position_v1'
const SLEEP_AFTER_MS = 7500
const JOLT_MS = 950

type Point = { x: number; y: number }
type Mood = 'awake' | 'asleep' | 'peek' | 'jolt'

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), Math.max(min, max))
}

function readPosition(): Point | null {
  const raw = readStored(POSITION_KEY)
  if (!raw) return null
  try {
    const parsed = JSON.parse(raw) as Partial<Point>
    if (
      typeof parsed.x === 'number' &&
      Number.isFinite(parsed.x) &&
      typeof parsed.y === 'number' &&
      Number.isFinite(parsed.y)
    ) {
      return { x: parsed.x, y: parsed.y }
    }
  } catch {
    // Ignore a damaged stored position and use the core bay instead.
  }
  return null
}

function savePosition(point: Point): void {
  writeStored(POSITION_KEY, JSON.stringify({ x: Math.round(point.x), y: Math.round(point.y) }))
}

type Props = {
  pageRef: RefObject<HTMLDivElement | null>
  slotRef: RefObject<HTMLDivElement | null>
  resetTick: number
  /** Called after the orb jolts awake when the visitor clicks or taps it. */
  onWake?: () => void
}

/**
 * The original HoloCore orb on Overview. It tilts with the pointer, pulses on
 * press and can be dragged anywhere inside the page. The last spot is stored
 * so a reload or a restart puts it back where it was left.
 *
 * It is also a small character: after a quiet spell it settles into a little
 * bed and sleeps, peeks one eye open when the pointer comes close, and jolts
 * upright with a bounce when clicked.
 */
export default function OverviewOrb({ pageRef, slotRef, resetTick, onWake }: Props) {
  const orbRef = useRef<HTMLDivElement | null>(null)
  const [position, setPosition] = useState<Point>({ x: 0, y: 0 })
  const posRef = useRef<Point>({ x: 0, y: 0 })
  // The point the user picked, before any temporary clamp for a small window.
  const preferredRef = useRef<Point>({ x: 0, y: 0 })
  const customRef = useRef(false)
  const [dragging, setDragging] = useState(false)
  const dragCleanupRef = useRef<(() => void) | null>(null)
  const lastResetRef = useRef(resetTick)
  const [mood, setMood] = useState<Mood>('awake')
  const [bubble, setBubble] = useState<string | null>(null)
  const joltTimerRef = useRef<number | null>(null)
  const bubbleTimerRef = useRef<number | null>(null)
  const onWakeRef = useRef(onWake)
  const orbState = useOrbState()

  useEffect(() => {
    onWakeRef.current = onWake
  }, [onWake])

  const clearMoodTimers = useCallback(() => {
    if (joltTimerRef.current !== null) {
      window.clearTimeout(joltTimerRef.current)
      joltTimerRef.current = null
    }
    if (bubbleTimerRef.current !== null) {
      window.clearTimeout(bubbleTimerRef.current)
      bubbleTimerRef.current = null
    }
  }, [])

  useEffect(() => clearMoodTimers, [clearMoodTimers])

  // After a quiet spell in the idle state the orb tucks itself into bed.
  useEffect(() => {
    if (orbState.state !== 'idle' || mood !== 'awake') return
    const timer = window.setTimeout(() => {
      setMood((current) => (current === 'awake' ? 'asleep' : current))
    }, SLEEP_AFTER_MS)
    return () => window.clearTimeout(timer)
  }, [orbState.state, mood])

  // Real activity wakes the character at once.
  useEffect(() => {
    if (orbState.state === 'idle') return
    setMood((current) => (current === 'asleep' || current === 'peek' ? 'awake' : current))
  }, [orbState.state])

  const wake = useCallback(() => {
    clearMoodTimers()
    setMood('jolt')
    setBubble("I'm up! Let's go.")
    joltTimerRef.current = window.setTimeout(() => {
      joltTimerRef.current = null
      setMood('awake')
      onWakeRef.current?.()
    }, JOLT_MS)
    bubbleTimerRef.current = window.setTimeout(() => {
      bubbleTimerRef.current = null
      setBubble(null)
    }, JOLT_MS + 650)
  }, [clearMoodTimers])

  const applyDom = useCallback((point: Point) => {
    posRef.current = point
    if (orbRef.current) {
      orbRef.current.style.transform = `translate3d(${point.x}px, ${point.y}px, 0)`
    }
  }, [])

  const clampPoint = useCallback(
    (point: Point): Point => {
      const page = pageRef.current
      const orb = orbRef.current
      if (!page || !orb) return point
      const width = orb.offsetWidth || 200
      const height = orb.offsetHeight || width
      const maxX = Math.max(0, page.clientWidth - width)
      const maxY = Math.max(0, page.scrollHeight - height)
      return { x: clamp(point.x, 0, maxX), y: clamp(point.y, 0, maxY) }
    },
    [pageRef],
  )

  const defaultPoint = useCallback((): Point => {
    const page = pageRef.current
    const slot = slotRef.current
    const orb = orbRef.current
    if (!page || !slot || !orb) return { x: 0, y: 0 }
    const pageRect = page.getBoundingClientRect()
    const slotRect = slot.getBoundingClientRect()
    const width = orb.offsetWidth || slotRect.width
    const height = orb.offsetHeight || slotRect.height
    return clampPoint({
      x: slotRect.left - pageRect.left + (slotRect.width - width) / 2,
      y: slotRect.top - pageRect.top + (slotRect.height - height) / 2,
    })
  }, [clampPoint, pageRef, slotRef])

  useLayoutEffect(() => {
    const stored = readPosition()
    if (stored) {
      customRef.current = true
      preferredRef.current = stored
      const next = clampPoint(stored)
      applyDom(next)
      setPosition(next)
      return
    }
    customRef.current = false
    const next = defaultPoint()
    preferredRef.current = next
    applyDom(next)
    setPosition(next)
  }, [applyDom, clampPoint, defaultPoint])

  // Keep the orb inside the page when the window or the tile grid changes size.
  useEffect(() => {
    const page = pageRef.current
    const slot = slotRef.current
    if (!page) return

    const sync = () => {
      const next = customRef.current
        ? clampPoint(preferredRef.current)
        : defaultPoint()
      if (!customRef.current) preferredRef.current = next
      applyDom(next)
      setPosition((previous) =>
        previous.x === next.x && previous.y === next.y ? previous : next,
      )
    }

    window.addEventListener('resize', sync)
    window.addEventListener('load', sync)
    let cancelled = false
    const fonts = typeof document !== 'undefined' ? document.fonts : undefined
    void fonts?.ready.then(() => {
      if (!cancelled) sync()
    })
    const frame = typeof requestAnimationFrame === 'function' ? requestAnimationFrame(sync) : 0
    let observer: ResizeObserver | null = null
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(sync)
      observer.observe(page)
      if (slot) observer.observe(slot)
      const head = page.querySelector('.nx-bento-head')
      if (head) observer.observe(head)
    }
    return () => {
      cancelled = true
      if (frame && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(frame)
      window.removeEventListener('resize', sync)
      window.removeEventListener('load', sync)
      observer?.disconnect()
    }
  }, [applyDom, clampPoint, defaultPoint, pageRef, slotRef])

  useEffect(() => {
    if (resetTick === lastResetRef.current) return
    lastResetRef.current = resetTick
    customRef.current = false
    writeStored(POSITION_KEY, null)
    const next = defaultPoint()
    preferredRef.current = next
    applyDom(next)
    setPosition(next)
  }, [applyDom, defaultPoint, resetTick])

  useEffect(() => () => dragCleanupRef.current?.(), [])

  const moveBy = useCallback(
    (dx: number, dy: number) => {
      const next = clampPoint({ x: posRef.current.x + dx, y: posRef.current.y + dy })
      customRef.current = true
      preferredRef.current = next
      applyDom(next)
      setPosition(next)
      savePosition(next)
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
    } else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      wake()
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
        preferredRef.current = pending
        savePosition(pending)
      } else {
        // A press without movement is a click: jolt awake and say hello.
        wake()
      }
    }

    dragCleanupRef.current = finish
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', finish)
    window.addEventListener('pointercancel', finish)
  }

  return (
    <div
      aria-label="Overview Nexus core character. Drag it, or use the arrow keys, to move it. Click it to wake it up."
      className={`nx-overview-orb nx-orb--${mood}${dragging ? ' is-dragging' : ''}`}
      data-mood={mood}
      data-testid="overview-orb"
      data-x={Math.round(position.x)}
      data-y={Math.round(position.y)}
      onBlur={() => setMood((current) => (current === 'peek' ? 'asleep' : current))}
      onFocus={() => setMood((current) => (current === 'asleep' ? 'peek' : current))}
      onKeyDown={onKeyDown}
      onPointerDown={onPointerDown}
      onPointerEnter={() => setMood((current) => (current === 'asleep' ? 'peek' : current))}
      onPointerLeave={() => setMood((current) => (current === 'peek' ? 'asleep' : current))}
      ref={orbRef}
      role="group"
      style={{ transform: `translate3d(${position.x}px, ${position.y}px, 0)` }}
      tabIndex={0}
    >
      <span aria-hidden="true" className="nx-orb-companion" />
      <span aria-hidden="true" className="nx-orb-bed">
        <span className="nx-orb-bed-frame" />
        <span className="nx-orb-bed-pillow" />
      </span>
      <span className="nx-orb-sleeper">
        <ChatCore className="nx-overview-core" testId="overview-orb-core" />
        <span aria-hidden="true" className="nx-orb-face">
          <span className="nx-orb-cheek nx-orb-cheek-l" />
          <span className="nx-orb-cheek nx-orb-cheek-r" />
          <span className="nx-orb-eye nx-orb-eye-l" />
          <span className="nx-orb-eye nx-orb-eye-r" />
          <span className="nx-orb-mouth" />
        </span>
      </span>
      <span aria-hidden="true" className="nx-orb-blanket" />
      <span aria-hidden="true" className="nx-orb-zzz">
        <span>z</span>
        <span>z</span>
        <span>z</span>
      </span>
      {bubble && (
        <span aria-hidden="true" className="nx-orb-bubble">
          {bubble}
        </span>
      )}
    </div>
  )
}
