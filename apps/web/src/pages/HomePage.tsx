import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type PointerEvent as ReactPointerEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  ApiError,
  controlMusic,
  getAutonomyStatus,
  getDials,
  getHomeSummary,
  getMusicLoginUrl,
  getMusicStatus,
  saveDials,
  setAutonomySwitch,
  type AutonomyStatus,
  type Dials,
  type HomeStat,
  type HomeSummary,
  type MusicStatus,
  type WorkLevel,
} from '../lib/api'
import { askNexus } from '../lib/nexusBus'
import { useAccountTimezone, useDisplayName } from '../lib/auth'
import { DEFAULT_GREETING_TIMEZONE, greetingLine } from '../lib/greeting'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function fmtTime(ms: number): string {
  const total = Math.max(0, Math.floor((ms || 0) / 1000))
  const m = Math.floor(total / 60)
  const s = String(total % 60).padStart(2, '0')
  return `${m}:${s}`
}

function fmtDate(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function fmtWhen(value: string | null | undefined): string {
  if (!value) return 'just now'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

/* ------------------------------------------------------------ SVG icons */

function IconChat() {
  return (
    <svg aria-hidden="true" fill="none" height="16" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" viewBox="0 0 24 24" width="16">
      <path d="M21 11.5a8.4 8.4 0 0 1-8.5 8.5 8.7 8.7 0 0 1-3.8-.9L3 21l1.9-5.6A8.4 8.4 0 0 1 12.5 3 8.4 8.4 0 0 1 21 11.5Z" />
    </svg>
  )
}

function IconBuild() {
  return (
    <svg aria-hidden="true" fill="none" height="16" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" viewBox="0 0 24 24" width="16">
      <path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18v3h3l6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4 2.5-2.5Z" />
    </svg>
  )
}

function IconResearch() {
  return (
    <svg aria-hidden="true" fill="none" height="16" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" viewBox="0 0 24 24" width="16">
      <circle cx="11" cy="11" r="7" />
      <path d="m20 20-3.5-3.5" />
    </svg>
  )
}

function IconPost() {
  return (
    <svg aria-hidden="true" fill="none" height="16" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" viewBox="0 0 24 24" width="16">
      <path d="M4 20V6a2 2 0 0 1 2-2h9l5 5v11a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2Z" />
      <path d="M14 4v5h5M8 13h8M8 17h5" />
    </svg>
  )
}

function IconFix() {
  return (
    <svg aria-hidden="true" fill="none" height="16" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" viewBox="0 0 24 24" width="16">
      <path d="m14.5 4.5 5 5M4 20l3.2-.7L19 7.5 16.5 5 4.7 16.8 4 20Z" />
      <path d="M13 8l3 3" />
    </svg>
  )
}

function IconDeep() {
  return (
    <svg aria-hidden="true" fill="none" height="15" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" viewBox="0 0 24 24" width="15">
      <path d="M12 3a6 6 0 0 0-3.7 10.7c.7.6 1.2 1.4 1.2 2.3v1h5v-1c0-.9.5-1.7 1.2-2.3A6 6 0 0 0 12 3Z" />
      <path d="M9.5 20h5M10 17.5h4" />
    </svg>
  )
}

function IconVoice() {
  return (
    <svg aria-hidden="true" fill="none" height="15" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" viewBox="0 0 24 24" width="15">
      <rect height="11" rx="2.5" width="6" x="9" y="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3M8.5 21h7" />
    </svg>
  )
}

function IconMusic() {
  return (
    <svg aria-hidden="true" fill="none" height="20" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" viewBox="0 0 24 24" width="20">
      <path d="M9 18V6l10-2v12" />
      <circle cx="6.5" cy="18" r="2.5" />
      <circle cx="16.5" cy="16" r="2.5" />
    </svg>
  )
}

function IconPrev() {
  return (
    <svg aria-hidden="true" fill="currentColor" height="18" viewBox="0 0 24 24" width="18">
      <path d="M6 5h2v14H6zM19 5v14L9 12z" />
    </svg>
  )
}

function IconNext() {
  return (
    <svg aria-hidden="true" fill="currentColor" height="18" viewBox="0 0 24 24" width="18">
      <path d="M16 5h2v14h-2zM5 5v14l10-7z" />
    </svg>
  )
}

function IconPlayPause({ playing }: { playing: boolean }) {
  return playing ? (
    <svg aria-hidden="true" fill="currentColor" height="20" viewBox="0 0 24 24" width="20">
      <path d="M7 5h4v14H7zM13 5h4v14h-4z" />
    </svg>
  ) : (
    <svg aria-hidden="true" fill="currentColor" height="20" viewBox="0 0 24 24" width="20">
      <path d="M8 5v14l11-7z" />
    </svg>
  )
}

/* ------------------------------------------------------------ Haven dial */

type DialProps = {
  id: string
  label: string
  show: string
  sublabel: string
  value: number
  onChange: (next: number) => void
  onStep: (direction: 1 | -1) => void
  powerOn: boolean
  powerBusy?: boolean
  onPowerToggle: () => void
}

function HavenDial({ id, label, show, sublabel, value, onChange, onStep, powerOn, powerBusy = false, onPowerToggle }: DialProps) {
  const svgRef = useRef<SVGSVGElement | null>(null)
  const clamp = (n: number) => Math.max(0, Math.min(1, n))
  const start = 135
  const sweep = 270
  const angle = start + sweep * clamp(value)
  const cx = 110
  const cy = 110
  const r = 80
  const polar = (deg: number, radius: number) => {
    const rad = (deg * Math.PI) / 180
    return { x: cx + radius * Math.cos(rad), y: cy + radius * Math.sin(rad) }
  }
  const arcPath = (fromDeg: number, toDeg: number, radius: number) => {
    const a = polar(fromDeg, radius)
    const b = polar(toDeg, radius)
    const large = toDeg - fromDeg > 180 ? 1 : 0
    return `M ${a.x.toFixed(2)} ${a.y.toFixed(2)} A ${radius} ${radius} 0 ${large} 1 ${b.x.toFixed(2)} ${b.y.toFixed(2)}`
  }
  const knob = polar(angle, r)
  const ticks = Array.from({ length: 27 }, (_, i) => {
    const deg = start + (sweep * i) / 26
    const outer = polar(deg, 62)
    const inner = polar(deg, i % 4 === 0 ? 51 : 56)
    return { x1: outer.x, y1: outer.y, x2: inner.x, y2: inner.y, key: i }
  })

  function valueFromEvent(event: ReactPointerEvent<SVGSVGElement>) {
    const rect = svgRef.current?.getBoundingClientRect()
    if (!rect) return
    const x = ((event.clientX - rect.left) / rect.width) * 220 - cx
    const y = ((event.clientY - rect.top) / rect.height) * 220 - cy
    let deg = (Math.atan2(y, x) * 180) / Math.PI
    if (deg < start) deg += 360
    if (deg < start || deg > start + sweep) return
    onChange(clamp((deg - start) / sweep))
  }

  function onPointerDown(event: ReactPointerEvent<SVGSVGElement>) {
    event.currentTarget.setPointerCapture?.(event.pointerId)
    valueFromEvent(event)
  }

  function onPointerMove(event: ReactPointerEvent<SVGSVGElement>) {
    if (event.buttons === 1) valueFromEvent(event)
  }

  return (
    <article className={`haven-dial-card panel${powerOn ? ' is-on' : ''}`} aria-label={label}>
      <h3 className="haven-dial-title">{label}</h3>
      <p className="haven-dial-sub">{sublabel}</p>
      <svg
        aria-label={`${label} dial, drag to change`}
        className="haven-dial"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        ref={svgRef}
        role="slider"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(clamp(value) * 100)}
        aria-valuetext={show}
        viewBox="0 0 220 220"
        style={{ width: 'min(220px, 74vw)', height: 'auto', touchAction: 'none', cursor: 'grab' }}
      >
        <defs>
          <linearGradient id={`haven-dial-grad-${id}`} x1="0" y1="1" x2="1" y2="0">
            <stop offset="0%" stopColor="#2aa797" />
            <stop offset="55%" stopColor="#7ee8d0" />
            <stop offset="100%" stopColor="#e3fbb0" />
          </linearGradient>
          <filter id={`haven-knob-glow-${id}`} height="300%" width="300%" x="-100%" y="-100%">
            <feGaussianBlur result="blur" stdDeviation="4.5" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>
        <path d={arcPath(start, start + sweep, r)} fill="none" stroke="rgba(255,255,255,0.12)" strokeLinecap="round" strokeWidth="16" />
        {value > 0.002 && (
          <path
            d={arcPath(start, angle, r)}
            fill="none"
            stroke={`url(#haven-dial-grad-${id})`}
            strokeLinecap="round"
            strokeWidth="16"
            style={{ filter: 'drop-shadow(0 0 8px rgba(126,232,208,0.45))' }}
          />
        )}
        {ticks.map((tick) => (
          <line
            key={tick.key}
            stroke="rgba(255,255,255,0.42)"
            strokeLinecap="round"
            strokeWidth={tick.key % 4 === 0 ? 1.6 : 1}
            x1={tick.x1}
            x2={tick.x2}
            y1={tick.y1}
            y2={tick.y2}
          />
        ))}
        <circle cx={knob.x} cy={knob.y} fill="#f4fff4" filter={`url(#haven-knob-glow-${id})`} r="8.5" stroke="rgba(255,255,255,0.7)" strokeWidth="1" />
        <circle
          cx={cx}
          cy={cy}
          fill={powerOn ? `url(#haven-dial-grad-${id})` : 'rgba(30,36,31,0.92)'}
          stroke={powerOn ? 'rgba(227,251,176,0.7)' : 'rgba(255,255,255,0.14)'}
          strokeWidth="1"
          r="31"
        />
        <g
          onClick={(event) => {
            event.stopPropagation()
            if (!powerBusy) onPowerToggle()
          }}
          onKeyDown={(event) => {
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault()
              event.stopPropagation()
              if (!powerBusy) onPowerToggle()
            }
          }}
          role="button"
          aria-pressed={powerOn}
          aria-label={`${powerOn ? 'Turn Nexus off' : 'Turn Nexus on'} (${label} dial)`}
          tabIndex={0}
          style={{ cursor: powerBusy ? 'wait' : 'pointer', outline: 'none' }}
          transform={`translate(${cx}, ${cy})`}
        >
          <circle fill="transparent" r="29" />
          <path d="M0 -9v9" fill="none" stroke={powerOn ? '#12221f' : '#eef4e8'} strokeLinecap="round" strokeWidth="2.4" />
          <path d="M-6.2 -5.6a9 9 0 1 0 12.4 0" fill="none" stroke={powerOn ? '#12221f' : '#eef4e8'} strokeLinecap="round" strokeWidth="2.4" />
        </g>
      </svg>
      <div className="haven-dial-value">{show}</div>
      <div className="haven-dial-actions">
        <button aria-label={`Decrease ${label}`} className="button button-quiet" onClick={() => onStep(-1)} type="button">
          −
        </button>
        <button aria-label={`Increase ${label}`} className="button button-quiet" onClick={() => onStep(1)} type="button">
          +
        </button>
      </div>
    </article>
  )
}

