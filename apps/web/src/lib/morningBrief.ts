import { useSyncExternalStore } from 'react'
import { readStored, writeStored } from './storage'

// One short daily brief: what happened, what is due, and what needs the
// owner. Every line comes from records the app already has. Nothing here
// guesses a number or invents activity.

export type BriefPass = {
  id?: number
  status?: string
  finished_at?: string
  did?: string[]
  needs?: string[]
  summary?: string
}

export type BriefNotice = {
  id?: number
  kind?: string
  priority?: string
  title?: string
  body?: string
  created_at?: string
}

export type BriefJob = {
  id?: string
  job_type?: string
  title?: string
  status?: string
  summary?: string
  detail?: Record<string, unknown>
  created_at?: string
  finished_at?: string
}

export type BriefPipelineSettings = {
  paused?: boolean
  sending_paused?: boolean
  daily_send_cap?: number
}

export type BriefBuiltSite = {
  id?: string
  title?: string
  status?: string
  published?: boolean
  draft?: boolean
  created_at?: string
  updated_at?: string
}

export type BriefLead = {
  id?: string
  name?: string
  status?: string
  created_at?: string
  sent_at?: string | null
  replied_at?: string | null
  reply_alert?: string
  draft_status?: string
}

export type BriefFacts = {
  now: Date
  backendDown?: boolean
  passes?: BriefPass[]
  notices?: BriefNotice[]
  jobs?: BriefJob[]
  settings?: BriefPipelineSettings | null
  builtSites?: BriefBuiltSite[]
  leads?: BriefLead[]
  followUpsDue?: number | null
}

export type MorningBriefSections = {
  happened: string[]
  due: string[]
  needs: string[]
}

export type MorningBrief = MorningBriefSections & {
  date: string
  dateLabel: string
  text: string
  generated_at: string
}

export type MorningBriefRecord = MorningBriefSections & {
  date: string
  dateLabel: string
  saved_at: string
  text: string
}

export const MORNING_BRIEF_RETENTION_DAYS = 14
export const MORNING_BRIEF_STORAGE_KEY = 'nexuscore.morning_briefs_v1'

const DAY_MS = 24 * 60 * 60 * 1000
const RUNNING_JOB_STATUSES = new Set([
  'running',
  'queued',
  'pending',
  'in_progress',
  'in-progress',
  'started',
  'working',
])

export function briefDateKey(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function briefDateLabel(date: Date): string {
  return date.toLocaleDateString(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
  })
}

function timeOf(value: string | null | undefined): number | null {
  if (!value) return null
  const parsed = new Date(value).getTime()
  return Number.isFinite(parsed) ? parsed : null
}

function inWindow(value: string | null | undefined, now: number): boolean {
  const stamp = timeOf(value)
  if (stamp === null) return false
  return stamp >= now - DAY_MS && stamp <= now + 60_000
}

function count(value: number, singular: string, plural: string): string {
  return `${value} ${value === 1 ? singular : plural}`
}

function cleanLine(value: string): string {
  const flat = value.replace(/\s+/g, ' ').trim()
  if (!flat) return ''
  return /[.!?]$/.test(flat) ? flat : `${flat}.`
}

/** True when a notice asks the owner to settle something. */
export function isActionableNotice(notice: BriefNotice): boolean {
  const kind = (notice.kind ?? '').trim().toLowerCase()
  const title = (notice.title ?? '').trim()
  const body = (notice.body ?? '').trim()
  if (!title) return false
  // Follow-ups and payment dates are shown in "What is due" instead.
  if (kind === 'followup' || kind === 'money' || kind === 'brief') return false
  if (kind === 'email') {
    // Automatic replies are information, not owner work.
    if (/replied automatically/i.test(body) || /^new customer reply/i.test(title)) {
      return false
    }
    return true
  }
  if (
    kind === 'lead' ||
    kind === 'quote' ||
    kind === 'job' ||
    kind === 'site' ||
    kind === 'error' ||
    kind === 'email_draft'
  ) {
    return true
  }
  return (notice.priority ?? '').toLowerCase() === 'urgent'
}

function noticePriorityRank(notice: BriefNotice): number {
  if ((notice.priority ?? '').toLowerCase() === 'urgent') return 2
  const kind = (notice.kind ?? '').trim().toLowerCase()
  if (kind === 'error' || kind === 'job' || kind === 'site') return 3
  return 4
}

