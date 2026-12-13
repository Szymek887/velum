import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'
import { useSearchParams } from 'react-router'
import { audit, users } from '../../api/endpoints'
import type { AuditEntry } from '../../api/types'
import { formatDateTime } from '../../format'
import { AUDIT_ACTION, T } from '../../teksty'
import { Button } from '../../ui/Button'
import { SelectField, TextField } from '../../ui/fields'
import { Alert, DataTable, EmptyState, PageHeader, Pager } from '../../ui/parts'
import { Spinner } from '../../ui/Spinner'
import { useAuth } from '../auth/AuthProvider'
import styles from './Admin.module.css'
import { describeDetails, describeObject } from './auditText'

const PAGE_SIZE = 50

/** Dziennik audytu (admin, IOD): filtr zdarzenia i użytkownika w adresie strony, od najnowszych. */
export default function AuditPage() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const [params, setParams] = useSearchParams()
  const action = params.get('akcja') ?? ''
  const userId = params.get('uzytkownik') ?? ''
  const page = Math.max(1, Number(params.get('strona') ?? '1') || 1)

  // IOD nie ma dostępu do listy kont, więc widzi numery użytkowników zamiast loginów.
  const accounts = useQuery({ queryKey: ['users'], queryFn: users.list, enabled: isAdmin })
  const logins = new Map((accounts.data ?? []).map((u) => [u.id, u.login]))
  const who = (id: number | null) => (id === null ? 'system' : (logins.get(id) ?? `użytkownik #${id}`))

  const filter = {
    action: action || undefined,
    user_id: userId ? Number(userId) : undefined,
    limit: PAGE_SIZE,
    offset: (page - 1) * PAGE_SIZE,
  }
  const log = useQuery({
    queryKey: ['audit', filter],
    queryFn: () => audit.list(filter),
    placeholderData: keepPreviousData,
  })
  const pages = Math.max(1, Math.ceil((log.data?.total ?? 0) / PAGE_SIZE))

  const update = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v)
      else next.delete(k)
    }
    if (!('strona' in changes)) next.delete('strona')
    setParams(next)
  }

  return (
    <>
      <PageHeader
        title="Dziennik audytu"
        description="Kto, kiedy i co zrobił w systemie. Wpisy nie zawierają treści materiałów ani danych osobowych z nagrań."
      />
      <Filters
        key={`${action}|${userId}`}
        action={action}
        userId={userId}
        accounts={isAdmin ? (accounts.data ?? []).map((u) => ({ id: u.id, login: u.login })) : null}
        onApply={(a, u) => update({ akcja: a, uzytkownik: u })}
      />
      {log.isPending ? (
        <Spinner label="Wczytywanie dziennika" />
      ) : log.isError ? (
        <Alert tone="danger" title="Nie udało się wczytać dziennika">
          {log.error.message}{' '}
          <Button variant="ghost" onClick={() => void log.refetch()}>
            {T.retry}
          </Button>
        </Alert>
      ) : log.data.items.length === 0 ? (
        <EmptyState title="Brak wpisów">
          {action || userId ? 'Żaden wpis nie pasuje do filtrów.' : 'Dziennik jest pusty.'}
        </EmptyState>
      ) : (
        <>
          <p className={styles.muted} aria-live="polite">
            Wpisów: {log.data.total}
          </p>
          <DataTable caption="Wpisy dziennika audytu">
            <thead>
              <tr>
                <th scope="col">Czas</th>
                <th scope="col">Użytkownik</th>
                <th scope="col">Zdarzenie</th>
                <th scope="col">Obiekt</th>
                <th scope="col">Szczegóły</th>
                <th scope="col">Adres IP</th>
              </tr>
            </thead>
            <tbody>
              {log.data.items.map((e: AuditEntry) => (
                <tr key={e.id}>
                  <td className="tabular">{formatDateTime(e.created_at)}</td>
                  <td>{who(e.user_id)}</td>
                  <td>{AUDIT_ACTION[e.action] ?? e.action}</td>
                  <td title={e.object_id ?? undefined}>{describeObject(e)}</td>
                  <td className={styles.details}>{describeDetails(e.details)}</td>
                  <td className="tabular">{e.ip ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </DataTable>
        </>
      )}
      <Pager label="Strony dziennika" page={page} pages={pages} onPage={(p) => update({ strona: String(p) })} />
    </>
  )
}

function Filters({
  action,
  userId,
  accounts,
  onApply,
}: {
  action: string
  userId: string
  accounts: { id: number; login: string }[] | null
  onApply: (action: string, userId: string) => void
}) {
  const [a, setA] = useState(action)
  const [u, setU] = useState(userId)
  const submit = (e: FormEvent) => {
    e.preventDefault()
    onApply(a, u.trim())
  }
  return (
    <form className={styles.filters} onSubmit={submit} aria-label="Filtry dziennika">
      <SelectField label="Zdarzenie" value={a} onChange={(e) => setA(e.target.value)}>
        <option value="">Wszystkie</option>
        {Object.entries(AUDIT_ACTION).map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </SelectField>
      {accounts ? (
        <SelectField label="Użytkownik" value={u} onChange={(e) => setU(e.target.value)}>
          <option value="">Wszyscy</option>
          {accounts.map((acc) => (
            <option key={acc.id} value={String(acc.id)}>
              {acc.login}
            </option>
          ))}
        </SelectField>
      ) : (
        <TextField
          label="Numer użytkownika"
          type="number"
          min={1}
          inputMode="numeric"
          value={u}
          onChange={(e) => setU(e.target.value)}
        />
      )}
      <div className={styles.filterActions}>
        <Button type="submit" variant="secondary">
          Filtruj
        </Button>
        {action || userId ? (
          <Button variant="ghost" onClick={() => onApply('', '')}>
            Wyczyść filtry
          </Button>
        ) : null}
      </div>
    </form>
  )
}
