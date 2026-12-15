import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { apiFetch } from '../../api/client'
import type { AuditPage as AuditPageData } from '../../api/types'
import { Button } from '../../components/Button'
import { Field, TextField } from '../../components/Field'
import { formatDateTime, warsawDayStart } from '../../format'
import { messageOf } from '../auth/errors'
import '../admin/admin.css'
import { ACTION_GROUPS, ACTION_LABEL, actionLabel, detailLines, objectLabel } from './labels'

const PAGE_SIZE = 50

interface Filters {
  dzialanie: string
  login: string
  od: string
  do: string
}

/** Dziennik audytu (WF-43) dla administratora i IOD: tylko odczyt, bez żadnych akcji (NF-15). */
export function AuditPage() {
  const [params, setParams] = useSearchParams()
  const filters: Filters = {
    dzialanie: params.get('dzialanie') ?? '',
    login: params.get('login') ?? '',
    od: params.get('od') ?? '',
    do: params.get('do') ?? '',
  }
  const page = Math.max(1, Number(params.get('strona')) || 1)
  const [draft, setDraft] = useState(filters)

  const query = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String((page - 1) * PAGE_SIZE) })
  if (filters.dzialanie) query.set('action', filters.dzialanie)
  if (filters.login.trim()) query.set('login', filters.login.trim())
  if (filters.od) query.set('from', warsawDayStart(filters.od))
  if (filters.do) query.set('to', warsawDayStart(filters.do, 1))

  const log = useQuery({
    queryKey: ['audit', query.toString()],
    queryFn: () => apiFetch<AuditPageData>(`/api/audit?${query}`),
    placeholderData: keepPreviousData,
  })
  const pages = Math.max(1, Math.ceil((log.data?.total ?? 0) / PAGE_SIZE))

  const link = (next: number) => {
    const copy = new URLSearchParams(params)
    copy.set('strona', String(next))
    return `?${copy}`
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const next = new URLSearchParams()
    for (const [key, value] of Object.entries(draft)) if (value.trim()) next.set(key, value.trim())
    setParams(next)
  }

  const set = (key: keyof Filters) => (value: string) => setDraft((d) => ({ ...d, [key]: value }))
  const filtered = Object.values(filters).some(Boolean)

  return (
    <>
      <div className="page-header">
        <h1>Dziennik audytu</h1>
      </div>
      <form className="panel audit-filters" onSubmit={submit} aria-label="Filtry dziennika">
        <Field label="Działanie">
          {(control) => (
            <span className="select">
              <select {...control} value={draft.dzialanie} onChange={(e) => set('dzialanie')(e.target.value)}>
                <option value="">Wszystkie działania</option>
                <optgroup label="Grupy działań">
                  {ACTION_GROUPS.map((g) => (
                    <option key={g.prefix} value={g.prefix}>
                      {g.label}: wszystkie
                    </option>
                  ))}
                </optgroup>
                {ACTION_GROUPS.map((g) => (
                  <optgroup key={g.prefix} label={g.label}>
                    {Object.entries(ACTION_LABEL)
                      .filter(([action]) => action.startsWith(g.prefix))
                      .map(([action, label]) => (
                        <option key={action} value={action}>
                          {label}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </select>
            </span>
          )}
        </Field>
        <TextField label="Login użytkownika" value={draft.login} onChange={(e) => set('login')(e.target.value)} autoComplete="off" spellCheck={false} />
        <TextField label="Od dnia" type="date" value={draft.od} onChange={(e) => set('od')(e.target.value)} />
        <TextField label="Do dnia" type="date" value={draft.do} onChange={(e) => set('do')(e.target.value)} />
        <div className="audit-filter-actions">
          <Button variant="primary" type="submit">
            Filtruj
          </Button>
          {filtered && (
            <Link
              to="?"
              onClick={() => setDraft({ dzialanie: '', login: '', od: '', do: '' })}
            >
              Wyczyść filtry
            </Link>
          )}
        </div>
      </form>

      {log.isPending && <p role="status">Wczytywanie dziennika…</p>}
      {log.isError && (
        <div className="alert" role="alert">
          <p>{messageOf(log.error)}</p>
        </div>
      )}
      {log.data && log.data.items.length === 0 && (
        <div className="empty">
          <p>{filtered ? 'Brak wpisów dla wybranych filtrów.' : 'Dziennik jest pusty.'}</p>
        </div>
      )}
      {log.data && log.data.items.length > 0 && (
        <>
          <p className="muted audit-count">Wpisów: {log.data.total}. Najnowsze na górze.</p>
          <table className="table audit-table">
            <caption className="visually-hidden">Dziennik audytu</caption>
            <thead>
              <tr>
                <th scope="col">Czas</th>
                <th scope="col">Użytkownik</th>
                <th scope="col">Działanie</th>
                <th scope="col">Obiekt</th>
                <th scope="col">Adres IP</th>
                <th scope="col">Szczegóły</th>
              </tr>
            </thead>
            <tbody>
              {log.data.items.map((entry) => {
                const lines = detailLines(entry.details)
                return (
                  <tr key={entry.id}>
                    <td className="nowrap">{formatDateTime(entry.created_at)}</td>
                    <td>{entry.user_login ?? (entry.user_id === null ? 'system' : `konto #${entry.user_id}`)}</td>
                    <td>{actionLabel(entry.action)}</td>
                    <td title={entry.object_id ?? undefined}>{objectLabel(entry.object_type, entry.object_id)}</td>
                    <td className="mono">{entry.ip ?? '—'}</td>
                    <td>
                      {lines.length ? (
                        <ul className="details">
                          {lines.map((line) => (
                            <li key={line}>{line}</li>
                          ))}
                        </ul>
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </>
      )}
      {log.data && pages > 1 && (
        <nav aria-label="Strony dziennika" className="pager">
          {page > 1 && <Link to={link(page - 1)}>Poprzednia strona</Link>}
          <span>
            Strona {page} z {pages}
          </span>
          {page < pages && <Link to={link(page + 1)}>Następna strona</Link>}
        </nav>
      )}
    </>
  )
}
