import { useContext, useEffect, useState } from 'react'
import { AuthContext } from '../lib/auth'
import {
  getCallSummary,
  getModelStatus,
  getNexusActivity,
  getPipelineOverview,
  getResearcherOverview,
  listBuiltSites,
} from '../lib/api'
import { useLiteMode } from '../lib/liteMode'
import { startVisiblePolling } from '../lib/polling'
import {
  MORNING_BRIEF_RETENTION_DAYS,
  buildMorningBrief,
  morningBriefRecord,
  saveMorningBriefRecord,
  useMorningBriefHistory,
  type MorningBrief as MorningBriefData,
} from '../lib/morningBrief'
import Icon from './Icon'

const COLLAPSED_LINES = 2

function BriefSection({
  title,
  lines,
  collapsed,
  tone,
}: {
  title: string
  lines: string[]
  collapsed: boolean
  tone?: 'due' | 'needs'
}) {
  const shown = collapsed ? lines.slice(0, COLLAPSED_LINES) : lines
  return (
    <section
      className={`brief-section${tone ? ` brief-section-${tone}` : ''}`}
      data-testid={`morning-brief-${title.toLowerCase().replace(/\s+/g, '-')}`}
    >
      <h3>{title}</h3>
      <ul>
        {shown.map((line, index) => (
          <li key={`${title}-${index}`}>{line}</li>
        ))}
      </ul>
    </section>
  )
}

function isQuiet(brief: { happened: string[]; due: string[]; needs: string[] }): boolean {
  return (
    brief.happened.length === 1 &&
    brief.happened[0] === 'Nothing today.' &&
    brief.due.length === 1 &&
    brief.due[0] === 'Nothing due today.' &&
    brief.needs.length === 1 &&
    brief.needs[0] === 'Nothing needs you.'
  )
}

/**
 * The morning brief card at the top of Overview. It is built only from
 * existing records. Lite mode renders the same text as plain text with no
 * polling and no animation.
 */
export default function MorningBrief() {
  const auth = useContext(AuthContext)
  const lite = useLiteMode()
  const owner =
    !auth?.session.user ||
    Boolean(auth.session.user.is_admin || auth.session.user.local)
  const history = useMorningBriefHistory()
  const [brief, setBrief] = useState<MorningBriefData | null>(null)
  const [expanded, setExpanded] = useState(false)
  const [selectedDate, setSelectedDate] = useState<string | null>(null)

  useEffect(() => {
    if (!owner) return
    let active = true
    const load = async () => {
      const [activity, pipeline, sites, leads, calls, status] = await Promise.allSettled([
        getNexusActivity(),
        getPipelineOverview(),
        listBuiltSites(),
        getResearcherOverview(),
        getCallSummary(),
        getModelStatus(),
      ])
      if (!active) return
      const backendDown =
        activity.status === 'rejected' && status.status === 'rejected'
      const next = buildMorningBrief({
        now: new Date(),
        backendDown,
        passes: activity.status === 'fulfilled' ? activity.value.passes : undefined,
        notices: activity.status === 'fulfilled' ? activity.value.notices : undefined,
        jobs: pipeline.status === 'fulfilled' ? pipeline.value.jobs : undefined,
        settings: pipeline.status === 'fulfilled' ? pipeline.value.settings : null,
        builtSites: sites.status === 'fulfilled' ? sites.value : undefined,
        leads: leads.status === 'fulfilled' ? leads.value.leads : undefined,
        followUpsDue: calls.status === 'fulfilled' ? calls.value.follow_ups_due : null,
      })
      setBrief(next)
      saveMorningBriefRecord(morningBriefRecord(next))
    }
    void load()
    if (lite.effective) {
      return () => {
        active = false
      }
    }
    const stop = startVisiblePolling(load, 15_000)
    return () => {
      active = false
      stop()
    }
  }, [owner, lite.effective])

  if (!owner) return null

  const selectedRecord = selectedDate
    ? history.find((record) => record.date === selectedDate) ?? null
    : null
  const shown: MorningBriefData | null = selectedRecord
    ? {
        ...selectedRecord,
        generated_at: selectedRecord.saved_at,
      }
    : brief

  if (!shown) {
    return (
      <article
        aria-label="Morning brief"
        className="brief-card brief-card-loading"
        data-testid="morning-brief"
      >
        <div className="brief-card-top">
          <span className="brief-card-kicker">
            <Icon name="book-open" size={15} />
            Morning brief
          </span>
        </div>
        <p className="brief-loading">Reading what happened since yesterday…</p>
      </article>
    )
  }

  const pastRecords = history.filter((record) => record.date !== shown.date)
  const quiet = isQuiet(shown)

  return (
    <article
      aria-labelledby="morning-brief-title"
      className={`brief-card${quiet ? ' brief-card-quiet' : ''}`}
      data-lite={lite.effective ? 'true' : undefined}
      data-testid="morning-brief"
    >
      <div className="brief-card-top">
        <div className="brief-card-heading">
          <span className="brief-card-kicker">
            <Icon name="book-open" size={15} />
            Morning brief
          </span>
          <h2 id="morning-brief-title">{shown.dateLabel}</h2>
        </div>
        {!lite.effective && (
          <button
            aria-expanded={expanded}
            className="brief-toggle"
            onClick={() => setExpanded((value) => !value)}
            type="button"
          >
            {expanded ? 'Show less' : 'Show all'}
          </button>
        )}
      </div>

      {lite.effective ? (
        <pre className="brief-plain-text" data-testid="morning-brief-text">
          {shown.text}
        </pre>
      ) : (
        <>
          <div className="brief-grid" data-testid="morning-brief-text">
            <BriefSection
              collapsed={!expanded}
              lines={shown.happened}
              title="What happened"
            />
            <BriefSection
              collapsed={!expanded}
              lines={shown.due}
              title="What is due"
              tone="due"
            />
            <BriefSection
              collapsed={!expanded}
              lines={shown.needs}
              title="What needs you"
              tone="needs"
            />
          </div>

          {expanded && (
            <div className="brief-history" data-testid="morning-brief-history">
              <div className="brief-history-head">
                <p className="brief-history-title">
                  Past briefs{' '}
                  <span>
                    last {MORNING_BRIEF_RETENTION_DAYS} days
                  </span>
                </p>
                {selectedRecord && (
                  <button
                    className="brief-history-today"
                    onClick={() => setSelectedDate(null)}
                    type="button"
                  >
                    Back to today
                  </button>
                )}
              </div>
              <div aria-label="Past briefs" className="brief-history-list" role="group">
                <button
                  aria-pressed={!selectedRecord}
                  className={!selectedRecord ? 'is-active' : undefined}
                  onClick={() => setSelectedDate(null)}
                  type="button"
                >
                  Today · {brief?.dateLabel ?? shown.dateLabel}
                </button>
                {pastRecords.map((record) => (
                  <button
                    aria-pressed={selectedRecord?.date === record.date}
                    className={selectedRecord?.date === record.date ? 'is-active' : undefined}
                    key={record.date}
                    onClick={() => setSelectedDate(record.date)}
                    type="button"
                  >
                    {record.dateLabel}
                  </button>
                ))}
              </div>
              {pastRecords.length === 0 && (
                <p className="brief-history-empty">
                  Older briefs will appear here. Nexus keeps the last{' '}
                  {MORNING_BRIEF_RETENTION_DAYS} days.
                </p>
              )}
            </div>
          )}
        </>
      )}
    </article>
  )
}