function didCount(passes: BriefPass[], now: number, pattern: RegExp): number {
  let total = 0
  for (const pass of passes) {
    if (!inWindow(pass.finished_at, now)) continue
    for (const raw of pass.did ?? []) {
      const match = String(raw).match(pattern)
      if (match) {
        const value = Number(match[1])
        if (Number.isFinite(value) && value > 0) total += value
      }
    }
  }
  return total
}

function builtFromDid(passes: BriefPass[], now: number): number {
  let total = 0
  for (const pass of passes) {
    if (!inWindow(pass.finished_at, now)) continue
    for (const raw of pass.did ?? []) {
      if (/\b(built|finished)\b.*\b(site|website|draft)\b/i.test(String(raw))) total += 1
    }
  }
  return total
}

function buildHappened(facts: BriefFacts, now: number): string[] {
  const passes = facts.passes ?? []
  const jobs = facts.jobs ?? []
  const lines: string[] = []

  const sitesKnown = Array.isArray(facts.builtSites)
  const sitesBuilt = sitesKnown
    ? facts.builtSites!.filter(
        (site) => site.status === 'ready' && inWindow(site.created_at, now),
      ).length
    : builtFromDid(passes, now)

  const leadsKnown = Array.isArray(facts.leads)
  const leadsFound = leadsKnown
    ? facts.leads!.filter((lead) => inWindow(lead.created_at, now)).length
    : didCount(passes, now, /saved (\d+) new leads?/i)

  let outreachSent = didCount(
    passes,
    now,
    /(?:^|\b)(?:auto pipeline )?sent (\d+) (?:approved )?outreach emails?/i,
  )
  if (outreachSent === 0 && leadsKnown) {
    outreachSent = facts.leads!.filter((lead) => inWindow(lead.sent_at, now)).length
  }

  const answered = didCount(
    passes,
    now,
    /answered (\d+) simple customer emails?/i,
  )

  const leadReplies = leadsKnown
    ? facts.leads!.filter((lead) => inWindow(lead.replied_at, now)).length
    : 0
  const inboxNew = jobs
    .filter((job) => job.job_type === 'replies' && inWindow(job.finished_at || job.created_at, now))
    .reduce((total, job) => {
      const value = Number(job.detail?.new_messages ?? 0)
      return total + (Number.isFinite(value) && value > 0 ? value : 0)
    }, 0)
  // The inbox count can include the same lead replies, so use the larger
  // real count instead of adding them twice.
  const replies = Math.max(leadReplies, inboxNew)

  const jobsRan = jobs.filter(
    (job) =>
      !['paused', 'skipped'].includes((job.status ?? '').toLowerCase()) &&
      inWindow(job.finished_at || job.created_at, now),
  ).length
  const passesRan = passes.filter((pass) => inWindow(pass.finished_at, now)).length

  if (sitesBuilt > 0) lines.push(cleanLine(count(sitesBuilt, 'site', 'sites') + ' built'))
  if (leadsFound > 0) lines.push(cleanLine(count(leadsFound, 'new business', 'new businesses') + ' found'))
  if (outreachSent > 0) lines.push(cleanLine(count(outreachSent, 'outreach email', 'outreach emails') + ' sent'))
  if (answered > 0) {
    lines.push(cleanLine(count(answered, 'customer email', 'customer emails') + ' answered automatically'))
  }
  if (replies > 0) {
    lines.push(cleanLine(`${replies} ${replies === 1 ? 'reply' : 'replies'} came in`))
  }
  if (jobsRan > 0) lines.push(cleanLine(count(jobsRan, 'pipeline job', 'pipeline jobs') + ' ran'))
  else if (passesRan > 0) {
    lines.push(cleanLine(count(passesRan, 'Nexus check', 'Nexus checks') + ' ran'))
  }

  return lines.length ? lines : ['Nothing today.']
}

