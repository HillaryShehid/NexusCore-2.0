import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useAccountTimezone, useDisplayName } from '../lib/auth'
import {
  ApiError,
  getCallSummary,
  getLeaderboard,
  getPaymentSummary,
  listBuiltSites,
  listCalls,
  listConversations,
  listMemories,
  listReminders,
  listWebsites,
  type BuiltSiteSummary,
  type CallRecord,
  type CallSummary,
  type ConversationSummary,
  type LeaderboardData,
  type Memory,
  type PaymentSummary,
  type Reminder,
  type Website,
} from '../lib/api'
import { describeModel, useModelStatus } from '../lib/useModelStatus'
import { useOrbState } from '../lib/orbState'
import { supportsViewTransition } from '../lib/paths'
import { askNexus } from '../lib/nexusBus'
import { DEFAULT_GREETING_TIMEZONE, greetingWord } from '../lib/greeting'
import { useTour } from '../components/AppTour'
import Icon from '../components/Icon'
import { chatPage, livePages } from './destinations'
import DeferredChart from '../components/charts/DeferredChart'
import AnimatedNumber from '../components/AnimatedNumber'
import OverviewOrb from '../components/OverviewOrb'
import OrbModeSwitch from '../components/OrbModeSwitch'
import NexusActivityPanel from '../components/NexusActivityPanel'
import MorningBrief from '../components/MorningBrief'
import OverviewJobsStatus from '../components/OverviewJobsStatus'

const OUTCOME_LABELS: Record<string, string> = {
  connected: 'Connected',
  no_answer: 'No answer',
  callback: 'Call back later',
  interested: 'Interested',
  not_interested: 'Not interested',
}

function when(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatMoney(cents: number, currency: string): string {
  try {
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency,
      maximumFractionDigits: cents % 100 === 0 ? 0 : 2,
    }).format(cents / 100)
  } catch {
    return `${currency} ${(cents / 100).toFixed(0)}`
  }
}

const QUICK_STARTS = [
  { label: 'Build a website', to: '/builder', icon: 'blocks' as const },
  { label: 'Answer a question', to: '/research', icon: 'book-open' as const },
  { label: 'Check calls', to: '/calls', icon: 'phone' as const },
  { label: 'Client add-ons', to: '/client-addons', icon: 'addons' as const },
]

