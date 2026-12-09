import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { apiFetch } from '../../api/client'
import { IN_PROGRESS, isInProgress, JOBS_KEY } from '../../api/jobs'
import type { Job, JobStatus, Page } from '../../api/types'
import { useAuth } from '../../auth/context'
import { Button } from '../../components/Button'
import { Dialog } from '../../components/Dialog'
import { useToast } from '../../components/toast-context'
import { messageOf } from '../auth/errors'
import { JobRow, type BatchPosition } from './JobRow'
import './jobs.css'

const PAGE_SIZE = 20

const FILTERS: { key: string; label: string; statuses: readonly JobStatus[] }[] = [
  { key: 'wszystkie', label: 'Wszystkie', statuses: [] },
  { key: 'w-toku', label: 'W toku', statuses: IN_PROGRESS },
  { key: 'do-przegladu', label: 'Do przeglądu', statuses: ['do_przegladu'] },
  { key: 'gotowe', label: 'Gotowe', statuses: ['gotowe'] },
]

/** Pozycja zadania w partii na bieżącej stronie, według kolejności utworzenia. */
function batchPositions(items: Job[]): Map<string, BatchPosition> {
  const groups = new Map<string, Job[]>()
  for (const job of items) {
    if (job.batch_id) groups.set(job.batch_id, [...(groups.get(job.batch_id) ?? []), job])
  }
  const positions = new Map<string, BatchPosition>()
  for (const members of groups.values()) {
    const ordered = [...members].sort((a, b) => a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id))
    ordered.forEach((job, i) => positions.set(job.id, { index: i + 1, count: ordered.length }))
  }
  return positions
}

/** Lista zadań z postępem (WF-11, WF-23, WF-26). */
export function JobsPage({ pollMs = 3000 }: { pollMs?: number }) {
  const { me } = useAuth()
  const notify = useToast()
  const client = useQueryClient()
  const [params] = useSearchParams()
  const filter = FILTERS.find((f) => f.key === params.get('stan')) ?? FILTERS[0]
  const batch = params.get('partia')
  const page = Math.max(1, Number(params.get('strona')) || 1)
  const [toDelete, setToDelete] = useState<Job | null>(null)

  const query = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String((page - 1) * PAGE_SIZE) })
  for (const status of filter.statuses) query.append('status', status)
  if (batch) query.set('batch_id', batch)
  const jobs = useQuery({
    queryKey: [...JOBS_KEY, 'lista', filter.key, batch, page],
    queryFn: () => apiFetch<Page<Job>>(`/api/jobs?${query}`),
    refetchInterval: (q) => (q.state.data?.items.some((job) => isInProgress(job.status)) ? pollMs : false),
  })

  const remove = useMutation({
    mutationFn: (job: Job) => apiFetch(`/api/jobs/${job.id}/result`, { method: 'DELETE' }),
    onSuccess: () => {
      setToDelete(null)
      notify({ title: 'Usunięto wynik', tone: 'success' })
      void client.invalidateQueries({ queryKey: JOBS_KEY })
    },
    onError: (error) => notify({ title: 'Nie udało się usunąć wyniku', description: messageOf(error), tone: 'error' }),
  })

  const link = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params)
    for (const [key, value] of Object.entries(patch)) {
      if (value === null) next.delete(key)
      else next.set(key, value)
    }
    const text = next.toString()
    return text ? `/zadania?${text}` : '/zadania'
  }

  const items = jobs.data?.items ?? []
  const pages = Math.max(1, Math.ceil((jobs.data?.total ?? 0) / PAGE_SIZE))
  const positions = batchPositions(items)

  return (
    <>
      <div className="page-header">
        <h1>Zadania</h1>
        <Link className="btn btn-primary" to="/zadania/nowe">
          Nowe zadanie
        </Link>
      </div>
      <nav aria-label="Filtr stanu" className="filters">
        <ul>
          {FILTERS.map((f) => (
            <li key={f.key}>
              <Link to={link({ stan: f.key === 'wszystkie' ? null : f.key, strona: null })} aria-current={f === filter ? 'page' : undefined}>
                {f.label}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      {batch && (
        <div className="notice batch-notice">
          <p>
            Widzisz zadania jednej partii. <Link to={link({ partia: null, strona: null })}>Pokaż wszystkie partie</Link>
          </p>
        </div>
      )}
      {jobs.isPending && <p role="status">Wczytywanie zadań…</p>}
      {jobs.isError && (
        <div className="alert" role="alert">
          <p>{messageOf(jobs.error)}</p>
        </div>
      )}
      {jobs.data && items.length === 0 && (
        <div className="empty">
          <p>{filter.key === 'wszystkie' && !batch ? 'Nie ma tu jeszcze zadań.' : 'Brak zadań w tym widoku.'}</p>
          {filter.key === 'wszystkie' && !batch && <Link to="/zadania/nowe">Utwórz nowe zadanie</Link>}
        </div>
      )}
      {items.length > 0 && me && (
        <table className="table jobs-table">
          <caption className="visually-hidden">Zadania</caption>
          <thead>
            <tr>
              <th scope="col">Plik</th>
              <th scope="col">Stan</th>
              <th scope="col">Postęp</th>
              <th scope="col">Utworzono</th>
              <th scope="col">Wygasa</th>
              <th scope="col">Działania</th>
            </tr>
          </thead>
          <tbody>
            {items.map((job) => (
              <JobRow key={job.id} job={job} role={me.role} batch={positions.get(job.id) ?? null} onDeleteResult={setToDelete} />
            ))}
          </tbody>
        </table>
      )}
      {pages > 1 && (
        <nav aria-label="Strony listy" className="pager">
          {page > 1 && <Link to={link({ strona: String(page - 1) })}>Poprzednia strona</Link>}
          <span>
            Strona {page} z {pages}
          </span>
          {page < pages && <Link to={link({ strona: String(page + 1) })}>Następna strona</Link>}
        </nav>
      )}
      <Dialog
        open={toDelete !== null}
        onOpenChange={(open) => {
          if (!open) setToDelete(null)
        }}
        tone="danger"
        title="Usunąć wynik?"
        description={toDelete ? `Plik wynikowy ${toDelete.result?.filename ?? ''} zniknie z serwera. Oryginał zostaje w sejfie do końca retencji.` : undefined}
        footer={
          <>
            <Button onClick={() => setToDelete(null)}>Anuluj</Button>
            <Button variant="danger" busy={remove.isPending} onClick={() => toDelete && remove.mutate(toDelete)}>
              Usuń wynik
            </Button>
          </>
        }
      />
    </>
  )
}
