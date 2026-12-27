import { useSyncExternalStore } from 'react'
import { readStored, writeStored } from './storage'

// NAIR = Nexus Adaptive Intelligence Routing.
// This module is the display and selection layer inside Nexus. It reads the
// routing result that NexusRoute already returns and the existing per-task
// model chains (the real fallback order). It never adds a model or a service.

export type NairRouting = {
  task?: string | null
  task_label?: string | null
  task_reason?: string | null
  task_scores?: Record<string, number> | null
  task_duration_ms?: number | null
  strategy?: string | null
  strategy_label?: string | null
  provider?: string | null
  provider_name?: string | null
  model?: string | null
  capability?: string | null
  attempts?: number | null
  fallback_used?: boolean | null
  compression_level?: string | null
  memory_used?: boolean | null
  cost_line?: string | null
  work_level?: string | null
  model_tier?: string | null
  reasoning_effort?: string | null
  work_reason?: string | null
}

export type NairComboStep = {
  provider: string
  provider_name?: string
  model: string
  connected?: boolean
  available?: boolean
}

export type NairCombosLike = {
  tasks: Array<{
    id: string
    label?: string
    detail?: string
    chain: NairComboStep[]
  }>
}

export type NairReasonKind =
  | 'fallback'
  | 'code'
  | 'long-text'
  | 'fast'
  | 'free-working'
  | 'work-dial'
  | 'local-reminder'
  | 'local-reply'

export type NairPickReason = {
  kind: NairReasonKind
  /** Short reason, used in compact labels. */
  short: string
  /** One plain sentence, for the answer line. */
  sentence: string
  /** The chosen model in plain words, or the local reply name. */
  modelLabel: string
}

export type NairBackup = {
  provider: string
  providerName: string
  model: string
  label: string
}

export type NairRecord = {
  id: string
  created_at: string
  task: string
  task_label: string
  provider: string
  provider_name: string
  model: string
  ok: boolean
  latency_ms: number
  fallback_used: boolean
  assistant_message_id: number | null
  compression_level?: string | null
  memory_used?: boolean
  cost_line?: string | null
}

export type NairCompressionLevel =
  | 'none'
  | 'light'
  | 'normal'
  | 'high'
  | 'very_high'

export const NAIR_RECENT_LIMIT = 20
export const NAIR_MAX_BACKUPS = 3
export const NAIR_STORAGE_KEY = 'nexuscore.nair_recent_v1'

/** Read the plain compression level returned by the backend compressor. */
export function nairCompressionLevel(value: unknown): NairCompressionLevel | null {
  const key = String(value ?? '')
    .trim()
    .toLowerCase()
    .replace(/[\s-]+/g, '_')
  if (key === 'none') return 'none'
  if (key === 'light') return 'light'
  if (key === 'normal') return 'normal'
  if (key === 'high') return 'high'
  if (key === 'very_high' || key === 'veryhigh' || key === 'max' || key === 'maximum') {
    return 'very_high'
  }
  return null
}

/** One short, quiet NAIR sentence that shows how much was compacted. */
export function nairCompressionNote(value: unknown): string | null {
  switch (nairCompressionLevel(value)) {
    case 'none':
      return 'NAIR kept this request whole.'
    case 'light':
      return 'NAIR compacted this a little to save room.'
    case 'normal':
      return 'NAIR compacted this to save room.'
    case 'high':
    case 'very_high':
      return 'NAIR compacted this a lot to save room.'
    default:
      return null
  }
}

/** The model NAIR picked, in plain words. */
export function nairModelLabel(routing: NairRouting | null | undefined): string {
  const model = (routing?.model ?? '').trim()
  if (model) return model
  const provider = (routing?.provider ?? '').trim().toLowerCase()
  if (provider === 'reminder') return 'local reminder'
  const name = (routing?.provider_name ?? '').trim()
  if (name) return name
  return 'a local reply'
}

