import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from 'react'
import { createPortal } from 'react-dom'
import {
  ApiError,
  browserTimezone,
  dismissRolePrompt as dismissRolePromptRequest,
  getAuthSession,
  googleSignInUrl,
  readAuthToken,
  recoverAccount,
  signIn as signInRequest,
  signOut as signOutRequest,
  signUp as signUpRequest,
  updateAccountName,
  updateAccountPersonality,
  updateAccountRole,
  updateAccountTimezone,
  type AccountRole,
  type AuthSession,
} from './api'
import { ACCOUNT_ROLES } from './roles'
import { useLivelySurfaces } from './lively'
import ThemeToggle from '../components/ThemeToggle'
import { resetModelStatus } from './useModelStatus'

export type AuthContextValue = {
  session: AuthSession
  signOut: () => Promise<void>
  updateName: (name: string) => Promise<void>
  updatePersonality: (personality: string) => Promise<void>
  updateTimezone: (timezone: string) => Promise<void>
  updateRole: (role: AccountRole) => Promise<void>
  dismissRolePrompt: () => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext)
  if (!value) {
    throw new Error('useAuth must be used inside AuthGate.')
  }
  return value
}

/** For components that also render in isolation in tests. */
export function useDisplayName(fallback = 'Hilal'): string {
  const value = useContext(AuthContext)
  return value?.session.user?.display_name?.trim() || fallback
}

/** The stored account timezone, or the browser timezone in isolated tests. */
export function useAccountTimezone(fallback = browserTimezone()): string {
  const value = useContext(AuthContext)
  return value?.session.user?.timezone?.trim() || fallback
}

function AuthScreen({ children }: { children: ReactNode }) {
  return (
    <div className="auth-screen">
      <a className="nx-skip-link" href="#main">
        Skip to sign in
      </a>
      <ThemeToggle className="nx-auth-theme" />
      <main id="main" tabIndex={-1}>
        <div className="auth-grid">
        <section className="auth-intro">
          <p className="auth-kicker">NexusCore / Private workspace</p>
          <h1>
            Your Nexus.
            <br />
            Your keys.
          </h1>
          <p className="auth-lede">
            Conversations, memories, reminders and provider keys belong to one
            account. Nobody else can read them or spend them.
          </p>
          <ul className="auth-points">
            <li>
              <span>01</span> Keys are encrypted with the server secret and shown masked.
            </li>
            <li>
              <span>02</span> Failover, cooldowns and the keyless tier work per person.
            </li>
            <li>
              <span>03</span> On your own machine, sign-in stays optional.
            </li>
          </ul>
        </section>
        {children}
        </div>
      </main>
    </div>
  )
}

/** Light skeleton for protected pages while the session check runs. */
function AuthBoot() {
  return (
    <div aria-live="polite" className="auth-boot" role="status">
      <div aria-hidden="true" className="auth-boot-card">
        <span className="auth-boot-line auth-boot-line-title" />
        <span className="auth-boot-line" />
        <span className="auth-boot-line auth-boot-line-short" />
      </div>
      <p className="auth-boot-text">Checking your session…</p>
    </div>
  )
}

/** Small note shown when the backend is still waking up. It goes into the
 * landing hero's slot under the buttons when that slot exists, so it never
 * covers the orb. Other pages get a bottom strip above the safe area. */
function WakeNotice({
  busy,
  onRetry,
}: {
  busy: boolean
  onRetry: () => void
}) {
  // The landing page loads in its own chunk. When the backend answers before
  // that chunk paints, the hero slot is not in the page yet. Watch the page so
  // the note moves into the hero as soon as the slot appears, instead of
  // staying fixed over the bottom of the page.
  const [slot, setSlot] = useState<HTMLElement | null>(() =>
    typeof document === 'undefined'
      ? null
      : document.getElementById('nx-wake-slot'),
  )

  useEffect(() => {
    if (typeof document === 'undefined') return
    const sync = () => {
      const next = document.getElementById('nx-wake-slot')
      setSlot((current) => (current === next ? current : next))
    }
    sync()
    if (typeof MutationObserver === 'undefined' || !document.body) return
    const observer = new MutationObserver(sync)
    observer.observe(document.body, { childList: true, subtree: true })
    return () => observer.disconnect()
  }, [])

  const note = (
    <div
      className={slot ? 'nx-wake-note nx-wake-note-inline' : 'nx-wake-note'}
      role="status"
    >
      <span>
        Nexus is waking up. This can take a few seconds on a free host.
      </span>
      <button
        className="nx-wake-retry"
        disabled={busy}
        onClick={onRetry}
        type="button"
      >
        {busy ? 'Checking…' : 'Retry'}
      </button>
    </div>
  )
  return slot ? createPortal(note, slot) : note
}

