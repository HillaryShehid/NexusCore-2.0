import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import LocalAiPanel from './LocalAiPanel'
import { resetLiteModeForTests, setLitePreference } from '../lib/liteMode'
import type {
  LocalAiDatasetStats,
  LocalAiEvalRun,
  LocalAiEvalTask,
  LocalAiSettings,
  LocalAiTask,
} from '../lib/api'

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    headers: new Headers({ 'Content-Type': 'application/json' }),
    json: async () => body,
  } as unknown as Response
}

const taskMeta: Array<{ task: string; title: string; description: string }> = [
  { task: 'route_pick', title: 'Route pick', description: 'Pick which route or task kind a request belongs to.' },
  { task: 'lesson_pick', title: 'Lesson pick', description: 'Pick which past lesson fits a new build or job.' },
  { task: 'judge_fail', title: 'Judge failure', description: 'Sort a failed run into guide miss, step failure, budget stop or generic failure.' },
  { task: 'paste_sort', title: 'Paste sort', description: 'Sort pasted text into contact, invoice, link, task or note.' },
]

const dataset: LocalAiDatasetStats = {
  built: true,
  built_at: '2026-12-24T10:00:00.000Z',
  data_dir: '/data/local_ai',
  total_rows: 64,
  counts: {
    route_pick: { train: 20, val: 4, test: 4, total: 28 },
    lesson_pick: { train: 16, val: 3, test: 3, total: 22 },
    judge_fail: { train: 10, val: 2, test: 2, total: 14 },
    paste_sort: { train: 8, val: 2, test: 2, total: 12 },
  },
  tasks: {
    route_pick: { task: 'route_pick', title: 'Route pick', counts: { train: 20, val: 4, test: 4, total: 28 }, total: 28 },
    lesson_pick: { task: 'lesson_pick', title: 'Lesson pick', counts: { train: 16, val: 3, test: 3, total: 22 }, total: 22 },
    judge_fail: { task: 'judge_fail', title: 'Judge failure', counts: { train: 10, val: 2, test: 2, total: 14 }, total: 14 },
    paste_sort: { task: 'paste_sort', title: 'Paste sort', counts: { train: 8, val: 2, test: 2, total: 12 }, total: 12 },
  },
  split: 'train / val / test by time',
  message: 'Dataset is ready.',
}

const evalTasks: LocalAiEvalTask[] = [
  {
    task: 'route_pick',
    title: 'Route pick',
    total: 4,
    local_correct: 3,
    local_accuracy: 0.75,
    local_cost_cents: 0,
    local_ms: 40,
    borrowed_correct: 2,
    borrowed_accuracy: 0.5,
    borrowed_cost_cents: 4,
    borrowed_ms: 90,
    passed: true,
    reason: 'Local accuracy is higher than NexusRoute.',
  },
  {
    task: 'paste_sort',
    title: 'Paste sort',
    total: 2,
    local_correct: 1,
    local_accuracy: 0.5,
    local_cost_cents: 0,
    local_ms: 20,
    borrowed_correct: 2,
    borrowed_accuracy: 1,
    borrowed_cost_cents: 2,
    borrowed_ms: 40,
    passed: false,
    reason: 'Local accuracy is lower than NexusRoute.',
  },
]

function latestEval(): LocalAiEvalRun {
  return {
    id: 'eval-1',
    created_at: '2026-12-24T10:30:00.000Z',
    artifact_path: '/models/nexus-small.gguf',
    local_label: 'local model',
    borrowed_label: 'NexusRoute',
    local_accuracy: 0.667,
    borrowed_accuracy: 0.667,
    local_ms: 60,
    borrowed_ms: 130,
    local_cost_cents: 0,
    borrowed_cost_cents: 6,
    eligible: true,
    eligible_tasks: ['route_pick', 'lesson_pick', 'judge_fail'],
    promoted_at: null,
    overall: {
      total: 6,
      rule: 'Promote only when local beats NexusRoute on accuracy, or ties it and is at least 20% faster.',
    },
    tasks: evalTasks,
  }
}

