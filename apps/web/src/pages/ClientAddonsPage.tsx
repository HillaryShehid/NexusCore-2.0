import {
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type FormEvent,
} from 'react'
import { AuthContext } from '../lib/auth'
import {
  ApiError,
  apiBaseUrl,
  approveSocialPost,
  createAddonClient,
  deleteAddonClient,
  generateSocialMonth,
  generateSocialPostImage,
  getClientAddonsOverview,
  getVoiceReceptionistOverview,
  markAddonJobDone,
  saveReceptionistSetting,
  skipSocialPost,
  updateAddonClient,
  updateSocialPost,
  type AddonClient,
  type AddonSocialPost,
  type ClientAddonsOverview,
  type VoiceReceptionistOverview,
} from '../lib/api'
import PageHeaderIcon from '../components/PageHeaderIcon'
import ReelEditorPanel from '../components/ReelEditorPanel'
import { clientAddonsPage } from './destinations'

const STATUS_LABELS: Record<string, string> = {
  queued: 'Queued',
  sent: 'Sent',
  skipped: 'Skipped',
  failed: 'Failed',
  draft: 'Draft',
  scheduled: 'Scheduled',
  booked: 'Saved',
  in_progress: 'In progress',
  info_given: 'Info given',
  asked_for_human: 'Asked for human',
  missed: 'Missed',
}

function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status
}

