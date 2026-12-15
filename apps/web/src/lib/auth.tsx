import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type FormEvent,
  type ReactNode,
} from 'react'
import {
  ApiError,
  browserTimezone,
  getAuthSession,
  readAuthToken,
  signIn as signInRequest,
  signOut as signOutRequest,
  signUp as signUpRequest,
  updateAccountName,
  updateAccountPersonality,
  updateAccountTimezone,
  type AuthSession,
} from './api'
import { resetModelStatus } from './useModelStatus'

export type AuthContextValue = {
  session: AuthSession
  signOut: () => Promise<void>
  updateName: (name: string) => Promise<void>
  updatePersonality: (personality: string) => Promise<void>
  updateTimezone: (timezone: string) => Promise<void>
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
      <div className="auth-grid">
        <section className="auth-intro">
          <p className="auth-kicker">NEXUSCORE / PRIVATE WORKSPACE</p>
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
    </div>
  )
}

function AuthLoading() {
  return (
    <AuthScreen>
      <section className="auth-panel auth-panel-loading" aria-live="polite">
        <p className="auth-kicker">CHECKING ACCESS</p>
        <h2>One moment.</h2>
        <p className="auth-muted">Reading this browser’s session.</p>
        <span aria-hidden="true" className="auth-loader" />
      </section>
    </AuthScreen>
  )
}

function AuthProblem({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <AuthScreen>
      <section className="auth-panel">
        <p className="auth-kicker">CONNECTION PROBLEM</p>
        <h2>Nexus cannot check your session.</h2>
        <p className="auth-error" role="alert">
          {message}
        </p>
        <button className="auth-submit" onClick={onRetry} type="button">
          Try again
        </button>
      </section>
    </AuthScreen>
  )
}

export function AuthPage({
  setupRequired,
  onAuthenticated,
}: {
  setupRequired: boolean
  onAuthenticated: (session: AuthSession) => void
}) {
  const [mode, setMode] = useState<'signin' | 'signup'>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [setupCode, setSetupCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const title = mode === 'signin' ? 'Sign in to NexusCore' : 'Create your account'

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    setBusy(true)
    try {
      const next =
        mode === 'signin'
          ? await signInRequest(email, password)
          : await signUpRequest(email, password, setupCode)
      setPassword('')
      setSetupCode('')
      onAuthenticated(next)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'The account request failed.')
    } finally {
      setBusy(false)
    }
  }

  function changeMode(next: 'signin' | 'signup') {
    setMode(next)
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
            : 'Use an email and a password. There is no email verification and no reset mail.'}
        </p>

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

          <label className="auth-field">
            <span>Password</span>
            <input
              autoComplete={mode === 'signin' ? 'current-password' : 'new-password'}
              maxLength={200}
              minLength={8}
              onChange={(event) => setPassword(event.target.value)}
              placeholder={mode === 'signup' ? 'At least 8 characters' : 'Your password'}
              required
              type="password"
              value={password}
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

          {error && (
            <p className="auth-error" role="alert">
              {error}
            </p>
          )}

          <button className="auth-submit" disabled={busy} type="submit">
            {busy ? 'Working…' : mode === 'signin' ? 'Sign in' : 'Create account'}
          </button>
        </form>

        <p className="auth-note">
          {mode === 'signup'
            ? setupRequired
              ? 'The first account claims the chats and memories already here. It needs the server setup code.'
              : 'Each account gets its own private workspace. No password reset by email.'
            : 'No password reset by email. Keep this password somewhere safe.'}
        </p>
      </section>
    </AuthScreen>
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
  /** Keep a public page available when the session check cannot finish. */
  errorFallback?: ReactNode
}

export function AuthGate({
  children,
  unauthenticated,
  loadingFallback,
  errorFallback,
}: AuthGateProps) {
  const [session, setSession] = useState<AuthSession | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const hadToken = readAuthToken() !== null
      let next = await getAuthSession()
      if (hadToken && next.auth_required && !next.user) {
        // That token was stale. The cleared token lets a valid cookie through.
        next = await getAuthSession()
      }
      setSession(next)
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : 'Cannot reach the Nexus backend. Check that it is running.',
      )
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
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
    resetModelStatus()
    setSession(next)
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

  if (loading) {
    return <>{loadingFallback ?? <AuthLoading />}</>
  }
  if (error) {
    if (errorFallback) return <>{errorFallback}</>
    return <AuthProblem message={error} onRetry={() => void load()} />
  }
  if (!session) {
    return <AuthProblem message="The server did not return a session." onRetry={() => void load()} />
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

  return (
    <AuthContext.Provider value={{ session, signOut, updateName, updatePersonality, updateTimezone }}>
      {children}
    </AuthContext.Provider>
  )
}