function OverviewPage() {
  const { startTour } = useTour()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const vt = supportsViewTransition()
  const { status, failed } = useModelStatus()
  const model = describeModel(status, failed)
  const orb = useOrbState()
  const name = useDisplayName()
  const accountTimezone = useAccountTimezone(DEFAULT_GREETING_TIMEZONE)
  const [summary, setSummary] = useState<CallSummary | null>(null)
  const [calls, setCalls] = useState<CallRecord[]>([])
  const [board, setBoard] = useState<LeaderboardData | null>(null)
  const [monthlyBoard, setMonthlyBoard] = useState<LeaderboardData | null>(null)
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [reminders, setReminders] = useState<Reminder[]>([])
  const [memories, setMemories] = useState<Memory[]>([])
  const [payments, setPayments] = useState<PaymentSummary | null>(null)
  const [websites, setWebsites] = useState<Website[]>([])
  const [builtSites, setBuiltSites] = useState<BuiltSiteSummary[]>([])
  const [secondary, setSecondary] = useState({
    paymentsLoaded: false,
    paymentsFailed: false,
    websitesLoaded: false,
    websitesFailed: false,
    buildsLoaded: false,
    buildsFailed: false,
  })
  const [loadError, setLoadError] = useState<string | null>(null)
  const pageRef = useRef<HTMLDivElement | null>(null)
  const coreSlotRef = useRef<HTMLDivElement | null>(null)
  const askInputRef = useRef<HTMLInputElement | null>(null)
  const [orbReset, setOrbReset] = useState(0)
  const [ask, setAsk] = useState('')

  function submitAsk(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = ask.trim()
    if (!text) {
      askInputRef.current?.focus()
      return
    }
    askNexus(text)
    setAsk('')
    // Keep the public demo inside /demo when the ask box opens chat.
    navigate(pathname.startsWith('/demo') ? '/demo' : '/')
  }

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const [
          nextSummary,
          nextCalls,
          nextBoard,
          nextMonthlyBoard,
          nextConversations,
          nextReminders,
          nextMemories,
        ] = await Promise.all([
          getCallSummary(),
          listCalls(),
          getLeaderboard('weekly'),
          getLeaderboard('monthly'),
          listConversations(),
          listReminders(),
          listMemories(),
        ])
        if (cancelled) return
        setSummary(nextSummary)
        setCalls(nextCalls)
        setBoard(nextBoard)
        setMonthlyBoard(nextMonthlyBoard)
        setConversations(nextConversations)
        setReminders(nextReminders)
        setMemories(nextMemories)
        setLoadError(null)
      } catch (cause) {
        if (!cancelled) {
          // A failed read must not leave old totals on the page.
          setSummary(null)
          setCalls([])
          setBoard(null)
          setMonthlyBoard(null)
          setConversations([])
          setReminders([])
          setMemories([])
          setLoadError(
            cause instanceof ApiError
              ? cause.message
              : 'Could not read the stored activity.',
          )
        }
      }
    })()

    // Secondary tiles read independently so one missing source cannot blank the
    // page, and each one can show an honest failure instead of looking empty.
    void Promise.allSettled([
      getPaymentSummary(),
      listWebsites(),
      listBuiltSites(),
    ]).then(([payResult, siteResult, buildResult]) => {
      if (cancelled) return
      if (payResult.status === 'fulfilled') setPayments(payResult.value)
      if (siteResult.status === 'fulfilled') setWebsites(siteResult.value)
      if (buildResult.status === 'fulfilled') setBuiltSites(buildResult.value)
      setSecondary({
        paymentsLoaded: true,
        paymentsFailed: payResult.status === 'rejected',
        websitesLoaded: true,
        websitesFailed: siteResult.status === 'rejected',
        buildsLoaded: true,
        buildsFailed: buildResult.status === 'rejected',
      })
    })

    return () => {
      cancelled = true
    }
  }, [])

  const recentCalls = calls.slice(0, 3)
  const topRows = board?.rows.filter((row) => row.total > 0).slice(0, 3) ?? []
  const monthlyActivity = monthlyBoard
    ? [
        {
          label: 'Chat',
          tableLabel: 'Chat messages',
          value: monthlyBoard.totals.chat_messages,
        },
        {
          label: 'Team',
          tableLabel: 'Team messages',
          value: monthlyBoard.totals.team_messages,
        },
        { label: 'Chats', value: monthlyBoard.totals.chats },
        { label: 'Reminders', value: monthlyBoard.totals.reminders },
      ]
    : []
  const moneyTotals = payments?.totals ?? []
  const primaryMoney = moneyTotals[0] ?? null
  const moneyValue = primaryMoney
    ? formatMoney(primaryMoney.in_cents, primaryMoney.currency)
    : '—'
  const moneyNote = primaryMoney
    ? `received in ${primaryMoney.currency} this month`
    : !secondary.paymentsLoaded
      ? 'Reading payments'
      : secondary.paymentsFailed
        ? 'Payments could not be read'
        : 'No paid income recorded this month'
  const modelsReady = status
    ? status.model_connected
      ? Math.max(1, status.active_keys)
      : 0
    : '—'
  const modelsNote = status?.last_provider
    ? `Last route: ${status.last_provider}`
    : model.live
      ? 'A model route is answering'
      : 'No model route is answering yet'
  const sitesUp = websites.filter((site) => site.status === 'up').length
  const sitesDown = websites.filter((site) => site.status === 'down').length
  const directoryPages = [chatPage, ...livePages]

  return (
    <div className="dashboard nx-bento-page" ref={pageRef}>
      <header className="nx-bento-head nx-hero">
        <div className="nx-bento-side nx-hero-visual">
          <div className="nx-overview-core-stage">
            <div className="nx-core-stage-head">
              <span className="nx-core-stage-title">
                <span className={`dot ${orb.state !== 'idle' || model.live ? 'dot-live' : 'dot-idle'}`} />
                Nexus core · {orb.label}
              </span>
              <div className="nx-core-stage-head-actions">
                <span className="nx-core-stage-meta">Drag · tilt · poke</span>
                <OrbModeSwitch />
              </div>
            </div>
            <div aria-hidden="true" className="nx-core-stage-slot" ref={coreSlotRef}>
              <span className="nx-core-stage-slot-label">Core bay</span>
            </div>
            <div className="nx-core-stage-foot">
              <span title={orb.detail}>{orb.detail}</span>
              <button
                className="nx-core-reset"
                onClick={() => setOrbReset((value) => value + 1)}
                type="button"
              >
                Reset orb
              </button>
            </div>
          </div>
        </div>
        <div className="nx-bento-intro nx-hero-intro">
          <p className="eyebrow">Overview</p>
          <h1 className="nx-page-title">
            {greetingWord(new Date(), accountTimezone)}, <em className="nx-page-name">{name}.</em>
          </h1>
          <p className="nx-page-lede">
            What would you like to do today? Ask Nexus, or start with one of these.
          </p>
          <form className="nx-ask" onSubmit={submitAsk}>
            <label className="visually-hidden" htmlFor="overview-ask">
              Ask Nexus
            </label>
            <span aria-hidden="true" className="nx-ask-icon">
              <Icon name="nexus" size={18} />
            </span>
            <input
              autoComplete="off"
              id="overview-ask"
              onChange={(event) => setAsk(event.target.value)}
              placeholder="Ask Nexus…"
              ref={askInputRef}
              value={ask}
            />
            <button className="button button-primary nx-ask-send" type="submit">
              Ask
              <Icon name="arrow-right" size={15} />
            </button>
          </form>
          <div aria-label="Quick starts" className="nx-mode-chips" role="group">
            <button
              className="nx-mode-chip"
              onClick={() => askInputRef.current?.focus()}
              type="button"
            >
              <Icon name="nexus" size={14} />
              Ask Nexus
            </button>
            {QUICK_STARTS.map((item) => (
              <Link className="nx-mode-chip" key={item.to} to={item.to} viewTransition={vt}>
                <Icon name={item.icon} size={14} />
                {item.label}
              </Link>
            ))}
          </div>
          <p className="nx-page-note">
            Every number below is counted from records in the database. A failed read shows a
            dash, never an invented figure.
          </p>
          <div className="nx-bento-actions">
            <Link className="nx-btn nx-btn-primary" to="/" viewTransition>
              <Icon name="nexus" size={16} />
              Open chat
            </Link>
            <button className="nx-btn nx-btn-ghost" onClick={startTour} type="button">
              Replay the tour
            </button>
          </div>
        </div>
      </header>

      <OverviewOrb
        onWake={() => navigate(pathname.startsWith('/demo') ? '/demo' : '/')}
        pageRef={pageRef}
        resetTick={orbReset}
        slotRef={coreSlotRef}
      />

      {loadError && (
        <p className="error-banner" role="alert">
          {loadError}
        </p>
      )}

      <section aria-label="Workspace overview" className="nx-bento" data-tour="bento">
        <article className="nx-tile nx-tile-money nx-tile-span-6">
          <div className="nx-tile-top">
            <p className="nx-tile-label">Money in</p>
            <span className="nx-tile-tag">{payments?.current_month ?? 'This month'}</span>
          </div>
          <p className="nx-tile-value nx-tile-value-hero">
            {primaryMoney ? (
              <AnimatedNumber
                format={(amount) => formatMoney(Math.round(amount), primaryMoney.currency)}
                value={primaryMoney.in_cents}
              />
            ) : (
              moneyValue
            )}
          </p>
          <p className="nx-tile-foot">{moneyNote}</p>
          {moneyTotals.length > 1 ? (
            <ul aria-label="Other currencies this month" className="nx-money-list">
              {moneyTotals.slice(1).map((total) => (
                <li key={total.currency}>
                  <span>{total.currency}</span>
                  <strong>{formatMoney(total.in_cents, total.currency)}</strong>
                  <span>in</span>
                </li>
              ))}
            </ul>
          ) : (
            <ul aria-hidden="true" className="nx-money-list nx-money-list-reserve">
              <li>
                <span>&nbsp;</span>
                <strong>&nbsp;</strong>
                <span>&nbsp;</span>
              </li>
            </ul>
          )}
          <Link className="nx-tile-link" to="/payments" viewTransition={vt}>
            Open Payments
            <Icon name="arrow-right" size={15} />
          </Link>
        </article>

        <article className="nx-tile nx-tile-stat nx-tile-span-3">
          <div className="nx-tile-top">
            <p className="nx-tile-label">Calls today</p>
            <span aria-hidden="true" className="nx-tile-glyph">
              <Icon name="phone" size={18} />
            </span>
          </div>
          <p className="nx-tile-value">
            {summary ? (
              <AnimatedNumber format={(amount) => String(Math.round(amount))} value={summary.calls_today} />
            ) : (
              '—'
            )}
          </p>
          <p className="nx-tile-foot">
            {summary ? `${summary.total_calls} recorded in total` : 'Reading records'}
          </p>
          <Link className="nx-tile-link" to="/calls" viewTransition={vt}>
            Open Calls
            <Icon name="arrow-right" size={15} />
          </Link>
        </article>

        <article className="nx-tile nx-tile-stat nx-tile-span-3">
          <div className="nx-tile-top">
            <p className="nx-tile-label">Follow-ups due</p>
            <span aria-hidden="true" className="nx-tile-glyph">
              <Icon name="message-circle" size={18} />
            </span>
          </div>
          <p className="nx-tile-value">
            {summary ? (
              <AnimatedNumber
                format={(amount) => String(Math.round(amount))}
                value={summary.follow_ups_due}
              />
            ) : (
              '—'
            )}
          </p>
          <p className="nx-tile-foot">
            {summary
              ? `${summary.interested} interested of ${summary.total_businesses} businesses`
              : 'Date reached or passed'}
          </p>
          <Link className="nx-tile-link" to="/calls" viewTransition={vt}>
            See who is due
            <Icon name="arrow-right" size={15} />
          </Link>
        </article>

        <article className="nx-tile nx-tile-activity nx-tile-span-8 nx-tile-tall">
          <div className="nx-tile-top">
            <div>
              <p className="nx-tile-label">Latest activity</p>
              <h2 className="nx-tile-title">The last 30 days, drawn in</h2>
            </div>
            <span className="nx-tile-tag">{board?.window_label ?? 'Stored records'}</span>
          </div>
          <div className="nx-chart-wrap">
            <DeferredChart
              barLineCap="butt"
              data={monthlyActivity}
              description="Counted from chats, team messages and reminders recorded in the last 30 days."
              emptyMessage={
                loadError
                  ? 'The stored activity could not be read.'
                  : monthlyBoard
                    ? 'No activity is stored for the last 30 days yet.'
                    : 'Reading stored activity…'
              }
              pending={!monthlyBoard && !loadError}
              series={[{ key: 'value', label: 'Count', color: 'var(--chart-line-primary)' }]}
              title="Activity, last 30 days"
              valueHeading="Action"
            />
          </div>
          <dl className="nx-pulse-row">
            <div>
              <dt>Chats</dt>
              <dd>{monthlyBoard ? monthlyBoard.totals.chats : '—'}</dd>
            </div>
            <div>
              <dt>Chat messages</dt>
              <dd>{monthlyBoard ? monthlyBoard.totals.chat_messages : '—'}</dd>
            </div>
            <div>
              <dt>Reminders</dt>
              <dd>{monthlyBoard ? monthlyBoard.totals.reminders : '—'}</dd>
            </div>
            <div>
              <dt>Saved facts</dt>
              <dd>{memories.length}</dd>
            </div>
          </dl>
        </article>

        <article className="nx-tile nx-tile-models nx-tile-span-4">
          <div className="nx-tile-top">
            <p className="nx-tile-label">Models ready</p>
            <span className={`dot ${model.live ? 'dot-live' : 'dot-idle'}`} />
          </div>
          <p className="nx-tile-value">
            {typeof modelsReady === 'number' ? (
              <AnimatedNumber format={(amount) => String(Math.round(amount))} value={modelsReady} />
            ) : (
              modelsReady
            )}
          </p>
          <p className="nx-tile-foot">{modelsNote}</p>
          <div className="nx-model-bar" aria-hidden="true">
            <span className={model.live ? 'is-live' : ''} />
          </div>
          <p className="nx-tile-note">{model.detail}</p>
          <Link className="nx-tile-link" to="/router" viewTransition={vt}>
            Open NexusRoute
            <Icon name="arrow-right" size={15} />
          </Link>
        </article>

        <article className="nx-tile nx-tile-builds nx-tile-span-5">
          <div className="nx-tile-top">
            <p className="nx-tile-label">Website builds</p>
            <span className="nx-tile-tag">Builder + Websites</span>
          </div>
          {!secondary.buildsLoaded ? (
            <p className="nx-tile-empty">Reading built sites…</p>
          ) : builtSites.length === 0 ? (
            <p className="nx-tile-empty">
              {secondary.buildsFailed ? (
                'Built sites could not be read.'
              ) : (
                <>
                  No built sites yet.{' '}
                  <Link className="inline-link" to="/builder" viewTransition={vt}>
                    Describe one in Builder.
                  </Link>
                </>
              )}
            </p>
          ) : (
            <ul className="nx-build-list">
              {builtSites.slice(0, 2).map((site) => {
                const chip = site.published
                  ? 'ready'
                  : site.status === 'failed'
                    ? 'archived'
                    : 'draft'
                return (
                  <li key={site.id}>
                    <span className="nx-build-name">{site.title}</span>
                    <span className={`nx-chip nx-chip-${chip}`}>
                      {site.published ? 'published' : site.status}
                    </span>
                  </li>
                )
              })}
            </ul>
          )}
          <p className="nx-tile-foot">
            {!secondary.websitesLoaded
              ? 'Reading websites'
              : secondary.websitesFailed
                ? 'Websites could not be read'
                : websites.length > 0
                  ? `${sitesUp} up · ${sitesDown} down · ${websites.length - sitesUp - sitesDown} unchecked`
                  : 'No websites on the watch list yet'}
          </p>
          <div className="nx-tile-links">
            <Link className="nx-tile-link" to="/builder" viewTransition={vt}>
              Builder
              <Icon name="arrow-right" size={15} />
            </Link>
            <Link className="nx-tile-link" to="/websites" viewTransition={vt}>
              Websites
              <Icon name="arrow-right" size={15} />
            </Link>
          </div>
        </article>

        <article className="nx-tile nx-tile-team nx-tile-span-3">
          <div className="nx-tile-top">
            <p className="nx-tile-label">Team activity</p>
            <span className="nx-tile-tag">This week</span>
          </div>
          {topRows.length === 0 ? (
            <p className="nx-tile-empty">
              No activity is stored for this week yet.
            </p>
          ) : (
            <ol className="nx-leader-list">
              {topRows.map((row, index) => (
                <li key={row.user_id}>
                  <span className="nx-leader-rank">{index + 1}</span>
                  <span className="nx-leader-name">{row.display_name}</span>
                  <strong>{row.total}</strong>
                </li>
              ))}
            </ol>
          )}
          <Link className="nx-tile-link" to="/leaderboard" viewTransition={vt}>
            Full leaderboard
            <Icon name="arrow-right" size={15} />
          </Link>
        </article>

        <article className="nx-tile nx-tile-pulse nx-tile-span-4">
          <div className="nx-tile-top">
            <p className="nx-tile-label">Your workspace</p>
            <span className="nx-tile-tag">Counted now</span>
          </div>
          <ul className="nx-pulse-list">
            <li>
              <strong>{conversations.length}</strong>{' '}
              {conversations.length === 1 ? 'Nexus chat' : 'Nexus chats'}
            </li>
            <li>
              <strong>{reminders.length}</strong> pending{' '}
              {reminders.length === 1 ? 'reminder' : 'reminders'}
            </li>
            <li>
              <strong>{memories.length}</strong> saved{' '}
              {memories.length === 1 ? 'memory' : 'memories'}
            </li>
            <li>
              <strong>{summary?.total_businesses ?? '—'}</strong> recorded{' '}
              {summary?.total_businesses === 1 ? 'business' : 'businesses'}
            </li>
          </ul>
          <Link className="nx-tile-link" to="/finder" viewTransition={vt}>
            Search with Finder
            <Icon name="arrow-right" size={15} />
          </Link>
        </article>

        <article className="nx-tile nx-tile-pages nx-tile-span-8">
          <div className="nx-tile-top">
            <div>
              <p className="nx-tile-label">Full workspace</p>
              <h2 className="nx-tile-title">Every page is live</h2>
            </div>
            <span className="nx-tile-tag">{directoryPages.length} pages</span>
          </div>
          <p className="nx-tile-foot">
            Each destination opens a page with stored data or real system status. There are
            no empty shells.
          </p>
          <div className="nx-page-directory">
            {directoryPages.map((page) => (
              <Link
                className="nx-page-chip"
                key={page.path}
                title={page.description}
                to={page.path}
                viewTransition={vt}
              >
                <span aria-hidden="true" className="nx-page-chip-icon">
                  <Icon name={page.icon} size={15} />
                </span>
                {page.label}
              </Link>
            ))}
          </div>
        </article>

        <article className="nx-tile nx-tile-assistant nx-tile-span-12">
          <div className="nx-tile-top">
            <div>
              <p className="nx-tile-label">Nexus assistant</p>
              <h2 className="nx-tile-title">Talk, remember, and start real work</h2>
            </div>
            <span className="nx-tile-tag">Own key for other apps</span>
          </div>
          <p className="nx-tile-foot">
            Nexus remembers you, speaks in your Nexus voice and shows what it did
            under each answer. Risky steps stop for your OK.
          </p>
          <Link className="nx-tile-link" to="/assistant" viewTransition={vt}>
            Open Nexus assistant
            <Icon name="arrow-right" size={15} />
          </Link>
        </article>

        <NexusActivityPanel />
      </section>

      <section aria-labelledby="overview-recent-title" className="nx-recent-panel">
        <div className="nx-recent-head">
          <h2 className="nx-recent-title" id="overview-recent-title">Recent</h2>
          <Link className="nx-recent-more" to="/calls" viewTransition={vt}>
            All calls
            <Icon name="arrow-right" size={14} />
          </Link>
        </div>
        {recentCalls.length === 0 ? (
          <p className="nx-recent-empty">
            No calls are recorded yet.{' '}
            <Link className="inline-link" to="/calls">
              Add a business and log a call.
            </Link>
          </p>
        ) : (
          <ul className="nx-recent-list">
            {recentCalls.map((call) => (
              <li key={call.id}>
                <span className="nx-call-main">
                  <strong>{call.business_name}</strong>
                  <span>
                    {call.caller} · {OUTCOME_LABELS[call.outcome] ?? call.outcome}
                  </span>
                </span>
                <time dateTime={call.created_at}>{when(call.created_at)}</time>
              </li>
            ))}
          </ul>
        )}
      </section>

      <details className="nx-more-panels" open>
        <summary>More details and tools</summary>
        <MorningBrief />
        <OverviewJobsStatus />
      </details>
    </div>
  )
}

export default OverviewPage