export function AuthPage({
  setupRequired,
  onAuthenticated,
}: {
  setupRequired: boolean
  onAuthenticated: (session: AuthSession) => void
}) {
  const [mode, setMode] = useState<'signin' | 'signup' | 'recover'>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [recoveryCode, setRecoveryCode] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [notice, setNotice] = useState<string | null>(null)
  const [setupCode, setSetupCode] = useState('')
  const [role, setRole] = useState<AccountRole | ''>('')
  const [error, setError] = useState<string | null>(() => {
    if (typeof window === 'undefined') return null
    const params = new URLSearchParams(window.location.search)
    return params.get('error') === 'google'
      ? 'Google sign-in did not finish. Try again.'
      : null
  })
  const [busy, setBusy] = useState(false)
  useLivelySurfaces()

  const title =
    mode === 'signin'
      ? 'Sign in to NexusCore'
      : mode === 'signup'
        ? 'Create your account'
        : 'Set a new password'

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    setNotice(null)
    if (mode === 'signup' && !role) {
      setError('Choose Builder, Caller, or Both.')
      return
    }
    setBusy(true)
    try {
      if (mode === 'recover') {
        await recoverAccount(email, recoveryCode, newPassword)
        setPassword('')
        setRecoveryCode('')
        setNewPassword('')
        setMode('signin')
        setNotice('Password changed. Sign in with your new password.')
        return
      }
      const next =
        mode === 'signin'
          ? await signInRequest(email, password)
          : await signUpRequest(email, password, setupCode, role || null)
      setPassword('')
      setSetupCode('')
      onAuthenticated(next)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'The account request failed.')
    } finally {
      setBusy(false)
    }
  }

  function changeMode(next: 'signin' | 'signup' | 'recover') {
    setMode(next)
    setError(null)
    setNotice(null)
  }

  function chooseRole(next: AccountRole) {
    setRole(next)
    setError(null)
  }

  return (
    <AuthScreen>
      <section className="auth-panel" aria-labelledby="auth-title">
        <div className="auth-brand">
          <span aria-hidden="true" className="auth-brand-mark">
            <span />
          </span>
          <span>NEXUSCORE</span>
        </div>

        <div className="auth-tabs" role="group" aria-label="Account action">
          <button
            aria-pressed={mode === 'signin'}
            className={mode === 'signin' ? 'auth-tab auth-tab-active' : 'auth-tab'}
            onClick={() => changeMode('signin')}
            type="button"
          >
            Sign in
          </button>
          <button
            aria-pressed={mode === 'signup'}
            className={mode === 'signup' ? 'auth-tab auth-tab-active' : 'auth-tab'}
            onClick={() => changeMode('signup')}
            type="button"
          >
            Create account
          </button>
        </div>

        <h2 id="auth-title">{title}</h2>
        <p className="auth-muted">
          {mode === 'signin'
            ? 'Your workspace is waiting. Sessions stay signed in for 30 days.'
            : mode === 'signup'
              ? 'Use an email and a password. There is no email verification and no reset mail.'
              : 'Enter the recovery code you saved in Settings and choose a new password. No email is sent.'}
        </p>

        {mode !== 'recover' && (
          <>
        <a className="auth-google" href={googleSignInUrl()}>
          <svg aria-hidden="true" className="auth-google-icon" viewBox="0 0 48 48">
            <path
              fill="#EA4335"
              d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.7 2.4 30.2 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.1C12.4 13.1 17.7 9.5 24 9.5z"
            />
            <path
              fill="#4285F4"
              d="M46.1 24.5c0-1.6-.1-3.1-.4-4.5H24v8.5h12.4c-.5 2.9-2.1 5.4-4.5 7l7.7 6c4.5-4.2 6.5-10.2 6.5-17z"
            />
            <path
              fill="#FBBC05"
              d="M10.5 28.7c-.5-1.5-.8-3.1-.8-4.7s.3-3.2.8-4.7l-7.9-6.1C1 16.3 0 20 0 24s1 7.7 2.6 10.8l7.9-6.1z"
            />
            <path
              fill="#34A853"
              d="M24 48c6.2 0 11.5-2 15.3-5.6l-7.7-6c-2.1 1.4-4.8 2.3-7.6 2.3-6.3 0-11.6-3.6-13.5-9.9l-7.9 6.1C6.5 42.6 14.6 48 24 48z"
            />
          </svg>
          <span>Continue with Google</span>
        </a>
        <div className="auth-divider" aria-hidden="true">
          <span>or use email</span>
        </div>
          </>
        )}

        <form className="auth-form" onSubmit={submit}>
          <label className="auth-field">
            <span>Email</span>
            <input
              autoComplete="email"
              inputMode="email"
              maxLength={254}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@example.com"
              required
              type="email"
              value={email}
            />
          </label>

          {mode === 'recover' && (
            <label className="auth-field">
              <span>Recovery code</span>
              <input
                autoComplete="off"
                maxLength={64}
                onChange={(event) => setRecoveryCode(event.target.value)}
                placeholder="NEXUS-XXXX-XXXX-XXXX"
                required
                type="text"
                value={recoveryCode}
              />
            </label>
          )}

          <label className="auth-field">
            <span>{mode === 'recover' ? 'New password' : 'Password'}</span>
            <input
              autoComplete={mode === 'signin' ? 'current-password' : 'new-password'}
              maxLength={200}
              minLength={8}
              onChange={(event) =>
                mode === 'recover'
                  ? setNewPassword(event.target.value)
                  : setPassword(event.target.value)
              }
              placeholder={
                mode === 'signin' ? 'Your password' : 'At least 8 characters'
              }
              required
              type="password"
              value={mode === 'recover' ? newPassword : password}
            />
          </label>

          {mode === 'signup' && setupRequired && (
            <label className="auth-field">
              <span>Setup code</span>
              <input
                autoComplete="off"
                maxLength={200}
                onChange={(event) => setSetupCode(event.target.value)}
                placeholder="From the server operator"
                required
                type="password"
                value={setupCode}
              />
            </label>
          )}

          {mode === 'signup' && (
            <fieldset className="auth-role-group">
              <legend>What role are you?</legend>
              <div className="auth-role-options">
                {ACCOUNT_ROLES.map((option) => (
                  <label
                    className={`auth-role-option${role === option.id ? ' is-selected' : ''}`}
                    key={option.id}
                  >
                    <input
                      checked={role === option.id}
                      className="auth-role-input"
                      name="signup-role"
                      onChange={() => chooseRole(option.id)}
                      type="radio"
                      value={option.id}
                    />
                    <span className="auth-role-copy">
                      <span className="auth-role-title">{option.label}</span>
                      <span className="auth-role-detail">{option.summary}</span>
                    </span>
                  </label>
                ))}
              </div>
              <p className="auth-role-hint">
                This turns on the free keyless providers and picks the best free
                model chains for the role. You can change it later in Settings.
              </p>
            </fieldset>
          )}

          {error && (
            <p className="auth-error" role="alert">
              {error}
            </p>
          )}

          <button className="auth-submit" disabled={busy} type="submit">
            {busy
              ? 'Working…'
              : mode === 'signin'
                ? 'Sign in'
                : mode === 'signup'
                  ? 'Create account'
                  : 'Set new password'}
          </button>
        </form>

        {mode === 'recover' ? (
          <button
            className="auth-recovery-link"
            onClick={() => changeMode('signin')}
            type="button"
          >
            Back to sign in
          </button>
        ) : (
          <button
            className="auth-recovery-link"
            onClick={() => changeMode('recover')}
            type="button"
          >
            Use a recovery code
          </button>
        )}

        {notice && (
          <p className="auth-notice" role="status">
            {notice}
          </p>
        )}

        <p className="auth-note">
          {mode === 'signup'
            ? setupRequired
              ? 'The first account claims the chats and memories already here. It needs the server setup code.'
              : 'Each account gets its own private workspace. Save a recovery code in Settings after your first sign-in.'
            : mode === 'recover'
              ? 'The code works once. After the password changes, sign in with the new password.'
              : 'No password reset by email. Use a recovery code from Settings, or keep this password safe.'}
        </p>
      </section>
    </AuthScreen>
  )
}

