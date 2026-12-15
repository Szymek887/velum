import { useMutation } from '@tanstack/react-query'
import { useCallback, useState, type FormEvent } from 'react'
import { Navigate, useLocation } from 'react-router'
import { apiFetch } from '../../api/client'
import type { NextStep } from '../../api/types'
import { useAuth } from '../../auth/context'
import { homeFor } from '../../auth/roles'
import { Button } from '../../components/Button'
import { TextField } from '../../components/Field'
import { ChangePasswordStep } from './ChangePasswordStep'
import { lockMessage, messageOf, sessionLost } from './errors'
import { TotpSetupStep } from './TotpSetupStep'
import { TotpStep } from './TotpStep'
import { useStepFocus } from './useStepFocus'
import './auth.css'

type Step = 'password' | NextStep

interface PasswordStepProps {
  notice: string | null
  focus: boolean
  onNext: (next: NextStep) => void
}

function PasswordStep({ notice, focus, onNext }: PasswordStepProps) {
  const heading = useStepFocus<HTMLHeadingElement>(focus)
  const [login, setLogin] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const submit = useMutation({
    mutationFn: () =>
      apiFetch<{ next: NextStep }>('/api/auth/login', { method: 'POST', json: { login, password } }),
    onSuccess: (data) => onNext(data.next),
    onError: (err) => {
      setError(messageOf(err))
      setPassword('')
    },
  })

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    if (!login.trim() || !password) {
      setError('Wpisz login i hasło')
      return
    }
    setError(null)
    submit.mutate()
  }

  return (
    <form onSubmit={onSubmit} noValidate className="auth-form">
      <h1 ref={heading} tabIndex={-1}>
        Logowanie
      </h1>
      {notice && (
        <div className="notice" role="alert">
          <p>{notice}</p>
        </div>
      )}
      <TextField
        label="Login"
        name="username"
        autoComplete="username"
        autoCapitalize="none"
        spellCheck={false}
        value={login}
        onChange={(event) => setLogin(event.target.value)}
      />
      <TextField
        label="Hasło"
        name="password"
        type="password"
        autoComplete="current-password"
        value={password}
        error={error}
        onChange={(event) => setPassword(event.target.value)}
      />
      <Button type="submit" variant="primary" busy={submit.isPending}>
        Zaloguj
      </Button>
    </form>
  )
}

const EXPIRED = 'Sesja wygasła. Zaloguj się ponownie, żeby wrócić do pracy.'
const LOGIN_EXPIRED = 'Czas na dokończenie logowania minął. Zaloguj się ponownie.'

/** Logowanie hasłem i drugim składnikiem (WF-01, WF-04), pierwsze logowanie (WF-03). */
export function LoginPage() {
  const { me, expired, refresh } = useAuth()
  const location = useLocation()
  const from = (location.state as { from?: string } | null)?.from
  const [step, setStep] = useState<Step>('password')
  const [notice, setNotice] = useState<string | null>(expired ? EXPIRED : null)
  const [restarted, setRestarted] = useState(false)

  /** Blokada albo utrata sesji logowania: powrót do hasła z komunikatem. */
  const onFatal = useCallback((error: unknown) => {
    const locked = lockMessage(error)
    if (!locked && !sessionLost(error)) return false
    setNotice(locked ?? LOGIN_EXPIRED)
    setRestarted(true)
    setStep('password')
    return true
  }, [])

  const onNext = (next: NextStep) => {
    setNotice(null)
    setStep(next)
  }

  if (me) return <Navigate to={from ?? homeFor(me.role)} replace />

  return (
    <div className="auth">
      <aside className="auth-side on-stol">
        <p className="auth-brand">
          <span className="auth-bar">Velum</span>
        </p>
        <p className="auth-tagline">Anonimizacja materiałów wideo i audio przed publikacją.</p>
      </aside>
      <main className="auth-main">
        {step === 'password' && <PasswordStep notice={notice} focus={restarted} onNext={onNext} />}
        {step === 'change_password' && <ChangePasswordStep onNext={onNext} onFatal={onFatal} />}
        {step === 'setup_totp' && <TotpSetupStep onDone={refresh} onFatal={onFatal} />}
        {step === 'totp' && <TotpStep onDone={refresh} onFatal={onFatal} />}
      </main>
    </div>
  )
}
