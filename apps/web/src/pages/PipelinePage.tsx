import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  getPipelineOverview,
  runPipelineNow,
  updatePipelineSettings,
  type PipelineJob,
  type PipelineSettings,
} from '../lib/api'
import { ingestOrbPipelineJobs, setOrbWork } from '../lib/orbState'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { pipelinePage } from './destinations'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function when(value: string | null | undefined): string {
  if (!value) return '—'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

function detailLines(job: PipelineJob): string[] {
  const detail = job.detail || {}
  const lines: string[] = []
  const leads = Array.isArray(detail.leads) ? detail.leads : []
  for (const raw of leads) {
    if (!raw || typeof raw !== 'object') continue
    const lead = raw as Record<string, unknown>
    const parts = [
      lead.name,
      lead.city,
      lead.contact_person ? `contact: ${lead.contact_person}` : '',
      lead.email ? `email: ${lead.email}` : '',
      lead.phone ? `phone: ${lead.phone}` : '',
      lead.site_status ? `site: ${lead.site_status}` : '',
      lead.source ? `source: ${lead.source}` : '',
      lead.fix_note ? `fix: ${lead.fix_note}` : '',
    ].filter(Boolean)
    if (parts.length) lines.push(parts.join(' · '))
  }
  if (detail.body) lines.push(`Reply: ${String(detail.body)}`)
  if (detail.reply_draft) lines.push(`Draft reply ready: ${String(detail.reply_draft)}`)
  if (detail.note) lines.push(String(detail.note))
  if (detail.site_id) {
    lines.push(
      `Site: ${String(detail.site_id)} · launch-ready: ${
        detail.launch_ready ? 'yes' : 'no'
      } · published: ${detail.published ? 'yes' : 'no (waiting for owner)'}`,
    )
  }
  if (Array.isArray(detail.required_failed) && detail.required_failed.length) {
    lines.push(`Required checklist failures: ${detail.required_failed.join(', ')}`)
  }
  if (detail.query) lines.push(`Search: ${String(detail.query)}`)
  if (detail.cap) lines.push(`Daily cap: ${String(detail.cap)}`)
  return lines
}

function PipelinePage() {
  const [settings, setSettings] = useState<PipelineSettings | null>(null)
  const [jobs, setJobs] = useState<PipelineJob[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [running, setRunning] = useState(false)
  const [capInput, setCapInput] = useState('10')

  const refresh = useCallback(async () => {
    try {
      const data = await getPipelineOverview()
      setSettings(data.settings)
      setCapInput(String(data.settings.daily_send_cap))
      setJobs(data.jobs)
      ingestOrbPipelineJobs(data.jobs)
      setError(null)
    } catch (cause) {
      setError(message(cause, 'Could not read the auto pipeline.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function saveSettings(changes: Partial<PipelineSettings>) {
    setSaving(true)
    setNotice(null)
    setError(null)
    try {
      const data = await updatePipelineSettings(changes)
      setSettings(data.settings)
      setCapInput(String(data.settings.daily_send_cap))
      setNotice('Pipeline settings saved.')
    } catch (cause) {
      setError(message(cause, 'Could not save pipeline settings.'))
    } finally {
      setSaving(false)
    }
  }

  async function submitCap(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const parsed = Number.parseInt(capInput, 10)
    if (!Number.isFinite(parsed) || parsed < 1) {
      setError('Daily cap must be a whole number of 1 or more.')
      return
    }
    await saveSettings({ daily_send_cap: parsed })
  }

  async function runNow() {
    setRunning(true)
    setNotice(null)
    setError(null)
    setOrbWork('pipeline', 'Running a pipeline pass')
    try {
      await runPipelineNow()
      setNotice('Pipeline pass finished. Read the job log below.')
      await refresh()
    } catch (cause) {
      setError(message(cause, 'Could not run the pipeline.'))
    } finally {
      setOrbWork('pipeline', null)
      setRunning(false)
    }
  }

  return (
    <section className="page">
      <header className="page-head">
        <div>
          <p className="page-kicker">Auto pipeline</p>
          <h1 className="page-title">
            <PageHeaderIcon page={pipelinePage} />
            Pipeline
          </h1>
          <span className="status-pill">Discovery · Outreach · Replies · Partners · Build</span>
        </div>
        <p className="section-lede">
          Nexus finds local businesses without a strong website, emails them under one daily cap,
          reads replies, adds interested businesses to Partners, and hands interested leads to the
          Builder. Sites wait for your approval; nothing publishes on its own.
        </p>
      </header>

      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}
      {notice && <p className="form-note">{notice}</p>}

      <section className="panel" aria-labelledby="pipeline-settings-title">
        <div className="panel-head">
          <h2 className="panel-title" id="pipeline-settings-title">
            Switches and cap
          </h2>
          <span className="panel-tag">{saving ? 'Saving…' : 'Owner controls'}</span>
        </div>
        {loading || !settings ? (
          <p className="empty-state">Loading pipeline settings…</p>
        ) : (
          <div className="form-grid">
            <label className="field" htmlFor="pipeline-paused">
              <span>Pause whole pipeline</span>
              <input
                id="pipeline-paused"
                type="checkbox"
                checked={settings.paused}
                disabled={saving}
                onChange={(event) => void saveSettings({ paused: event.target.checked })}
              />
              <small>
                Stops discovery, sending, Partner sync and Builder handoff. Opt-out replies are
                still recorded.
              </small>
            </label>
            <label className="field" htmlFor="pipeline-sending-paused">
              <span>Pause only sending</span>
              <input
                id="pipeline-sending-paused"
                type="checkbox"
                checked={settings.sending_paused}
                disabled={saving}
                onChange={(event) =>
                  void saveSettings({ sending_paused: event.target.checked })
                }
              />
              <small>Keeps reading replies and logging jobs but sends no outbound email.</small>
            </label>
            <form className="field" onSubmit={submitCap}>
              <label htmlFor="pipeline-cap">Daily outbound email cap</label>
              <input
                id="pipeline-cap"
                min={1}
                max={100}
                type="number"
                value={capInput}
                disabled={saving}
                onChange={(event) => setCapInput(event.target.value)}
              />
              <div className="form-actions">
                <button className="button button-primary" disabled={saving} type="submit">
                  Save cap
                </button>
                <button
                  className="button button-quiet"
                  disabled={running}
                  onClick={() => void runNow()}
                  type="button"
                >
                  {running ? 'Running…' : 'Run pipeline now'}
                </button>
              </div>
            </form>
          </div>
        )}
        <p className="form-note">
          Settings: <code>pipeline_paused</code>, <code>pipeline_sending_paused</code>,{' '}
          <code>pipeline_daily_send_cap</code> (default 10).
        </p>
      </section>

      <section className="panel" aria-labelledby="pipeline-log-title">
        <div className="panel-head">
          <h2 className="panel-title" id="pipeline-log-title">
            Job log
          </h2>
          <span className="panel-tag">
            {jobs.length} {jobs.length === 1 ? 'job' : 'jobs'}
          </span>
        </div>
        {loading ? (
          <p className="empty-state">Loading the pipeline job log…</p>
        ) : jobs.length === 0 ? (
          <p className="empty-state">
            No pipeline jobs yet. Nexus runs discovery on the 15-minute check and logs every step
            here.
          </p>
        ) : (
          <table className="data-table">
            <caption className="visually-hidden">Pipeline jobs</caption>
            <thead>
              <tr>
                <th scope="col">When</th>
                <th scope="col">Job</th>
                <th scope="col">Status</th>
                <th scope="col">What happened</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => {
                const lines = detailLines(job)
                return (
                  <tr key={job.id}>
                    <th scope="row">{when(job.created_at)}</th>
                    <td>
                      <strong>{job.title}</strong>
                      <br />
                      <span className="page-kicker">{job.job_type}</span>
                    </td>
                    <td>{job.status}</td>
                    <td>
                      <p>{job.summary}</p>
                      {job.error && <p className="form-note-error">{job.error}</p>}
                      {lines.length > 0 && (
                        <ul>
                          {lines.map((line, index) => (
                            <li key={`${job.id}-${index}`}>{line}</li>
                          ))}
                        </ul>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </section>
    </section>
  )
}

export default PipelinePage
