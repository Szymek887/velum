import { Copy, ShieldCheck } from 'lucide-react'
import QRCode from 'qrcode'
import type { FormEvent, ReactNode } from 'react'
import { useEffect, useRef, useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router'
import { ApiError } from '../../api/client'
import { auth } from '../../api/endpoints'
import type { NextStep } from '../../api/types'
import { formatDateTime } from '../../format'
import { APP_NAME, T } from '../../teksty'
import { Button } from '../../ui/Button'
import { TextField } from '../../ui/fields'
import { Alert } from '../../ui/parts'
import { useAuth } from './AuthProvider'
import { homeFor } from './guards'
import styles from './LoginPage.module.css'

type Step = 'credentials' | NextStep

const PASSWORD_MIN = 12
const PASSWORD_MAX = 128

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 423) {
      const until = (error.payload as { locked_until?: string } | null)?.locked_until
      return until
        ? `Konto zablokowane po zbyt wielu nieudanych próbach. Spróbuj ponownie po ${formatDateTime(until)}.`
        : 'Konto zablokowane po zbyt wielu nieudanych próbach.'
    }
    if (error.status === 401 && error.message === 'Wymagane zalogowanie') {
      return 'Czas na ten krok minął. Zaloguj się ponownie.'
    }
    return error.message
  }
  return 'Nieoczekiwany błąd. Spróbuj ponownie.'
}

function Card({ title, intro, children }: { title: string; intro?: ReactNode; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null)
  // Po zmianie kroku fokus na nagłówku: czytnik ekranu ogłasza nowy etap.
  useEffect(() => {
    heading.current?.focus()
  }, [title])
  return (
    <section className={styles.card} aria-labelledby="login-step">
      <h2 id="login-step" ref={heading} tabIndex={-1} className={styles.stepTitle}>
        {title}
      </h2>
      {intro ? <p className={styles.intro}>{intro}</p> : null}
      {children}
    </section>
  )
}

function CodeForm({ submitLabel, onSubmit }: { submitLabel: string; onSubmit: (code: string) => Promise<void> }) {
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setPending(true)
    setError(null)
    try {
      await onSubmit(code.replace(/\s/g, ''))
    } catch (e) {
      setError(errorText(e))
      setCode('')
    } finally {
      setPending(false)
    }
  }

  return (
    <form onSubmit={submit} className={styles.form} noValidate>
      <TextField
        label="Kod z aplikacji uwierzytelniającej"
        hint="6 cyfr, zmienia się co 30 sekund"
        inputMode="numeric"
        autoComplete="one-time-code"
        pattern="[0-9 ]*"
        maxLength={8}
        value={code}
        onChange={(e) => setCode(e.target.value)}
        error={error}
        required
        autoFocus
      />
      <Button type="submit" variant="primary" loading={pending} disabled={code.replace(/\s/g, '').length < 6}>
        {submitLabel}
      </Button>
    </form>
  )
}

function CredentialsStep({ onNext }: { onNext: (step: NextStep) => void }) {
  const [login, setLogin] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setPending(true)
    setError(null)
    try {
      const { next } = await auth.login(login, password)
      onNext(next)
    } catch (e) {
      setError(errorText(e))
      setPassword('')
    } finally {
      setPending(false)
    }
  }

  return (
    <Card title="Logowanie">
      <form onSubmit={submit} className={styles.form} noValidate>
        {error ? <Alert tone="danger" title={error} /> : null}
        <TextField label="Login" autoComplete="username" value={login} onChange={(e) => setLogin(e.target.value)} required />
        <TextField
          label="Hasło"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
        <Button type="submit" variant="primary" loading={pending} disabled={!login || !password}>
          Dalej
        </Button>
      </form>
    </Card>
  )
}

function PasswordStep({ onNext }: { onNext: (step: NextStep) => void }) {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [repeat, setRepeat] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const lengthError =
    next && (next.length < PASSWORD_MIN || next.length > PASSWORD_MAX)
      ? `Hasło musi mieć od ${PASSWORD_MIN} do ${PASSWORD_MAX} znaków`
      : null
  const repeatError = repeat && repeat !== next ? 'Hasła różnią się' : null

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (lengthError || repeatError) return
    setPending(true)
    setError(null)
    try {
      const result = await auth.changePassword(current, next)
      onNext(result.next)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setPending(false)
    }
  }

  return (
    <Card title="Ustaw własne hasło" intro="To pierwsze logowanie. Zastąp hasło tymczasowe od administratora własnym.">
      <form onSubmit={submit} className={styles.form} noValidate>
        {error ? <Alert tone="danger" title={error} /> : null}
        <TextField
          label="Hasło tymczasowe"
          type="password"
          autoComplete="current-password"
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
          required
          autoFocus
        />
        <TextField
          label="Nowe hasło"
          type="password"
          autoComplete="new-password"
          hint={`Od ${PASSWORD_MIN} do ${PASSWORD_MAX} znaków. Najłatwiej zapamiętać kilka słów.`}
          value={next}
          onChange={(e) => setNext(e.target.value)}
          error={lengthError}
          required
        />
        <TextField
          label="Powtórz nowe hasło"
          type="password"
          autoComplete="new-password"
          value={repeat}
          onChange={(e) => setRepeat(e.target.value)}
          error={repeatError}
          required
        />
        <Button
          type="submit"
          variant="primary"
          loading={pending}
          disabled={!current || !next || next !== repeat || Boolean(lengthError)}
        >
          Zmień hasło
        </Button>
      </form>
    </Card>
  )
}

