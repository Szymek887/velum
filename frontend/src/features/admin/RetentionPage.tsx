import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'
import { settings } from '../../api/endpoints'
import type { Retention } from '../../api/types'
import { formatPeriod, splitPeriod } from '../../format'
import { T } from '../../teksty'
import { Button } from '../../ui/Button'
import { PeriodField, type PeriodValue } from '../../ui/fields'
import { Alert, PageHeader, Panel } from '../../ui/parts'
import { Spinner } from '../../ui/Spinner'
import { useToast } from '../../ui/Toast'
import styles from './Admin.module.css'

const toValue = (seconds: number): PeriodValue => {
  const { amount, unit } = splitPeriod(seconds)
  return { amount: String(amount), unit }
}
const toSeconds = (v: PeriodValue) => Number(v.amount) * v.unit

export default function RetentionPage() {
  const query = useQuery({ queryKey: ['settings', 'retention'], queryFn: settings.retention })
  return (
    <>
      <PageHeader
        title="Retencja"
        description="Jak długo po zatwierdzeniu lub odrzuceniu zadania przechowywany jest zaszyfrowany oryginał. Po tym czasie klucz jest niszczony, a pliku nie da się odzyskać."
      />
      {query.isPending ? (
        <Spinner label="Wczytywanie ustawień" />
      ) : query.isError ? (
        <Alert tone="danger" title="Nie udało się wczytać ustawień">
          {query.error.message}{' '}
          <Button variant="ghost" onClick={() => void query.refetch()}>
            {T.retry}
          </Button>
        </Alert>
      ) : (
        <RetentionForm current={query.data} />
      )}
    </>
  )
}

function RetentionForm({ current }: { current: Retention }) {
  const client = useQueryClient()
  const notify = useToast()
  const [def, setDef] = useState(() => toValue(current.default_retention_s))
  const [max, setMax] = useState(() => toValue(current.max_retention_s))
  const [errors, setErrors] = useState<{ def?: string; max?: string }>({})
  const range = `od ${formatPeriod(current.min_retention_s)} do ${formatPeriod(current.limit_retention_s)}`

  const save = useMutation({
    mutationFn: () => settings.setRetention(toSeconds(def), toSeconds(max)),
    onSuccess: (saved) => {
      client.setQueryData(['settings', 'retention'], saved)
      notify('Zapisano ustawienia retencji.', 'success')
    },
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const d = toSeconds(def)
    const m = toSeconds(max)
    const valid = (s: number) =>
      Number.isInteger(s) && s >= current.min_retention_s && s <= current.limit_retention_s
    const next = {
      max: valid(m) ? undefined : `Podaj okres ${range}.`,
      def: !valid(d) ? `Podaj okres ${range}.` : valid(m) && d > m ? 'Domyślny okres nie może być dłuższy niż maksymalny.' : undefined,
    }
    setErrors(next)
    if (!next.def && !next.max) save.mutate()
  }

  return (
    <Panel>
      <form className={styles.form} onSubmit={submit} noValidate>
        <PeriodField
          legend="Okres domyślny"
          value={def}
          onChange={setDef}
          error={errors.def}
          note="Podpowiadany operatorowi przy tworzeniu zadania."
        />
        <PeriodField
          legend="Okres maksymalny"
          value={max}
          onChange={setMax}
          error={errors.max}
          note={`Operator nie ustawi dłuższego okresu. Dopuszczalny zakres: ${range}.`}
        />
        {save.isError && (
          <Alert tone="danger" title="Nie udało się zapisać">
            {save.error.message}
          </Alert>
        )}
        <div className={styles.formActions}>
          <Button type="submit" variant="primary" loading={save.isPending}>
            {T.save}
          </Button>
        </div>
      </form>
    </Panel>
  )
}