function buildSettings(options: {
  enabled?: Record<string, boolean>
  latest?: LocalAiEvalRun | null
  built?: boolean
  hasArtifact?: boolean
  promoted?: string
  modelPath?: string
} = {}): LocalAiSettings {
  const enabled = options.enabled || {}
  const built = options.built !== false
  const modelPath = options.modelPath ?? '/models/nexus-small.gguf'
  const taskList: LocalAiTask[] = taskMeta.map((row) => ({
    ...row,
    enabled: Boolean(enabled[row.task]),
    active_slot: enabled[row.task] ? 'local' : 'nexusroute',
    active_label: enabled[row.task] ? 'local model' : 'NexusRoute',
    default_off: true,
  }))
  return {
    tasks: Object.fromEntries(taskMeta.map((row) => [row.task, Boolean(enabled[row.task])])),
    switches: Object.fromEntries(taskMeta.map((row) => [row.task, Boolean(enabled[row.task])])),
    task_list: taskList,
    model_path: modelPath,
    artifact_path: modelPath,
    promoted_eval_id: options.promoted || '',
    promoted_at: options.promoted ? '2026-12-24T10:35:00.000Z' : '',
    default_off: true,
    has_artifact: options.hasArtifact !== false,
    local_ready: options.hasArtifact !== false,
    active_slot: taskList.some((row) => row.enabled) ? 'local' : 'nexusroute',
    latest_eval: options.latest === undefined ? latestEval() : options.latest,
    dataset: built
      ? dataset
      : {
          ...dataset,
          built: false,
          built_at: '',
          total_rows: 0,
          counts: {},
          tasks: {},
          message:
            'No dataset built yet. Build the dataset from logged runs, lessons, pastes and guide misses.',
        },
  }
}

type Call = { method: string; url: string; body: unknown }

function installFetch(options: { built?: boolean; latest?: LocalAiEvalRun | null } = {}) {
  const calls: Call[] = []
  let built = options.built !== false
  let latest = options.latest === undefined ? latestEval() : options.latest
  let enabled: Record<string, boolean> = {}
  let promoted = ''
  let modelPath = '/models/nexus-small.gguf'
  const settingsPayload = () =>
    buildSettings({ enabled, latest, built, promoted, modelPath })
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = (init?.method || 'GET').toUpperCase()
      const body = init?.body ? JSON.parse(String(init.body)) : null
      calls.push({ method, url, body })
      if (url === '/api/local-ai/settings' && method === 'GET') {
        return jsonResponse(settingsPayload())
      }
      if (url === '/api/local-ai/settings' && method === 'PUT') {
        const changes = (body?.tasks || {}) as Record<string, boolean>
        for (const [task, value] of Object.entries(changes)) enabled[task] = Boolean(value)
        if (typeof body?.model_path === 'string') modelPath = body.model_path.trim()
        return jsonResponse({ ...settingsPayload(), ok: true, message: 'Local AI switches saved.' })
      }
      if (url === '/api/local-ai/dataset/build' && method === 'POST') {
        built = true
        return jsonResponse({
          ok: true,
          message: 'Built 64 clean training rows across 4 tasks.',
          manifest: { total_rows: 64 },
          stats: dataset,
        })
      }
      if (url === '/api/local-ai/promote' && method === 'POST') {
        const run = latest
        if (!run) return jsonResponse({ detail: 'No eval run found.' }, 400)
        for (const task of run.eligible_tasks) enabled[task] = true
        promoted = run.id
        latest = { ...run, promoted_at: '2026-12-24T10:35:00.000Z' }
        return jsonResponse({
          ok: true,
          message: 'Promoted local model. Local model now handles 3 tasks.',
          promoted_tasks: run.eligible_tasks,
          eval: latest,
          settings: settingsPayload(),
        })
      }
      if (url === '/api/local-ai/revert' && method === 'POST') {
        enabled = {}
        promoted = ''
        return jsonResponse({
          ok: true,
          changed: true,
          message: 'Reverted Local AI to NexusRoute. Every task uses NexusRoute now. Eval history is kept.',
          settings: settingsPayload(),
        })
      }
      return jsonResponse({ detail: 'Not Found' }, 404)
    }),
  )
  return { calls }
}

beforeEach(() => {
  vi.restoreAllMocks()
  resetLiteModeForTests()
})

afterEach(() => {
  vi.unstubAllGlobals()
  resetLiteModeForTests()
})

