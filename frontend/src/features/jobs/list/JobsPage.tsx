import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Download, Eye, FileAudio, FileText, Film, Plus, Trash2 } from 'lucide-react'
import { Fragment, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { ApiError } from '../../../api/client'
import { jobs } from '../../../api/endpoints'
import type { Job, JobStatus } from '../../../api/types'
import { formatBytes, formatDateTime, formatDuration, formatEta, plural } from '../../../format'
import { STATUS } from '../../../teksty'
import { Button } from '../../../ui/Button'
import { ConfirmDialog } from '../../../ui/Dialog'
import { SelectField } from '../../../ui/fields'
import { Alert, DataTable, EmptyState, PageHeader, Pager, ProgressBar, StatusBadge } from '../../../ui/parts'
import { Spinner } from '../../../ui/Spinner'
import { useToast } from '../../../ui/Toast'
import { useAuth } from '../../auth/AuthProvider'
import styles from './JobsPage.module.css'
import { useJobsPolling } from './useJobsPolling'

export const PAGE_SIZE = 20

const FILTERS: (JobStatus | '')[] = ['', 'do_przegladu', 'analiza', 'w_kolejce', 'zatwierdzone', 'eksport', 'gotowe', 'odrzucone', 'blad', 'wygasle']

interface Group {
  batchId: string | null
  jobs: Job[]
}

/** Zadania jednej partii obok siebie pod wspólnym nagłówkiem (WF-06). */
export function groupByBatch(items: Job[]): Group[] {
  const groups: Group[] = []
  for (const job of items) {
    const last = groups.at(-1)
    if (job.batch_id && last && last.batchId === job.batch_id) last.jobs.push(job)
    else groups.push({ batchId: job.batch_id, jobs: [job] })
  }
  return groups
}

function progressText(job: Job): string {
  const percent = `${Math.round(job.progress * 100)}%`
  const eta = formatEta(job.eta_s)
  return eta ? `${percent} · ${eta}` : percent
}

function JobRow({ job, onDelete }: { job: Job; onDelete: (job: Job) => void }) {
  const { user } = useAuth()
  const Icon = job.container === 'mp3' ? FileAudio : Film
  const running = job.status === 'analiza' || job.status === 'eksport'
  return (
    <tr>
      <th scope="row" className={styles.fileCell}>
        <span className={styles.file}>
          <Icon size={18} aria-hidden="true" className={styles.icon} />
          <span>
            <span className={styles.name}>{job.source}</span>
            <span className={styles.meta}>
              {[job.container?.toUpperCase(), job.duration_s !== null ? formatDuration(job.duration_s) : null]
                .filter(Boolean)
                .join(' · ')}
            </span>
          </span>
        </span>
      </th>
      <td className="tabular">{formatDateTime(job.created_at)}</td>
      <td>
        <div className={styles.status}>
          <StatusBadge status={job.status} />
          {running ? (
            <ProgressBar
              value={job.progress}
              label={`${job.status === 'analiza' ? 'Analiza' : 'Eksport'}: ${job.source}`}
              valueText={progressText(job)}
            />
          ) : null}
          {job.status === 'blad' && job.error ? <span className={styles.error}>{job.error}</span> : null}
        </div>
      </td>
      <td>
        <div className={styles.actions}>
          {job.status === 'do_przegladu' ? (
            <Link to={`/zadania/${job.id}/przeglad`} className={styles.primaryLink}>
              <Eye size={16} aria-hidden="true" />
              {user?.role === 'redaktor' ? 'Przejrzyj' : 'Podgląd'}
              <span className="visually-hidden">: {job.source}</span>
            </Link>
          ) : null}
          {job.result ? (
            <>
              <a href={jobs.resultUrl(job.id)} download className={styles.link}>
                <Download size={16} aria-hidden="true" />
                Pobierz
                <span className="visually-hidden">: {job.result.filename}</span>
                <span className={styles.size}>({formatBytes(job.result.size_bytes)})</span>
              </a>
              {job.result.has_subtitles ? (
                <>
                  <a href={jobs.subtitlesUrl(job.id, 'srt')} download className={styles.link}>
                    <FileText size={16} aria-hidden="true" />
                    Napisy SRT
                    <span className="visually-hidden">: {job.source}</span>
                  </a>
                  <a href={jobs.subtitlesUrl(job.id, 'txt')} download className={styles.link}>
                    <FileText size={16} aria-hidden="true" />
                    Transkrypcja
                    <span className="visually-hidden">: {job.source}</span>
                  </a>
                </>
              ) : null}
              <Button
                size="sm"
                variant="ghost"
                icon={<Trash2 size={14} aria-hidden="true" />}
                aria-label={`Usuń wynik: ${job.result.filename}`}
                onClick={() => onDelete(job)}
              >
                Usuń
              </Button>
            </>
          ) : null}
        </div>
      </td>
    </tr>
  )
}

export default function JobsPage() {
  const [params, setParams] = useSearchParams()
  const status = (params.get('status') ?? '') as JobStatus | ''
  const page = Math.max(1, Number(params.get('strona') ?? '1') || 1)
  const filter = { status: status || undefined, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE }
  const query = useJobsPolling(filter)
  const queryClient = useQueryClient()
  const notify = useToast()
  const [toDelete, setToDelete] = useState<Job | null>(null)

  const remove = useMutation({
    mutationFn: (job: Job) => jobs.deleteResult(job.id),
    onSuccess: () => {
      notify('Wynik usunięty z serwera.', 'success')
      setToDelete(null)
      void queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
    onError: (error) => notify(error instanceof ApiError ? error.message : 'Nie udało się usunąć wyniku', 'error'),
  })

  const total = query.data?.total ?? 0
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  const setFilter = (value: string) => {
    const next = new URLSearchParams()
    if (value) next.set('status', value)
    setParams(next)
  }
  const goTo = (target: number) => {
    const next = new URLSearchParams(params)
    next.set('strona', String(target))
    setParams(next)
  }

  return (
    <>
      <PageHeader
        title="Zadania"
        actions={
          <Link to="/zadania/nowe" className={styles.newJob}>
            <Plus size={16} aria-hidden="true" />
            Nowe zadanie
          </Link>
        }
      />
      <div className={styles.toolbar}>
        <SelectField label="Status" value={status} onChange={(e) => setFilter(e.target.value)} className={styles.filter}>
          {FILTERS.map((value) => (
            <option key={value} value={value}>
              {value ? STATUS[value] : 'Wszystkie'}
            </option>
          ))}
        </SelectField>
        <p className={styles.count} aria-live="polite">
          {query.data ? `Zadań: ${total}` : ''}
        </p>
      </div>

      {query.isError ? (
        <Alert tone="danger" title="Nie udało się wczytać zadań">
          {query.error instanceof ApiError ? query.error.message : null}
        </Alert>
      ) : null}
      {query.isPending ? <Spinner label="Wczytywanie zadań" /> : null}
      {query.data && query.data.items.length === 0 ? (
        <EmptyState title={status ? 'Brak zadań o tym statusie' : 'Brak zadań'}>
          {status ? null : <Link to="/zadania/nowe">Wgraj pierwszy materiał</Link>}
        </EmptyState>
      ) : null}
      {query.data && query.data.items.length > 0 ? (
        <DataTable caption="Lista zadań">
          <thead>
            <tr>
              <th scope="col">Plik</th>
              <th scope="col">Utworzone</th>
              <th scope="col">Status</th>
              <th scope="col">Akcje</th>
            </tr>
          </thead>
          <tbody>
            {groupByBatch(query.data.items).map((group, index) => (
              <Fragment key={group.batchId ?? `single-${group.jobs[0].id}-${index}`}>
                {group.batchId && group.jobs.length > 1 ? (
                  <tr className={styles.batch}>
                    <td colSpan={4}>
                      Partia: {group.jobs.length} {plural(group.jobs.length, 'plik', 'pliki', 'plików')} z{' '}
                      {formatDateTime(group.jobs[0].created_at)}
                    </td>
                  </tr>
                ) : null}
                {group.jobs.map((job) => (
                  <JobRow key={job.id} job={job} onDelete={setToDelete} />
                ))}
              </Fragment>
            ))}
          </tbody>
        </DataTable>
      ) : null}

      <Pager label="Strony listy zadań" page={page} pages={pages} onPage={goTo} />

      <ConfirmDialog
        open={toDelete !== null}
        onOpenChange={(open) => !open && setToDelete(null)}
        title="Usunąć wynik?"
        description="Plik wynikowy zostanie trwale usunięty z serwera. Zadanie zostanie na liście, ale wyniku nie będzie można już pobrać."
        confirmLabel="Usuń wynik"
        danger
        pending={remove.isPending}
        onConfirm={() => toDelete && remove.mutate(toDelete)}
      />
    </>
  )
}