function when(value: string | null): string {
  if (!value) return '—'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function message(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback
}

type PostDraft = { caption: string; image_prompt: string }

export default function ClientAddonsPage() {
  const user = useContext(AuthContext)?.session.user
  const blocked = Boolean(user && !user.is_admin && !user.local)

  const [overview, setOverview] = useState<ClientAddonsOverview | null>(null)
  const [voiceOverview, setVoiceOverview] = useState<VoiceReceptionistOverview | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState('')

  // New client form.
  const [newName, setNewName] = useState('')
  const [newPhone, setNewPhone] = useState('')
  const [newReview, setNewReview] = useState('')
  const [newSlots, setNewSlots] = useState('')
  const [newSiteInfo, setNewSiteInfo] = useState('')

  // Selected client settings form.
  const [editName, setEditName] = useState('')
  const [editPhone, setEditPhone] = useState('')
  const [editReview, setEditReview] = useState('')
  const [editTemplate, setEditTemplate] = useState('')
  const [editSlots, setEditSlots] = useState('')
  const [editSiteInfo, setEditSiteInfo] = useState('')

  // Review text form.
  const [customerName, setCustomerName] = useState('')
  const [customerPhone, setCustomerPhone] = useState('')
  const [jobNote, setJobNote] = useState('')

  // Social planner form and inline edits.
  const [startDate, setStartDate] = useState('')
  const [postCount, setPostCount] = useState('12')
  const [focus, setFocus] = useState('')
  const [postEdits, setPostEdits] = useState<Record<string, PostDraft>>({})

  // Voice receptionist form for the selected client.
  const [recEnabled, setRecEnabled] = useState(false)
  const [recGreeting, setRecGreeting] = useState('')
  const [recRules, setRecRules] = useState('')
  const [recProvider, setRecProvider] = useState('')

  const refresh = useCallback(async () => {
    try {
      const [next, voice] = await Promise.all([
        getClientAddonsOverview(),
        getVoiceReceptionistOverview(),
      ])
      setOverview(next)
      setVoiceOverview(voice)
      setLoadError(null)
      setSelectedId((current) => {
        if (current && next.clients.some((client) => client.id === current)) {
          return current
        }
        return next.clients[0]?.id ?? ''
      })
    } catch (cause) {
      setLoadError(message(cause, 'Could not read the client add-ons.'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (blocked) {
      setLoading(false)
      return
    }
    void refresh()
  }, [blocked, refresh])

  const selectedClient = useMemo<AddonClient | null>(
    () => overview?.clients.find((client) => client.id === selectedId) ?? null,
    [overview, selectedId],
  )

  const receptionist = useMemo(
    () => voiceOverview?.settings.find((item) => item.client_id === selectedId) ?? null,
    [voiceOverview, selectedId],
  )

  useEffect(() => {
    if (!receptionist) {
      setRecEnabled(false)
      setRecGreeting('')
      setRecRules('')
      setRecProvider('')
      return
    }
    setRecEnabled(receptionist.enabled)
    setRecGreeting(receptionist.greeting)
    setRecRules(receptionist.booking_rules)
    setRecProvider(receptionist.voice_provider)
  }, [receptionist?.client_id, receptionist?.updated_at])

  const clientVoiceCalls = useMemo(
    () => (voiceOverview?.calls ?? []).filter((item) => item.client_id === selectedId),
    [voiceOverview, selectedId],
  )

  useEffect(() => {
    if (!selectedClient) return
    setEditName(selectedClient.name)
    setEditPhone(selectedClient.phone)
    setEditReview(selectedClient.google_review_url)
    setEditTemplate(selectedClient.missed_call_template)
    setEditSlots(selectedClient.booking_slots.join('\n'))
    setEditSiteInfo(selectedClient.site_info)
  }, [selectedClient?.id, selectedClient?.updated_at])

  const bookings = useMemo(
    () => (overview?.bookings ?? []).filter((item) => item.client_id === selectedId),
    [overview, selectedId],
  )
  const missedCalls = useMemo(
    () => (overview?.missed_calls ?? []).filter((item) => item.client_id === selectedId),
    [overview, selectedId],
  )
  const reviewRequests = useMemo(
    () => (overview?.review_requests ?? []).filter((item) => item.client_id === selectedId),
    [overview, selectedId],
  )
  const posts = useMemo(
    () =>
      (overview?.social_posts ?? [])
        .filter((item) => item.client_id === selectedId)
        .slice()
        .sort((a, b) => a.post_date.localeCompare(b.post_date)),
    [overview, selectedId],
  )
  const scheduledPosts = posts.filter((post) => post.status === 'scheduled')
  const otherPosts = posts.filter((post) => post.status !== 'scheduled')

  function begin(action: string) {
    setBusy(action)
    setNotice(null)
    setError(null)
  }

  async function run(action: string, label: string, work: () => Promise<string | void>) {
    begin(action)
    try {
      const done = await work()
      if (done) setNotice(done)
      await refresh()
    } catch (cause) {
      setError(message(cause, `${label} failed.`))
    } finally {
      setBusy(null)
    }
  }

  async function submitClient(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!newName.trim()) {
      setError('Give the client a business name first.')
      setNotice(null)
      return
    }
    await run('create-client', 'Could not add that client', async () => {
      const created = await createAddonClient({
        name: newName.trim(),
        phone: newPhone.trim(),
        google_review_url: newReview.trim(),
        booking_slots: newSlots,
        site_info: newSiteInfo.trim(),
      })
      setNewName('')
      setNewPhone('')
      setNewReview('')
      setNewSlots('')
      setNewSiteInfo('')
      setSelectedId(created.id)
      return `Added ${created.name}.`
    })
  }

  async function saveClient(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedClient) return
    await run('save-client', 'Could not save that client', async () => {
      await updateAddonClient(selectedClient.id, {
        name: editName.trim(),
        phone: editPhone.trim(),
        google_review_url: editReview.trim(),
        missed_call_template: editTemplate.trim(),
        booking_slots: editSlots,
        site_info: editSiteInfo.trim(),
      })
      return `Saved ${editName.trim()}.`
    })
  }

  async function removeClient() {
    if (!selectedClient) return
    const name = selectedClient.name
    await run('delete-client', 'Could not remove that client', async () => {
      await deleteAddonClient(selectedClient.id)
      setSelectedId('')
      return `Removed ${name}.`
    })
  }

  async function saveReceptionist(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedClient) return
    await run('save-receptionist', 'Could not save the receptionist', async () => {
      await saveReceptionistSetting(selectedClient.id, {
        enabled: recEnabled,
        greeting: recGreeting.trim(),
        booking_rules: recRules.trim(),
        voice_provider: recProvider,
      })
      return recEnabled
        ? `Receptionist saved and on for ${selectedClient.name}.`
        : `Receptionist saved and off for ${selectedClient.name}.`
    })
  }

  async function submitJobDone(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedClient) return
    await run('job-done', 'Could not create the review text', async () => {
      const row = await markAddonJobDone(selectedClient.id, {
        customer_name: customerName.trim(),
        customer_phone: customerPhone.trim(),
        job_note: jobNote.trim(),
      })
      setCustomerName('')
      setCustomerPhone('')
      setJobNote('')
      const state = statusLabel(row.status).toLowerCase()
      return `Review request ${state}.${row.error ? ` ${row.error}` : ''}`
    })
  }

  async function submitSocialPlan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedClient) return
    const count = Math.round(Number(postCount) || 12)
    await run('social-plan', 'Could not write the month plan', async () => {
      const result = await generateSocialMonth(selectedClient.id, {
        start_date: startDate || undefined,
        post_count: Math.max(1, Math.min(31, count)),
        focus: focus.trim() || undefined,
      })
      return `Nexus wrote ${result.posts.length} draft post${result.posts.length === 1 ? '' : 's'}. Review each one below.`
    })
  }

  async function savePost(post: AddonSocialPost) {
    const draft = postEdits[post.id] ?? {
      caption: post.caption,
      image_prompt: post.image_prompt,
    }
    await run(`save-post-${post.id}`, 'Could not save that post', async () => {
      await updateSocialPost(post.id, {
        caption: draft.caption,
        image_prompt: draft.image_prompt,
      })
      setPostEdits((current) => {
        const next = { ...current }
        delete next[post.id]
        return next
      })
      return 'Post changes saved.'
    })
  }

  async function approvePost(post: AddonSocialPost) {
    await run(`approve-post-${post.id}`, 'Could not schedule that post', async () => {
      await approveSocialPost(post.id)
      return 'Post added to the scheduled list.'
    })
  }

  async function skipPost(post: AddonSocialPost) {
    await run(`skip-post-${post.id}`, 'Could not skip that post', async () => {
      await skipSocialPost(post.id)
      return 'Post skipped.'
    })
  }

  async function makeImage(post: AddonSocialPost) {
    await run(`image-post-${post.id}`, 'Could not make that image', async () => {
      await generateSocialPostImage(post.id)
      return 'Image made and saved.'
    })
  }

  function renderPost(post: AddonSocialPost) {
    const draft = postEdits[post.id] ?? {
      caption: post.caption,
      image_prompt: post.image_prompt,
    }
    return (
      <article className="panel addon-post" key={post.id}>
        <div className="panel-head">
          <h3 className="panel-title">
            {post.post_date} · {post.platform}
          </h3>
          <span className="panel-tag">{statusLabel(post.status)}</span>
        </div>
        <label className="field field-wide" htmlFor={`caption-${post.id}`}>
          <span>Caption</span>
          <textarea
            id={`caption-${post.id}`}
            onChange={(event) =>
              setPostEdits((current) => ({
                ...current,
                [post.id]: { ...draft, caption: event.target.value },
              }))
            }
            rows={3}
            value={draft.caption}
          />
        </label>
        <label className="field field-wide" htmlFor={`prompt-${post.id}`}>
          <span>Image prompt</span>
          <input
            id={`prompt-${post.id}`}
            onChange={(event) =>
              setPostEdits((current) => ({
                ...current,
                [post.id]: { ...draft, image_prompt: event.target.value },
              }))
            }
            value={draft.image_prompt}
          />
        </label>
        <div className="form-actions">
          <button
            className="button"
            disabled={busy !== null}
            onClick={() => void savePost(post)}
            type="button"
          >
            Save changes
          </button>
          {post.status !== 'scheduled' && (
            <button
              className="button button-primary"
              disabled={busy !== null}
              onClick={() => void approvePost(post)}
              type="button"
            >
              Approve and schedule
            </button>
          )}
          {post.status !== 'skipped' && (
            <button
              className="button"
              disabled={busy !== null}
              onClick={() => void skipPost(post)}
              type="button"
            >
              Skip post
            </button>
          )}
          <button
            className="button"
            disabled={busy !== null}
            onClick={() => void makeImage(post)}
            type="button"
          >
            Make image
          </button>
        </div>
        {post.image_url && (
          <p className="form-note">
            Image ready:{' '}
            <a href={post.image_url} rel="noreferrer" target="_blank">
              {post.image_url}
            </a>
          </p>
        )}
        {post.image_error && (
          <p className="form-note form-note-error" role="alert">
            {post.image_error}
          </p>
        )}
      </article>
    )
  }

  return (
    <section aria-labelledby="client-addons-title" className="section-page">
      <header className="section-hero">
        <PageHeaderIcon page={clientAddonsPage} />
        <p className="eyebrow">Monthly add-ons</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="client-addons-title">
            Client add-ons
          </h1>
          {overview && (
            <span className="status-pill">
              {overview.provider.connected
                ? `SMS connected · ${overview.provider.provider}`
                : 'SMS not connected yet'}
            </span>
          )}
        </div>
        <p className="section-lede">
          Monthly services for local businesses. Each client keeps its own state. Nothing sends
          unless a real provider is connected.
        </p>
      </header>

      {blocked ? (
        <p className="error-banner" role="alert">
          Only the owner can open and change Client add-ons.
        </p>
      ) : (
        <>
          {loadError && (
            <p className="error-banner" role="alert">
              {loadError}
            </p>
          )}
          {error && (
            <p className="error-banner" role="alert">
              {error}
            </p>
          )}
          {notice && <p className="form-note">{notice}</p>}
          {loading && <p className="empty-state">Loading client add-ons…</p>}

          {overview && (
            <>
              <section className="panel" aria-labelledby="provider-state">
                <div className="panel-head">
                  <h2 className="panel-title" id="provider-state">
                    Phone and SMS provider
                  </h2>
                  <span className="panel-tag">
                    {overview.provider.connected ? 'Connected' : 'Not connected yet'}
                  </span>
                </div>
                <p className="panel-note">{overview.provider.message}</p>
              </section>

              {voiceOverview && (
                <section className="panel" aria-labelledby="voice-line-state">
                  <div className="panel-head">
                    <h2 className="panel-title" id="voice-line-state">
                      Voice receptionist line
                    </h2>
                    <span className="panel-tag">
                      {voiceOverview.telephony.connected ? 'Connected' : 'Not connected yet'}
                    </span>
                  </div>
                  <p className="panel-note">{voiceOverview.telephony.message}</p>
                  {!voiceOverview.telephony.connected && (
                    <p className="panel-note">
                      Server settings needed:{' '}
                      <code>{voiceOverview.telephony.required_env.join(', ')}</code>
                    </p>
                  )}
                  {!voiceOverview.telephony.connected && voiceOverview.telephony.alternate && (
                    <p className="panel-note">
                      Second option ({voiceOverview.telephony.alternate.provider}):{' '}
                      <code>{voiceOverview.telephony.alternate.required_env.join(', ')}</code>
                    </p>
                  )}
                  <p className="panel-note">
                    Voice slot: {voiceOverview.voice.label}. {voiceOverview.voice.message}
                  </p>
                </section>
              )}

              <section className="panel" aria-labelledby="add-client">
                <div className="panel-head">
                  <h2 className="panel-title" id="add-client">
                    Add a client
                  </h2>
                  <span className="panel-tag">{overview.clients.length} clients</span>
                </div>
                <form className="form-grid" onSubmit={submitClient}>
                  <label className="field" htmlFor="addon-new-name">
                    <span>Business name</span>
                    <input
                      id="addon-new-name"
                      onChange={(event) => setNewName(event.target.value)}
                      placeholder="Willow Cafe"
                      value={newName}
                    />
                  </label>
                  <label className="field" htmlFor="addon-new-phone">
                    <span>Business phone</span>
                    <input
                      id="addon-new-phone"
                      onChange={(event) => setNewPhone(event.target.value)}
                      placeholder="902-555-0100"
                      value={newPhone}
                    />
                  </label>
                  <label className="field field-wide" htmlFor="addon-new-review">
                    <span>Google review link</span>
                    <input
                      id="addon-new-review"
                      onChange={(event) => setNewReview(event.target.value)}
                      placeholder="https://g.page/r/…/review"
                      value={newReview}
                    />
                  </label>
                  <label className="field field-wide" htmlFor="addon-new-slots">
                    <span>Booking slots (one per line)</span>
                    <textarea
                      id="addon-new-slots"
                      onChange={(event) => setNewSlots(event.target.value)}
                      placeholder={'Mon 10:00\nTue 14:00'}
                      rows={2}
                      value={newSlots}
                    />
                  </label>
                  <label className="field field-wide" htmlFor="addon-new-info">
                    <span>Site info for the chat helper (optional)</span>
                    <textarea
                      id="addon-new-info"
                      onChange={(event) => setNewSiteInfo(event.target.value)}
                      placeholder="What the business offers, its hours, its address."
                      rows={2}
                      value={newSiteInfo}
                    />
                  </label>
                  <div className="form-actions">
                    <button
                      className="button button-primary"
                      disabled={busy !== null}
                      type="submit"
                    >
                      {busy === 'create-client' ? 'Adding…' : 'Add client'}
                    </button>
                  </div>
                </form>
              </section>

              <section className="panel" aria-labelledby="client-list">
                <div className="panel-head">
                  <h2 className="panel-title" id="client-list">
                    Clients
                  </h2>
                  <span className="panel-tag">{overview.clients.length} stored</span>
                </div>
                {overview.clients.length === 0 ? (
                  <p className="empty-state">
                    No clients yet. Add the first local business above to set up its add-ons.
                  </p>
                ) : (
                  <table className="data-table">
                    <caption className="visually-hidden">Clients with add-ons</caption>
                    <thead>
                      <tr>
                        <th scope="col">Client</th>
                        <th scope="col">Phone</th>
                        <th scope="col">Bookings</th>
                        <th scope="col">Queued texts</th>
                        <th scope="col">Scheduled posts</th>
                        <th scope="col">Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {overview.clients.map((client) => {
                        const queued =
                          overview.missed_calls.filter(
                            (item) => item.client_id === client.id && item.status === 'queued',
                          ).length +
                          overview.review_requests.filter(
                            (item) => item.client_id === client.id && item.status === 'queued',
                          ).length
                        return (
                          <tr key={client.id}>
                            <th scope="row">{client.name}</th>
                            <td>{client.phone || '—'}</td>
                            <td>
                              {
                                overview.bookings.filter(
                                  (item) => item.client_id === client.id,
                                ).length
                              }
                            </td>
                            <td>{queued}</td>
                            <td>
                              {
                                overview.social_posts.filter(
                                  (item) =>
                                    item.client_id === client.id && item.status === 'scheduled',
                                ).length
                              }
                            </td>
                            <td>
                              <button
                                aria-label={`Open ${client.name}`}
                                className="row-action"
                                onClick={() => {
                                  setSelectedId(client.id)
                                  setNotice(null)
                                  setError(null)
                                }}
                                type="button"
                              >
                                Open
                              </button>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                )}
              </section>

              {selectedClient && (
                <>
                  <section className="panel" aria-labelledby="client-settings">
                    <div className="panel-head">
                      <h2 className="panel-title" id="client-settings">
                        {selectedClient.name} settings
                      </h2>
                      <span className="panel-tag">Widget key {selectedClient.widget_key}</span>
                    </div>
                    <form className="form-grid" onSubmit={saveClient}>
                      <label className="field" htmlFor="addon-edit-name">
                        <span>Business name</span>
                        <input
                          id="addon-edit-name"
                          onChange={(event) => setEditName(event.target.value)}
                          value={editName}
                        />
                      </label>
                      <label className="field" htmlFor="addon-edit-phone">
                        <span>Business phone</span>
                        <input
                          id="addon-edit-phone"
                          onChange={(event) => setEditPhone(event.target.value)}
                          value={editPhone}
                        />
                      </label>
                      <label className="field field-wide" htmlFor="addon-edit-review">
                        <span>Google review link</span>
                        <input
                          id="addon-edit-review"
                          onChange={(event) => setEditReview(event.target.value)}
                          value={editReview}
                        />
                      </label>
                      <label className="field field-wide" htmlFor="addon-edit-slots">
                        <span>Booking slots (one per line)</span>
                        <textarea
                          id="addon-edit-slots"
                          onChange={(event) => setEditSlots(event.target.value)}
                          rows={3}
                          value={editSlots}
                        />
                      </label>
                      <label className="field field-wide" htmlFor="addon-edit-info">
                        <span>Site info for the chat helper</span>
                        <textarea
                          id="addon-edit-info"
                          onChange={(event) => setEditSiteInfo(event.target.value)}
                          rows={3}
                          value={editSiteInfo}
                        />
                      </label>
                      <label className="field field-wide" htmlFor="addon-edit-template">
                        <span>Missed-call text template</span>
                        <textarea
                          id="addon-edit-template"
                          onChange={(event) => setEditTemplate(event.target.value)}
                          rows={2}
                          value={editTemplate}
                        />
                      </label>
                      <div className="form-actions">
                        <button
                          className="button button-primary"
                          disabled={busy !== null}
                          type="submit"
                        >
                          {busy === 'save-client' ? 'Saving…' : 'Save client'}
                        </button>
                        <button
                          className="button"
                          disabled={busy !== null}
                          onClick={() => void removeClient()}
                          type="button"
                        >
                          Remove client
                        </button>
                      </div>
                    </form>
                    <p className="panel-note">
                      Website chat widget embed:{' '}
                      <code>{`<script src="${apiBaseUrl()}/addons/widget.js?key=${selectedClient.widget_key}" async></script>`}</code>
                    </p>
                  </section>

                  <section className="panel" aria-labelledby="missed-call-addon">
                    <div className="panel-head">
                      <h2 className="panel-title" id="missed-call-addon">
                        1. Missed-call text-back
                      </h2>
                      <span className="panel-tag">
                        {overview.provider.connected ? 'Sends for real' : 'Queued until SMS is connected'}
                      </span>
                    </div>
                    <p className="panel-note">
                      Give this webhook URL to the phone provider. When a call is missed, the
                      template above is sent back by text. Webhook:{' '}
                      <code>{`${apiBaseUrl()}/addons/webhooks/missed-call/${selectedClient.widget_key}`}</code>
                    </p>
                    {missedCalls.length === 0 ? (
                      <p className="empty-state">
                        No missed calls yet. Events appear here after the phone provider calls the
                        webhook.
                      </p>
                    ) : (
                      <table className="data-table">
                        <caption className="visually-hidden">Missed-call text-backs</caption>
                        <thead>
                          <tr>
                            <th scope="col">Caller</th>
                            <th scope="col">Call state</th>
                            <th scope="col">Text</th>
                            <th scope="col">State</th>
                            <th scope="col">When</th>
                            <th scope="col">Reason</th>
                          </tr>
                        </thead>
                        <tbody>
                          {missedCalls.map((item) => (
                            <tr key={item.id}>
                              <th scope="row">{item.from_number || 'Unknown caller'}</th>
                              <td>{item.call_status}</td>
                              <td>{item.message}</td>
                              <td>{statusLabel(item.status)}</td>
                              <td>{when(item.created_at)}</td>
                              <td>{item.error || '—'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </section>

                  <section className="panel" aria-labelledby="chat-addon">
                    <div className="panel-head">
                      <h2 className="panel-title" id="chat-addon">
                        2. Website chat helper and bookings
                      </h2>
                      <span className="panel-tag">
                        {selectedClient.booking_slots.length} slots set
                      </span>
                    </div>
                    <p className="panel-note">
                      The widget answers only from this client&apos;s site info and open booking
                      slots. Anything unclear asks for a person. A booking appears below only after
                      the visitor saves it.
                    </p>
                    {bookings.length === 0 ? (
                      <p className="empty-state">
                        No bookings yet. Saved appointments from the website widget appear here.
                      </p>
                    ) : (
                      <table className="data-table">
                        <caption className="visually-hidden">Saved appointments</caption>
                        <thead>
                          <tr>
                            <th scope="col">Customer</th>
                            <th scope="col">Phone</th>
                            <th scope="col">Slot</th>
                            <th scope="col">Notes</th>
                            <th scope="col">Saved</th>
                          </tr>
                        </thead>
                        <tbody>
                          {bookings.map((item) => (
                            <tr key={item.id}>
                              <th scope="row">{item.customer_name}</th>
                              <td>{item.customer_phone || '—'}</td>
                              <td>{item.slot}</td>
                              <td>{item.notes || '—'}</td>
                              <td>{when(item.created_at)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </section>

                  <section className="panel" aria-labelledby="review-addon">
                    <div className="panel-head">
                      <h2 className="panel-title" id="review-addon">
                        3. Review texts
                      </h2>
                      <span className="panel-tag">
                        {overview.provider.connected ? 'SMS connected' : 'Queued until SMS is connected'}
                      </span>
                    </div>
                    <form className="form-grid" onSubmit={submitJobDone}>
                      <label className="field" htmlFor="addon-review-name">
                        <span>Customer name</span>
                        <input
                          id="addon-review-name"
                          onChange={(event) => setCustomerName(event.target.value)}
                          placeholder="Sam Rivera"
                          value={customerName}
                        />
                      </label>
                      <label className="field" htmlFor="addon-review-phone">
                        <span>Customer phone</span>
                        <input
                          id="addon-review-phone"
                          onChange={(event) => setCustomerPhone(event.target.value)}
                          placeholder="+1 902 555 0111"
                          value={customerPhone}
                        />
                      </label>
                      <label className="field field-wide" htmlFor="addon-review-note">
                        <span>Job note (optional)</span>
                        <input
                          id="addon-review-note"
                          onChange={(event) => setJobNote(event.target.value)}
                          placeholder="What was done"
                          value={jobNote}
                        />
                      </label>
                      <div className="form-actions">
                        <button
                          className="button button-primary"
                          disabled={busy !== null}
                          type="submit"
                        >
                          {busy === 'job-done' ? 'Saving…' : 'Mark job done and send review text'}
                        </button>
                      </div>
                    </form>
                    {reviewRequests.length === 0 ? (
                      <p className="empty-state">
                        No review requests yet. Mark a finished job above to create one.
                      </p>
                    ) : (
                      <table className="data-table">
                        <caption className="visually-hidden">Review request texts</caption>
                        <thead>
                          <tr>
                            <th scope="col">Customer</th>
                            <th scope="col">Phone</th>
                            <th scope="col">Text</th>
                            <th scope="col">State</th>
                            <th scope="col">Reason</th>
                          </tr>
                        </thead>
                        <tbody>
                          {reviewRequests.map((item) => (
                            <tr key={item.id}>
                              <th scope="row">{item.customer_name || 'Customer'}</th>
                              <td>{item.customer_phone || '—'}</td>
                              <td>{item.message || '—'}</td>
                              <td>{statusLabel(item.status)}</td>
                              <td>{item.error || '—'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </section>

                  <section className="panel" aria-labelledby="social-addon">
                    <div className="panel-head">
                      <h2 className="panel-title" id="social-addon">
                        4. Social post planner
                      </h2>
                      <span className="panel-tag">No auto-posting</span>
                    </div>
                    <p className="panel-note">
                      Nexus writes a month of captions and image prompts. You approve, edit or skip
                      each post. Approved posts move to the scheduled list below. Nothing is posted
                      to a social network.
                    </p>
                    <form className="form-grid" onSubmit={submitSocialPlan}>
                      <label className="field" htmlFor="addon-social-date">
                        <span>Month start date (optional)</span>
                        <input
                          id="addon-social-date"
                          onChange={(event) => setStartDate(event.target.value)}
                          type="date"
                          value={startDate}
                        />
                      </label>
                      <label className="field" htmlFor="addon-social-count">
                        <span>Number of posts</span>
                        <input
                          id="addon-social-count"
                          max={31}
                          min={1}
                          onChange={(event) => setPostCount(event.target.value)}
                          type="number"
                          value={postCount}
                        />
                      </label>
                      <label className="field field-wide" htmlFor="addon-social-focus">
                        <span>Focus (optional)</span>
                        <input
                          id="addon-social-focus"
                          onChange={(event) => setFocus(event.target.value)}
                          placeholder="A new menu, a holiday, an offer"
                          value={focus}
                        />
                      </label>
                      <div className="form-actions">
                        <button
                          className="button button-primary"
                          disabled={busy !== null}
                          type="submit"
                        >
                          {busy === 'social-plan' ? 'Writing…' : 'Generate month plan'}
                        </button>
                      </div>
                    </form>

                    <h3 className="panel-title">Scheduled list</h3>
                    {scheduledPosts.length === 0 ? (
                      <p className="empty-state">
                        No approved posts yet. Approve a draft to add it to the scheduled list.
                      </p>
                    ) : (
                      <div className="addon-post-list">
                        {scheduledPosts.map((post) => renderPost(post))}
                      </div>
                    )}

                    <h3 className="panel-title">Drafts and skipped</h3>
                    {otherPosts.length === 0 ? (
                      <p className="empty-state">
                        No drafts yet. Generate a month plan above.
                      </p>
                    ) : (
                      <div className="addon-post-list">
                        {otherPosts.map((post) => renderPost(post))}
                      </div>
                    )}
                  </section>

                  <section className="panel" aria-labelledby="voice-addon">
                    <div className="panel-head">
                      <h2 className="panel-title" id="voice-addon">
                        5. AI voice receptionist
                      </h2>
                      <span className="panel-tag">
                        {!voiceOverview
                          ? 'Loading'
                          : !voiceOverview.telephony.connected
                            ? 'Not connected yet'
                            : receptionist?.enabled
                              ? `On · ${voiceOverview.telephony.label}`
                              : `Off · ${voiceOverview.telephony.label}`}
                      </span>
                    </div>
                    {voiceOverview && (
                      <>
                        {!voiceOverview.telephony.connected && (
                          <p className="panel-note" role="status">
                            {voiceOverview.telephony.message} No call is answered until this is
                            connected.
                          </p>
                        )}
                        <p className="panel-note">
                          Business phone: {selectedClient.phone ||
                            'No business phone saved yet. Add it in the client settings above.'}
                        </p>
                        <p className="panel-note">
                          Provider webhook URLs for this client. Incoming:{' '}
                          <code>{`${voiceOverview.public_backend_url || apiBaseUrl()}/addons/voice/${selectedClient.widget_key}/incoming`}</code>{' '}
                          Speech:{' '}
                          <code>{`${voiceOverview.public_backend_url || apiBaseUrl()}/addons/voice/${selectedClient.widget_key}/speech`}</code>{' '}
                          Status:{' '}
                          <code>{`${voiceOverview.public_backend_url || apiBaseUrl()}/addons/voice/${selectedClient.widget_key}/status`}</code>
                        </p>
                        <form className="form-grid" onSubmit={saveReceptionist}>
                          <label className="field field-wide" htmlFor="addon-voice-enabled">
                            <span>Answer this client&apos;s calls with the receptionist</span>
                            <input
                              checked={recEnabled}
                              id="addon-voice-enabled"
                              onChange={(event) => setRecEnabled(event.target.checked)}
                              type="checkbox"
                            />
                          </label>
                          <label className="field field-wide" htmlFor="addon-voice-greeting">
                            <span>Greeting script</span>
                            <textarea
                              id="addon-voice-greeting"
                              onChange={(event) => setRecGreeting(event.target.value)}
                              rows={3}
                              value={recGreeting}
                            />
                          </label>
                          <label className="field field-wide" htmlFor="addon-voice-provider">
                            <span>Voice slot</span>
                            <select
                              id="addon-voice-provider"
                              onChange={(event) => setRecProvider(event.target.value)}
                              value={recProvider}
                            >
                              <option value="">Server default (free edge-tts)</option>
                              <option value="edge">Free edge-tts</option>
                              <option value="omnivoice">OmniVoice (needs your machine or a GPU host)</option>
                            </select>
                          </label>
                          <label className="field field-wide" htmlFor="addon-voice-rules">
                            <span>Booking rules</span>
                            <textarea
                              id="addon-voice-rules"
                              onChange={(event) => setRecRules(event.target.value)}
                              rows={3}
                              value={recRules}
                            />
                          </label>
                          <div className="form-actions">
                            <button
                              className="button button-primary"
                              disabled={busy !== null}
                              type="submit"
                            >
                              {busy === 'save-receptionist' ? 'Saving…' : 'Save receptionist'}
                            </button>
                          </div>
                        </form>
                        <p className="panel-note">
                          The receptionist answers only from the saved site info and open booking
                          slots above. It hands urgent calls, requests for a person and anything
                          off-script to a person. A booking is called booked only after it is saved
                          to the bookings list.
                        </p>
                        <p className="panel-note">
                          Voice slot: {voiceOverview.voice.label}. {voiceOverview.voice.message}
                        </p>
                        <h3 className="panel-title">Call log</h3>
                        {clientVoiceCalls.length === 0 ? (
                          <p className="empty-state">
                            No calls yet. Calls appear here only after the phone provider sends a
                            real call to the webhook.
                          </p>
                        ) : (
                          <table className="data-table">
                            <caption className="visually-hidden">
                              Voice receptionist call log
                            </caption>
                            <thead>
                              <tr>
                                <th scope="col">Caller</th>
                                <th scope="col">Started</th>
                                <th scope="col">Ended</th>
                                <th scope="col">Outcome</th>
                                <th scope="col">What the receptionist did</th>
                                <th scope="col">Transcript</th>
                              </tr>
                            </thead>
                            <tbody>
                              {clientVoiceCalls.map((call) => (
                                <tr key={call.id}>
                                  <th scope="row">{call.caller_number || 'Unknown caller'}</th>
                                  <td>{when(call.started_at)}</td>
                                  <td>{when(call.ended_at)}</td>
                                  <td>{statusLabel(call.outcome)}</td>
                                  <td>
                                    {call.action_text || '—'}
                                    {call.error ? ` (${call.error})` : ''}
                                  </td>
                                  <td>
                                    {call.transcript.length === 0
                                      ? '—'
                                      : call.transcript.map((line, index) => (
                                          <p key={`${call.id}-${index}`}>
                                            <strong>
                                              {line.role === 'caller' ? 'Caller' : 'Receptionist'}:
                                            </strong>{' '}
                                            {line.text}
                                          </p>
                                        ))}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        )}
                      </>
                    )}
                  </section>

                  <ReelEditorPanel clientId={selectedClient.id} clientName={selectedClient.name} />
                </>
              )}
            </>
          )}
        </>
      )}
    </section>
  )
}
