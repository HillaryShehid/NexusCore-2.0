import { describe, expect, it } from 'vitest'
import {
  MORNING_BRIEF_RETENTION_DAYS,
  buildMorningBrief,
  getMorningBriefRecords,
  morningBriefRecord,
  resetMorningBriefForTests,
  saveMorningBriefRecord,
  trimMorningBriefRecords,
  type BriefFacts,
  type MorningBriefRecord,
} from './morningBrief'

const NOW = new Date(2026, 11, 22, 8, 0, 0)
const HOUR = 60 * 60 * 1000

function iso(offsetMs: number): string {
  return new Date(NOW.getTime() + offsetMs).toISOString()
}

function facts(overrides: Partial<BriefFacts> = {}): BriefFacts {
  return { now: NOW, ...overrides }
}

function record(date: string, text = `Brief ${date}`): MorningBriefRecord {
  return {
    date,
    dateLabel: date,
    saved_at: `${date}T08:00:00.000Z`,
    text,
    happened: ['1 site built.'],
    due: ['Nothing due today.'],
    needs: ['Nothing needs you.'],
  }
}

describe('morning brief builder', () => {
  it('says nothing in each section when there are no facts', () => {
    const brief = buildMorningBrief(facts())
    expect(brief.happened).toEqual(['Nothing today.'])
    expect(brief.due).toEqual(['Nothing due today.'])
    expect(brief.needs).toEqual(['Nothing needs you.'])
    expect(brief.text).toContain('Morning brief —')
    expect(brief.text).toContain('What happened\n- Nothing today.')
    expect(brief.text).toContain('What is due\n- Nothing due today.')
    expect(brief.text).toContain('What needs you\n- Nothing needs you.')
  })

  it('counts what happened since yesterday from real records only', () => {
    const brief = buildMorningBrief(
      facts({
        passes: [
          {
            id: 1,
            status: 'ok',
            finished_at: iso(-2 * HOUR),
            did: [
              'Sent 2 approved outreach emails.',
              'Answered 1 simple customer email automatically.',
              'Auto pipeline saved 3 new leads.',
              'Built a review website for Willow & Stone.',
            ],
          },
          {
            id: 2,
            status: 'ok',
            finished_at: iso(-30 * HOUR),
            did: ['Sent 5 approved outreach emails.'],
          },
        ],
        jobs: [
          { id: 'j1', job_type: 'discovery', title: 'Discovery', status: 'ok', created_at: iso(-3 * HOUR) },
          { id: 'j2', job_type: 'outreach', title: 'Outreach', status: 'ok', created_at: iso(-2 * HOUR) },
          { id: 'j3', job_type: 'pipeline', title: 'Paused', status: 'paused', created_at: iso(-1 * HOUR) },
          { id: 'j4', job_type: 'pipeline', title: 'Old', status: 'ok', created_at: iso(-30 * HOUR) },
        ],
      }),
    )
    expect(brief.happened).toEqual([
      '1 site built.',
      '3 new businesses found.',
      '2 outreach emails sent.',
      '1 customer email answered automatically.',
      '2 pipeline jobs ran.',
    ])
  })

  it('uses site and lead records for counts and avoids double counting replies', () => {
    const brief = buildMorningBrief(
      facts({
        builtSites: [
          { id: 's1', title: 'Cafe site', status: 'ready', published: false, created_at: iso(-4 * HOUR) },
          { id: 's2', title: 'Bakery site', status: 'ready', published: true, created_at: iso(-2 * HOUR) },
          { id: 's3', title: 'Old site', status: 'ready', published: true, created_at: iso(-30 * HOUR) },
        ],
        leads: [
          { id: 'l1', name: 'A', status: 'sent', created_at: iso(-2 * HOUR), replied_at: iso(-1 * HOUR) },
          { id: 'l2', name: 'B', status: 'sent', created_at: iso(-3 * HOUR), replied_at: null },
          { id: 'l3', name: 'C', status: 'new', created_at: iso(-30 * HOUR), replied_at: null },
        ],
        jobs: [
          {
            id: 'r1',
            job_type: 'replies',
            title: 'Inbox poll',
            status: 'ok',
            detail: { new_messages: 2 },
            finished_at: iso(-1 * HOUR),
          },
        ],
      }),
    )
    expect(brief.happened).toContain('2 sites built.')
    expect(brief.happened).toContain('2 new businesses found.')
    expect(brief.happened).toContain('2 replies came in.')
  })

  it('lists due items with real dates and paused sends', () => {
    const brief = buildMorningBrief(
      facts({
        followUpsDue: 3,
        settings: { paused: false, sending_paused: true },
        leads: [
          { id: 'l1', status: 'approved' },
          { id: 'l2', status: 'queued' },
          { id: 'l3', status: 'sending' },
          { id: 'l4', status: 'sent', draft_status: 'started' },
        ],
        jobs: [{ id: 'j1', status: 'running', title: 'Build' }],
        notices: [
          {
            id: 1,
            kind: 'money',
            priority: 'normal',
            title: 'Payment expected: $250 from Willow & Stone',
            body: 'Project is due 2026-12-23.',
          },
          {
            id: 2,
            kind: 'money',
            priority: 'normal',
            title: 'Payment recorded: $100 from Acme',
            body: 'Paid today.',
          },
        ],
      }),
    )
    expect(brief.due).toEqual([
      '3 follow-ups due.',
      '2 approved outreach emails waiting because sending is paused.',
      '2 builds in progress.',
      '1 job running now.',
      'Payment expected: $250 from Willow & Stone.',
    ])
  })

  it('says nothing due today when there is nothing with a date', () => {
    const brief = buildMorningBrief(
      facts({
        settings: { paused: false, sending_paused: false },
        leads: [],
        jobs: [{ id: 'j1', status: 'ok', title: 'Done' }],
      }),
    )
    expect(brief.due).toEqual(['Nothing due today.'])
    expect(brief.needs).toEqual(['Nothing needs you.'])
  })

  it('orders what needs him: backend, failed pass, urgent, failures, then the rest', () => {
    const brief = buildMorningBrief(
      facts({
        backendDown: true,
        passes: [{ id: 9, status: 'error', finished_at: iso(-1 * HOUR), did: [], needs: [] }],
        notices: [
          {
            id: 1,
            kind: 'followup',
            priority: 'normal',
            title: 'Follow-up due: Cafe',
            body: 'Call them.',
          },
          {
            id: 2,
            kind: 'email_draft',
            priority: 'low',
            title: 'Draft still unsent: Spring offer',
            body: 'Open Email.',
          },
          {
            id: 3,
            kind: 'job',
            priority: 'normal',
            title: 'Builder run failed: Bakery',
            body: 'The build failed.',
          },
          {
            id: 4,
            kind: 'error',
            priority: 'urgent',
            title: 'Publish failed: Cafe site',
            body: 'The publish did not finish.',
          },
          {
            id: 5,
            kind: 'email',
            priority: 'normal',
            title: 'New customer reply: Hello',
            body: 'Nexus replied automatically.',
          },
          {
            id: 6,
            kind: 'money',
            priority: 'normal',
            title: 'Payment recorded: $100 from Acme',
            body: 'Paid today.',
          },
        ],
        followUpsDue: 1,
      }),
    )
    expect(brief.needs).toEqual([
      'The backend could not be reached.',
      'The last Nexus pass failed.',
      'Publish failed: Cafe site.',
      'Builder run failed: Bakery.',
      'Draft still unsent: Spring offer.',
    ])
    expect(brief.due).toContain('1 follow-up due.')
    expect(brief.needs.join(' ')).not.toContain('Follow-up due')
    expect(brief.needs.join(' ')).not.toContain('replied automatically')
    expect(brief.needs.join(' ')).not.toContain('Payment recorded')
  })

  it('adds failed jobs, sites waiting for review and replies that need a call', () => {
    const brief = buildMorningBrief(
      facts({
        jobs: [
          {
            id: 'j1',
            job_type: 'build',
            title: 'Builder run: Bakery',
            status: 'error',
            finished_at: iso(-2 * HOUR),
          },
          {
            id: 'j2',
            job_type: 'build',
            title: 'Old failure',
            status: 'error',
            finished_at: iso(-40 * HOUR),
          },
        ],
        builtSites: [
          {
            id: 's1',
            title: 'Cafe site',
            status: 'ready',
            published: false,
            draft: true,
            created_at: iso(-3 * HOUR),
          },
          {
            id: 's2',
            title: 'Live site',
            status: 'ready',
            published: true,
            draft: true,
            created_at: iso(-3 * HOUR),
          },
        ],
        leads: [
          { id: 'l1', name: 'Willow & Stone', status: 'interested', reply_alert: 'needs_decision' },
          { id: 'l2', name: 'Plain lead', status: 'sent', reply_alert: '' },
        ],
      }),
    )
    expect(brief.needs).toEqual([
      'Job failed: Builder run: Bakery.',
      'Site waiting for your review: Cafe site.',
      'Reply needs your call: Willow & Stone.',
    ])
  })

  it('does not repeat a failed job or site when a notice already names it', () => {
    const brief = buildMorningBrief(
      facts({
        notices: [
          {
            id: 1,
            kind: 'job',
            priority: 'urgent',
            title: 'Builder run failed: Bakery',
            body: 'The build failed.',
          },
          {
            id: 2,
            kind: 'lead',
            priority: 'normal',
            title: 'Website built for review: Cafe',
            body: 'Approve it before publishing.',
          },
        ],
        jobs: [
          { id: 'j1', job_type: 'build', title: 'Bakery', status: 'error', finished_at: iso(-1 * HOUR) },
        ],
        builtSites: [
          { id: 's1', title: 'Cafe', status: 'ready', published: false, draft: true },
        ],
      }),
    )
    expect(brief.needs).toEqual([
      'Builder run failed: Bakery.',
      'Website built for review: Cafe.',
    ])
  })
})

