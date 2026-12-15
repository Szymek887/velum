import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { ApiError, apiFetch } from '../../api/client'
import type { NextStep } from '../../api/types'
import { Button } from '../../components/Button'
import { TextField } from '../../components/Field'
import { messageOf } from './errors'
import { useStepFocus } from './useStepFocus'

/** Wymagania backendu (`app/security/passwords.py`). */
export const MIN_PASSWORD = 12
export const MAX_PASSWORD = 128

interface Errors {
  current?: string
  next?: string
  repeat?: string
}

interface ChangePasswordStepProps {
  onNext: (next: NextStep) => void
  onFatal: (error: unknown) => boolean
}

export function ChangePasswordStep({ onNext, onFatal }: ChangePasswordStepProps) {
  const heading = useStepFocus<HTMLHeadingElement>()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [repeat, setRepeat] = useState('')
  const [errors, setErrors] = useState<Errors>({})
  const submit = useMutation({
    mutationFn: () =>
      apiFetch<{ next: NextStep }>('/api/auth/password', {
        method: 'POST',
        json: { current_password: current, new_password: next },
      }),
    onSuccess: (data) => onNext(data.next),
    onError: (err) => {
      if (err instanceof ApiError && err.status === 401 && err.detail === 'Nieprawidłowy login lub hasło') {
        setErrors({ current: 'Obecne hasło jest nieprawidłowe' })
        return
      }
      if (onFatal(err)) return
      setErrors({ next: messageOf(err) })
    },
  })

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    const found: Errors = {}
    if (!current) found.current = 'Wpisz hasło tymczasowe od administratora'
    if (next.length < MIN_PASSWORD) found.next = `Hasło jest za krótkie: co najmniej ${MIN_PASSWORD} znaków`
    else if (next.length > MAX_PASSWORD) found.next = `Hasło jest za długie: najwyżej ${MAX_PASSWORD} znaków`
    else if (next === current) found.next = 'Nowe hasło musi różnić się od tymczasowego'
    if (repeat !== next) found.repeat = 'Hasła się różnią'
    setErrors(found)
    if (Object.keys(found).length === 0) submit.mutate()
  }

  return (
    <form onSubmit={onSubmit} noValidate className="auth-form">
      <h1 ref={heading} tabIndex={-1}>
        Ustaw własne hasło
      </h1>
      <p className="muted">Hasło od administratora było jednorazowe. Ustaw hasło, które znasz tylko Ty.</p>
      <TextField
        label="Obecne hasło (tymczasowe)"
        type="password"
        autoComplete="current-password"
        value={current}
        error={errors.current}
        onChange={(event) => setCurrent(event.target.value)}
      />
      <TextField
        label="Nowe hasło"
        type="password"
        autoComplete="new-password"
        hint={`Co najmniej ${MIN_PASSWORD} znaków. Najłatwiej zapamiętać kilka zwykłych słów.`}
        value={next}
        error={errors.next}
        onChange={(event) => setNext(event.target.value)}
      />
      <TextField
        label="Powtórz nowe hasło"
        type="password"
        autoComplete="new-password"
        value={repeat}
        error={errors.repeat}
        onChange={(event) => setRepeat(event.target.value)}
      />
      <Button type="submit" variant="primary" busy={submit.isPending}>
        Zmień hasło
      </Button>
    </form>
  )
}