/* ------------------------------------------------------------ sparkline */

function Sparkline({ points }: { points: { day: string; value: number }[] }) {
  const width = 520
  const height = 92
  const pad = 8
  const values = points.length ? points.map((p) => p.value) : [0]
  const max = Math.max(1, ...values)
  const step = points.length > 1 ? (width - pad * 2) / (points.length - 1) : 0
  const coords = values.map((v, i) => ({
    x: pad + i * step,
    y: height - pad - (v / max) * (height - pad * 2 - 6),
  }))
  const line = coords.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ')
  const area = `${line} L ${coords[coords.length - 1]?.x.toFixed(1) ?? width - pad} ${height - pad} L ${coords[0]?.x.toFixed(1) ?? pad} ${height - pad} Z`
  return (
    <svg aria-label="Last 7 days activity" className="haven-spark" preserveAspectRatio="none" viewBox={`0 0 ${width} ${height}`}>
      <defs>
        <linearGradient id="haven-spark-fill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#7ee8d0" stopOpacity="0.4" />
          <stop offset="100%" stopColor="#7ee8d0" stopOpacity="0" />
        </linearGradient>
        <linearGradient id="haven-spark-line" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stopColor="#2aa797" />
          <stop offset="55%" stopColor="#7ee8d0" />
          <stop offset="100%" stopColor="#d9f99d" />
        </linearGradient>
      </defs>
      {[0.25, 0.5, 0.75].map((line) => (
        <line key={line} stroke="rgba(255,255,255,0.06)" strokeWidth="1" x1={0} x2={width} y1={height * line} y2={height * line} />
      ))}
      <path d={area} fill="url(#haven-spark-fill)" />
      <path d={line} fill="none" stroke="url(#haven-spark-line)" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.4" />
      {coords.map((p, i) => (
        <circle key={i} cx={p.x} cy={p.y} fill="#e3fbb0" r={i === coords.length - 1 ? 3.2 : 0} />
      ))}
    </svg>
  )
}