describe('LocalAiPanel', () => {
  it('shows dataset counts, side-by-side eval numbers, switches, promote and revert', async () => {
    const { calls } = installFetch()
    render(<LocalAiPanel />)
    const panel = await screen.findByRole('region', { name: 'Local AI' })
    expect(panel).toBeTruthy()

    // Dataset counts per task.
    expect(screen.getByText('Training rows per task')).toBeTruthy()
    expect(screen.getByText('28 rows')).toBeTruthy()
    expect(screen.getByText('Train 20 · Val 4 · Test 4')).toBeTruthy()
    expect(screen.getByText('Train 16 · Val 3 · Test 3')).toBeTruthy()
    expect(screen.getByText('Train 10 · Val 2 · Test 2')).toBeTruthy()
    expect(screen.getByText('Train 8 · Val 2 · Test 2')).toBeTruthy()

    // Free notebook note, no claim that a model was trained.
    expect(screen.getByText(/notebooks\/train_nexus_local\.ipynb/)).toBeTruthy()
    expect(screen.getByText(/notebook has not been run here/i)).toBeTruthy()
    expect(screen.getByText(/no weights are stored in the repository/i)).toBeTruthy()

    // Last eval numbers side by side with local and borrowed costs.
    expect(screen.getByText('Last eval: local vs borrowed')).toBeTruthy()
    expect(screen.getByText('Passed promotion rule')).toBeTruthy()
    const compare = screen.getByRole('group', { name: 'Overall eval comparison' })
    expect(compare.textContent).toContain('Local model')
    expect(compare.textContent).toContain('NexusRoute')
    expect(compare.textContent).toContain('66.7%')
    expect(compare.textContent).toContain('Cost $0.00')
    expect(compare.textContent).toContain('Cost $0.06')
    expect(compare.textContent).toContain('Time 60 ms')
    expect(compare.textContent).toContain('Time 130 ms')
    expect(screen.getByText(/Local 75% · 40 ms · \$0\.00/)).toBeTruthy()
    expect(screen.getByText(/NexusRoute 100% · 40 ms · \$0\.02/)).toBeTruthy()
    expect(screen.getByText('Local accuracy is lower than NexusRoute.')).toBeTruthy()

    // Default switches are off.
    const routeSwitch = screen.getByLabelText('Use local model for Route pick') as HTMLInputElement
    expect(routeSwitch.checked).toBe(false)
    expect(screen.getByText(/Every task starts off and uses NexusRoute/)).toBeTruthy()

    // Promote and revert are present; promote is enabled for an eligible eval with an artifact.
    const promoteButton = screen.getByRole('button', { name: /Promote local model/ }) as HTMLButtonElement
    expect(promoteButton.disabled).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: /Build dataset/ }))
    expect(await screen.findByText(/Built 64 clean training rows/)).toBeTruthy()

    // Toggle one task on.
    fireEvent.click(routeSwitch)
    await waitFor(() =>
      expect(screen.getByLabelText('Use local model for Route pick')).toBeChecked(),
    )
    expect(calls.some((call) => call.method === 'PUT' && call.url === '/api/local-ai/settings')).toBe(true)
    expect(screen.getByText('Route pick now uses the local model.')).toBeTruthy()

    // Promote turns on the passed tasks.
    fireEvent.click(screen.getByRole('button', { name: /Promote local model/ }))
    await waitFor(() => expect(screen.getByText(/Promoted local model/)).toBeTruthy())
    expect(calls.some((call) => call.method === 'POST' && call.url === '/api/local-ai/promote')).toBe(true)
    await waitFor(() =>
      expect(screen.getByLabelText('Use local model for Lesson pick')).toBeChecked(),
    )
    expect(screen.getByLabelText('Use local model for Paste sort')).not.toBeChecked()

    // Revert takes every task back to NexusRoute at once.
    fireEvent.click(screen.getByRole('button', { name: /Revert to NexusRoute/ }))
    await waitFor(() => expect(screen.getByText(/Reverted Local AI to NexusRoute/)).toBeTruthy())
    expect(calls.some((call) => call.method === 'POST' && call.url === '/api/local-ai/revert')).toBe(true)
    await waitFor(() =>
      expect(screen.getByLabelText('Use local model for Lesson pick')).not.toBeChecked(),
    )
    expect(screen.getByLabelText('Use local model for Route pick')).not.toBeChecked()
    expect(screen.getByText(/keeps the eval history/i)).toBeTruthy()
  })

  it('shows the empty dataset and empty eval states and enables promote only after an eligible eval', async () => {
    installFetch({ built: false, latest: null })
    render(<LocalAiPanel />)
    await screen.findByRole('region', { name: 'Local AI' })
    expect(screen.getByText(/No dataset built yet/)).toBeTruthy()
    expect(screen.getAllByText(/No eval run yet/).length).toBeGreaterThan(0)
    expect(screen.getByText(/No model path set|Artifact found|No artifact found/)).toBeTruthy()
    const promoteButton = screen.getByRole('button', { name: /Promote local model/ }) as HTMLButtonElement
    expect(promoteButton.disabled).toBe(true)
    expect(screen.getByText(/No eval run yet\. Run the eval harness/)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: /Build dataset/ }))
    await screen.findByText(/Built 64 clean training rows/)
    expect(await screen.findByText('28 rows')).toBeTruthy()
    expect(screen.getByText('Train 20 · Val 4 · Test 4')).toBeTruthy()
  })

  it('does not claim a model was trained on the demo-like empty panel and hides on 404', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse({ detail: 'Not Found' }, 404)),
    )
    const { container } = render(<LocalAiPanel />)
    await waitFor(() => expect(container.firstChild).toBeNull())
    expect(screen.queryByText('Local AI')).toBeNull()
  })

  it('uses plain lite-mode styling and keeps the text content', async () => {
    setLitePreference('on')
    installFetch()
    render(<LocalAiPanel />)
    const panel = await screen.findByRole('region', { name: 'Local AI' })
    expect(panel.className).toContain('is-lite')
    expect(screen.getByText('Training rows per task')).toBeTruthy()
    expect(screen.getByText('Per-task switches')).toBeTruthy()
  })
})
