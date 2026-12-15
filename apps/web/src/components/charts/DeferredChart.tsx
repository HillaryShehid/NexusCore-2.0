import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import Reveal from '../Reveal'
import type { ChartPanelProps } from './ChartPanel'

const ChartPanel = lazy(() => import('./ChartPanel'))

type DeferredChartProps = ChartPanelProps & { pending?: boolean }

function hasChartData({ data, series }: Pick<ChartPanelProps, 'data' | 'series'>) {
  return data.length > 0 && data.some((row) => series.some((item) => Number(row[item.key]) > 0))
}

/**
 * Mirrors ChartPanel's own panel, heading, note and frame geometry so the
 * slot holds the exact height of whatever state the chart is in, including
 * its compact empty/error panel. No magic heights are needed.
 */
function ChartSkeleton({ pending = false, ...props }: DeferredChartProps) {
  const { title, description, emptyMessage } = props
  return (
    <div className="chart-skeleton" role="status">
      <span className="visually-hidden">Loading chart…</span>
      <section aria-hidden="true" className="panel chart-panel chart-panel-skeleton">
        <div className="panel-head">
          <h2 className="panel-title">{title}</h2>
          <span className="panel-tag">Stored data</span>
        </div>
        <p className="panel-note chart-note">{description}</p>
        {pending || hasChartData(props) ? (
          <div className="chart-frame">
            <div className="chart-slot-placeholder" />
          </div>
        ) : (
          <p className="empty-state">{emptyMessage}</p>
        )}
      </section>
    </div>
  )
}

/**
 * Keeps the chart height reserved and loads the chart chunk only when the
 * slot nears the viewport or the person interacts with the page.
 */
export default function DeferredChart({ pending = false, ...props }: DeferredChartProps) {
  const slotRef = useRef<HTMLDivElement>(null)
  const [shouldLoad, setShouldLoad] = useState(false)

  useEffect(() => {
    if (shouldLoad) return
    const node = slotRef.current
    if (!node) return

    if (typeof IntersectionObserver === 'undefined') {
      setShouldLoad(true)
      return
    }

    let active = true
    let observer: IntersectionObserver | null = null
    const events: (keyof WindowEventMap)[] = ['pointerdown', 'touchstart', 'keydown', 'wheel', 'focusin']

    const stop = () => {
      observer?.disconnect()
      observer = null
      events.forEach((event) => window.removeEventListener(event, load))
    }
    function load() {
      if (!active) return
      active = false
      stop()
      setShouldLoad(true)
    }

    observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) load()
      },
      { rootMargin: '80px 0px', threshold: 0.01 },
    )
    observer.observe(node)
    events.forEach((event) => window.addEventListener(event, load, { passive: true }))

    return () => {
      active = false
      stop()
    }
  }, [shouldLoad])

  return (
    <div className="chart-slot" ref={slotRef}>
      {shouldLoad ? (
        <Reveal>
          <Suspense fallback={<ChartSkeleton {...props} pending={pending} />}>
            <ChartPanel {...props} />
          </Suspense>
        </Reveal>
      ) : (
        <ChartSkeleton {...props} pending={pending} />
      )}
    </div>
  )
}