function RolePrompt({
  onChoose,
  onSkip,
}: {
  onChoose: (role: AccountRole) => Promise<void>
  onSkip: () => Promise<void>
}) {
  const [busy, setBusy] = useState<AccountRole | 'skip' | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function choose(role: AccountRole) {
    setBusy(role)
    setError(null)
    try {
      await onChoose(role)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'The role could not be saved.')
      setBusy(null)
    }
  }

  async function skip() {
    setBusy('skip')
    setError(null)
    try {
      await onSkip()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'The prompt could not be closed.')
      setBusy(null)
    }
  }

  return (
    <div className="role-prompt-backdrop">
      <section
        aria-describedby="role-prompt-detail"
        aria-labelledby="role-prompt-title"
        aria-modal="true"
        className="role-prompt"
        role="dialog"
      >
        <p className="role-prompt-kicker">One quick question</p>
        <h2 id="role-prompt-title">What role are you?</h2>
        <p className="role-prompt-detail" id="role-prompt-detail">
          Nexus uses this once to turn on the free keyless providers and pick the
          best free model chains for you. You can change it later in Settings.
        </p>
        <div className="role-prompt-options">
          {ACCOUNT_ROLES.map((option) => (
            <button
              className="role-prompt-option"
              disabled={busy !== null}
              key={option.id}
              onClick={() => void choose(option.id)}
              type="button"
            >
              <span className="role-prompt-option-title">
                {option.label}
                {busy === option.id ? ' — saving…' : ''}
              </span>
              <span className="role-prompt-option-summary">{option.summary}</span>
              <span className="role-prompt-option-detail">{option.detail}</span>
            </button>
          ))}
        </div>
        {error && (
          <p className="auth-error" role="alert">
            {error}
          </p>
        )}
        <button
          className="role-prompt-skip"
          disabled={busy !== null}
          onClick={() => void skip()}
          type="button"
        >
          {busy === 'skip' ? 'Closing…' : 'Skip for now'}
        </button>
      </section>
    </div>
  )
}

