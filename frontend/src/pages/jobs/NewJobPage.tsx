import { useMutation, useQuery } from '@tanstack/react-query'
import { useMemo, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { ApiError, apiFetch } from '../../api/client'
import type { BatchOut, Reporter, Retention } from '../../api/types'
import { Button } from '../../components/Button'
import { useToast } from '../../components/toast-context'
import { forgetStored, storedUploads, type StoredUpload } from '../../upload/uploader'
import { useUploads } from '../../upload/useUploads'
import { FileQueue } from './FileQueue'
import { CategoriesSection, ReportersSection, RetentionSection } from './JobConfigForm'
import { defaultConfig, jobRequest, retentionError, type JobConfig } from './jobConfig'
import { filesLabel, MAX_FILES } from './labels'
import './jobs.css'

interface Errors {
  categories?: string
  retention?: string
  form?: string
}

/** Nowe zadanie (szkic A, WF-05–WF-10): pliki partii, kategorie, reporterzy, retencja. */
export function NewJobPage() {
  const navigate = useNavigate()
  const notify = useToast()
  const { uploads, snapshots, announcement, add, remove, detach } = useUploads()
  const reporters = useQuery({ queryKey: ['reporters'], queryFn: () => apiFetch<Reporter[]>('/api/reporters') })
  const retention = useQuery({
    queryKey: ['settings', 'retention'],
    queryFn: () => apiFetch<Retention>('/api/settings/retention'),
  })
  const [config, setConfig] = useState<JobConfig | null>(null)
  const [errors, setErrors] = useState<Errors>({})
  const [jobErrors, setJobErrors] = useState<Record<string, string>>({})
  const [started, setStarted] = useState<{ count: number; href: string } | null>(null)
  const [leftovers, setLeftovers] = useState<StoredUpload[]>(storedUploads)

  // Domyślna retencja z ustawień administratora; bez nich ustawienia ogólne.
  const defaults = retention.data ? defaultConfig(retention.data) : retention.isError ? defaultConfig() : null
  const effective = config ?? defaults
  const change = (patch: Partial<JobConfig>) =>
    setConfig((current) => ({ ...(current ?? defaults ?? defaultConfig()), ...patch }))

  const ready = snapshots.filter((s) => s.state === 'ready' && s.uploadId)
  const hasMp3 = snapshots.some((s) => s.state !== 'removed' && (s.media?.container === 'mp3' || s.name.toLowerCase().endsWith('.mp3')))
  const voiceless = useMemo(() => new Set((reporters.data ?? []).filter((r) => !r.has_voice).map((r) => r.id)), [reporters.data])
  const visibleLeftovers = leftovers.filter(
    (entry) => !uploads.some(({ file }) => file.name === entry.name && file.size === entry.size && file.lastModified === entry.lastModified),
  )

  const onFiles = (files: File[]) => {
    const room = MAX_FILES - uploads.length
    if (files.length > room) {
      setErrors((e) => ({ ...e, form: `Partia może mieć najwyżej ${filesLabel(MAX_FILES)}. Pominięto: ${files.slice(Math.max(room, 0)).map((f) => f.name).join(', ')}.` }))
    } else {
      setErrors((e) => ({ ...e, form: undefined }))
    }
    if (room > 0) add(files.slice(0, room))
  }

  const discardLeftover = async (entry: StoredUpload) => {
    try {
      await apiFetch(`/api/uploads/${entry.id}`, { method: 'DELETE' })
    } catch {
      // Wysyłka mogła już wygasnąć na serwerze.
    }
    forgetStored([entry.id])
    setLeftovers(storedUploads())
  }

  const submit = useMutation({
    mutationFn: (body: ReturnType<typeof jobRequest>) => apiFetch<BatchOut>('/api/jobs', { method: 'POST', json: body }),
    onSuccess: (result) => {
      const created = result.results.filter((r) => r.job_id).map((r) => r.upload_id)
      const rejected = Object.fromEntries(result.results.filter((r) => r.error).map((r) => [r.upload_id, r.error as string]))
      forgetStored(created)
      detach(uploads.filter((u) => u.snapshot.uploadId && created.includes(u.snapshot.uploadId)))
      const href = result.batch_id ? `/zadania?partia=${result.batch_id}` : '/zadania'
      if (created.length) notify({ title: `Uruchomiono anonimizację: ${filesLabel(created.length)}`, tone: 'success' })
      if (Object.keys(rejected).length === 0) {
        navigate(href)
        return
      }
      setJobErrors(rejected)
      setStarted(created.length ? { count: created.length, href } : null)
    },
    onError: (error) => {
      const detail = error instanceof ApiError ? error.detail : 'Nie udało się uruchomić anonimizacji'
      setErrors(detail.startsWith('Retencja') ? { retention: detail } : { form: detail })
    },
  })

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    if (!effective) return
    const found: Errors = {}
    const body = jobRequest(effective, ready.map((s) => s.uploadId as string), hasMp3, voiceless)
    if (body.categories.length === 0) found.categories = 'Wybierz co najmniej jedną kategorię'
    const retentionProblem = retentionError(effective, retention.data)
    if (retentionProblem) found.retention = retentionProblem
    setErrors(found)
    setJobErrors({})
    setStarted(null)
    if (Object.keys(found).length === 0) submit.mutate(body)
  }

  return (
    <>
      <div className="page-header">
        <h1>Nowe zadanie anonimizacji</h1>
      </div>
      {effective === null ? (
        <p role="status">Wczytywanie…</p>
      ) : (
        <form className="new-job" onSubmit={onSubmit} noValidate>
          <div className="new-job-grid">
            <div className="new-job-column">
              <section className="panel" aria-labelledby="sekcja-zrodlo">
                <h2 id="sekcja-zrodlo">Źródło materiału</h2>
                <FileQueue
                  uploads={uploads}
                  jobErrors={jobErrors}
                  leftovers={visibleLeftovers}
                  announcement={announcement}
                  onFiles={onFiles}
                  onRemove={(upload) => void remove(upload)}
                  onDiscardLeftover={(entry) => void discardLeftover(entry)}
                />
              </section>
              <ReportersSection config={effective} reporters={reporters.data} hasMp3={hasMp3} onChange={change} />
            </div>
            <div className="new-job-column">
              <CategoriesSection config={effective} hasMp3={hasMp3} error={errors.categories} onChange={change} />
              <RetentionSection config={effective} retention={retention.data} error={errors.retention} onChange={change} />
            </div>
          </div>
          <div className="action-bar">
            <div className="action-bar-messages">
              {errors.form && (
                <p className="alert" role="alert">
                  {errors.form}
                </p>
              )}
              {started && (
                <div className="notice" role="status">
                  <p>
                    Uruchomiono anonimizację: {filesLabel(started.count)}. Pozostałe pliki wymagają poprawek.{' '}
                    <Link to={started.href}>Zobacz uruchomione zadania</Link>
                  </p>
                </div>
              )}
            </div>
            <Button type="submit" variant="primary" disabled={ready.length === 0} busy={submit.isPending}>
              Uruchom anonimizację ({filesLabel(ready.length)})
            </Button>
          </div>
        </form>
      )}
    </>
  )
}
