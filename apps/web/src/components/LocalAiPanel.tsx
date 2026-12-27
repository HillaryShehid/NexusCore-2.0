import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  buildLocalAiDataset,
  createLocalRunnerWorkflow,
  getLocalAiSettings,
  getLocalRunnerStatus,
  listLocalRunnerWorkflows,
  promoteLocalAi,
  revertLocalAi,
  saveLocalAiSettings,
  type LocalAiDatasetStats,
  type LocalAiEvalRun,
  type LocalAiSettings,
  type LocalAiTask,
  type LocalRunnerJob,
  type LocalRunnerStatus,
} from '../lib/api'
import { useLiteMode } from '../lib/liteMode'
import '../styles/41-local-ai.css'

const TASK_ORDER = ['route_pick', 'lesson_pick', 'judge_fail', 'paste_sort']

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function isMissingRoute(cause: unknown): boolean {
  return (
    cause instanceof ApiError &&
    (cause.code === 'not_found' || /not found/i.test(cause.message))
  )
}

function when(iso?: string | null): string {
  if (!iso) return 'Not yet'
  const value = new Date(iso)
  if (Number.isNaN(value.getTime())) return iso
  return value.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function pct(value?: number | null): string {
  const number = Number(value) || 0
  return `${Math.round(number * 1000) / 10}%`
}

function usd(cents?: number | null): string {
  const amount = Math.max(0, Number(cents) || 0) / 100
  return `$${amount.toFixed(2)}`
}

function ms(value?: number | null): string {
  const number = Math.max(0, Number(value) || 0)
  return `${Math.round(number * 10) / 10} ms`
}

function ChipIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="18" viewBox="0 0 24 24" width="18">
      <rect height="9" rx="2" stroke="currentColor" strokeWidth="1.7" width="9" x="7.5" y="7.5" />
      <path
        d="M10 4V2.5M14 4V2.5M10 21.5V20M14 21.5V20M4 10H2.5M4 14H2.5M21.5 10H20M21.5 14H20M17 10h2a2 2 0 0 1 2 2v0M7 14H5a2 2 0 0 1-2-2v0"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="1.7"
      />
    </svg>
  )
}

function DatabaseIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <ellipse cx="12" cy="5.5" rx="7" ry="3" stroke="currentColor" strokeWidth="1.7" />
      <path
        d="M5 5.5v6c0 1.7 3.1 3 7 3s7-1.3 7-3v-6M5 11.5v6c0 1.7 3.1 3 7 3s7-1.3 7-3v-6"
        stroke="currentColor"
        strokeWidth="1.7"
      />
    </svg>
  )
}

function SparkIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3ZM18.5 15.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8.8-2.2Z"
        stroke="currentColor"
        strokeLinejoin="round"
        strokeWidth="1.6"
      />
    </svg>
  )
}

function PromoteIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M12 19V5M6.5 10.5L12 5l5.5 5.5"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function RevertIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M12 5v14M6.5 13.5L12 19l5.5-5.5"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function RefreshIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="15" viewBox="0 0 24 24" width="15">
      <path
        d="M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2"
      />
    </svg>
  )
}

function CheckIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="13" viewBox="0 0 24 24" width="13">
      <path
        d="M5 12.5l4.5 4.5L19 7"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2.2"
      />
    </svg>
  )
}

function XIcon() {
  return (
    <svg aria-hidden="true" fill="none" height="13" viewBox="0 0 24 24" width="13">
      <path
        d="M6 6l12 12M18 6L6 18"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="2.2"
      />
    </svg>
  )
}

function taskRowsFrom(settings: LocalAiSettings | null, dataset?: LocalAiDatasetStats | null): LocalAiTask[] {
  if (settings?.task_list?.length) {
    const order = new Map(TASK_ORDER.map((task, index) => [task, index]))
    return [...settings.task_list].sort(
      (a, b) => (order.get(a.task) ?? 99) - (order.get(b.task) ?? 99),
    )
  }
  const counts = dataset?.tasks || {}
  return TASK_ORDER.filter((task) => counts[task]).map((task) => ({
    task,
    title: counts[task].title || task,
    description: '',
    enabled: Boolean(settings?.tasks?.[task]),
    active_slot: settings?.tasks?.[task] ? 'local' : 'nexusroute',
    active_label: settings?.tasks?.[task] ? 'local model' : 'NexusRoute',
    default_off: true,
  }))
}

