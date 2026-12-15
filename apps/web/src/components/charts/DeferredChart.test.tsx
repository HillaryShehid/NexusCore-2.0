import type { ReactNode } from 'react'
import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ChartPanelProps } from './ChartPanel'
import DeferredChart from './DeferredChart'

const chartMock = vi.hoisted(() => ({ renders: 0 }))

vi.mock('./ChartPanel', () => ({
  default: function MockChartPanel() {
    chartMock.renders += 1
    return <div data-testid="chart-panel">Chart ready</div>
  },
}))

vi.mock('../Reveal', () => ({
  default: ({ children }: { children: ReactNode }) => <>{children}</>,
}))

type ObserverRecord = {
  callback: IntersectionObserverCallback
  options?: IntersectionObserverInit
  observed: Element[]
  disconnected: boolean
}

let observers: ObserverRecord[] = []

class MockIntersectionObserver implements IntersectionObserver {
  readonly root = null
  readonly rootMargin: string
  readonly thresholds: readonly number[] = []
  private record: ObserverRecord

  constructor(callback: IntersectionObserverCallback, options?: IntersectionObserverInit) {
    this.rootMargin = options?.rootMargin ?? '0px'
    this.record = { callback, options, observed: [], disconnected: false }
    observers.push(this.record)
  }

  observe(target: Element) {
    this.record.observed.push(target)
  }

  unobserve() {}

  disconnect() {
    this.record.disconnected = true
  }

  takeRecords(): IntersectionObserverEntry[] {
    return []
  }
}

const props: ChartPanelProps = {
  title: 'Activity',
  description: 'Counted from stored records.',
  data: [{ label: 'Chat', value: 4 }],
  series: [{ key: 'value', label: 'Total', color: 'var(--chart-line-primary)' }],
  emptyMessage: 'Nothing stored yet.',
}

beforeEach(() => {
  observers = []
  chartMock.renders = 0
  vi.stubGlobal('IntersectionObserver', MockIntersectionObserver)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('DeferredChart', () => {
  it('reserves the chart slot and loads only after intersecting near the viewport', async () => {
    render(<DeferredChart {...props} />)

    const slot = document.querySelector('.chart-slot')
    expect(slot).not.toBeNull()
    expect(document.querySelector('.chart-slot-placeholder')).not.toBeNull()
    expect(screen.getByText('Loading chart…')).toBeInTheDocument()
    expect(screen.queryByTestId('chart-panel')).toBeNull()
    expect(chartMock.renders).toBe(0)

    expect(observers).toHaveLength(1)
    expect(observers[0].options).toEqual({ rootMargin: '80px 0px', threshold: 0.01 })
    expect(observers[0].observed[0]).toBe(slot)

    await act(async () => {
      observers[0].callback(
        [{ isIntersecting: true, target: slot as Element } as IntersectionObserverEntry],
        {} as IntersectionObserver,
      )
    })

    expect(await screen.findByTestId('chart-panel')).toBeInTheDocument()
    expect(chartMock.renders).toBe(1)
    expect(observers[0].disconnected).toBe(true)
    expect(screen.queryByText('Loading chart…')).toBeNull()
    expect(document.querySelector('.chart-slot')).not.toBeNull()
  })

  it('loads on an early user interaction without waiting for scroll', async () => {
    render(<DeferredChart {...props} />)

    expect(chartMock.renders).toBe(0)
    expect(screen.queryByTestId('chart-panel')).toBeNull()

    await act(async () => {
      window.dispatchEvent(new Event('pointerdown'))
    })

    expect(await screen.findByTestId('chart-panel')).toBeInTheDocument()
    expect(chartMock.renders).toBe(1)
    expect(observers[0].disconnected).toBe(true)
  })

  it('mirrors the compact empty/error panel without reserving a chart frame', () => {
    render(<DeferredChart {...props} data={[]} emptyMessage="The chart could not be read." />)

    expect(screen.getByText('The chart could not be read.')).toBeInTheDocument()
    expect(screen.getByText('Activity')).toBeInTheDocument()
    expect(document.querySelector('.chart-slot-placeholder')).toBeNull()
    expect(document.querySelector('.chart-frame')).toBeNull()
    expect(chartMock.renders).toBe(0)
  })

  it('reserves the chart frame while data is pending and keeps it when data arrives', () => {
    const { rerender } = render(<DeferredChart {...props} data={[]} pending />)

    expect(document.querySelector('.chart-frame')).not.toBeNull()
    expect(document.querySelector('.chart-slot-placeholder')).not.toBeNull()
    expect(screen.queryByText('Nothing stored yet.')).toBeNull()

    rerender(<DeferredChart {...props} pending={false} />)

    expect(document.querySelector('.chart-frame')).not.toBeNull()
    expect(document.querySelector('.chart-slot-placeholder')).not.toBeNull()
    expect(chartMock.renders).toBe(0)
  })
})