function StatusPill({ status }: { status: string }) {
  const cls =
    status === 'Completed'
      ? 'haven-status haven-status-completed'
      : status === 'Failed'
        ? 'haven-status haven-status-failed'
        : 'haven-status haven-status-pending'
  return <span className={cls}>{status}</span>
}

function DeltaRow({ stat }: { stat: HomeStat }) {
  const up = stat.delta.direction === 'up'
  const value = stat.delta.value
  const prefix = value > 0 ? '+' : ''
  return (
    <div className="haven-delta">
      <span className={up ? 'haven-delta-up' : 'haven-delta-down'}>
        {prefix}
        {value} this week ({prefix}
        {stat.delta.percent}%)
      </span>
      {stat.delta_note && <span>{stat.delta_note}</span>}
    </div>
  )
}

/* ------------------------------------------------------------ Now Playing */

function NowPlaying() {
  const [status, setStatus] = useState<MusicStatus | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const next = await getMusicStatus()
      setStatus(next)
      setError(next.error || null)
    } catch (cause) {
      setError(message(cause, 'Could not read Spotify status.'))
    }
  }, [])

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    if (params.get('music') === 'connected') {
      setNotice('Spotify connected.')
      window.history.replaceState({}, '', window.location.pathname)
    } else if (params.get('music') === 'error') {
      setError('Spotify login did not finish. Try Connect Spotify again.')
      window.history.replaceState({}, '', window.location.pathname)
    }
    void refresh()
    const timer = window.setInterval(() => {
      if (status?.connected) void refresh()
    }, 12000)
    return () => window.clearInterval(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refresh])

  async function connect() {
    setBusy('connect')
    setError(null)
    try {
      const result = await getMusicLoginUrl()
      if (!result.configured || !result.url) {
        setError(result.message || 'Spotify is not configured on the server yet.')
        return
      }
      window.location.href = result.url
    } catch (cause) {
      setError(message(cause, 'Could not start Spotify login.'))
    } finally {
      setBusy(null)
    }
  }

  async function act(action: string) {
    setBusy(action)
    setError(null)
    setNotice(null)
    try {
      const result = await controlMusic({ action })
      if (!result.ok) {
        setError(result.error || 'Spotify did not accept that action.')
      } else {
        if (result.message) setNotice(result.message)
        await refresh()
      }
    } catch (cause) {
      setError(message(cause, 'Could not reach Spotify.'))
    } finally {
      setBusy(null)
    }
  }

  const track = status?.track ?? null
  const progress = track && track.duration_ms > 0 ? Math.min(100, (track.progress_ms / track.duration_ms) * 100) : 0

  return (
    <section aria-labelledby="now-playing-title" className="haven-music-card panel">
      <div className="haven-section-head" style={{ marginBottom: 0 }}>
        <h2 id="now-playing-title">Now Playing</h2>
        {status?.connected && (
          <button className="button button-quiet" disabled={busy !== null} onClick={() => void connect()} type="button" style={{ padding: '6px 12px', fontSize: 11 }}>
            Reconnect
          </button>
        )}
      </div>

      {!status ? (
        <p className="haven-empty">Checking Spotify...</p>
      ) : !status.configured ? (
        <div>
          <p className="haven-empty">
            Spotify is not configured on the Nexus server yet. Add SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET on Railway, then come back and connect your account. No song is shown until then.
          </p>
        </div>
      ) : !status.connected ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="haven-music-row">
            <div className="haven-album" aria-hidden="true">
              <IconMusic />
            </div>
            <div>
              <span className="haven-now-pill">Not connected</span>
              <p className="haven-music-artist" style={{ marginTop: 8 }}>
                Connect your Spotify account so Nexus can play, pause, skip, change volume and start a song or playlist when you ask. It needs Spotify Premium for playback control.
              </p>
            </div>
          </div>
          <button className="button button-primary" disabled={busy !== null} onClick={() => void connect()} type="button">
            {busy === 'connect' ? 'Opening Spotify...' : 'Connect Spotify'}
          </button>
        </div>
      ) : (
        <>
          <div className="haven-music-row">
            <div className="haven-album">
              {track?.album_art ? <img alt={`${track.title} album art`} src={track.album_art} /> : <IconMusic />}
            </div>
            <div style={{ minWidth: 0, flex: 1 }}>
              <span className="haven-now-pill">
                <svg aria-hidden="true" fill="currentColor" height="10" viewBox="0 0 10 10" width="10">
                  <circle cx="5" cy="5" r="5" />
                </svg>
                {track?.is_playing ? 'Now Playing' : track ? 'Paused' : 'Idle'}
              </span>
              <div className="haven-music-title">{track?.title ?? 'Nothing playing'}</div>
              <div className="haven-music-artist">{track?.artist ?? `Connected as ${status.display_name || 'Spotify'}`}</div>
              {track && (
                <div className="haven-music-artist" style={{ marginTop: 4 }}>
                  {fmtTime(track.progress_ms)} / {fmtTime(track.duration_ms)}
                  {track.device ? ` · ${track.device}` : ''}
                </div>
              )}
            </div>
          </div>
          {track && (
            <div className="haven-progress" aria-hidden="true">
              <span style={{ width: `${progress}%` }} />
            </div>
          )}
          <div className="haven-music-controls">
            <button aria-label="Previous song" className="haven-music-btn" disabled={busy !== null} onClick={() => void act('previous')} type="button">
              <IconPrev />
            </button>
            <button
              aria-label={track?.is_playing ? 'Pause' : 'Play'}
              className="haven-music-btn haven-music-btn-play"
              disabled={busy !== null}
              onClick={() => void act(track?.is_playing ? 'pause' : 'play')}
              type="button"
            >
              <IconPlayPause playing={Boolean(track?.is_playing)} />
            </button>
            <button aria-label="Next song" className="haven-music-btn" disabled={busy !== null} onClick={() => void act('next')} type="button">
              <IconNext />
            </button>
          </div>
          <p className="haven-empty" style={{ margin: 0, textAlign: 'center' }}>
            Ask Nexus in chat: “play lo-fi playlist”, “pause the music”, “skip this song” or “set volume to 40”.
          </p>
        </>
      )}
      {notice && <p className="form-note" style={{ margin: 0 }}>{notice}</p>}
      {error && <p className="error-banner" role="alert" style={{ margin: 0 }}>{error}</p>}
    </section>
  )
}