function buildDue(facts: BriefFacts, now: number): string[] {
  const lines: string[] = []
  const notices = facts.notices ?? []
  const leadsKnown = Array.isArray(facts.leads)
  const leads = facts.leads ?? []
  const jobs = facts.jobs ?? []
  const passes = facts.passes ?? []

  const followUps =
    typeof facts.followUpsDue === 'number' && Number.isFinite(facts.followUpsDue)
      ? Math.max(0, Math.round(facts.followUpsDue))
      : notices.filter((notice) => (notice.kind ?? '').toLowerCase() === 'followup').length
  if (followUps > 0) {
    lines.push(cleanLine(count(followUps, 'follow-up', 'follow-ups') + ' due'))
  }

  const waitingLeads = leads.filter(
    (lead) => lead.status === 'approved' || lead.status === 'queued',
  ).length
  const paused = Boolean(facts.settings?.paused || facts.settings?.sending_paused)
  if (waitingLeads > 0) {
    lines.push(
      cleanLine(
        count(waitingLeads, 'approved outreach email', 'approved outreach emails') +
          (paused ? ' waiting because sending is paused' : ' waiting to send'),
      ),
    )
  } else if (!leadsKnown) {
    const queued = didCount(passes, now, /queued (\d+) (?:approved )?outreach emails?/i)
    if (queued > 0) {
      lines.push(
        cleanLine(
          count(queued, 'approved outreach email', 'approved outreach emails') + ' waiting to send',
        ),
      )
    }
  }

  const builds = leads.filter(
    (lead) => lead.draft_status === 'started' || lead.status === 'sending',
  ).length
  if (builds > 0) {
    lines.push(cleanLine(count(builds, 'build', 'builds') + ' in progress'))
  }

  const runningJobs = jobs.filter((job) =>
    RUNNING_JOB_STATUSES.has((job.status ?? '').trim().toLowerCase()),
  ).length
  if (runningJobs > 0) {
    lines.push(cleanLine(count(runningJobs, 'job', 'jobs') + ' running now'))
  }

  // Payment dates that are due or close are shown as plain due lines.
  const duePayments = notices.filter(
    (notice) =>
      (notice.kind ?? '').toLowerCase() === 'money' &&
      !/^payment (recorded|updated)/i.test((notice.title ?? '').trim()) &&
      /\b(due|overdue|expected|invoiced)\b/i.test(
        `${notice.title ?? ''} ${notice.body ?? ''}`,
      ),
  )
  for (const notice of duePayments.slice(0, 2)) {
    const title = cleanLine(notice.title ?? '')
    if (title) lines.push(title)
  }

  return lines.length ? lines : ['Nothing due today.']
}

function buildNeeds(facts: BriefFacts, now: number): string[] {
  const items: Array<{ rank: number; order: number; text: string }> = []
  const seen = new Set<string>()
  const passes = facts.passes ?? []
  const notices = facts.notices ?? []
  const jobs = facts.jobs ?? []
  const builtSites = facts.builtSites ?? []
  const leads = facts.leads ?? []

  const add = (text: string, rank: number) => {
    const clean = cleanLine(text)
    if (!clean) return
    const key = clean.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()
    if (!key || seen.has(key)) return
    seen.add(key)
    items.push({ rank, order: items.length, text: clean })
  }

  const addNamed = (text: string, rank: number, name: string | undefined) => {
    const needle = (name ?? '').trim().toLowerCase()
    if (
      needle &&
      items.some((item) => item.text.toLowerCase().includes(needle))
    ) {
      return
    }
    add(text, rank)
  }

  if (facts.backendDown) {
    add('The backend could not be reached.', 0)
  }

  const latestPass = passes[0]
  if ((latestPass?.status ?? '').toLowerCase() === 'error') {
    add('The last Nexus pass failed.', 1)
  }

  for (const notice of notices) {
    if (!isActionableNotice(notice)) continue
    add(notice.title ?? '', noticePriorityRank(notice))
  }

  for (const job of jobs) {
    if ((job.status ?? '').toLowerCase() !== 'error') continue
    if (!inWindow(job.finished_at || job.created_at, now)) continue
    const title = (job.title ?? '').trim() || (job.job_type ?? '').trim() || 'Job'
    addNamed(`Job failed: ${title}`, 3, title)
  }

  for (const site of builtSites) {
    if (site.status !== 'ready' || site.published || site.draft !== true) continue
    const title = (site.title ?? '').trim() || 'Untitled site'
    addNamed(`Site waiting for your review: ${title}`, 4, title)
  }

  for (const lead of leads) {
    if ((lead.reply_alert ?? '').trim().toLowerCase() !== 'needs_decision') continue
    const name = (lead.name ?? '').trim() || 'a business'
    addNamed(`Reply needs your call: ${name}`, 4, name)
  }

  items.sort((a, b) => a.rank - b.rank || a.order - b.order)
  const lines = items.map((item) => item.text)
  return lines.length ? lines : ['Nothing needs you.']
}

export function morningBriefText(dateLabel: string, sections: MorningBriefSections): string {
  return [
    `Morning brief — ${dateLabel}`,
    '',
    'What happened',
    ...sections.happened.map((line) => `- ${line}`),
    '',
    'What is due',
    ...sections.due.map((line) => `- ${line}`),
    '',
    'What needs you',
    ...sections.needs.map((line) => `- ${line}`),
  ].join('\n')
}