type AuthGateProps = {
  children: ReactNode
  /**
   * What to show when the workspace requires sign-in and no user is present.
   * Defaults to the sign-in screen. Public routes use this to show the landing
   * page or to redirect protected paths to /login.
   */
  unauthenticated?: (props: {
    setupRequired: boolean
    onAuthenticated: (session: AuthSession) => void
  }) => ReactNode
  /** A neutral boot for public routes while the session is read. */
  loadingFallback?: ReactNode
  /**
   * Public pages (landing and sign-in) render their signed-out view at once,
   * before the background session check answers. Protected routes keep the
   * light skeleton until the check settles so a signed-in deep link is not
   * bounced to /login first.
   */
  immediate?: boolean
}

export function AuthGate({
  children,
  unauthenticated,
  loadingFallback,
  immediate = false,
}: AuthGateProps) {
  const [session, setSession] = useState<AuthSession | null>(null)
  const [status, setStatus] = useState<'checking' | 'ready' | 'unavailable'>(
    'checking',
  )
  // Set when a check failed once, so a retry keeps the waking note visible.
  const failedRef = useRef(false)
  // A sign-in that lands while a background check is in flight wins.
  const epochRef = useRef(0)

  const load = useCallback(async () => {
    const epoch = epochRef.current
    setStatus('checking')
    try {
      const hadToken = readAuthToken() !== null
      let next = await getAuthSession()
      if (hadToken && next.auth_required && !next.user) {
        // That token was stale. The cleared token lets a valid cookie through.
        next = await getAuthSession()
      }
      if (epochRef.current !== epoch) return
      failedRef.current = false
      setSession(next)
      setStatus('ready')
    } catch {
      if (epochRef.current !== epoch) return
      failedRef.current = true
      setStatus('unavailable')
    }
  }, [])

  // The session check runs in the background after the first paint. The
  // page renders from the static bundle at once and fills in when it answers.
  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    let frame = 0
    const kick = () => {
      if (!cancelled) void load()
    }
    if (typeof requestAnimationFrame === 'function') {
      frame = requestAnimationFrame(() => {
        timer = setTimeout(kick, 0)
      })
    } else {
      timer = setTimeout(kick, 0)
    }
    return () => {
      cancelled = true
      if (frame && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(frame)
      if (timer !== undefined) clearTimeout(timer)
    }
  }, [load])

  useEffect(() => {
    const reopen = () => {
      resetModelStatus()
      setSession((current) =>
        current?.auth_required ? { ...current, user: null } : current,
      )
    }
    window.addEventListener('nexus:unauthorized', reopen)
    return () => window.removeEventListener('nexus:unauthorized', reopen)
  }, [])

  const authenticated = useCallback((next: AuthSession) => {
    epochRef.current += 1
    failedRef.current = false
    resetModelStatus()
    setSession(next)
    setStatus('ready')
  }, [])

  const signOut = useCallback(async () => {
    try {
      await signOutRequest()
    } catch {
      // The local session must still close when the backend cannot be reached.
    } finally {
      resetModelStatus()
      setSession((current) =>
        current ? { ...current, user: null } : current,
      )
    }
  }, [])

  const updateName = useCallback(async (name: string) => {
    const user = await updateAccountName(name)
    setSession((current) =>
      current ? { ...current, user } : current,
    )
  }, [])

  const updatePersonality = useCallback(async (personality: string) => {
    const user = await updateAccountPersonality(personality)
    setSession((current) =>
      current ? { ...current, user } : current,
    )
  }, [])

  const updateTimezone = useCallback(async (timezone: string) => {
    const user = await updateAccountTimezone(timezone)
    setSession((current) =>
      current ? { ...current, user } : current,
    )
  }, [])

  const updateRole = useCallback(async (role: AccountRole) => {
    const user = await updateAccountRole(role)
    setSession((current) =>
      current ? { ...current, user } : current,
    )
  }, [])

  const dismissRolePrompt = useCallback(async () => {
    const user = await dismissRolePromptRequest()
    setSession((current) =>
      current ? { ...current, user } : current,
    )
  }, [])

  const signedOut = !session || (session.auth_required && !session.user)
  // Public pages (landing and sign-in) render at once, before any answer from
  // the backend. A signed-in visitor is moved on as soon as the check answers.
  const publicView =
    immediate && unauthenticated && signedOut
      ? unauthenticated({
          setupRequired: session?.setup_required ?? false,
          onAuthenticated: authenticated,
        })
      : null

  if (status === 'checking') {
    return (
      <>
        {publicView ?? <>{loadingFallback ?? <AuthBoot />}</>}
        {failedRef.current && (
          <WakeNotice busy onRetry={() => void load()} />
        )}
      </>
    )
  }
  if (status === 'unavailable') {
    return (
      <>
        {publicView ?? <>{loadingFallback ?? <AuthBoot />}</>}
        <WakeNotice busy={false} onRetry={() => void load()} />
      </>
    )
  }
  if (!session) {
    return (
      <>
        <AuthBoot />
        <WakeNotice busy={false} onRetry={() => void load()} />
      </>
    )
  }
  if (session.auth_required && !session.user) {
    if (unauthenticated) {
      return (
        <>
          {unauthenticated({
            setupRequired: session.setup_required,
            onAuthenticated: authenticated,
          })}
        </>
      )
    }
    return (
      <AuthPage
        onAuthenticated={authenticated}
        setupRequired={session.setup_required}
      />
    )
  }

  const needsRolePrompt = Boolean(
    session.user && !session.user.role && !session.user.role_prompted,
  )

  return (
    <AuthContext.Provider
      value={{
        session,
        signOut,
        updateName,
        updatePersonality,
        updateTimezone,
        updateRole,
        dismissRolePrompt,
      }}
    >
      {children}
      {needsRolePrompt && (
        <RolePrompt onChoose={updateRole} onSkip={dismissRolePrompt} />
      )}
    </AuthContext.Provider>
  )
}