/** Map the real routing result to one short, plain reason. */
export function nairPickReason(routing: NairRouting | null | undefined): NairPickReason {
  const provider = (routing?.provider ?? '').trim().toLowerCase()
  const model = (routing?.model ?? '').trim()
  const modelLabel = nairModelLabel(routing)

  if (!model) {
    if (provider === 'reminder') {
      return {
        kind: 'local-reminder',
        short: 'Local reminder',
        sentence: 'NAIR did not call a model. Nexus saved this reminder locally.',
        modelLabel,
      }
    }
    return {
      kind: 'local-reply',
      short: 'Local reply',
      sentence: 'NAIR did not call a model. Nexus answered locally.',
      modelLabel,
    }
  }

  const attempts = Number(routing?.attempts ?? 1)
  if (routing?.fallback_used === true || (Number.isFinite(attempts) && attempts > 1)) {
    return {
      kind: 'fallback',
      short: 'Fallback after another model failed',
      sentence: `NAIR picked ${modelLabel} because another model failed first.`,
      modelLabel,
    }
  }

  const workReason = (routing?.work_reason ?? '').trim()
  if (workReason) {
    return {
      kind: 'work-dial',
      short: workReason,
      sentence: `NAIR picked ${modelLabel} because ${workReason.charAt(0).toLowerCase()}${workReason.slice(1)}`,
      modelLabel,
    }
  }

  const task = (routing?.task ?? '').trim().toLowerCase()
  if (task === 'coding' || task === 'website') {
    return {
      kind: 'code',
      short: 'Best for code',
      sentence: `NAIR picked ${modelLabel} because it is best for code.`,
      modelLabel,
    }
  }
  if (task === 'research') {
    return {
      kind: 'long-text',
      short: 'Best for long text',
      sentence: `NAIR picked ${modelLabel} because it is best for long text.`,
      modelLabel,
    }
  }
  if (task === 'quick_chat') {
    return {
      kind: 'fast',
      short: 'Fast and free',
      sentence: `NAIR picked ${modelLabel} because it is fast and free for this request.`,
      modelLabel,
    }
  }
  return {
    kind: 'free-working',
    short: 'Free and working',
    sentence: `NAIR picked ${modelLabel} because it is free and working for this request.`,
    modelLabel,
  }
}

/**
 * Next models in line from the existing per-task chain. The chosen model is
 * skipped, disconnected or unavailable steps are skipped, and the list is
 * capped so it stays short.
 */
export function nairBackups(
  combos: NairCombosLike | null | undefined,
  routing: NairRouting | null | undefined,
  limit = NAIR_MAX_BACKUPS,
): NairBackup[] {
  const pickedModel = (routing?.model ?? '').trim()
  if (!pickedModel) return []
  const taskId = (routing?.task ?? 'quick_chat').trim().toLowerCase() || 'quick_chat'
  const task =
    combos?.tasks?.find((item) => item.id === taskId) ??
    combos?.tasks?.find((item) => item.id === 'quick_chat')
  const chain = Array.isArray(task?.chain) ? task.chain : []
  const pickedProvider = (routing?.provider ?? '').trim().toLowerCase()
  const max = Math.max(0, Math.min(limit, 10))
  const seen = new Set<string>()
  const rows: NairBackup[] = []

  for (const step of chain) {
    if (!step || !step.provider || !step.model) continue
    if (step.connected === false || step.available === false) continue
    const providerId = step.provider.trim().toLowerCase()
    const sameModel = step.model.trim() === pickedModel
    if (sameModel && (!pickedProvider || providerId === pickedProvider)) continue
    const key = `${providerId}\u0000${step.model}`
    if (seen.has(key)) continue
    seen.add(key)
    const providerName = (step.provider_name ?? '').trim() || step.provider
    rows.push({
      provider: step.provider,
      providerName,
      model: step.model,
      label: `${providerName} · ${step.model}`,
    })
    if (rows.length >= max) break
  }
  return rows
}

export function formatNairLatency(ms: number): string {
  const safe = Number.isFinite(ms) ? Math.max(0, Math.round(ms)) : 0
  if (safe < 1000) return `${safe} ms`
  return `${(safe / 1000).toFixed(1)} s`
}

/** Keep only the newest rows, capped. Pure, so trimming is easy to test. */
export function trimNairRecords(
  rows: NairRecord[],
  limit = NAIR_RECENT_LIMIT,
): NairRecord[] {
  const max = Math.max(0, Math.floor(limit))
  return Array.isArray(rows) ? rows.slice(0, max) : []
}

export function buildNairRecord(
  routing: NairRouting | null | undefined,
  options: {
    latencyMs: number
    ok: boolean
    assistantMessageId?: number | null
    at?: Date
  },
): NairRecord {
  const at = options.at ?? new Date()
  const task = (routing?.task ?? '').trim()
  const taskLabel =
    (routing?.task_label ?? '').trim() ||
    (task ? task.replace(/_/g, ' ') : 'Chat')
  return {
    id: `nair_${at.getTime()}_${Math.random().toString(36).slice(2, 8)}`,
    created_at: at.toISOString(),
    task,
    task_label: taskLabel,
    provider: (routing?.provider ?? '').trim(),
    provider_name: (routing?.provider_name ?? '').trim(),
    model: (routing?.model ?? '').trim(),
    ok: options.ok,
    latency_ms: Math.max(0, Math.round(options.latencyMs || 0)),
    fallback_used: Boolean(routing?.fallback_used),
    assistant_message_id:
      typeof options.assistantMessageId === 'number' ? options.assistantMessageId : null,
    compression_level: nairCompressionLevel(routing?.compression_level),
    memory_used: Boolean(routing?.memory_used),
    cost_line:
      typeof routing?.cost_line === 'string' && routing.cost_line.trim()
        ? routing.cost_line.trim()
        : null,
  }
}

