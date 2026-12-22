import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  ApiError,
  getRouterCombos,
  resetRouterCombo,
  saveRouterCombo,
  type RouterComboStep,
  type RouterCombos,
} from '../lib/api'
import { invalidateNairCombosCache } from './NairReplyLine'

type Props = {
  /** Changes when the key pool changes, so connected flags stay fresh. */
  refreshSignal?: string
}

function errorMessage(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function stepFrom(value: string): { provider: string; model: string } | null {
  const [provider, model] = value.split('\u0000')
  if (!provider || !model) return null
  return { provider, model }
}

function optionLabel(item: RouterComboStep): string {
  const name = item.provider_name || item.provider
  const state = !item.connected
    ? 'not connected'
    : item.available === false
      ? 'model not available'
      : ''
  return `${name} — ${item.model}${state ? ` (${state})` : ''}`
}

export default function RouterTaskCombos({ refreshSignal = '' }: Props) {
  const [data, setData] = useState<RouterCombos | null>(null)
  const [taskId, setTaskId] = useState('coding')
  const [loadError, setLoadError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [choice, setChoice] = useState('')
  const [loading, setLoading] = useState(true)

  const load = useCallback(async () => {
    try {
      const next = await getRouterCombos()
      setData(next)
      setLoadError(null)
      setTaskId((current) =>
        next.tasks.some((task) => task.id === current) ? current : next.tasks[0]?.id ?? '',
      )
    } catch (cause) {
      setLoadError(errorMessage(cause, 'Could not load task model chains.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load, refreshSignal])

  const task = useMemo(
    () => data?.tasks.find((item) => item.id === taskId) ?? data?.tasks[0] ?? null,
    [data, taskId],
  )

  const availableOptions = useMemo(() => {
    if (!data || !task) return []
    const used = new Set(task.chain.map((step) => `${step.provider}\u0000${step.model}`))
    const options = data.options.filter(
      (item) => !used.has(`${item.provider}\u0000${item.model}`),
    )
    return [...options].sort((a, b) => {
      const aReady = a.connected && a.available !== false ? 0 : 1
      const bReady = b.connected && b.available !== false ? 0 : 1
      if (aReady !== bReady) return aReady - bReady
      return `${a.provider_name ?? a.provider} ${a.model}`.localeCompare(
        `${b.provider_name ?? b.provider} ${b.model}`,
      )
    })
  }, [data, task])

  async function commit(
    chain: Array<{ provider: string; model: string }>,
    successMessage: string,
  ) {
    if (!task) return
    setActionError(null)
    setNotice(null)
    setSaving(true)
    try {
      setData(await saveRouterCombo(task.id, chain))
      invalidateNairCombosCache()
      setChoice('')
      setNotice(successMessage)
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not save that order.'))
    } finally {
      setSaving(false)
    }
  }

  async function move(index: number, direction: -1 | 1) {
    if (!task) return
    const target = index + direction
    if (target < 0 || target >= task.chain.length) return
    const next = [...task.chain]
    const [item] = next.splice(index, 1)
    next.splice(target, 0, item)
    await commit(
      next.map((step) => ({ provider: step.provider, model: step.model })),
      'Saved the new order for this task.',
    )
  }

  async function remove(index: number) {
    if (!task) return
    const next = task.chain.filter((_, position) => position !== index)
    if (next.length === 0) {
      await reset()
      return
    }
    await commit(
      next.map((step) => ({ provider: step.provider, model: step.model })),
      'Removed that model from the chain.',
    )
  }

  async function add() {
    if (!task) return
    const picked = stepFrom(choice)
    if (!picked) return
    if (task.chain.length >= 20) {
      setActionError('Use up to 20 models in a task chain.')
      return
    }
    await commit(
      [
        ...task.chain.map((step) => ({ provider: step.provider, model: step.model })),
        picked,
      ],
      'Added that model to the end of the chain.',
    )
  }

  async function reset() {
    if (!task) return
    setActionError(null)
    setNotice(null)
    setSaving(true)
    try {
      setData(await resetRouterCombo(task.id))
      invalidateNairCombosCache()
      setChoice('')
      setNotice('Restored the default order for this task.')
    } catch (cause) {
      setActionError(errorMessage(cause, 'Could not reset that task.'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <article aria-labelledby="router-task-combos-title" className="router-subsection router-combos">
      <div className="router-subsection-head">
        <div>
          <h3 id="router-task-combos-title">Model order by task</h3>
          <p>
            Put the models you want first for each task. The Task-aware strategy walks this list
            in order, then falls back to the built-in defaults. Other strategies keep their own
            order.
          </p>
        </div>
        {task && (
          <span className={`router-count${task.customized ? ' is-custom' : ''}`}>
            {task.customized ? 'Custom order' : 'Default order'}
          </span>
        )}
      </div>

      {loadError && <p className="router-muted">{loadError}</p>}
      {loading ? (
        <p className="router-muted">Loading task chains…</p>
      ) : data && task ? (
        <>
          <div aria-label="Task" className="router-combo-task-chips" role="group">
            {data.tasks.map((item) => (
              <button
                aria-pressed={item.id === task.id}
                className={item.id === task.id ? 'is-active' : undefined}
                key={item.id}
                onClick={() => {
                  setTaskId(item.id)
                  setChoice('')
                  setActionError(null)
                  setNotice(null)
                }}
                type="button"
              >
                {item.label}
                {item.customized && <span aria-hidden="true" className="router-combo-dot" />}
              </button>
            ))}
          </div>

          <p className="router-muted router-combo-detail">
            {task.detail || `Models tried first for ${task.label}.`}{' '}
            {saving ? 'Saving…' : ''}
          </p>

          <ol className="router-combo-chain">
            {task.chain.map((step, index) => (
              <li key={`${step.provider}-${step.model}`}>
                <span className="router-combo-index" aria-hidden="true">
                  {index + 1}
                </span>
                <div className="router-combo-step">
                  <strong>{step.provider_name || step.provider}</strong>
                  <code>{step.model}</code>
                  {step.connected === false ? (
                    <span className="router-combo-flag">Provider not connected</span>
                  ) : step.available === false ? (
                    <span className="router-combo-flag is-warn">
                      Model not available on this provider
                    </span>
                  ) : null}
                </div>
                <div className="router-combo-actions">
                  <button
                    aria-label={`Move ${step.model} up`}
                    className="router-quiet-button"
                    disabled={saving || index === 0}
                    onClick={() => void move(index, -1)}
                    type="button"
                  >
                    Up
                  </button>
                  <button
                    aria-label={`Move ${step.model} down`}
                    className="router-quiet-button"
                    disabled={saving || index === task.chain.length - 1}
                    onClick={() => void move(index, 1)}
                    type="button"
                  >
                    Down
                  </button>
                  <button
                    aria-label={`Remove ${step.model} from ${task.label}`}
                    className="router-quiet-button"
                    disabled={saving}
                    onClick={() => void remove(index)}
                    type="button"
                  >
                    Remove
                  </button>
                </div>
              </li>
            ))}
          </ol>

          <div className="router-combo-add">
            <label>
              <span className="visually-hidden">Add a model</span>
              <select
                aria-label="Add a model"
                disabled={saving || availableOptions.length === 0}
                onChange={(event) => setChoice(event.target.value)}
                value={choice}
              >
                <option value="">
                  {availableOptions.length ? 'Choose a model to add…' : 'All known models are in this chain'}
                </option>
                {availableOptions.map((item) => (
                  <option
                    key={`${item.provider}\u0000${item.model}`}
                    value={`${item.provider}\u0000${item.model}`}
                  >
                    {optionLabel(item)}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="router-secondary-button"
              disabled={saving || !choice}
              onClick={() => void add()}
              type="button"
            >
              Add to chain
            </button>
            <button
              className="router-quiet-button"
              disabled={saving || !task.customized}
              onClick={() => void reset()}
              type="button"
            >
              Reset to defaults
            </button>
          </div>

          {actionError && <p className="router-inline-error">{actionError}</p>}
          {notice && <p className="router-inline-notice">{notice}</p>}
        </>
      ) : (
        <p className="router-muted">No tasks are available yet.</p>
      )}
    </article>
  )
}