/** Build the short daily brief from real app facts. Pure and testable. */
export function buildMorningBrief(facts: BriefFacts): MorningBrief {
  const now = facts.now.getTime()
  const sections: MorningBriefSections = {
    happened: buildHappened(facts, now),
    due: buildDue(facts, now),
    needs: buildNeeds(facts, now),
  }
  const date = briefDateKey(facts.now)
  const dateLabel = briefDateLabel(facts.now)
  return {
    date,
    dateLabel,
    ...sections,
    text: morningBriefText(dateLabel, sections),
    generated_at: facts.now.toISOString(),
  }
}

export function morningBriefRecord(brief: MorningBrief): MorningBriefRecord {
  return {
    date: brief.date,
    dateLabel: brief.dateLabel,
    saved_at: brief.generated_at,
    text: brief.text,
    happened: brief.happened,
    due: brief.due,
    needs: brief.needs,
  }
}

function cleanStringList(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.filter((item): item is string => typeof item === 'string' && item.trim().length > 0)
}

function cleanBriefRecord(value: unknown): MorningBriefRecord | null {
  if (!value || typeof value !== 'object') return null
  const row = value as Partial<MorningBriefRecord>
  if (typeof row.date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(row.date)) return null
  const dateLabel = typeof row.dateLabel === 'string' ? row.dateLabel : row.date
  const sections: MorningBriefSections = {
    happened: cleanStringList(row.happened),
    due: cleanStringList(row.due),
    needs: cleanStringList(row.needs),
  }
  const storedText = typeof row.text === 'string' ? row.text : ''
  return {
    date: row.date,
    dateLabel,
    saved_at: typeof row.saved_at === 'string' ? row.saved_at : `${row.date}T00:00:00.000Z`,
    text: storedText.trim() ? storedText : morningBriefText(dateLabel, sections),
    ...sections,
  }
}

/** Keep one row per day, newest first, at most 14 days. */
export function trimMorningBriefRecords(
  rows: MorningBriefRecord[],
  limit = MORNING_BRIEF_RETENTION_DAYS,
): MorningBriefRecord[] {
  const max = Math.max(0, Math.floor(limit))
  const sorted = [...(Array.isArray(rows) ? rows : [])].sort((a, b) =>
    b.date.localeCompare(a.date),
  )
  const seen = new Set<string>()
  const kept: MorningBriefRecord[] = []
  for (const row of sorted) {
    if (seen.has(row.date)) continue
    seen.add(row.date)
    kept.push(row)
    if (kept.length >= max) break
  }
  return kept
}

let cachedRecords: MorningBriefRecord[] | null = null
const listeners = new Set<() => void>()

function emit() {
  for (const listener of [...listeners]) listener()
}

function loadRecords(): MorningBriefRecord[] {
  if (cachedRecords) return cachedRecords
  const raw = readStored(MORNING_BRIEF_STORAGE_KEY)
  if (!raw) {
    cachedRecords = []
    return cachedRecords
  }
  try {
    const parsed = JSON.parse(raw) as unknown
    const rows = Array.isArray(parsed)
      ? parsed.map(cleanBriefRecord).filter((row): row is MorningBriefRecord => row !== null)
      : []
    cachedRecords = trimMorningBriefRecords(rows)
  } catch {
    cachedRecords = []
  }
  return cachedRecords
}

export function getMorningBriefRecords(): MorningBriefRecord[] {
  return loadRecords()
}

export function subscribeMorningBriefs(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function useMorningBriefHistory(): MorningBriefRecord[] {
  return useSyncExternalStore(subscribeMorningBriefs, getMorningBriefRecords, getMorningBriefRecords)
}

/** Save today's brief (replace the same day) and trim older days. */
export function saveMorningBriefRecord(record: MorningBriefRecord): MorningBriefRecord[] {
  const next = trimMorningBriefRecords([
    record,
    ...loadRecords().filter((row) => row.date !== record.date),
  ])
  cachedRecords = next
  writeStored(MORNING_BRIEF_STORAGE_KEY, JSON.stringify(next))
  emit()
  return next
}

/** Test helper: return the daily record list and storage to empty. */
export function resetMorningBriefForTests(): void {
  cachedRecords = []
  writeStored(MORNING_BRIEF_STORAGE_KEY, null)
  emit()
}
