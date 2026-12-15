import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { apiFetch } from '../../api/client'
import type { Retention } from '../../api/types'
import { Button } from '../../components/Button'
import { Field } from '../../components/Field'
import { useToast } from '../../components/toast-context'
import { formatRetention } from '../../format'
import { messageOf } from '../auth/errors'
import './admin.css'

const RETENTION_KEY = ['settings', 'retention'] as const

type Unit = 'sekundy' | 'minuty' | 'godziny' | 'dni'

const UNITS: { value: Unit; label: string; seconds: number }[] = [
  { value: 'sekundy', label: 'sekundy', seconds: 1 },
  { value: 'minuty', label: 'minuty', seconds: 60 },
  { value: 'godziny', label: 'godziny', seconds: 3600 },
  { value: 'dni', label: 'dni', seconds: 86400 },
]

const AMOUNT_ERROR = 'Wpisz liczbę całkowitą większą od zera.'

interface Duration {
  amount: string
  unit: Unit
}

/** Największa jednostka, w której wartość jest liczbą całkowitą (3 dni, nie 259200 s). */
function toDuration(seconds: number): Duration {
  const unit = [...UNITS].reverse().find((u) => seconds % u.seconds === 0) ?? UNITS[0]
  return { amount: String(seconds / unit.seconds), unit: unit.value }
}

function toSeconds(duration: Duration): number | null {
  if (!/^\d+$/.test(duration.amount.trim())) return null
  const amount = Number(duration.amount)
  if (amount < 1) return null
  return amount * UNITS.find((u) => u.value === duration.unit)!.seconds
}

interface DurationFieldProps {
  label: string
  hint: string
  value: Duration
  error?: string
  onChange: (value: Duration) => void
}

function DurationField({ label, hint, value, error, onChange }: DurationFieldProps) {
  return (
    <Field label={label} hint={hint} error={error}>
      {(control) => (
        <span className="duration">
          <input
            {...control}
            className="input"
            type="number"
            min={1}
            step={1}
            inputMode="numeric"
            value={value.amount}
            onChange={(e) => onChange({ ...value, amount: e.target.value })}
          />
          <span className="select">
            <select aria-label={`Jednostka: ${label.toLowerCase()}`} value={value.unit} onChange={(e) => onChange({ ...value, unit: e.target.value as Unit })}>
              {UNITS.map((u) => (
                <option key={u.value} value={u.value}>
                  {u.label}
                </option>
              ))}
            </select>
          </span>
        </span>
      )}
    </Field>
  )
}

/** Retencja oryginałów w sejfie (WF-39, T-27): domyślna i maksymalna dla nowych zadań. */
export function RetentionPage() {
  const retention = useQuery({ queryKey: RETENTION_KEY, queryFn: () => apiFetch<Retention>('/api/settings/retention') })
  return (
    <>
      <div className="page-header">
        <h1>Retencja</h1>
      </div>
      {retention.isPending && <p role="status">Wczytywanie ustawień…</p>}
      {retention.isError && (
        <div className="alert" role="alert">
          <p>{messageOf(retention.error)}</p>
        </div>
      )}
      {retention.data && <RetentionForm settings={retention.data} />}
    </>
  )
}

function RetentionForm({ settings }: { settings: Retention }) {
  const client = useQueryClient()
  const toast = useToast()
  const [standard, setStandard] = useState(() => toDuration(settings.default_retention_s))
  const [maximum, setMaximum] = useState(() => toDuration(settings.max_retention_s))
  const [errors, setErrors] = useState<{ standard?: string; maximum?: string }>({})

  const save = useMutation({
    mutationFn: (body: { default_retention_s: number; max_retention_s: number }) =>
      apiFetch<Retention>('/api/settings/retention', { method: 'PUT', json: body }),
    onSuccess: (saved) => {
      client.setQueryData(RETENTION_KEY, saved)
      toast({ title: 'Zapisano retencję', description: 'Nowe wartości dotyczą nowych zadań. Istniejące zachowują swoją retencję.', tone: 'success' })
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const defaultS = toSeconds(standard)
    const maxS = toSeconds(maximum)
    setErrors({ standard: defaultS === null ? AMOUNT_ERROR : undefined, maximum: maxS === null ? AMOUNT_ERROR : undefined })
    if (defaultS === null || maxS === null) return
    save.mutate({ default_retention_s: defaultS, max_retention_s: maxS })
  }

  return (
    <section className="panel admin-form retention-panel" aria-labelledby="retencja-opis">
      <p id="retencja-opis" className="retention-intro">
        Retencja to czas, przez jaki oryginał zostaje w sejfie po zatwierdzeniu zadania. Potem jest trwale usuwany.
      </p>
      <p className="retention-range">
        Dozwolony zakres: od {formatRetention(settings.min_retention_s)} do {formatRetention(settings.limit_retention_s)}.
      </p>
      <form onSubmit={submit} noValidate>
        <DurationField
          label="Domyślna retencja"
          hint="Proponowana przy każdym nowym zadaniu."
          value={standard}
          error={errors.standard}
          onChange={setStandard}
        />
        <DurationField
          label="Maksymalna retencja"
          hint="Najdłuższa, jaką operator może ustawić w zadaniu."
          value={maximum}
          error={errors.maximum}
          onChange={setMaximum}
        />
        {save.isError && (
          <div className="alert" role="alert">
            <p>{messageOf(save.error)}</p>
          </div>
        )}
        <Button variant="primary" type="submit" busy={save.isPending}>
          Zapisz retencję
        </Button>
      </form>
    </section>
  )
}
