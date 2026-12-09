import { useMutation } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'
import { apiFetch } from '../../api/client'
import { Button } from '../../components/Button'
import { TextField } from '../../components/Field'
import { messageOf } from './errors'
import { useStepFocus } from './useStepFocus'

interface TotpStepProps {
  onDone: () => Promise<void>
  /** Błąd inny niż zły kod (blokada, utrata sesji) – decyduje strona logowania. */
  onFatal: (error: unknown) => boolean
}

export function TotpStep({ onDone, onFatal }: TotpStepProps) {
  const heading = useStepFocus<HTMLHeadingElement>()
  const input = useRef<HTMLInputElement>(null)
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const submit = useMutation({
    mutationFn: (value: string) => apiFetch('/api/auth/totp', { method: 'POST', json: { code: value } }),
    onSuccess: onDone,
    onError: (err) => {
      if (onFatal(err)) return
      setError(messageOf(err))
      setCode('')
      input.current?.focus()
    },
  })

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    if (!/^\d{6}$/.test(code.trim())) {
      setError('Wpisz 6 cyfr z aplikacji uwierzytelniającej')
      input.current?.focus()
      return
    }
    setError(null)
    submit.mutate(code.trim())
  }

  return (
    <form onSubmit={onSubmit} noValidate className="auth-form">
      <h1 ref={heading} tabIndex={-1}>
        Kod z aplikacji
      </h1>
      <p className="muted">Otwórz aplikację uwierzytelniającą i przepisz bieżący kod Velum.</p>
      <TextField
        ref={input}
        label="Kod jednorazowy"
        name="code"
        inputMode="numeric"
        autoComplete="one-time-code"
        maxLength={6}
        className="field-code"
        value={code}
        error={error}
        onChange={(event) => setCode(event.target.value.replace(/\D/g, ''))}
      />
      <Button type="submit" variant="primary" busy={submit.isPending}>
        Potwierdź
      </Button>
    </form>
  )
}