/* ------------------------------------------------------------ Home page */

function HomePage() {
  const navigate = useNavigate()
  const displayName = useDisplayName()
  const accountTimezone = useAccountTimezone(DEFAULT_GREETING_TIMEZONE)
  const greeting = greetingLine(new Date(), accountTimezone, displayName)
  const [summary, setSummary] = useState<HomeSummary | null>(null)
  const [summaryError, setSummaryError] = useState<string | null>(null)
  const [dials, setDials] = useState<Dials | null>(null)
  const [dialError, setDialError] = useState<string | null>(null)
  const [dialNotice, setDialNotice] = useState<string | null>(null)
  const [savingDials, setSavingDials] = useState(false)
  const [autonomy, setAutonomy] = useState<AutonomyStatus | null>(null)
  const [autonomyBusy, setAutonomyBusy] = useState(false)
  const [autonomyError, setAutonomyError] = useState<string | null>(null)
  const [prompt, setPrompt] = useState('')
  const [mode, setMode] = useState<'normal' | 'deep' | 'voice'>('normal')

  const refreshAutonomy = useCallback(async () => {
    try {
      const next = await getAutonomyStatus()
      setAutonomy(next)
      setAutonomyError(null)
    } catch (cause) {
      setAutonomyError(message(cause, 'Could not read the Nexus switch.'))
    }
  }, [])

  const load = useCallback(async () => {
    try {
      const [home, dialData] = await Promise.all([
        getHomeSummary(),
        getDials().catch(() => null),
        refreshAutonomy(),
      ])
      setSummary(home)
      if (dialData) setDials(dialData.dials)
      setSummaryError(null)
    } catch (cause) {
      setSummaryError(message(cause, 'Could not load your home summary.'))
    }
  }, [refreshAutonomy])

  useEffect(() => {
    void load()
  }, [load])

  useEffect(() => {
    const timer = window.setInterval(() => {
      void refreshAutonomy()
    }, 5000)
    return () => window.clearInterval(timer)
  }, [refreshAutonomy])

  const saveTimer = useRef<number | null>(null)
  const pendingDial = useRef<Partial<{ work_level: string; money_cap_usd: number; people_cap: number }>>({})

  const queueSave = useCallback((patch: Partial<{ work_level: string; money_cap_usd: number; people_cap: number }>) => {
    pendingDial.current = { ...pendingDial.current, ...patch }
    if (saveTimer.current) window.clearTimeout(saveTimer.current)
    saveTimer.current = window.setTimeout(async () => {
      const send = pendingDial.current
      pendingDial.current = {}
      setSavingDials(true)
      setDialError(null)
      try {
        const saved = await saveDials(send)
        setDials(saved.dials)
        setDialNotice('Saved. Nexus now uses these caps.')
      } catch (cause) {
        setDialError(message(cause, 'Could not save the dials.'))
      } finally {
        setSavingDials(false)
      }
    }, 350)
  }, [])

  useEffect(() => () => {
    if (saveTimer.current) window.clearTimeout(saveTimer.current)
  }, [])

  const levels = dials?.work_levels ?? []
  const workIndex = useMemo(() => {
    if (!dials) return 0
    const found = dials.work_levels.findIndex((item) => item.key === dials.work_level)
    return found < 0 ? 0 : found
  }, [dials])

  async function toggleAutonomy() {
    if (!autonomy || autonomyBusy) return
    setAutonomyBusy(true)
    setAutonomyError(null)
    try {
      // Flush any dial change first so the switch starts with the caps on screen.
      if (saveTimer.current) {
        window.clearTimeout(saveTimer.current)
        saveTimer.current = null
      }
      const pending = pendingDial.current
      if (Object.keys(pending).length > 0) {
        pendingDial.current = {}
        const saved = await saveDials(pending)
        setDials(saved.dials)
      }
      const next = await setAutonomySwitch(!autonomy.enabled)
      setAutonomy(next)
      setDialNotice(
        next.enabled
          ? 'Nexus is ON. It works on its own with the dial caps shown.'
          : 'Nexus is OFF. New autonomous work stopped; a running pass can finish.',
      )
    } catch (cause) {
      setAutonomyError(message(cause, 'Could not change the Nexus switch.'))
    } finally {
      setAutonomyBusy(false)
    }
  }

  function setWork(index: number) {
    if (!dials || dials.work_levels.length === 0) return
    const next = dials.work_levels[Math.max(0, Math.min(dials.work_levels.length - 1, index))] as WorkLevel
    setDials({ ...dials, work_level: next.key, work: next })
    queueSave({ work_level: next.key })
  }

  function setMoney(usd: number) {
    if (!dials) return
    const clamped = Math.max(0, Math.min(1000, Math.round(usd * 100) / 100))
    setDials({ ...dials, money_cap_usd: clamped, money_cap_cents: Math.round(clamped * 100) })
    queueSave({ money_cap_usd: clamped })
  }

  function setPeople(count: number) {
    if (!dials) return
    const clamped = Math.max(0, Math.min(500, Math.round(count)))
    setDials({ ...dials, people_cap: clamped })
    queueSave({ people_cap: clamped })
  }

  function startChat(text: string, target = '/chat') {
    const cleaned = text.trim()
    if (cleaned) askNexus(cleaned)
    navigate(target)
  }

  function submitPrompt(event: FormEvent) {
    event.preventDefault()
    const cleaned = prompt.trim()
    if (!cleaned) return
    const prefix = mode === 'deep' ? 'Think deeply and check your steps: ' : ''
    setPrompt('')
    startChat(`${prefix}${cleaned}`)
  }

  const quickActions = [
    { label: 'Chat', icon: <IconChat />, run: () => startChat(prompt) },
    { label: 'Build', icon: <IconBuild />, run: () => navigate('/builder') },
    { label: 'Research', icon: <IconResearch />, run: () => navigate('/research') },
    { label: 'Post', icon: <IconPost />, run: () => navigate('/websites') },
    { label: 'Fix', icon: <IconFix />, run: () => navigate('/control-room') },
  ]

  return (
    <div className="haven-home">
      <header className="haven-hero panel">
        <div className="haven-orb-row">
          <span aria-hidden="true" className="haven-orb-dot" />
          <p className="eyebrow" style={{ margin: 0 }}>Nexus brief</p>
        </div>
        <h1>{greeting}.</h1>
        <p className="haven-brief">
          {summary?.brief ?? 'Loading what Nexus did since last time...'}
        </p>
        {summaryError && (
          <p className="error-banner" role="alert" style={{ margin: 0 }}>
            {summaryError}
          </p>
        )}

        <form className="haven-prompt" onSubmit={submitPrompt}>
          <textarea
            aria-label="Ask Nexus"
            onChange={(event) => setPrompt(event.target.value)}
            placeholder="Ask Nexus to build, research, fix, post or run a job on your devices..."
            rows={3}
            value={prompt}
          />
          <div className="haven-prompt-bar">
            <div className="haven-chips" role="group" aria-label="Prompt mode">
              <button aria-pressed={mode === 'normal'} className="haven-chip" onClick={() => setMode('normal')} type="button">
                Normal
              </button>
              <button aria-pressed={mode === 'deep'} className="haven-chip" onClick={() => setMode('deep')} type="button">
                <IconDeep /> Deep Think
              </button>
              <button aria-pressed={mode === 'voice'} className="haven-chip" onClick={() => setMode('voice')} type="button">
                <IconVoice /> Voice
              </button>
            </div>
            <button className="button button-primary" type="submit">
              {mode === 'deep' ? 'Think' : mode === 'voice' ? 'Open voice chat' : 'Send'}
            </button>
          </div>
          {mode === 'voice' && (
            <p className="haven-empty" style={{ margin: 0 }}>
              Voice opens the chat where the microphone button listens and speaks. Turn on the mic there after you send.
            </p>
          )}
        </form>

        <div className="haven-pills" aria-label="Quick actions">
          {quickActions.map((item) => (
            <button className="haven-pill" key={item.label} onClick={item.run} type="button">
              {item.icon}
              {item.label}
            </button>
          ))}
        </div>
      </header>

      <section
        aria-labelledby="haven-autonomy-title"
        className={`haven-autonomy panel${autonomy?.enabled ? ' is-on' : ''}`}
      >
        <div className="haven-autonomy-head">
          <button
            aria-label={autonomy?.enabled ? 'Turn Nexus master switch off' : 'Turn Nexus master switch on'}
            aria-pressed={Boolean(autonomy?.enabled)}
            className="haven-power"
            disabled={autonomyBusy || !autonomy}
            onClick={() => void toggleAutonomy()}
            type="button"
          >
            <svg aria-hidden="true" fill="none" height="30" stroke="currentColor" strokeLinecap="round" strokeWidth="2.4" viewBox="0 0 24 24" width="30">
              <path d="M12 3v9" />
              <path d="M6.3 6.8a8.5 8.5 0 1 0 11.4 0" />
            </svg>
          </button>
          <div className="haven-autonomy-copy">
            <p className="eyebrow">Master switch</p>
            <h2 id="haven-autonomy-title">
              {!autonomy
                ? 'Reading the switch…'
                : autonomy.enabled
                  ? 'Nexus is ON'
                  : 'Nexus is OFF'}
            </h2>
            <p className="haven-autonomy-lede" role="status">
              {!autonomy
                ? 'Loading the live state from your account.'
                : autonomy.enabled
                  ? autonomy.running
                    ? `Working on its own now. One pass started ${fmtWhen(autonomy.started_at)}. This pass can finish if you turn the switch off.`
                    : `Switch is on${autonomy.last_result?.at ? ` · last pass ${fmtWhen(autonomy.last_result.at)}` : ''}. The loop runs every ${Math.round((autonomy.interval_seconds || 900) / 60)} minutes.`
                  : 'New autonomous work is stopped. A pass already running can finish. Reload keeps this off state.'}
            </p>
          </div>
          <span className={`haven-autonomy-pill${autonomy?.enabled ? ' is-on' : ''}`}>
            <i aria-hidden="true" />
            {autonomy?.enabled ? 'ON' : 'OFF'}
          </span>
        </div>

        {autonomy && (
          <>
            <div className="haven-autonomy-caps" aria-label="Dials feeding this switch">
              <span><b>{autonomy.caps.work_label}</b> work dial</span>
              <span><b>${Number(autonomy.caps.money_cap_usd).toFixed(2)}</b> money cap · over this still asks you</span>
              <span><b>{autonomy.caps.people_cap}</b> people / day</span>
              <span><b>{autonomy.caps.sent_today}</b> sent today</span>
            </div>
            {autonomy.unavailable.length > 0 && (
              <ul aria-label="Unavailable parts" className="haven-autonomy-warn">
                {autonomy.unavailable.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            )}
            {autonomy.enabled && (
              <div className="haven-autonomy-live">
                <div className="haven-autonomy-live-head">
                  <span className={`haven-live-dot${autonomy.running ? ' is-live' : ''}`} aria-hidden="true" />
                  <strong>{autonomy.running ? 'Pass in progress' : 'Switch on, waiting for the next pass'}</strong>
                </div>
                {autonomy.current_job ? (
                  <p className="haven-autonomy-job">
                    <span>{autonomy.current_job.title}</span>
                    <em>{autonomy.current_job.status}</em>
                  </p>
                ) : (
                  <p className="haven-autonomy-job">
                    <span>No autonomous job yet. The first pass will show here as it runs.</span>
                  </p>
                )}
              </div>
            )}
            <div className="haven-autonomy-feed">
              <div className="haven-autonomy-feed-head">
                <h3>Activity feed</h3>
                <Link className="button button-quiet" style={{ padding: '6px 12px', fontSize: 11 }} to="/pipeline">
                  Open pipeline log
                </Link>
              </div>
              {autonomy.activity.length === 0 ? (
                <p className="haven-empty" style={{ margin: 0 }}>
                  No autonomous jobs yet. Discovered companies, contact lookups, outreach batches, replies and Builder handoffs will appear here.
                </p>
              ) : (
                <ul className="haven-autonomy-list">
                  {autonomy.activity.slice(0, 5).map((job) => (
                    <li key={job.id}>
                      <span className="haven-autonomy-job-title">{job.title}</span>
                      <span className="haven-autonomy-job-meta">{job.status} · {fmtWhen(job.created_at)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <p className="haven-autonomy-note">{autonomy.note}</p>
          </>
        )}
        {autonomyError && (
          <p className="error-banner" role="alert" style={{ margin: 0 }}>
            {autonomyError}
          </p>
        )}
      </section>

      <section className="haven-grid-hero" aria-label="Nexus stats">
        <article className="haven-stat-hero panel">
          <div className="haven-stat-label">{summary?.hero.label ?? 'Nexus jobs done'}</div>
          <div className="haven-stat-value">{summary?.hero.display ?? '0'}</div>
          {summary?.hero && <DeltaRow stat={summary.hero} />}
          {summary?.hero && !summary.hero.has_data && (
            <p className="haven-empty" style={{ margin: 0 }}>
              None yet. Real completed jobs will fill this chart. No placeholder numbers.
            </p>
          )}
          <Sparkline points={summary?.hero.spark ?? []} />
        </article>

        <article className="haven-side-rows panel">
          {(summary?.side ?? [
            { label: 'Sites built', value: 0, display: '0', delta: { value: 0, percent: 0, direction: 'up' as const }, has_data: false },
            { label: 'Chats answered', value: 0, display: '0', delta: { value: 0, percent: 0, direction: 'up' as const }, has_data: false },
            { label: 'Connector tool calls', value: 0, display: '0', delta: { value: 0, percent: 0, direction: 'up' as const }, has_data: false },
          ]).map((stat) => (
            <div className="haven-side-row" key={stat.label}>
              <span>{stat.label}</span>
              <strong>{stat.display}</strong>
            </div>
          ))}
        </article>
      </section>

      <section className="haven-section panel" aria-labelledby="haven-activity-title">
        <div className="haven-section-head">
          <h2 id="haven-activity-title">Recent activity</h2>
          <Link className="button button-quiet" style={{ padding: '6px 12px', fontSize: 11 }} to="/overview">
            Open Overview
          </Link>
        </div>
        {!summary || summary.activity.length === 0 ? (
          <p className="haven-empty">No activity yet. Jobs, connector calls, approvals and built sites will appear here as they happen.</p>
        ) : (
          <div className="haven-table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Description</th>
                  <th>Outcome</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {summary.activity.map((item, index) => (
                  <tr key={`${item.date}-${index}`}>
                    <td style={{ whiteSpace: 'nowrap' }}>{fmtDate(item.date)}</td>
                    <td style={{ color: '#f2ede1', fontWeight: 600 }}>{item.description}</td>
                    <td>{item.outcome}</td>
                    <td>
                      <StatusPill status={item.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="haven-dials-grid" aria-label="Control dials">
        <HavenDial
          id="work"
          label="How hard Nexus works"
          show={dials?.work.label ?? (levels[workIndex]?.label ?? 'Normal')}
          sublabel={dials?.work.note ?? 'Drives tool calls, retries, agents and model tier.'}
          value={levels.length > 1 ? workIndex / (levels.length - 1) : 0.5}
          onChange={(next) => setWork(Math.round(next * Math.max(0, levels.length - 1)))}
          onStep={(dir) => setWork(workIndex + dir)}
          powerOn={Boolean(autonomy?.enabled)}
          powerBusy={autonomyBusy || !autonomy}
          onPowerToggle={() => void toggleAutonomy()}
        />
        <HavenDial
          id="money"
          label="Money"
          show={`$${Number(dials?.money_cap_usd ?? 5).toFixed(2)}`}
          sublabel="Monthly cap in dollars. Agents stop and ask before going over it."
          value={Math.min(1, (dials?.money_cap_usd ?? 5) / 1000)}
          onChange={(next) => setMoney(Math.round(next * 1000))}
          onStep={(dir) => setMoney((dials?.money_cap_usd ?? 5) + dir * 5)}
          powerOn={Boolean(autonomy?.enabled)}
          powerBusy={autonomyBusy || !autonomy}
          onPowerToggle={() => void toggleAutonomy()}
        />
        <HavenDial
          id="people"
          label="People"
          show={`${dials?.people_cap ?? 20}`}
          sublabel="People Nexus may email or message per day. Outreach jobs obey it."
          value={Math.min(1, (dials?.people_cap ?? 20) / 500)}
          onChange={(next) => setPeople(Math.round(next * 500))}
          onStep={(dir) => setPeople((dials?.people_cap ?? 20) + dir * 5)}
          powerOn={Boolean(autonomy?.enabled)}
          powerBusy={autonomyBusy || !autonomy}
          onPowerToggle={() => void toggleAutonomy()}
        />
      </section>
      <p className="haven-empty" style={{ margin: 0 }}>
        The round power button in the middle of any dial is the same master switch. Each dial sets the limits Nexus works under while it is on.
      </p>
      {(dialError || dialNotice || savingDials) && (
        <p className={dialError ? 'error-banner' : 'form-note'} role={dialError ? 'alert' : undefined} style={{ margin: 0 }}>
          {dialError || (savingDials ? 'Saving dials...' : dialNotice)}
        </p>
      )}

      <section className="haven-two-col" aria-label="How Nexus did it and chat">
        <article className="haven-section panel" aria-labelledby="haven-how-title">
          <div className="haven-section-head">
            <h2 id="haven-how-title">How we&apos;ve done it</h2>
          </div>
          <ul className="haven-how-list">
            {(summary?.how ?? []).map((item) => (
              <li key={item.stat}>
                <strong>{item.stat}</strong>
                <span>{item.line}</span>
              </li>
            ))}
            {!summary && <li><span>Loading the real counts...</span></li>}
          </ul>
        </article>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
          <article className="haven-section panel" aria-labelledby="haven-agents-title">
            <div className="haven-section-head">
              <h2 id="haven-agents-title">AI agents running</h2>
              <span className="haven-agents-badge">
                {summary?.agents_running ?? 0}
                <small>{summary?.pending_approvals ? `${summary.pending_approvals} approval(s) waiting` : 'live jobs and workers'}</small>
              </span>
            </div>
            <p className="haven-empty" style={{ marginTop: 0 }}>
              Counts real running or queued jobs, local runner work and clone workers. Approvals waiting for your OK are never run until you approve.
            </p>
          </article>

          <article className="haven-section panel" aria-labelledby="haven-conv-title">
            <div className="haven-section-head">
              <h2 id="haven-conv-title">Recent conversations</h2>
              <Link className="button button-quiet" style={{ padding: '6px 12px', fontSize: 11 }} to="/chat">
                Open chat
              </Link>
            </div>
            {!summary || summary.conversations.length === 0 ? (
              <p className="haven-empty">No conversations yet. Ask Nexus something in the prompt box above.</p>
            ) : (
              <ul className="haven-conv-list">
                {summary.conversations.map((item) => (
                  <li key={item.id}>
                    <Link to={`/conversations/${encodeURIComponent(item.id)}`}>
                      <span style={{ overflowWrap: 'anywhere' }}>{item.title}</span>
                      <time dateTime={item.updated_at ?? undefined}>{fmtDate(item.updated_at)}</time>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </article>
        </div>
      </section>

      <NowPlaying />
    </div>
  )
}

export default HomePage
