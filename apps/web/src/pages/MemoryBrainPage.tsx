import { lazy, Suspense, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ApiError,
  getMemoryBrain,
  type MemoryBrain,
  type MemoryBrainItem,
} from '../lib/api'
import { useLiteMode } from '../lib/liteMode'
import {
  KIND_COLORS,
  KIND_LABELS,
  KIND_ORDER,
  MORPH_SHAPES,
  kindColor,
  shapePosition,
  type MemoryKind,
  type MorphShape,
} from '../lib/memoryShapes'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { memoryBrainPage } from './destinations'

const MemoryBrain3D = lazy(() => import('../components/MemoryBrain3D'))

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function when(value: string): string {
  if (!value) return 'No date'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

function LiteCloud({
  items,
  shape,
  selectedId,
  onSelect,
}: {
  items: MemoryBrainItem[]
  shape: MorphShape
  selectedId: string | null
  onSelect: (dotId: string | null) => void
}) {
  const width = 800
  const height = 440
  const radius = items.length <= 6 ? 9 : items.length <= 30 ? 7 : 5
  return (
    <svg
      aria-label={`2D memory cloud with ${items.length} real dots`}
      className="h-full w-full"
      onClick={(event) => {
        if (event.target === event.currentTarget) onSelect(null)
      }}
      role="img"
      viewBox={`0 0 ${width} ${height}`}
    >
      <defs>
        <radialGradient id="brainLiteGlow">
          <stop offset="0%" stopColor="#2dd4bf" stopOpacity="0.22" />
          <stop offset="55%" stopColor="#8b5cf6" stopOpacity="0.12" />
          <stop offset="100%" stopColor="#020617" stopOpacity="0" />
        </radialGradient>
      </defs>
      <rect fill="url(#brainLiteGlow)" height={height} rx="28" width={width} />
      {items.map((item, index) => {
        const [x, y] = shapePosition(shape, index, items.length)
        const cx = width / 2 + x * 125
        const cy = height / 2 - y * 118
        const selected = selectedId === item.dot_id
        return (
          <g
            key={item.dot_id}
            onClick={(event) => {
              event.stopPropagation()
              onSelect(selected ? null : item.dot_id)
            }}
            style={{ cursor: 'pointer' }}
          >
            <title>{`${KIND_LABELS[item.kind as MemoryKind] ?? item.kind}: ${item.title}`}</title>
            <circle
              cx={cx}
              cy={cy}
              fill={kindColor(item.kind)}
              opacity={selected ? 0.35 : 0.18}
              r={radius + (selected ? 10 : 5)}
            />
            <circle
              cx={cx}
              cy={cy}
              fill={kindColor(item.kind)}
              r={selected ? radius + 3 : radius}
              stroke={selected ? '#f0fdfa' : 'transparent'}
              strokeWidth={selected ? 2 : 0}
            />
          </g>
        )
      })}
    </svg>
  )
}

function MemoryBrainPage() {
  const lite = useLiteMode()
  const liteMode = Boolean(lite.effective)
  const [data, setData] = useState<MemoryBrain | null>(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [shape, setShape] = useState<MorphShape>('brain')
  const [selectedId, setSelectedId] = useState<string | null>(null)

  async function load(manual = false) {
    if (manual) setRefreshing(true)
    try {
      const next = await getMemoryBrain()
      setData(next)
      setError(null)
      setSelectedId((current) =>
        current && next.items.some((item) => item.dot_id === current) ? current : null,
      )
    } catch (cause) {
      setError(message(cause, 'Could not read your Nexus memory.'))
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const items = data?.items ?? []
  const selected = useMemo(
    () => items.find((item) => item.dot_id === selectedId) ?? null,
    [items, selectedId],
  )
  const total = data?.total_items ?? 0
  const counts = data?.counts ?? {
    chats: 0,
    jobs: 0,
    lessons: 0,
    files: 0,
    goals: 0,
  }
  const shown = data?.shown ?? counts

  return (
    <section aria-labelledby="memory-brain-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={memoryBrainPage} />
        <p className="eyebrow">Tools</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="memory-brain-title">
            Memory brain
          </h1>
          <span className="status-pill">
            {liteMode ? 'Lite · simple 2D view' : 'Live 3D · real items only'}
          </span>
        </div>
        <p className="section-lede">
          Every dot is one real item from this account: a chat message, a job, a
          kept lesson, a saved file or note, or a goal. Counts below are counted
          from your stored rows, never estimated.
        </p>
      </header>

      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}

      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <article className="stat-card">
          <p className="stat-label">Total items</p>
          <p className="stat-value">{loading ? '—' : total}</p>
          <p className="stat-foot">Real stored rows</p>
        </article>
        {KIND_ORDER.map((kind) => (
          <article className="stat-card" key={kind}>
            <p className="stat-label flex items-center gap-1.5">
              <span
                aria-hidden="true"
                className="inline-block h-2 w-2 rounded-full"
                style={{ background: KIND_COLORS[kind] }}
              />
              {KIND_LABELS[kind]}
            </p>
            <p className="stat-value">{loading ? '—' : counts[kind]}</p>
            <p className="stat-foot">
              {data && shown[kind] < counts[kind]
                ? `${shown[kind]} dots shown`
                : `${counts[kind]} dot${counts[kind] === 1 ? '' : 's'}`}
            </p>
          </article>
        ))}
      </div>

      <section
        aria-label="Memory cloud"
        className="rounded-3xl border border-teal/20 bg-[radial-gradient(circle_at_50%_45%,rgba(45,212,191,0.12),rgba(8,15,26,0.96)_58%,#050b13)] p-4 shadow-[0_0_46px_rgba(45,212,191,0.08)] sm:p-5"
      >
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Morph view">
            {MORPH_SHAPES.map((option) => (
              <button
                aria-pressed={shape === option.id}
                className={
                  shape === option.id
                    ? 'rounded-full border border-teal/50 bg-teal/15 px-3 py-1.5 text-xs font-semibold text-teal-100 shadow-[0_0_16px_rgba(45,212,191,0.18)]'
                    : 'rounded-full border border-white/10 bg-white/[0.02] px-3 py-1.5 text-xs font-semibold text-slate-400 transition hover:border-teal/30 hover:text-slate-200'
                }
                key={option.id}
                onClick={() => setShape(option.id)}
                type="button"
              >
                {option.label}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-2">
            <span className="text-[11px] text-slate-500">
              {loading
                ? 'Reading stored items…'
                : `${data?.shown_items ?? 0} real dot${(data?.shown_items ?? 0) === 1 ? '' : 's'} shown`}
            </span>
            <button
              className="button button-quiet"
              disabled={loading || refreshing}
              onClick={() => void load(true)}
              type="button"
            >
              {refreshing ? 'Refreshing…' : 'Refresh'}
            </button>
          </div>
        </div>

        <div className="relative h-[330px] w-full overflow-hidden rounded-2xl sm:h-[440px]">
          {loading ? (
            <p className="flex h-full items-center justify-center text-xs text-slate-500">
              Loading your memory cloud…
            </p>
          ) : items.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center gap-2 px-6 text-center">
              <span
                aria-hidden="true"
                className="h-16 w-16 rounded-full border border-teal/30 bg-teal/[0.08] shadow-[0_0_42px_rgba(45,212,191,0.35)]"
              />
              <p className="text-sm font-semibold text-slate-200">
                Your cloud is ready for its first dot.
              </p>
              <p className="max-w-sm text-xs leading-relaxed text-slate-500">
                Start a chat, save a note or finish a job. It will show up here as a
                real dot. Nothing is seeded or faked.
              </p>
              <Link className="text-xs font-semibold text-teal-300 hover:text-teal-200" to="/">
                Open chat
              </Link>
            </div>
          ) : liteMode ? (
            <LiteCloud
              items={items}
              onSelect={setSelectedId}
              selectedId={selectedId}
              shape={shape}
            />
          ) : (
            <Suspense
              fallback={
                <p className="flex h-full items-center justify-center text-xs text-slate-500">
                  Loading the 3D cloud…
                </p>
              }
            >
              <MemoryBrain3D
                items={items}
                onSelect={setSelectedId}
                selectedId={selectedId}
                shape={shape}
              />
            </Suspense>
          )}
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
          <p>
            {liteMode
              ? 'Lite mode shows a simple 2D view. Click a dot to read the real item.'
              : 'Click a dot to read the real item. Drag to turn the cloud.'}
          </p>
          {data?.truncated && (
            <p>
              Showing the newest {data.shown_items} of {data.total_items} real items.
              Counts stay full.
            </p>
          )}
        </div>
      </section>

      {selected && (
        <section
          aria-live="polite"
          className="mt-4 rounded-2xl border border-violet-400/25 bg-violet-400/[0.05] p-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-400">
              <span
                aria-hidden="true"
                className="inline-block h-2.5 w-2.5 rounded-full"
                style={{ background: kindColor(selected.kind) }}
              />
              {KIND_LABELS[selected.kind as MemoryKind] ?? selected.kind}
              <span className="normal-case tracking-normal text-slate-500">
                · {when(selected.created_at)}
              </span>
            </p>
            <Link
              className="text-xs font-semibold text-teal-300 hover:text-teal-200"
              to={selected.route}
            >
              Open source →
            </Link>
          </div>
          <h2 className="mt-2 text-base font-semibold text-slate-100">
            {selected.title}
          </h2>
          <p className="mt-1 text-sm leading-relaxed text-slate-300">
            {selected.detail}
          </p>
        </section>
      )}
    </section>
  )
}

export default MemoryBrainPage