describe('morning brief daily records', () => {
  it('keeps only the last 14 days and trims older rows', () => {
    const rows = Array.from({ length: 20 }, (_, index) => {
      const date = new Date(Date.UTC(2026, 11, 1 + index))
      return record(date.toISOString().slice(0, 10))
    })
    const trimmed = trimMorningBriefRecords(rows)
    expect(trimmed).toHaveLength(MORNING_BRIEF_RETENTION_DAYS)
    expect(trimmed[0].date).toBe('2026-12-20')
    expect(trimmed[trimmed.length - 1].date).toBe('2026-12-07')
    expect(trimmed.some((row) => row.date === '2026-12-01')).toBe(false)
  })

  it('saves one row per day, replaces the same day and trims old days', () => {
    resetMorningBriefForTests()
    for (let day = 1; day <= 18; day += 1) {
      const date = `2026-12-${String(day).padStart(2, '0')}`
      saveMorningBriefRecord(record(date))
    }
    let stored = getMorningBriefRecords()
    expect(stored).toHaveLength(MORNING_BRIEF_RETENTION_DAYS)
    expect(stored[0].date).toBe('2026-12-18')
    expect(stored[stored.length - 1].date).toBe('2026-12-05')

    saveMorningBriefRecord(record('2026-12-18', 'Updated brief text'))
    stored = getMorningBriefRecords()
    expect(stored).toHaveLength(MORNING_BRIEF_RETENTION_DAYS)
    expect(stored.filter((row) => row.date === '2026-12-18')).toHaveLength(1)
    expect(stored[0].text).toBe('Updated brief text')
  })

  it('stores the same plain text shown on the card', () => {
    resetMorningBriefForTests()
    const brief = buildMorningBrief(
      facts({
        builtSites: [
          { id: 's1', title: 'Cafe site', status: 'ready', published: true, created_at: iso(-1 * HOUR) },
        ],
      }),
    )
    saveMorningBriefRecord(morningBriefRecord(brief))
    const stored = getMorningBriefRecords()[0]
    expect(stored.text).toBe(brief.text)
    expect(stored.text).toContain('- 1 site built.')
  })
})
