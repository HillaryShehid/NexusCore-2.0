import { useCallback, useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  ApiError,
  addStudyStuck,
  createStudySession,
  getStudySession,
  listStudySessions,
  resolveStudyStuck,
  type StudyDiagram,
  type StudyLessonSummary,
  type StudySession,
  type StudySessionSummary,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import { studyPage } from './destinations'

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

function when(value: string): string {
  if (!value) return ''
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function StudyDiagramView({ diagram }: { diagram: StudyDiagram }) {
  const nodes = diagram.nodes || []
  if (nodes.length === 0) return null
  const boxWidth = 440
  const boxHeight = 54
  const gap = 30
  const height = 30 + nodes.length * (boxHeight + gap)
  const centers = new Map<string, { x: number; y: number }>()
  nodes.forEach((node, index) => {
    centers.set(node.label, { x: 320, y: 30 + index * (boxHeight + gap) + boxHeight / 2 })
  })
  return (
    <div className="rounded-2xl border border-teal/20 bg-teal/[0.04] p-4">
      <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-teal/70">
        Diagram · {diagram.title}
      </p>
      <svg
        aria-label={`Diagram: ${diagram.title}`}
        className="mt-2 h-auto w-full"
        role="img"
        viewBox={`0 0 640 ${height}`}
      >
        <defs>
          <marker id="studyArrow" markerHeight="8" markerWidth="8" orient="auto" refX="7" refY="4">
            <path d="M0,0 L8,4 L0,8 z" fill="#5eead4" />
          </marker>
        </defs>
        {(diagram.edges || []).map(([from, to], index) => {
          const source = centers.get(from)
          const target = centers.get(to)
          if (!source || !target) return null
          const sameCol = Math.abs(source.x - target.x) < 2
          const x1 = source.x
          const y1 = sameCol && target.y > source.y ? source.y + boxHeight / 2 : source.y
          const x2 = target.x
          const y2 = sameCol && target.y > source.y ? target.y - boxHeight / 2 : target.y
          const midY = (y1 + y2) / 2
          return (
            <path
              d={
                sameCol && target.y > source.y
                  ? `M ${x1} ${y1} L ${x2} ${y2}`
                  : `M ${x1} ${y1} C ${x1 + 70} ${midY}, ${x2 + 70} ${midY}, ${x2} ${y2}`
              }
              fill="none"
              key={`${from}-${to}-${index}`}
              markerEnd="url(#studyArrow)"
              stroke="#5eead4"
              strokeOpacity="0.7"
              strokeWidth="2"
            />
          )
        })}
        {nodes.map((node, index) => {
          const y = 30 + index * (boxHeight + gap)
          return (
            <g key={`${node.label}-${index}`}>
              <rect
                fill="rgba(45,212,191,0.1)"
                height={boxHeight}
                rx="16"
                stroke="rgba(94,234,212,0.45)"
                width={boxWidth}
                x={320 - boxWidth / 2}
                y={y - boxHeight / 2}
              />
              <text
                fill="#e2e8f0"
                fontSize="14"
                fontWeight="600"
                textAnchor="middle"
                x="320"
                y={y - 3}
              >
                {node.label.slice(0, 44)}
              </text>
              {node.detail && (
                <text fill="#94a3b8" fontSize="11" textAnchor="middle" x="320" y={y + 14}>
                  {node.detail.slice(0, 56)}
                </text>
              )}
            </g>
          )
        })}
      </svg>
    </div>
  )
}

function StudyPage() {
  const [params, setParams] = useSearchParams()
  const [sessions, setSessions] = useState<StudySessionSummary[]>([])
  const [lessons, setLessons] = useState<StudyLessonSummary[]>([])
  const [session, setSession] = useState<StudySession | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const [material, setMaterial] = useState('')
  const [lessonKey, setLessonKey] = useState('python')
  const [imageData, setImageData] = useState<string | null>(null)
  const [imageName, setImageName] = useState('')
  const [documentData, setDocumentData] = useState<string | null>(null)
  const [documentName, setDocumentName] = useState('')
  const [fileError, setFileError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)

  const [answers, setAnswers] = useState<Record<number, number>>({})
  const [checked, setChecked] = useState<Record<number, boolean>>({})
  const [stuckNote, setStuckNote] = useState('')
  const [stuckTopic, setStuckTopic] = useState('')
  const [savingStuck, setSavingStuck] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const startedFromQuery = useRef(false)

  const refreshList = useCallback(async () => {
    try {
      const listed = await listStudySessions()
      setSessions(listed.items ?? [])
      setLessons(listed.lessons ?? [])
    } catch (cause) {
      setError(message(cause, 'Could not load your study sessions.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refreshList()
  }, [refreshList])

  const startStudy = useCallback(
    async (text: string, key: string, image?: { data: string; name: string } | null, doc?: { data: string; name: string } | null) => {
      setError(null)
      setNotice(null)
      if (!text.trim() && !image && !doc) {
        setError('Paste text or attach an image or file to study.')
        return
      }
      setStarting(true)
      try {
        const created = await createStudySession({
          material: text.trim(),
          lesson_key: key.trim() || 'python',
          image: image?.data,
          image_name: image?.name,
          document: doc?.data,
          document_name: doc?.name,
        })
        setSession(created)
        setAnswers({})
        setChecked({})
        setMaterial('')
        setImageData(null)
        setImageName('')
        setDocumentData(null)
        setDocumentName('')
        setNotice(`Study session ready: ${created.title}.`)
        await refreshList()
      } catch (cause) {
        setError(message(cause, 'Study Mode could not build this session.'))
      } finally {
        setStarting(false)
      }
    },
    [refreshList],
  )

  useEffect(() => {
    const ask = (params.get('ask') || '').trim()
    if (!ask || startedFromQuery.current) return
    startedFromQuery.current = true
    setMaterial(ask)
    void startStudy(ask, 'python').then(() => {
      setParams({}, { replace: true })
    })
  }, [params, setParams, startStudy])

  async function openSession(id: string) {
    setError(null)
    setNotice(null)
    try {
      const detail = await getStudySession(id)
      setSession(detail)
      setAnswers({})
      setChecked({})
      setStuckNote('')
      setStuckTopic('')
    } catch (cause) {
      setError(message(cause, 'Could not open that study session.'))
    }
  }

  async function onPickFile(event: ChangeEvent<HTMLInputElement>) {
    setFileError(null)
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    if (file.size > 10 * 1024 * 1024) {
      setFileError('Keep the file under 10 MB.')
      return
    }
    const reader = new FileReader()
    reader.onload = () => {
      const value = String(reader.result || '')
      if (!value.startsWith('data:')) {
        setFileError('Could not read that file.')
        return
      }
      if (file.type.startsWith('image/')) {
        setImageData(value)
        setImageName(file.name)
        setDocumentData(null)
        setDocumentName('')
      } else {
        setDocumentData(value)
        setDocumentName(file.name)
        setImageData(null)
        setImageName('')
      }
    }
    reader.onerror = () => setFileError('Could not read that file.')
    reader.readAsDataURL(file)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    await startStudy(
      material,
      lessonKey,
      imageData ? { data: imageData, name: imageName || 'image' } : null,
      documentData ? { data: documentData, name: documentName || 'document' } : null,
    )
  }

  async function saveStuck(stepIndex: number, topic: string, note: string) {
    if (!session) return
    setError(null)
    setSavingStuck(true)
    try {
      await addStudyStuck(session.id, { step_index: stepIndex, topic, note })
      const detail = await getStudySession(session.id)
      setSession(detail)
      setStuckNote('')
      setStuckTopic('')
      setNotice(`Saved where you got stuck: ${topic}.`)
      await refreshList()
    } catch (cause) {
      setError(message(cause, 'Could not save that stuck point.'))
    } finally {
      setSavingStuck(false)
    }
  }

  async function toggleStuck(id: number, resolved: boolean) {
    if (!session) return
    try {
      await resolveStudyStuck(id, resolved)
      setSession(await getStudySession(session.id))
      await refreshList()
    } catch (cause) {
      setError(message(cause, 'Could not update that stuck point.'))
    }
  }

  async function submitStuckNote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!stuckTopic.trim() && !stuckNote.trim()) {
      setError('Write what you are stuck on first.')
      return
    }
    await saveStuck(0, stuckTopic.trim() || session?.steps[0]?.title || 'General', stuckNote.trim())
  }

  return (
    <section aria-labelledby="study-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={studyPage} />
        <p className="eyebrow">Tools</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="study-title">
            Study Mode
          </h1>
          <span className="status-pill">Step by step · quizzes · stuck points</span>
        </div>
        <p className="section-lede">
          Paste text or attach an image or file you are studying. Nexus explains it step
          by step, defines the terms, draws a simple diagram and quizzes you. Stuck points
          are saved per Python lesson tag so you can see where you got stuck.
        </p>
      </header>

      {error && (
        <p className="error-banner" role="alert">
          {error}
        </p>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="space-y-4">
          <section className="panel" aria-labelledby="study-new-title">
            <div className="panel-head">
              <h2 className="panel-title" id="study-new-title">
                New study session
              </h2>
              <span className="panel-tag">In chat: type /study followed by your text</span>
            </div>
            <form className="form-grid" onSubmit={submit}>
              <label className="field field-wide" htmlFor="study-material">
                <span>Paste text to study</span>
                <textarea
                  id="study-material"
                  maxLength={40000}
                  onChange={(event) => setMaterial(event.target.value)}
                  placeholder="Paste notes, a lesson paragraph or Python code here."
                  rows={5}
                  value={material}
                />
              </label>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="field" htmlFor="study-lesson">
                  <span>Lesson tag (for your Python lessons)</span>
                  <input
                    id="study-lesson"
                    maxLength={60}
                    onChange={(event) => setLessonKey(event.target.value)}
                    placeholder="python-functions"
                    value={lessonKey}
                  />
                </label>
                <label className="field" htmlFor="study-file">
                  <span>Or attach an image or file</span>
                  <input
                    accept="image/*,.pdf,.docx,.txt,.md,.csv,.json"
                    id="study-file"
                    onChange={(event) => void onPickFile(event)}
                    type="file"
                  />
                </label>
              </div>
              {(imageName || documentName) && (
                <p className="form-note">
                  Attached: {imageName || documentName}.{' '}
                  <button
                    className="row-action"
                    onClick={() => {
                      setImageData(null)
                      setImageName('')
                      setDocumentData(null)
                      setDocumentName('')
                    }}
                    type="button"
                  >
                    Remove
                  </button>
                </p>
              )}
              {fileError && (
                <p className="form-note form-note-error" role="alert">
                  {fileError}
                </p>
              )}
              <div className="form-actions">
                <button className="button button-primary" disabled={starting} type="submit">
                  {starting ? 'Explaining step by step…' : 'Start studying'}
                </button>
              </div>
              {notice && <p className="form-note">{notice}</p>}
            </form>
          </section>

          {session ? (
            <section className="panel" aria-labelledby="study-session-title">
              <div className="panel-head">
                <div>
                  <h2 className="panel-title" id="study-session-title">
                    {session.title}
                  </h2>
                  <p className="mt-1 text-xs text-slate-400">
                    Lesson tag: <span className="text-teal-300">{session.lesson_key}</span>
                    {session.source_name ? ` · ${session.source_name}` : ''}
                    {session.created_at ? ` · ${when(session.created_at)}` : ''}
                  </p>
                </div>
                <span className="panel-tag">{session.steps.length} steps</span>
              </div>

              <ol className="space-y-3">
                {session.steps.map((step, index) => (
                  <li
                    className="rounded-2xl border border-white/10 bg-white/[0.02] p-4"
                    key={`${step.title}-${index}`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <h3 className="text-sm font-semibold text-slate-100">
                        <span className="mr-2 text-teal-300">{index + 1}.</span>
                        {step.title}
                      </h3>
                      <button
                        className="rounded-full border border-amber-400/30 bg-amber-400/[0.06] px-2.5 py-1 text-[11px] text-amber-200 transition hover:border-amber-300/50 disabled:opacity-50"
                        disabled={savingStuck}
                        onClick={() => void saveStuck(index, step.title, '')}
                        type="button"
                      >
                        I&apos;m stuck here
                      </button>
                    </div>
                    <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-slate-300">
                      {step.explanation}
                    </p>
                  </li>
                ))}
              </ol>

              {session.terms.length > 0 && (
                <div className="mt-5">
                  <h3 className="text-xs font-semibold uppercase tracking-[0.14em] text-violet-200/80">
                    Terms
                  </h3>
                  <dl className="mt-2 grid gap-2 sm:grid-cols-2">
                    {session.terms.map((term) => (
                      <div
                        className="rounded-2xl border border-violet-400/15 bg-violet-400/[0.04] p-3"
                        key={term.term}
                      >
                        <dt className="text-xs font-semibold text-violet-100">{term.term}</dt>
                        <dd className="mt-1 text-xs leading-relaxed text-slate-400">
                          {term.definition}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </div>
              )}

              {session.diagram && session.diagram.nodes?.length > 0 && (
                <div className="mt-5">
                  <StudyDiagramView diagram={session.diagram} />
                </div>
              )}

              {session.quiz.length > 0 && (
                <div className="mt-5">
                  <h3 className="text-xs font-semibold uppercase tracking-[0.14em] text-teal-200/80">
                    Quiz
                  </h3>
                  <div className="mt-2 space-y-3">
                    {session.quiz.map((item, questionIndex) => {
                      const selected = answers[questionIndex]
                      const isChecked = Boolean(checked[questionIndex])
                      const correct = selected === item.answer_index
                      return (
                        <div
                          className="rounded-2xl border border-white/10 bg-white/[0.02] p-4"
                          key={`${item.question}-${questionIndex}`}
                        >
                          <p className="text-sm font-medium text-slate-100">
                            {questionIndex + 1}. {item.question}
                          </p>
                          <div className="mt-3 grid gap-1.5">
                            {item.options.map((option, optionIndex) => (
                              <label
                                className={
                                  isChecked && optionIndex === item.answer_index
                                    ? 'flex cursor-pointer items-center gap-2 rounded-xl border border-teal/40 bg-teal/10 px-3 py-2 text-xs text-teal-100'
                                    : isChecked && selected === optionIndex
                                      ? 'flex cursor-pointer items-center gap-2 rounded-xl border border-rose-400/40 bg-rose-400/10 px-3 py-2 text-xs text-rose-100'
                                      : 'flex cursor-pointer items-center gap-2 rounded-xl border border-white/10 px-3 py-2 text-xs text-slate-300 hover:border-teal/30'
                                }
                                key={`${option}-${optionIndex}`}
                              >
                                <input
                                  checked={selected === optionIndex}
                                  disabled={isChecked}
                                  name={`quiz-${session.id}-${questionIndex}`}
                                  onChange={() =>
                                    setAnswers((current) => ({
                                      ...current,
                                      [questionIndex]: optionIndex,
                                    }))
                                  }
                                  type="radio"
                                />
                                {option}
                              </label>
                            ))}
                          </div>
                          <div className="mt-3 flex flex-wrap items-center gap-2">
                            <button
                              className="button button-quiet"
                              disabled={selected === undefined || isChecked}
                              onClick={() => {
                                setChecked((current) => ({ ...current, [questionIndex]: true }))
                                if (!correct) {
                                  void saveStuck(
                                    0,
                                    `Quiz: ${item.question}`,
                                    `Missed quiz: chose "${item.options[selected]}". Correct answer: "${item.options[item.answer_index]}".`,
                                  )
                                }
                              }}
                              type="button"
                            >
                              Check answer
                            </button>
                            {isChecked && (
                              <p className={correct ? 'text-xs text-teal-200' : 'text-xs text-rose-200'}>
                                {correct ? 'Correct. ' : 'Not yet. Saved to stuck points. '}
                                {item.why}
                              </p>
                            )}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                </div>
              )}

              <div className="mt-5 rounded-2xl border border-amber-400/20 bg-amber-400/[0.04] p-4">
                <h3 className="text-xs font-semibold uppercase tracking-[0.14em] text-amber-200/80">
                  Stuck points for this session
                </h3>
                <form className="mt-3 grid gap-2 sm:grid-cols-[200px_1fr_auto]" onSubmit={submitStuckNote}>
                  <input
                    aria-label="Stuck topic"
                    className="rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-xs text-slate-200"
                    maxLength={200}
                    onChange={(event) => setStuckTopic(event.target.value)}
                    placeholder="Topic, for example for loops"
                    value={stuckTopic}
                  />
                  <input
                    aria-label="What is unclear"
                    className="rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2 text-xs text-slate-200"
                    maxLength={1000}
                    onChange={(event) => setStuckNote(event.target.value)}
                    placeholder="What is unclear?"
                    value={stuckNote}
                  />
                  <button className="button button-quiet" disabled={savingStuck} type="submit">
                    Save stuck point
                  </button>
                </form>
                {session.stuck?.length ? (
                  <ul className="mt-3 space-y-1.5">
                    {session.stuck.map((item) => (
                      <li
                        className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/10 bg-white/[0.02] px-3 py-2 text-xs"
                        key={item.id}
                      >
                        <span className={item.resolved ? 'text-slate-500 line-through' : 'text-slate-200'}>
                          {item.topic || `Step ${item.step_index + 1}`}
                          {item.note ? ` · ${item.note}` : ''}
                        </span>
                        <button
                          className="row-action"
                          onClick={() => void toggleStuck(item.id, !item.resolved)}
                          type="button"
                        >
                          {item.resolved ? 'Reopen' : 'Mark clear'}
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-2 text-xs text-slate-500">
                    No stuck points saved yet. Press “I&apos;m stuck here” on any step.
                  </p>
                )}
              </div>
            </section>
          ) : (
            <p className="empty-state">
              No study session open yet. Paste something above or pick one from your list.
            </p>
          )}
        </div>

        <aside className="space-y-4">
          <section className="panel" aria-labelledby="study-lessons-title">
            <div className="panel-head">
              <h2 className="panel-title" id="study-lessons-title">
                Python lessons
              </h2>
              <span className="panel-tag">{sessions.length} session(s)</span>
            </div>
            {lessons.length === 0 ? (
              <p className="empty-state">
                Lesson tags appear here after your first study session or stuck point.
              </p>
            ) : (
              <ul className="space-y-2">
                {lessons.map((item) => (
                  <li
                    className="rounded-2xl border border-teal/15 bg-teal/[0.04] px-3 py-2.5"
                    key={item.lesson_key}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-xs font-semibold text-slate-100">{item.lesson_key}</p>
                      <span
                        className={
                          item.stuck_open > 0
                            ? 'rounded-full border border-amber-400/35 bg-amber-400/10 px-2 py-0.5 text-[10px] text-amber-200'
                            : 'rounded-full border border-teal/35 bg-teal/10 px-2 py-0.5 text-[10px] text-teal-200'
                        }
                      >
                        {item.stuck_open} stuck open
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-slate-500">
                      {item.sessions} session(s) · {item.stuck_total} stuck point(s) saved
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="panel" aria-labelledby="study-history-title">
            <div className="panel-head">
              <h2 className="panel-title" id="study-history-title">
                Study history
              </h2>
              <span className="panel-tag">Saved per account</span>
            </div>
            {loading ? (
              <p className="empty-state">Loading your study history…</p>
            ) : sessions.length === 0 ? (
              <p className="empty-state">No saved study sessions yet.</p>
            ) : (
              <ul className="space-y-1.5">
                {sessions.map((item) => (
                  <li key={item.id}>
                    <button
                      className={
                        session?.id === item.id
                          ? 'w-full rounded-xl border border-teal/40 bg-teal/10 px-3 py-2 text-left text-xs text-teal-100'
                          : 'w-full rounded-xl border border-white/10 bg-white/[0.02] px-3 py-2 text-left text-xs text-slate-300 transition hover:border-teal/30'
                      }
                      onClick={() => void openSession(item.id)}
                      type="button"
                    >
                      <span className="block font-semibold">{item.title}</span>
                      <span className="mt-0.5 block text-[11px] text-slate-500">
                        {item.lesson_key} · {when(item.created_at)}
                        {item.stuck_open > 0 ? ` · ${item.stuck_open} stuck` : ''}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </aside>
      </div>
    </section>
  )
}

export default StudyPage