/** Owner-only Local AI panel: dataset counts, eval numbers, promote and switches. */
export default function LocalAiPanel() {
  const lite = useLiteMode()
  const liteMode = Boolean(lite.effective)
  const [settings, setSettings] = useState<LocalAiSettings | null>(null)
  const [loading, setLoading] = useState(true)
  const [unavailable, setUnavailable] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [pathDraft, setPathDraft] = useState('')
  const [runner, setRunner] = useState<LocalRunnerStatus | null>(null)
  const [runnerJobs, setRunnerJobs] = useState<LocalRunnerJob[]>([])
  const [runnerPrompt, setRunnerPrompt] = useState('')
  const [runnerModelPath, setRunnerModelPath] = useState('')
  const [runnerBusy, setRunnerBusy] = useState(false)
  const [runnerError, setRunnerError] = useState<string | null>(null)
  const [runnerNotice, setRunnerNotice] = useState<string | null>(null)

  const reload = useCallback(async () => {
    const next = await getLocalAiSettings()
    setSettings(next)
    setUnavailable(false)
    return next
  }, [])

  const refreshRunner = useCallback(async () => {
    try {
      const [status, listed] = await Promise.all([
        getLocalRunnerStatus(),
        listLocalRunnerWorkflows(),
      ])
      setRunner(status)
      setRunnerJobs((listed.items ?? []).filter((job) => job.kind === 'agent').slice(0, 5))
      setRunnerError(null)
    } catch (cause) {
      setRunner(null)
      setRunnerJobs([])
      setRunnerError(message(cause, 'Could not read the local runner state.'))
    }
  }, [])

  useEffect(() => {
    void refreshRunner()
  }, [refreshRunner])

  async function queueAgentWorkflow() {
    if (runnerBusy || !runnerPrompt.trim()) return
    setRunnerBusy(true)
    setRunnerError(null)
    setRunnerNotice(null)
    try {
      const created = await createLocalRunnerWorkflow({
        title: `Local agent: ${runnerPrompt.trim().slice(0, 80)}`,
        kind: 'agent',
        payload: { prompt: runnerPrompt.trim(), model_path: runnerModelPath.trim() },
      })
      setRunnerNotice(
        runner?.online
          ? `Queued agent workflow ${created.id}. Your online runner will claim it.`
          : `Queued agent workflow ${created.id}. Your machine is offline, so it waits until the runner is online.`,
      )
      setRunnerPrompt('')
      await refreshRunner()
    } catch (cause) {
      setRunnerError(message(cause, 'Could not queue the agent workflow.'))
    } finally {
      setRunnerBusy(false)
    }
  }

  useEffect(() => {
    let active = true
    void (async () => {
      try {
        const next = await getLocalAiSettings()
        if (!active) return
        setSettings(next)
        setPathDraft(next.model_path || '')
        setUnavailable(false)
        setLoading(false)
      } catch (cause) {
        if (!active) return
        if (isMissingRoute(cause)) {
          setUnavailable(true)
        } else {
          setError(message(cause, 'Could not read Local AI settings.'))
        }
        setLoading(false)
      }
    })()
    return () => {
      active = false
    }
  }, [])

  async function runAction(key: string, work: () => Promise<void>) {
    if (busy) return
    setBusy(key)
    setError(null)
    setNotice(null)
    try {
      await work()
    } catch (cause) {
      if (isMissingRoute(cause)) {
        setUnavailable(true)
      } else {
        setError(message(cause, 'Local AI could not finish that change.'))
      }
    } finally {
      setBusy(null)
    }
  }

  async function buildDataset() {
    await runAction('build', async () => {
      const result = await buildLocalAiDataset()
      const next = await reload()
      setPathDraft(next.model_path || '')
      setNotice(result.message)
    })
  }

  async function refresh() {
    await runAction('refresh', async () => {
      const next = await reload()
      setPathDraft(next.model_path || '')
      setNotice('Local AI status refreshed.')
    })
  }

  async function toggleTask(task: LocalAiTask) {
    const nextValue = !task.enabled
    await runAction(`task:${task.task}`, async () => {
      const saved = await saveLocalAiSettings({ tasks: { [task.task]: nextValue } })
      setSettings(saved)
      setNotice(
        `${task.title} now uses ${nextValue ? 'the local model' : 'NexusRoute'}.`,
      )
    })
  }

  async function savePath() {
    await runAction('path', async () => {
      const saved = await saveLocalAiSettings({ model_path: pathDraft.trim() })
      setSettings(saved)
      setNotice('Model artifact path saved.')
    })
  }

  async function promote() {
    const latest = settings?.latest_eval
    if (!latest) return
    await runAction('promote', async () => {
      const result = await promoteLocalAi(latest.id)
      await reload()
      setNotice(result.message)
    })
  }

  async function revert() {
    await runAction('revert', async () => {
      const result = await revertLocalAi()
      await reload()
      setNotice(result.message)
    })
  }

  if (unavailable) return null

  const dataset = settings?.dataset || null
  const latest: LocalAiEvalRun | null = settings?.latest_eval || null
  const tasks = taskRowsFrom(settings, dataset)
  const enabledCount = tasks.filter((task) => Boolean(settings?.tasks?.[task.task])).length
  const canPromote = Boolean(
    latest && latest.eligible && settings?.has_artifact && !busy,
  )
  const canRevert = Boolean(
    enabledCount > 0 || settings?.promoted_eval_id,
  )
  const promoteNote = !latest
    ? 'No eval run yet. Run the eval harness after training.'
    : !latest.eligible
      ? 'This eval did not pass the promotion rule. A worse model is never promoted.'
      : !settings?.has_artifact
        ? 'No model artifact on disk yet. Copy the trained GGUF to the server and set its path first.'
        : 'Promote turns on only the tasks that passed.'

  return (
    <section
      aria-labelledby="local-ai-title"
      className={`panel local-ai-panel${liteMode ? ' is-lite' : ''}`}
      id="local-ai"
    >
      <div className="panel-head jobs-head local-ai-head">
        <div className="local-ai-title-wrap">
          <span aria-hidden="true" className="local-ai-mark">
            <ChipIcon />
          </span>
          <div>
            <h2 className="panel-title" id="local-ai-title">
              Local AI
            </h2>
            <p className="panel-note">
              Work toward a small local model that handles four small tasks. NexusRoute
              answers every task until you promote a model that passes the eval rule.
              Nothing breaks when no local model exists.
            </p>
          </div>
        </div>
        <div className="jobs-head-actions">
          <span className="panel-tag">
            <SparkIcon /> Pipeline ready
          </span>
          <button
            className="button button-quiet jobs-small-button"
            disabled={Boolean(busy)}
            onClick={() => void refresh()}
            type="button"
          >
            <RefreshIcon />
            <span>{busy === 'refresh' ? 'Refreshing…' : 'Refresh'}</span>
          </button>
        </div>
      </div>

      <div className="local-ai-colab-note">
        <span aria-hidden="true" className="local-ai-note-icon">
          <SparkIcon />
        </span>
        <p>
          <strong>Free training:</strong> build the dataset here, then open{' '}
          <code>notebooks/train_nexus_local.ipynb</code> in Google Colab or Kaggle with a
          free T4 GPU. It runs <code>scripts/train_local_model.py</code>, evaluates the
          local model and writes a result file and artifact. The pipeline is ready. The
          notebook has not been run here, and no weights are stored in the repository.
        </p>
      </div>

      {loading && !settings && (
        <p className="empty-state">Reading Local AI status…</p>
      )}

      {error && (
        <p className="error-banner local-ai-error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="account-help local-ai-notice" role="status">
          {notice}
        </p>
      )}

      {settings && (
        <>
          <section aria-labelledby="local-ai-dataset-title" className="local-ai-block">
            <div className="local-ai-block-head">
              <div>
                <h3 id="local-ai-dataset-title">Training rows per task</h3>
                <p className="panel-note">
                  Clean rows come from the run log, run lessons, pastes, guide misses and
                  site review rows. Secrets, emails, phone numbers and keys are scrubbed.
                  Splits are train / val / test by time.
                </p>
              </div>
              <button
                className="button local-ai-build-button"
                disabled={Boolean(busy)}
                onClick={() => void buildDataset()}
                type="button"
              >
                <DatabaseIcon />
                <span>{busy === 'build' ? 'Building…' : 'Build dataset'}</span>
              </button>
            </div>

            {!dataset?.built && (
              <p className="empty-state local-ai-dataset-empty">
                {dataset?.message ||
                  'No dataset built yet. Build the dataset from logged runs, lessons, pastes and guide misses.'}
              </p>
            )}

            <ul aria-label="Training rows per task" className="local-ai-count-grid">
              {tasks.map((task) => {
                const entry = dataset?.tasks?.[task.task]
                const counts = entry?.counts || { train: 0, val: 0, test: 0, total: 0 }
                return (
                  <li className="local-ai-count-card" key={task.task}>
                    <div className="local-ai-count-top">
                      <strong>{task.title}</strong>
                      <code>{task.task}</code>
                    </div>
                    <p className="local-ai-count-total">
                      {counts.total} {counts.total === 1 ? 'row' : 'rows'}
                    </p>
                    <p className="local-ai-count-splits">
                      Train {counts.train} · Val {counts.val} · Test {counts.test}
                    </p>
                  </li>
                )
              })}
            </ul>

            {dataset?.built && (
              <p className="local-ai-dataset-meta">
                {dataset.total_rows} total training rows. Built {when(dataset.built_at)}.
                Saved as JSONL under <code>{dataset.data_dir}</code>.
              </p>
            )}
          </section>

          <section aria-labelledby="local-ai-eval-title" className="local-ai-block">
            <div className="local-ai-block-head">
              <div>
                <h3 id="local-ai-eval-title">Last eval: local vs borrowed</h3>
                <p className="panel-note">
                  The same fixed held-out rows run through LocalSlot and NexusRouteSlot.
                  Local cost is always $0.00. A model is promoted only if it beats
                  NexusRoute on accuracy, or ties it and is clearly faster.
                </p>
              </div>
              {latest && (
                <span
                  className={`local-ai-verdict${latest.eligible ? ' is-passed' : ' is-failed'}`}
                >
                  {latest.eligible ? <CheckIcon /> : <XIcon />}
                  {latest.eligible ? 'Passed promotion rule' : 'Did not pass'}
                </span>
              )}
            </div>

            {!latest ? (
              <p className="empty-state local-ai-eval-empty">
                No eval run yet. Build the dataset, train a small model with the free
                notebook, then run the eval harness.
              </p>
            ) : (
              <>
                <p className="local-ai-eval-meta">
                  Eval {when(latest.created_at)} · {latest.overall?.total ?? latest.tasks.reduce((sum, row) => sum + row.total, 0)} held-out rows
                  {latest.promoted_at ? ` · Promoted ${when(latest.promoted_at)}` : ''}
                </p>
                <div aria-label="Overall eval comparison" className="local-ai-compare" role="group">
                  <div className="local-ai-side is-local">
                    <div className="local-ai-side-head">
                      <span className="local-ai-side-title">Local model</span>
                      <span className="local-ai-side-tag">Cost $0.00</span>
                    </div>
                    <strong className="local-ai-accuracy">{pct(latest.local_accuracy)}</strong>
                    <p>Accuracy on held-out rows</p>
                    <div className="local-ai-side-stats">
                      <span>Cost {usd(latest.local_cost_cents)}</span>
                      <span>Time {ms(latest.local_ms)}</span>
                    </div>
                  </div>
                  <div className="local-ai-side is-borrowed">
                    <div className="local-ai-side-head">
                      <span className="local-ai-side-title">NexusRoute</span>
                      <span className="local-ai-side-tag">Borrowed</span>
                    </div>
                    <strong className="local-ai-accuracy">{pct(latest.borrowed_accuracy)}</strong>
                    <p>Accuracy on the same rows</p>
                    <div className="local-ai-side-stats">
                      <span>Cost {usd(latest.borrowed_cost_cents)}</span>
                      <span>Time {ms(latest.borrowed_ms)}</span>
                    </div>
                  </div>
                </div>

                <ul aria-label="Per-task eval numbers" className="local-ai-eval-list">
                  {latest.tasks.map((row) => (
                    <li
                      className={`local-ai-eval-row${row.passed ? ' is-passed' : ' is-failed'}`}
                      key={row.task}
                    >
                      <div className="local-ai-eval-row-head">
                        <strong>{row.title || row.task}</strong>
                        <span className="local-ai-eval-rows">{row.total} rows</span>
                        <span className={`local-ai-verdict${row.passed ? ' is-passed' : ' is-failed'}`}>
                          {row.passed ? <CheckIcon /> : <XIcon />}
                          {row.passed ? 'Passed' : 'Not passed'}
                        </span>
                      </div>
                      <div className="local-ai-task-compare">
                        <span className="is-local">
                          Local {pct(row.local_accuracy)} · {ms(row.local_ms)} · {usd(row.local_cost_cents)}
                        </span>
                        <span className="is-borrowed">
                          NexusRoute {pct(row.borrowed_accuracy)} · {ms(row.borrowed_ms)} · {usd(row.borrowed_cost_cents)}
                        </span>
                      </div>
                      {row.reason && <p className="local-ai-reason">{row.reason}</p>}
                    </li>
                  ))}
                </ul>
              </>
            )}

            <div className="local-ai-actions">
              <button
                className="button local-ai-promote-button"
                disabled={!canPromote}
                onClick={() => void promote()}
                type="button"
              >
                <PromoteIcon />
                <span>{busy === 'promote' ? 'Promoting…' : 'Promote local model'}</span>
              </button>
              <button
                className="button button-quiet local-ai-revert-button"
                disabled={Boolean(busy) || !canRevert}
                onClick={() => void revert()}
                type="button"
              >
                <RevertIcon />
                <span>{busy === 'revert' ? 'Reverting…' : 'Revert to NexusRoute'}</span>
              </button>
              <p className="local-ai-action-note">{promoteNote}</p>
            </div>
            <p className="local-ai-history-note">
              Every promote and revert writes to the run log and the undo record. Revert
              keeps the eval history.
            </p>
          </section>

          <section aria-labelledby="local-ai-switches-title" className="local-ai-block">
            <h3 id="local-ai-switches-title">Per-task switches</h3>
            <p className="panel-note">
              Every task starts off and uses NexusRoute. Promote turns on the tasks the
              model passed. You can also set each switch yourself.
            </p>

            <div className="local-ai-path-row">
              <label htmlFor="local-ai-model-path">Model artifact path</label>
              <div className="local-ai-path-controls">
                <input
                  disabled={Boolean(busy)}
                  id="local-ai-model-path"
                  onChange={(event) => setPathDraft(event.target.value)}
                  placeholder="/models/nexus_local_model.gguf"
                  type="text"
                  value={pathDraft}
                />
                <button
                  className="button button-quiet jobs-small-button"
                  disabled={Boolean(busy) || pathDraft.trim() === (settings.model_path || '')}
                  onClick={() => void savePath()}
                  type="button"
                >
                  {busy === 'path' ? 'Saving…' : 'Save path'}
                </button>
              </div>
              <p className="local-ai-path-state">
                {settings.has_artifact
                  ? 'Artifact found on disk. The local runtime loads it through llama-cpp-python when installed.'
                  : settings.model_path
                    ? 'No artifact found at this path yet.'
                    : 'No model path set. NexusRoute keeps handling every task.'}
              </p>
            </div>

            <ul aria-label="Per-task switches" className="local-ai-switch-list">
              {tasks.map((task) => {
                const enabled = Boolean(settings.tasks?.[task.task])
                const rowBusy = busy === `task:${task.task}`
                return (
                  <li className={`local-ai-switch-row${enabled ? ' is-local' : ''}`} key={task.task}>
                    <div className="local-ai-switch-main">
                      <strong>{task.title}</strong>
                      <code>{task.task}</code>
                      {task.description && <p>{task.description}</p>}
                    </div>
                    <div className="local-ai-switch-control">
                      <span className={`local-ai-route-tag${enabled ? ' is-local' : ''}`}>
                        {enabled ? 'Local model' : 'NexusRoute'}
                      </span>
                      <label className="local-ai-toggle">
                        <input
                          aria-label={`Use local model for ${task.title}`}
                          checked={enabled}
                          disabled={Boolean(busy)}
                          onChange={() => void toggleTask(task)}
                          type="checkbox"
                        />
                        <span aria-hidden="true" className="local-ai-toggle-track">
                          <span />
                        </span>
                        <span className="local-ai-toggle-text">
                          {rowBusy ? 'Saving…' : enabled ? 'On' : 'Off'}
                        </span>
                      </label>
                    </div>
                  </li>
                )
              })}
            </ul>
            <p className="local-ai-footnote">
              LocalSlot handles only these four small task prompts. It never answers open
              chat; NexusRoute keeps open chat, and any local error falls back to
              NexusRoute with one run-log line.
            </p>
          </section>

          <section aria-labelledby="local-ai-runner-title" className="local-ai-block">
            <div className="local-ai-block-head">
              <div>
                <h3 id="local-ai-runner-title">Run an agent workflow on your machine</h3>
                <p className="panel-note">
                  The existing local runner can claim an agent workflow when your machine is
                  online. Nexus never runs your local model in the cloud and never pretends a
                  local model exists.
                </p>
              </div>
              <span className="panel-tag">
                {!runner
                  ? 'Runner state unknown'
                  : runner.online
                    ? 'Runner online'
                    : runner.paired
                      ? 'Runner offline'
                      : 'Runner not paired'}
              </span>
            </div>
            <p className="panel-note">
              {!runner
                ? runnerError || 'Could not read the local runner state.'
                : runner.online
                  ? `Your runner checked in ${when(runner.last_seen_at)}. An agent workflow will be claimed shortly.`
                  : runner.paired
                    ? `Your machine has not checked in recently (last seen ${when(runner.last_seen_at)}). Queued workflows wait until it is online; nothing runs in the cloud.`
                    : 'No runner token is paired yet. Open Local runner to pair your machine.'}
            </p>
            <div className="local-ai-path-row">
              <label htmlFor="local-ai-agent-prompt">Agent prompt</label>
              <div className="local-ai-path-controls">
                <input
                  disabled={runnerBusy}
                  id="local-ai-agent-prompt"
                  onChange={(event) => setRunnerPrompt(event.target.value)}
                  placeholder="Summarize today's customer notes"
                  type="text"
                  value={runnerPrompt}
                />
                <button
                  className="button button-quiet jobs-small-button"
                  disabled={runnerBusy || !runnerPrompt.trim()}
                  onClick={() => void queueAgentWorkflow()}
                  type="button"
                >
                  {runnerBusy ? 'Queuing…' : 'Queue agent workflow'}
                </button>
              </div>
            </div>
            <div className="local-ai-path-row">
              <label htmlFor="local-ai-agent-model">Local model file on your machine (optional)</label>
              <div className="local-ai-path-controls">
                <input
                  disabled={runnerBusy}
                  id="local-ai-agent-model"
                  onChange={(event) => setRunnerModelPath(event.target.value)}
                  placeholder="C:\\models\\nexus_local_model.gguf"
                  type="text"
                  value={runnerModelPath}
                />
              </div>
              <p className="local-ai-path-state">
                The runner needs a real GGUF file and llama-cpp-python on your machine. Without
                them the workflow fails honestly; it does not fake an answer. Setup lives on{' '}
                <a href="/local-runner">Local runner</a>.
              </p>
            </div>
            {runnerNotice && (
              <p className="panel-note" role="status">
                {runnerNotice}
              </p>
            )}
            {runnerError && (
              <p className="panel-note" role="alert">
                {runnerError}
              </p>
            )}
            {runnerJobs.length > 0 && (
              <ul className="plain-list">
                {runnerJobs.map((job) => (
                  <li key={job.id}>
                    <strong>{job.title}</strong> · {job.status} · {when(job.created_at)}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </section>
  )
}