/** Rebuild a routing result from a stored record for restored chat answers. */
export function routingFromNairRecord(record: NairRecord): NairRouting {
  return {
    task: record.task || null,
    task_label: record.task_label || null,
    provider: record.provider || null,
    provider_name: record.provider_name || null,
    model: record.model || null,
    attempts: record.fallback_used ? 2 : 1,
    fallback_used: record.fallback_used,
    compression_level: nairCompressionLevel(record.compression_level),
    memory_used: record.memory_used === true,
    cost_line: record.cost_line ?? null,
  }
}

function cleanRecord(value: unknown): NairRecord | null {
  if (!value || typeof value !== 'object') return null
  const row = value as Partial<NairRecord>
  if (typeof row.id !== 'string' || typeof row.created_at !== 'string') return null
  return {
    id: row.id,
    created_at: row.created_at,
    task: typeof row.task === 'string' ? row.task : '',
    task_label: typeof row.task_label === 'string' ? row.task_label : 'Chat',
    provider: typeof row.provider === 'string' ? row.provider : '',
    provider_name: typeof row.provider_name === 'string' ? row.provider_name : '',
    model: typeof row.model === 'string' ? row.model : '',
    ok: row.ok === true,
    latency_ms:
      typeof row.latency_ms === 'number' && Number.isFinite(row.latency_ms)
        ? Math.max(0, Math.round(row.latency_ms))
        : 0,
    fallback_used: row.fallback_used === true,
    assistant_message_id:
      typeof row.assistant_message_id === 'number' && Number.isFinite(row.assistant_message_id)
        ? row.assistant_message_id
        : null,
    compression_level: nairCompressionLevel(row.compression_level),
    memory_used: row.memory_used === true,
    cost_line: typeof row.cost_line === 'string' ? row.cost_line : null,
  }
}

let cachedRecords: NairRecord[] | null = null
const listeners = new Set<() => void>()

function emit() {
  for (const listener of [...listeners]) listener()
}

function loadRecords(): NairRecord[] {
  if (cachedRecords) return cachedRecords
  const raw = readStored(NAIR_STORAGE_KEY)
  if (!raw) {
    cachedRecords = []
    return cachedRecords
  }
  try {
    const parsed = JSON.parse(raw) as unknown
    const rows = Array.isArray(parsed)
      ? parsed.map(cleanRecord).filter((row): row is NairRecord => row !== null)
      : []
    cachedRecords = trimNairRecords(rows)
  } catch {
    cachedRecords = []
  }
  return cachedRecords
}

export function getNairRecords(): NairRecord[] {
  return loadRecords()
}

export function subscribeNairRecords(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function useNairRecords(): NairRecord[] {
  return useSyncExternalStore(subscribeNairRecords, getNairRecords, getNairRecords)
}

/** Add one request record, trim old rows and save the short list. */
export function recordNairRequest(record: NairRecord): NairRecord[] {
  const next = trimNairRecords([record, ...loadRecords()])
  cachedRecords = next
  writeStored(NAIR_STORAGE_KEY, JSON.stringify(next))
  emit()
  return next
}

/** Attach stored NAIR results to restored assistant messages. */
export function attachNairToMessages<
  T extends { id: number; role: string; nair?: NairRouting | null },
>(messages: T[]): T[] {
  const records = loadRecords()
  if (records.length === 0) return messages
  const byMessage = new Map<number, NairRecord>()
  for (const record of records) {
    if (
      record.ok &&
      record.assistant_message_id !== null &&
      !byMessage.has(record.assistant_message_id)
    ) {
      byMessage.set(record.assistant_message_id, record)
    }
  }
  if (byMessage.size === 0) return messages
  return messages.map((message) => {
    if (message.role !== 'assistant' || message.nair) return message
    const record = byMessage.get(message.id)
    return record ? { ...message, nair: routingFromNairRecord(record) } : message
  })
}

/** Test helper: return the recent list and storage to empty. */
export function resetNairForTests(): void {
  cachedRecords = []
  writeStored(NAIR_STORAGE_KEY, null)
  emit()
}