function TotpSetupStep({ onDone }: { onDone: () => Promise<void> }) {
  const [secret, setSecret] = useState<string | null>(null)
  const [qr, setQr] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const started = useRef(false)

  useEffect(() => {
    // Jedno wywołanie także w StrictMode: każde zakłada nowy sekret.
    if (started.current) return
    started.current = true
    auth
      .totpSetup()
      .then(async (data) => {
        setSecret(data.secret)
        // Kod QR generowany lokalnie: sekret nie opuszcza przeglądarki.
        setQr(await QRCode.toDataURL(data.otpauth_uri, { margin: 1, width: 200 }))
      })
      .catch((e: unknown) => setError(errorText(e)))
  }, [])

  const copy = async () => {
    if (!secret) return
    await navigator.clipboard?.writeText(secret)
    setCopied(true)
  }

  return (
    <Card
      title="Włącz logowanie dwuskładnikowe"
      intro="Zeskanuj kod aplikacją uwierzytelniającą (np. Google Authenticator, Microsoft Authenticator, Aegis), a potem wpisz wygenerowany kod."
    >
      {error ? <Alert tone="danger" title={error} /> : null}
      {secret ? (
        <div className={styles.setup}>
          {qr ? <img src={qr} width={200} height={200} alt="Kod QR do dodania konta w aplikacji uwierzytelniającej" className={styles.qr} /> : null}
          <div className={styles.secret}>
            <p>Nie możesz zeskanować? Wpisz klucz ręcznie:</p>
            <code className={styles.code}>{secret.match(/.{1,4}/g)?.join(' ')}</code>
            <Button size="sm" icon={<Copy size={14} aria-hidden="true" />} onClick={copy}>
              {copied ? 'Skopiowano' : 'Kopiuj klucz'}
            </Button>
          </div>
        </div>
      ) : null}
      {secret ? (
        <CodeForm
          submitLabel="Potwierdź i zaloguj"
          onSubmit={async (code) => {
            await auth.totpConfirm(code)
            await onDone()
          }}
        />
      ) : null}
    </Card>
  )
}

export default function LoginPage() {
  const { user, refresh } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const state = (location.state ?? {}) as { from?: string; expired?: boolean }
  const [step, setStep] = useState<Step>('credentials')

  if (user) return <Navigate to={state.from && state.from !== '/' ? state.from : homeFor(user.role)} replace />

  const finish = async () => {
    await refresh()
    navigate(state.from && state.from !== '/' ? state.from : '/', { replace: true })
  }

  return (
    <main id="tresc" className={styles.page}>
      <div className={styles.column}>
        <div className={styles.brand}>
          <ShieldCheck size={28} aria-hidden="true" />
          <h1>{APP_NAME}</h1>
        </div>
        <p className={styles.tagline}>System anonimizacji materiałów wideo i audio</p>
        {state.expired && step === 'credentials' ? <Alert tone="warning" title={T.sessionExpired} /> : null}
        {step === 'credentials' ? <CredentialsStep onNext={setStep} /> : null}
        {step === 'change_password' ? <PasswordStep onNext={setStep} /> : null}
        {step === 'setup_totp' ? <TotpSetupStep onDone={finish} /> : null}
        {step === 'totp' ? (
          <Card title="Kod weryfikacyjny" intro="Otwórz aplikację uwierzytelniającą i wpisz aktualny kod dla Velum.">
            <CodeForm
              submitLabel="Zaloguj"
              onSubmit={async (code) => {
                await auth.totp(code)
                await finish()
              }}
            />
          </Card>
        ) : null}
        {step !== 'credentials' ? (
          <Button variant="ghost" onClick={() => setStep('credentials')}>
            Wróć do logowania
          </Button>
        ) : null}
      </div>
    </main>
  )
}
