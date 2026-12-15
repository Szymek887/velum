import { useMutation } from '@tanstack/react-query'
import QRCode from 'qrcode'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { apiFetch } from '../../api/client'
import { Button } from '../../components/Button'
import { TextField } from '../../components/Field'
import { useToast } from '../../components/toast-context'
import { messageOf } from './errors'
import { useStepFocus } from './useStepFocus'

interface Setup {
  secret: string
  otpauth_uri: string
}

interface TotpSetupStepProps {
  onDone: () => Promise<void>
  onFatal: (error: unknown) => boolean
}

/** Klucz w grupach po 4 znaki – łatwiej przepisać bez pomyłki. */
function grouped(secret: string) {
  return secret.match(/.{1,4}/g)?.join(' ') ?? secret
}

export function TotpSetupStep({ onDone, onFatal }: TotpSetupStepProps) {
  const heading = useStepFocus<HTMLHeadingElement>()
  const notify = useToast()
  const input = useRef<HTMLInputElement>(null)
  const [qr, setQr] = useState<string | null>(null)
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)

  const setup = useMutation({
    mutationFn: () => apiFetch<Setup>('/api/auth/totp/setup', { method: 'POST' }),
    onSuccess: async (data) => {
      // Kod QR powstaje w przeglądarce: klucz nie trafia do żadnej usługi zewnętrznej.
      const svg = await QRCode.toString(data.otpauth_uri, { type: 'svg', margin: 1, errorCorrectionLevel: 'M' })
      setQr(`data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`)
    },
    onError: (err) => {
      if (!onFatal(err)) setError(messageOf(err))
    },
  })
  const confirm = useMutation({
    mutationFn: (value: string) => apiFetch('/api/auth/totp/confirm', { method: 'POST', json: { code: value } }),
    onSuccess: onDone,
    onError: (err) => {
      if (onFatal(err)) return
      setError(messageOf(err))
      setCode('')
      input.current?.focus()
    },
  })

  // Każde wywołanie zakłada nowy klucz, więc tylko jedno na krok (także w StrictMode).
  const started = useRef(false)
  const start = setup.mutate
  useEffect(() => {
    if (started.current) return
    started.current = true
    start()
  }, [start])

  const copy = async () => {
    if (!setup.data) return
    try {
      await navigator.clipboard.writeText(setup.data.secret)
      notify({ title: 'Skopiowano klucz', tone: 'success' })
    } catch {
      notify({ title: 'Nie udało się skopiować klucza', description: 'Zaznacz go i skopiuj ręcznie.', tone: 'error' })
    }
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    if (!/^\d{6}$/.test(code)) {
      setError('Wpisz 6 cyfr z aplikacji uwierzytelniającej')
      input.current?.focus()
      return
    }
    setError(null)
    confirm.mutate(code)
  }

  return (
    <form onSubmit={onSubmit} noValidate className="auth-form">
      <h1 ref={heading} tabIndex={-1}>
        Włącz logowanie dwuskładnikowe
      </h1>
      <ol className="steps">
        <li>Zainstaluj aplikację uwierzytelniającą, np. Aegis, FreeOTP albo Microsoft Authenticator.</li>
        <li>Zeskanuj kod QR albo przepisz klucz.</li>
        <li>Wpisz kod, który pokaże aplikacja.</li>
      </ol>
      <div className="totp-setup" aria-busy={!qr}>
        {qr ? (
          <img className="totp-qr" src={qr} alt="Kod QR do zeskanowania aplikacją uwierzytelniającą" width={176} height={176} />
        ) : (
          <div className="totp-qr totp-qr-empty" role="status">
            {setup.isError ? 'Brak kodu' : 'Przygotowuję kod…'}
          </div>
        )}
        {setup.data && (
          <div className="totp-secret">
            <p className="field-label" id="klucz-opis">
              Klucz do przepisania
            </p>
            <p className="timecode totp-secret-value" aria-describedby="klucz-opis">
              {grouped(setup.data.secret)}
            </p>
            <Button variant="secondary" onClick={() => void copy()}>
              Kopiuj klucz
            </Button>
          </div>
        )}
      </div>
      <TextField
        ref={input}
        label="Kod jednorazowy"
        inputMode="numeric"
        autoComplete="one-time-code"
        maxLength={6}
        className="field-code"
        value={code}
        error={error}
        onChange={(event) => setCode(event.target.value.replace(/\D/g, ''))}
      />
      <Button type="submit" variant="primary" busy={confirm.isPending} disabled={!setup.data}>
        Włącz i zaloguj
      </Button>
    </form>
  )
}
