import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  createLocalRunnerToken,
  createLocalRunnerWorkflow,
  getLocalRunnerStatus,
  listLocalRunnerWorkflows,
  listOrganizerRuns,
  saveOrganizerConfig,
  type LocalRunnerJob,
  type LocalRunnerStatus,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { localRunnerPage } from './destinations'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

type RuleDraft = { name: string; destination: string; extensions: string; keywords: string }

function when(value: string | null | undefined): string {
  if (!value) return ''
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function LocalRunnerPage() {
  const [status, setStatus] = useState<LocalRunnerStatus | null>(null)
  const [jobs, setJobs] = useState<LocalRunnerJob[]>([])
  const [runs, setRuns] = useState<{ id: number; source_folder: string; result: Record<string, unknown>; created_at: string }[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [token, setToken] = useState<string | null>(null)
  const [tokenBusy, setTokenBusy] = useState(false)

  const [sourceFolder, setSourceFolder] = useState('')
  const [fallback, setFallback] = useState('')
  const [rules, setRules] = useState<RuleDraft[]>([
    { name: '', destination: '', extensions: '', keywords: '' },
  ])
  const [savingRules, setSavingRules] = useState(false)

  const [workflowTitle, setWorkflowTitle] = useState('')
  const [workflowKind, setWorkflowKind] = useState('organize')
  const [specPath, setSpecPath] = useState('')
  const [outFolder, setOutFolder] = useState('')
  const [queuing, setQueuing] = useState(false)

  const refresh = useCallback(async () => {
    try {
      const [nextStatus, listed, organizerRuns] = await Promise.all([
        getLocalRunnerStatus(),
        listLocalRunnerWorkflows(),
        listOrganizerRuns(),
      ])
      setStatus(nextStatus)
      setJobs(listed.items ?? [])
      setRuns(organizerRuns.items ?? [])
      setError(null)
      if (nextStatus.organizer) {
        setSourceFolder((current) => current || nextStatus.organizer.source_folder || '')
        setFallback((current) => current || nextStatus.organizer.fallback_destination || '')
        if (nextStatus.organizer.rules.length > 0) {
          setRules(
            (current) =>
              current.length === 1 && !current[0].destination
                ? nextStatus.organizer.rules.map((rule) => ({
                    name: rule.name,
                    destination: rule.destination,
                    extensions: rule.extensions.join(', '),
                    keywords: rule.keywords.join(', '),
                  }))
                : current,
          )
        }
      }
    } catch (cause) {
      setError(message(cause, 'Could not load the local runner.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function makeToken() {
    setTokenBusy(true)
    setError(null)
    setNotice(null)
    try {
      const created = await createLocalRunnerToken()
      setToken(created.token)
      setNotice('New runner token created. Copy it now; it is shown only this once.')
      await refresh()
    } catch (cause) {
      setError(message(cause, 'Could not create a runner token.'))
    } finally {
      setTokenBusy(false)
    }
  }

  function updateRule(index: number, patch: Partial<RuleDraft>) {
    setRules((current) => current.map((rule, i) => (i === index ? { ...rule, ...patch } : rule)))
  }

  async function submitRules(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSavingRules(true)
    setError(null)
    setNotice(null)
    try {
      const saved = await saveOrganizerConfig({
        source_folder: sourceFolder.trim(),
        fallback_destination: fallback.trim(),
        rules: rules.filter((rule) => rule.destination.trim()),
      })
      setStatus((current) => (current ? { ...current, organizer: saved } : current))
      setNotice(`Organizer rules saved: ${saved.rules.length} rule(s).`)
    } catch (cause) {
      setError(message(cause, 'Could not save the organizer rules.'))
    } finally {
      setSavingRules(false)
    }
  }

  async function queueWorkflow(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setQueuing(true)
    setError(null)
    setNotice(null)
    try {
      const payload =
        workflowKind === 'reel'
          ? { spec_path: specPath.trim(), out_folder: outFolder.trim() }
          : {}
      const created = await createLocalRunnerWorkflow({
        title: workflowTitle.trim(),
        kind: workflowKind,
        payload,
      })
      setWorkflowTitle('')
      setSpecPath('')
      setOutFolder('')
      setNotice(`Queued workflow: ${created.title}. Your local runner will claim it.`)
      await refresh()
    } catch (cause) {
      setError(message(cause, 'Could not queue that workflow.'))
    } finally {
      setQueuing(false)
    }
  }

  const apiBase =
    (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim() ||
    'https://nexus-backend-production-893e2b23.up.railway.app'
  const runCommand = `python scripts/nexus_local_runner.py --api ${apiBase} --token ${token ?? 'nxr_your_token'} --watch --organize`
  const organizeOnce = `python scripts/nexus_local_runner.py --api ${apiBase} --token ${token ?? 'nxr_your_token'} --organize-once`

  return (
    <section aria-labelledby="local-runner-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={localRunnerPage} />
        <p className="eyebrow">Tools</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="local-runner-title">
            Local runner
          </h1>
          <span className="status-pill">
            {status?.paired ? `Paired · last seen ${when(status.last_seen_at) || 'not yet'}` : 'Not paired'}
          </span>
        </div>
        <p className="section-lede">
          Runs real workflows on your own machine. Queue an auto-organizer pass or a reel
          render here, then start the runner script on that computer. The server is cloud
          only and cannot touch your disk by itself.
        </p>
      </header>

      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}
      {notice && <p className="form-note mb-3">{notice}</p>}
      {loading && <p className="empty-state">Loading local runner…</p>}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="space-y-4">
          <section className="panel" aria-labelledby="runner-pair-title">
            <div className="panel-head">
              <h2 className="panel-title" id="runner-pair-title">
                1. Pair this machine
              </h2>
              <span className="panel-tag">
                {status?.paired ? 'Runner token is saved' : 'No runner token yet'}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                className="button button-primary"
                disabled={tokenBusy}
                onClick={() => void makeToken()}
                type="button"
              >
                {tokenBusy ? 'Creating…' : status?.paired ? 'Create a new runner token' : 'Create runner token'}
              </button>
              <button className="button button-quiet" onClick={() => void refresh()} type="button">
                Refresh
              </button>
            </div>
            {token && (
              <div className="mt-3 rounded-2xl border border-amber-400/30 bg-amber-400/[0.06] p-3">
                <p className="text-[11px] font-semibold text-amber-200">
                  Copy this token now. It is shown once and never again.
                </p>
                <code className="mt-2 block break-all rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-xs text-slate-100">
                  {token}
                </code>
              </div>
            )}
            <div className="mt-3 space-y-1.5 text-[11px] text-slate-500">
              <p>Run on your machine from the NexusCore folder:</p>
              <code className="block break-all rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-slate-300">
                {runCommand}
              </code>
              <p>Organizer only, now:</p>
              <code className="block break-all rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-slate-300">
                {organizeOnce}
              </code>
              <p>{status?.limits}</p>
            </div>
          </section>

          <section className="panel" aria-labelledby="runner-organizer-title">
            <div className="panel-head">
              <h2 className="panel-title" id="runner-organizer-title">
                2. Auto-organizer places
              </h2>
              <span className="panel-tag">You pick every folder</span>
            </div>
            <form className="form-grid" onSubmit={submitRules}>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="field" htmlFor="organizer-source">
                  <span>Source folder on your machine</span>
                  <input
                    id="organizer-source"
                    maxLength={500}
                    onChange={(event) => setSourceFolder(event.target.value)}
                    placeholder="/Users/hilal/Downloads"
                    value={sourceFolder}
                  />
                </label>
                <label className="field" htmlFor="organizer-fallback">
                  <span>Fallback destination (optional)</span>
                  <input
                    id="organizer-fallback"
                    maxLength={500}
                    onChange={(event) => setFallback(event.target.value)}
                    placeholder="/Users/hilal/Documents/Other"
                    value={fallback}
                  />
                </label>
              </div>
              <div className="space-y-2">
                {rules.map((rule, index) => (
                  <div
                    className="grid gap-2 rounded-2xl border border-white/10 bg-white/[0.02] p-3 sm:grid-cols-[1fr_1.2fr_0.7fr_0.8fr_auto]"
                    key={index}
                  >
                    <input
                      aria-label="Rule name"
                      className="rounded-xl border border-white/10 bg-white/[0.03] px-2.5 py-2 text-xs text-slate-200"
                      onChange={(event) => updateRule(index, { name: event.target.value })}
                      placeholder="Invoices"
                      value={rule.name}
                    />
                    <input
                      aria-label="Destination folder"
                      className="rounded-xl border border-white/10 bg-white/[0.03] px-2.5 py-2 text-xs text-slate-200"
                      onChange={(event) => updateRule(index, { destination: event.target.value })}
                      placeholder="/Users/hilal/Finance/Invoices"
                      value={rule.destination}
                    />
                    <input
                      aria-label="Extensions"
                      className="rounded-xl border border-white/10 bg-white/[0.03] px-2.5 py-2 text-xs text-slate-200"
                      onChange={(event) => updateRule(index, { extensions: event.target.value })}
                      placeholder=".pdf, .png"
                      value={rule.extensions}
                    />
                    <input
                      aria-label="Keywords"
                      className="rounded-xl border border-white/10 bg-white/[0.03] px-2.5 py-2 text-xs text-slate-200"
                      onChange={(event) => updateRule(index, { keywords: event.target.value })}
                      placeholder="invoice, receipt"
                      value={rule.keywords}
                    />
                    <button
                      className="row-action"
                      onClick={() => setRules((current) => current.filter((_, i) => i !== index))}
                      type="button"
                    >
                      Remove
                    </button>
                  </div>
                ))}
              </div>
              <div className="form-actions">
                <button
                  className="button button-quiet"
                  onClick={() =>
                    setRules((current) => [
                      ...current,
                      { name: '', destination: '', extensions: '', keywords: '' },
                    ])
                  }
                  type="button"
                >
                  Add rule
                </button>
                <button className="button button-primary" disabled={savingRules} type="submit">
                  {savingRules ? 'Saving…' : 'Save organizer rules'}
                </button>
              </div>
              <p className="form-note">
                A rule matches when the extension is in its list and a keyword appears in the
                file name (leave keywords empty to match only by extension). Files never get
                deleted. A name clash becomes “name (2).ext”.
              </p>
            </form>
          </section>

          <section className="panel" aria-labelledby="runner-queue-title">
            <div className="panel-head">
              <h2 className="panel-title" id="runner-queue-title">
                3. Queue a workflow
              </h2>
              <span className="panel-tag">{jobs.length} queued or done</span>
            </div>
            <form className="form-grid" onSubmit={queueWorkflow}>
              <div className="grid gap-3 sm:grid-cols-[1fr_180px]">
                <label className="field" htmlFor="runner-workflow-title">
                  <span>Workflow title</span>
                  <input
                    id="runner-workflow-title"
                    maxLength={160}
                    onChange={(event) => setWorkflowTitle(event.target.value)}
                    placeholder="Organize new downloads"
                    value={workflowTitle}
                  />
                </label>
                <label className="field" htmlFor="runner-workflow-kind">
                  <span>Workflow kind</span>
                  <select
                    id="runner-workflow-kind"
                    onChange={(event) => setWorkflowKind(event.target.value)}
                    value={workflowKind}
                  >
                    <option value="organize">Auto-organizer</option>
                    <option value="reel">Existing reel runner</option>
                  </select>
                </label>
              </div>
              {workflowKind === 'reel' && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="field" htmlFor="runner-spec-path">
                    <span>Runner spec path on your machine</span>
                    <input
                      id="runner-spec-path"
                      onChange={(event) => setSpecPath(event.target.value)}
                      placeholder="/Users/hilal/Downloads/runner-spec.json"
                      value={specPath}
                    />
                  </label>
                  <label className="field" htmlFor="runner-out-folder">
                    <span>Output library folder</span>
                    <input
                      id="runner-out-folder"
                      onChange={(event) => setOutFolder(event.target.value)}
                      placeholder="/Users/hilal/Reels/library"
                      value={outFolder}
                    />
                  </label>
                </div>
              )}
              <div className="form-actions">
                <button
                  className="button button-primary"
                  disabled={queuing || !workflowTitle.trim()}
                  type="submit"
                >
                  {queuing ? 'Queuing…' : 'Queue workflow'}
                </button>
              </div>
              <p className="form-note">
                The reel workflow calls the existing <code>scripts/reel_runner.py</code> on your
                machine. It needs FFmpeg, ffprobe, Node 22+, edge-tts and faster-whisper there.
                The auto-organizer needs only Python and access to your folders.
              </p>
            </form>

            {jobs.length > 0 && (
              <ul className="mt-4 space-y-2">
                {jobs.map((job) => (
                  <li
                    className="rounded-2xl border border-white/10 bg-white/[0.02] p-3"
                    key={job.id}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-xs font-semibold text-slate-100">{job.title}</p>
                      <span
                        className={
                          job.status === 'done'
                            ? 'rounded-full border border-teal/35 bg-teal/10 px-2 py-0.5 text-[10px] text-teal-200'
                            : job.status === 'failed'
                              ? 'rounded-full border border-rose-400/35 bg-rose-400/10 px-2 py-0.5 text-[10px] text-rose-200'
                              : job.status === 'running'
                                ? 'rounded-full border border-sky-400/35 bg-sky-400/10 px-2 py-0.5 text-[10px] text-sky-200'
                                : 'rounded-full border border-white/10 px-2 py-0.5 text-[10px] text-slate-400'
                        }
                      >
                        {job.status}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-slate-500">
                      {job.kind} · queued {when(job.created_at)}
                      {job.finished_at ? ` · finished ${when(job.finished_at)}` : ''}
                    </p>
                    {job.error && (
                      <p className="mt-1 text-[11px] text-rose-300">{job.error}</p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        <aside className="space-y-4">
          <section className="panel" aria-labelledby="runner-runs-title">
            <div className="panel-head">
              <h2 className="panel-title" id="runner-runs-title">
                Organizer runs
              </h2>
              <span className="panel-tag">{status?.organizer_runs ?? runs.length}</span>
            </div>
            {runs.length === 0 ? (
              <p className="empty-state">
                No organizer runs reported yet. Run the script with --organize-once or
                --watch --organize.
              </p>
            ) : (
              <ul className="space-y-2">
                {runs.map((run) => (
                  <li
                    className="rounded-2xl border border-white/10 bg-white/[0.02] p-3 text-xs text-slate-300"
                    key={run.id}
                  >
                    <p className="font-semibold text-slate-100">
                      {String((run.result as { moved_count?: number }).moved_count ?? 0)} file(s) moved
                    </p>
                    <p className="mt-0.5 break-all text-[11px] text-slate-500">
                      {run.source_folder || 'No source folder'} · {when(run.created_at)}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <section className="panel" aria-labelledby="runner-missing-title">
            <div className="panel-head">
              <h2 className="panel-title" id="runner-missing-title">
                What it needs
              </h2>
            </div>
            <ul className="space-y-1.5 text-xs leading-relaxed text-slate-400">
              <li>· Your machine awake with Python 3.11 or newer and this repo.</li>
              <li>· Network access to the Nexus backend and a runner token.</li>
              <li>· For reel workflows: FFmpeg, ffprobe, Node 22+, edge-tts and faster-whisper on that machine.</li>
              <li>· No model file is needed for organizer or reel workflows. A local model step would need a GGUF model file and llama-cpp-python.</li>
              <li>· Nexus cannot reach your disk from the cloud. Nothing moves until you run the script.</li>
            </ul>
          </section>
        </aside>
      </div>
    </section>
  )
}

export default LocalRunnerPage
